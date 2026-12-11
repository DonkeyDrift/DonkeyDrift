#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""非交互启停核心：drive / web 进程拉起与停止、项目扫描与切换。

从 tui.DriveCommand 与 launcher/server._launch_drive 的启动序列提取，
不带任何 rich/交互，供 Mac 图形启动器 bridge（launcher_bridge.py）调用：

- ``launch_drive``：孤儿清扫 → 复用存活实例或新起 ``donkey web``（等就绪）
  → 起车进程（env 同 tui）→ 写 drive.pid；
- ``drive_status`` / ``stop_drive``：只读状态与按自己 spawn 的进程组终止；
- ``launch_web`` / ``stop_web`` / ``web_status``：TUI 菜单 8（Web UI）口径；
- ``list_projects`` / ``open_project``：复用 tui 的项目扫描/切换逻辑。

约束（务必保持）：

- **杀进程只按自己 spawn 的 pid/进程组**（start_new_session 的 killpg），
  绝不 pkill/宽匹配；复用的外部实例一律不停；
- 不开浏览器（``--open`` 不进命令行；open_browser 仅控制是否给
  ``donkey web`` 传 ``--open``，由 GUI 决定）。
"""

import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from donkeycar.webui_instance import (
    find_live_instance,
    read_instance,
    read_drive_pids,
    write_drive_pids,
    remove_drive_pid_file,
    probe_http_ok,
    sweep_orphan_processes,
    select_car_python,
    takeover_car_processes,
    find_webui_backend_processes,
    _pid_alive,
    _terminate_processes,
    _run_ps_snapshot,
    _descendant_pids,
)
# 项目扫描/切换与 URL 拼接复用 tui 同一套逻辑（任务要求勿重写）
from donkeycar.management.tui import (
    _find_valid_projects,
    _is_valid_project_dir,
    _ensure_myconfig,
    _save_last_project_path,
    _drive_page_url,
    _lan_host,
    _get_bundled_web_ui_path,
)

# Web UI 就绪等待：实例登记出现 + 前端 HTTP 探测（参考 launcher
# _wait_for_web_ready；任务口径：超时 60s 报错，不再返回 warning 照跑）
WEB_READY_TIMEOUT_S = 60.0

# Windows 无 SIGKILL；_SIGKILL 为 None 时跳过第二阶段
_SIGKILL = getattr(signal, "SIGKILL", None)


class LaunchError(RuntimeError):
    """启动/停止失败；code 供 bridge 映射为协议 error.code。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# 进程跟踪（仅本链路 spawn 的进程；跨链路状态只读探测）
# ---------------------------------------------------------------------------

_proc_lock = threading.Lock()
_state = {
    "web": None,        # 本链路 spawn 的 web Popen（复用外部实例时为 None）
    "car": None,        # 本链路 spawn 的车进程 Popen
    "tasks": [],        # 本链路 spawn 的通用任务进程（run/train 等）
    "web_owned": False,
    "car_owned": False,
    "wrote_drive_pids": False,
    "backend_port": None,
    "frontend_port": None,
    "project": None,
}


def _reset_state_for_tests():
    """测试用：清空进程跟踪表（不杀任何进程）。"""
    with _proc_lock:
        for key in ("web", "car", "backend_port", "frontend_port", "project"):
            _state[key] = None
        _state["tasks"] = []
        _state["web_owned"] = False
        _state["car_owned"] = False
        _state["wrote_drive_pids"] = False


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def _venv_bin_dir() -> str:
    """当前 Python 环境的可执行目录（venv 的 bin/Scripts）。

    注意不能 ``Path(sys.executable).resolve().parent``——venv 的 python 是
    指向基础解释器的符号链接，resolve() 会跳出 venv，PATH 前置了解释器
    真实目录，``donkey`` 便解析不到（E2E 实测踩坑）。以 sys.prefix 判定。
    """
    in_venv = (getattr(sys, "base_prefix", sys.prefix) != sys.prefix
               or getattr(sys, "real_prefix", None) is not None)
    if in_venv:
        subdir = "Scripts" if os.name == "nt" else "bin"
        return str(Path(sys.prefix) / subdir)
    return str(Path(sys.executable).parent)


def spawn_env(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """子进程环境：PATH 前置当前解释器目录（固定 donkey CLI =
    <venv>/bin/donkey），并强制 PYTHONUNBUFFERED（stdout 走管道读行时
    不加会整块缓冲，log 事件延迟到进程结束）。"""
    env = os.environ.copy()
    env["PATH"] = _venv_bin_dir() + os.pathsep + env.get("PATH", "")
    env["PYTHONUNBUFFERED"] = "1"
    if extra:
        env.update(extra)
    return env


def terminate_process_group(proc, sig=signal.SIGINT, grace: float = 10.0):
    """终止子进程及其进程组：killpg(sig) → grace 秒 → killpg(SIGKILL)。

    只作用于 proc 自己的进程组（本模块一律 start_new_session=True 启动，
    子进程即组长）；无 killpg 的平台退化为 taskkill /T /F 或 proc.kill。
    已退出的进程直接返回。
    """
    if proc is None:
        return
    if proc.poll() is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(proc.pid, sig)
        except (OSError, SystemError):
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=grace)
        except Exception:
            try:
                if _SIGKILL is not None:
                    os.killpg(proc.pid, _SIGKILL)
                else:
                    proc.kill()
            except (OSError, SystemError):
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    elif sys.platform == "win32":
        # uv shim 是 re-exec 结构，只杀直接子进程会留孤儿（见 tui 同名处理）
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
            )
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    else:
        try:
            proc.terminate()
            proc.wait(timeout=grace)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _proc_exit_code_signal(returncode):
    """Popen.returncode → (code, signal)（POSIX 负值表示被信号杀）。"""
    if returncode is None:
        return None, None
    if returncode < 0:
        return None, -returncode
    return returncode, None


def stream_process_output(proc, source: str,
                          on_event: Optional[Callable] = None):
    """把子进程 stdout/stderr 逐行转成 log 回调（后台 reader 线程）。

    on_event(kind, **fields)：kind="log" 时 fields 为 stream/source/text。
    返回 reader 线程列表（daemon；proc 的管道 EOF 时自然结束）。
    """
    threads = []

    def _pump(stream, stream_name):
        try:
            for line in iter(stream.readline, ""):
                text = line.rstrip("\n").rstrip("\r")
                if on_event is not None:
                    on_event("log", stream=stream_name, source=source, text=text)
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    for stream, name in ((getattr(proc, "stdout", None), "stdout"),
                         (getattr(proc, "stderr", None), "stderr")):
        if stream is None:
            continue
        t = threading.Thread(target=_pump, args=(stream, name), daemon=True)
        t.start()
        threads.append(t)
    return threads


def monitor_process_exit(proc, source: str,
                         on_event: Optional[Callable] = None):
    """子进程退出时推 proc_exit 事件（后台 daemon 线程）。"""

    def _watch():
        try:
            rc = proc.wait()
        except Exception:
            rc = getattr(proc, "returncode", None)
        if on_event is not None:
            code, sig = _proc_exit_code_signal(rc)
            on_event("proc_exit", source=source, code=code, signal=sig)

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    return t


def choose_available_backend_port(preferred_port: int = 8000) -> int:
    """从 preferred_port 起找可用端口（同 tui.DriveCommand 口径）。"""
    port = preferred_port
    while port < preferred_port + 100:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("0.0.0.0", port))
                return port
            except OSError:
                port += 1
    return preferred_port


def get_drive_api_server_url(backend_port: int = 8000) -> str:
    """车端回连的 Drive API WS 地址（env 覆盖优先，同 tui）。"""
    server_url = os.environ.get("DRIVE_API_SERVER_URL")
    if server_url:
        return server_url
    host = os.environ.get("DRIVE_API_PUBLIC_HOST")
    if host:
        return f"ws://{host}:{backend_port}/api/drive/ws"
    return f"ws://localhost:{backend_port}/api/drive/ws"


def drive_page_url(frontend_port: int) -> str:
    """Drive 页面 URL（局域网 IP + ?token=，同 tui._drive_page_url）。"""
    return _drive_page_url(_lan_host(), frontend_port)


def web_page_url(frontend_port: int) -> str:
    """Web UI 根页面 URL；有访问令牌时拼 ?token= 过鉴权门。"""
    host = _lan_host()
    token = ""
    try:
        from donkeycar.management.tui import _drive_api_token
        token = _drive_api_token()
    except Exception:
        token = ""
    if token:
        return f"http://{host}:{frontend_port}/?token={token}"
    return f"http://{host}:{frontend_port}/"


def wait_for_web_ready(web_proc, timeout: float = WEB_READY_TIMEOUT_S) -> Tuple[int, int]:
    """等 ``donkey web`` 就绪并回读实例登记的实际端口。

    两级等待（同 launcher._wait_for_web_ready）：新登记出现 → 前端 ``/``
    HTTP 探测通过。web 提前退出或超时抛 LaunchError（任务口径 60s 报错）。
    """
    started_after = time.time()
    deadline = started_after + timeout
    inst = None
    while time.time() < deadline:
        inst = read_instance()
        if inst and float(inst.get("started_at") or 0.0) >= started_after:
            break
        if web_proc is not None and web_proc.poll() is not None:
            raise LaunchError("web_exited",
                              "donkey web 进程提前退出（依赖缺失/构建失败等）")
        time.sleep(0.5)
    else:
        raise LaunchError("web_timeout",
                          f"Web UI 在 {timeout:.0f}s 内未就绪（实例登记未出现）")

    actual_frontend = int(inst["frontend_port"])
    actual_backend = int(inst["backend_port"])
    while time.time() < deadline:
        if probe_http_ok(actual_frontend, "/"):
            return actual_frontend, actual_backend
        time.sleep(0.5)
    raise LaunchError("web_timeout",
                      f"Web UI 前端端口 {actual_frontend} 在 {timeout:.0f}s 内探测未通过")


def web_command(backend_port: Optional[int] = None,
                open_browser: bool = False,
                route: Optional[str] = None) -> List[str]:
    """构造 ``donkey web`` 命令行（bridge 口径：不主动开浏览器）。

    ``--open`` 仅当 open_browser=True（GUI 显式决定）才带上；
    ``--backend-host 0.0.0.0`` 显式对外监听（P0 默认仅回环，实车/局域网必带）。
    """
    cmd = ["donkey", "web", "--install-deps"]
    web_ui_path = _get_bundled_web_ui_path()
    if web_ui_path is not None:
        cmd.extend(["--path", str(web_ui_path)])
    if backend_port is not None:
        cmd.extend(["--backend-port", str(int(backend_port))])
    cmd.extend(["--backend-host",
                os.environ.get("DRIVE_WEB_HOST", "").strip() or "0.0.0.0"])
    if route:
        cmd.extend(["--route", route])
    if open_browser:
        cmd.append("--open")
    return cmd


def startup_sweep() -> dict:
    """App 启动孤儿清扫：只清「真孤儿」，不打断在跑链路。

    与 drive 启动时的全量接管（``sweep_orphan_processes``，TUI 同口径，
    新 drive 抢占车端槽位前清场）不同，这里保护：

    - ``drive.pid`` 登记且存活的车进程（TUI/其它链路起的 drive 不受
      App 启动影响，与「只展示不控制」一致）；
    - ``webui.json`` 登记实例的整个进程树（同 sweep 的 uvicorn 保护）。

    只清「无登记」车端与游离 uvicorn。返回
    ``{"car_pids", "backend_pids", "protected_car_pids"}``。
    """
    protected_cars = [pid for pid in read_drive_pids() if _pid_alive(pid)]
    car_pids = takeover_car_processes(exclude_pids=protected_cars or None)
    inst = find_live_instance()
    protected_web = []
    if inst:
        snapshot = _run_ps_snapshot()
        protected_web = [int(inst["pid"])] + _descendant_pids(
            int(inst["pid"]), snapshot)
    backend_pids = find_webui_backend_processes(protected_pids=protected_web)
    if backend_pids:
        _terminate_processes(backend_pids, grace_s=1.0)
    return {"car_pids": list(car_pids), "backend_pids": list(backend_pids),
            "protected_car_pids": protected_cars}


# ---------------------------------------------------------------------------
# drive 启停
# ---------------------------------------------------------------------------

def launch_drive(project_dir: Optional[os.PathLike] = None,
                 model: Optional[str] = None,
                 on_event: Optional[Callable] = None) -> dict:
    """一键拉起 drive：web（复用或新起）+ 车进程。

    返回 ``{url, reused, web_pid, car_pid, backend_port}``：

    - 复用存活实例时 web_pid 记登记 pid、reused=True 且不代管 web；
    - 新起 web 时先等就绪（60s 超时报 LaunchError）再起车，使车端连接
      实际后端端口；
    - 项目目录无效时同 tui：仅拉 Web Console，car_pid 为 None。
    """
    emit = on_event or (lambda kind, **fields: None)
    project = Path(project_dir) if project_dir is not None else Path.cwd()

    # 孤儿清扫（与 tui DriveCommand / launcher _launch_drive 同口径）
    swept = sweep_orphan_processes()
    cleaned = []
    if swept["car_pids"]:
        cleaned.append(f"车端 {swept['car_pids']}")
    if swept["backend_pids"]:
        cleaned.append(f"Web 后端 {swept['backend_pids']}")
    if cleaned:
        emit("log", stream="stdout", source="bridge",
             text="检测到孤儿进程，已清理: " + "、".join(cleaned))
    emit("status", domain="drive", data={"stage": "sweeped",
                                         "car_pids": swept["car_pids"],
                                         "backend_pids": swept["backend_pids"]})

    inst = find_live_instance()
    if inst:
        reused = True
        backend_port = int(inst["backend_port"])
        frontend_port = int(inst["frontend_port"])
        web_pid = int(inst["pid"])
        emit("log", stream="stdout", source="bridge",
             text=f"复用运行中的 Web UI 实例 (backend=:{backend_port} "
                  f"frontend=:{frontend_port})")
        emit("status", domain="drive",
             data={"stage": "reused_instance", "backend_port": backend_port,
                   "frontend_port": frontend_port})
    else:
        reused = False
        backend_port = choose_available_backend_port(8000)
        cmd = web_command(backend_port=backend_port, route="/drive")
        emit("status", domain="drive",
             data={"stage": "starting_web", "command": cmd,
                   "backend_port": backend_port})
        try:
            web_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=spawn_env(),
                start_new_session=True,
            )
        except FileNotFoundError:
            raise LaunchError("launch_failed",
                              "未找到 donkey 命令，请确认 donkeycar 已正确安装")
        except Exception as e:
            raise LaunchError("launch_failed", f"启动 Web 进程失败: {e}")
        with _proc_lock:
            _state["web"] = web_proc
            _state["web_owned"] = True
        stream_process_output(web_proc, "web", on_event)
        monitor_process_exit(web_proc, "web", on_event)
        frontend_port, backend_port = wait_for_web_ready(web_proc)
        web_pid = web_proc.pid
        emit("status", domain="drive",
             data={"stage": "web_ready", "backend_port": backend_port,
                   "frontend_port": frontend_port})

    has_car = _is_valid_project_dir(project)
    car_pid = None
    if has_car:
        car_cmd = [select_car_python(), "manage.py", "drive"]
        if model:
            car_cmd.extend(["--model", str(model)])
        car_env = spawn_env()
        car_env["DRIVE_API_SERVER_URL"] = get_drive_api_server_url(backend_port)
        # 探针开关由启动 bridge 前的 shell env 决定；显式归一化 0/1（同 tui）
        probe = os.environ.get(
            "DRIVE_WEBRTC_LATENCY_PROBE", "").strip() in ("1", "true", "True")
        car_env["DRIVE_WEBRTC_LATENCY_PROBE"] = "1" if probe else "0"
        car_env.setdefault(
            "DRIVE_WEB_CONSOLE_URL", f"http://{_lan_host()}:{frontend_port}")
        emit("status", domain="drive",
             data={"stage": "starting_car", "command": car_cmd,
                   "project": str(project)})
        try:
            car_proc = subprocess.Popen(
                car_cmd,
                cwd=str(project),
                env=car_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=True,
            )
        except Exception as e:
            raise LaunchError("launch_failed", f"启动车进程失败: {e}")
        with _proc_lock:
            _state["car"] = car_proc
            _state["car_owned"] = True
            _state["project"] = str(project)
            # 只记车进程（web pid 写进 drive.pid 会让下轮启动误杀 Web UI）
            write_drive_pids([car_proc.pid])
            _state["wrote_drive_pids"] = True
        stream_process_output(car_proc, "car", on_event)
        monitor_process_exit(car_proc, "car", on_event)
        car_pid = car_proc.pid
    else:
        # 与 tui 一致：未进入 mycar 项目时只开 Web Console，不启动车辆进程
        emit("log", stream="stdout", source="bridge",
             text=f"目录 {project} 不是有效 mycar 项目（缺 manage.py/myconfig.py），"
                  "仅启动 Web Console，不启动车辆进程")
        remove_drive_pid_file()
        with _proc_lock:
            _state["wrote_drive_pids"] = False

    url = drive_page_url(frontend_port)
    emit("status", domain="drive",
         data={"stage": "launched", "url": url, "reused": reused,
               "web_pid": web_pid, "car_pid": car_pid,
               "backend_port": backend_port})
    return {
        "url": url,
        "reused": reused,
        "web_pid": web_pid,
        "car_pid": car_pid,
        "backend_port": backend_port,
    }


def drive_status() -> dict:
    """drive 当前状态（只读；web 含外部链路实例）。

    返回 ``{running, web:{running,pid}, car:{running,pid}, url, instance}``。
    car 进程：本链路 spawn 的优先，否则按 drive.pid 存活探测（只读，
    不属于本链路的车进程不会被 stop_drive 杀）。
    """
    inst = find_live_instance()
    web_running = inst is not None
    web_pid = int(inst["pid"]) if inst else None

    car_pid = None
    car_running = False
    with _proc_lock:
        car_proc = _state.get("car")
    if car_proc is not None and car_proc.poll() is None:
        car_pid = car_proc.pid
        car_running = True
    else:
        # 只读探测 drive.pid（TUI/其它链路起的车也如实上报）
        for pid in read_drive_pids():
            if _pid_alive(pid):
                car_pid = pid
                car_running = True
                break

    url = None
    if inst:
        url = drive_page_url(int(inst["frontend_port"]))

    return {
        "running": bool(web_running or car_running),
        "web": {"running": web_running, "pid": web_pid},
        "car": {"running": car_running, "pid": car_pid},
        "url": url,
        "instance": inst,
    }


def stop_drive(owned_web: bool = False) -> dict:
    """停止本链路的车进程（进程组 SIGINT→10s→SIGKILL）并清 drive.pid。

    owned_web=True 时连本链路起的 web 一起停；复用的外部 web 不停。
    只杀自己 spawn 的进程，drive.pid 里非本链路的车进程不动。
    """
    stopped = []
    with _proc_lock:
        car_proc = _state.get("car")
        web_proc = _state.get("web")
        web_owned = _state.get("web_owned", False)
        wrote_pids = _state.get("wrote_drive_pids", False)

    if car_proc is not None:
        terminate_process_group(car_proc, sig=signal.SIGINT, grace=10.0)
        stopped.append("car")
        with _proc_lock:
            _state["car"] = None
            _state["car_owned"] = False
        if wrote_pids:
            remove_drive_pid_file()
            with _proc_lock:
                _state["wrote_drive_pids"] = False

    if owned_web and web_proc is not None and web_owned:
        terminate_process_group(web_proc, sig=signal.SIGINT, grace=10.0)
        stopped.append("web")
        with _proc_lock:
            _state["web"] = None
            _state["web_owned"] = False
            _state["backend_port"] = None
            _state["frontend_port"] = None

    return {"stopped": stopped}


# ---------------------------------------------------------------------------
# web 启停（TUI 菜单 8）
# ---------------------------------------------------------------------------

def launch_web(open_browser: bool = False,
               on_event: Optional[Callable] = None) -> dict:
    """启动 Web UI（前后端）：``donkey web --install-deps --path <bundled>
    --backend-host 0.0.0.0``；``--open`` 仅当 open_browser=True 才带
    （GUI 决定，bridge 自己不开浏览器）。

    存活实例直接复用（不代管）。返回 ``{url, pid, backend_port}``。
    """
    emit = on_event or (lambda kind, **fields: None)
    inst = find_live_instance()
    if inst:
        emit("log", stream="stdout", source="bridge",
             text=f"复用运行中的 Web UI 实例 (backend=:{inst['backend_port']})")
        return {
            "url": web_page_url(int(inst["frontend_port"])),
            "pid": int(inst["pid"]),
            "backend_port": int(inst["backend_port"]),
        }

    backend_port = choose_available_backend_port(8000)
    cmd = web_command(backend_port=backend_port, open_browser=open_browser)
    emit("status", domain="web",
         data={"stage": "starting", "command": cmd,
               "backend_port": backend_port})
    try:
        web_proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=spawn_env(),
            start_new_session=True,
        )
    except FileNotFoundError:
        raise LaunchError("launch_failed",
                          "未找到 donkey 命令，请确认 donkeycar 已正确安装")
    except Exception as e:
        raise LaunchError("launch_failed", f"启动 Web 进程失败: {e}")

    with _proc_lock:
        _state["web"] = web_proc
        _state["web_owned"] = True
    stream_process_output(web_proc, "web", on_event)
    monitor_process_exit(web_proc, "web", on_event)
    frontend_port, backend_port = wait_for_web_ready(web_proc)
    with _proc_lock:
        _state["backend_port"] = backend_port
        _state["frontend_port"] = frontend_port

    url = web_page_url(frontend_port)
    emit("status", domain="web",
         data={"stage": "ready", "url": url, "pid": web_proc.pid,
               "backend_port": backend_port})
    return {"url": url, "pid": web_proc.pid, "backend_port": backend_port}


def stop_web() -> dict:
    """停止本链路起的 web 进程；外部/复用实例不动。"""
    stopped = []
    with _proc_lock:
        web_proc = _state.get("web")
        web_owned = _state.get("web_owned", False)
    if web_proc is not None and web_owned:
        terminate_process_group(web_proc, sig=signal.SIGINT, grace=10.0)
        stopped.append("web")
    with _proc_lock:
        _state["web"] = None
        _state["web_owned"] = False
        _state["backend_port"] = None
        _state["frontend_port"] = None
    return {"stopped": stopped}


def web_status() -> dict:
    """web 当前状态（含外部链路实例；owned 标记是否本链路代管）。"""
    inst = find_live_instance()
    with _proc_lock:
        web_proc = _state.get("web")
        web_owned = _state.get("web_owned", False)
    if web_proc is not None and web_proc.poll() is None:
        return {
            "running": True,
            "pid": web_proc.pid,
            "owned": web_owned,
            "backend_port": int(inst["backend_port"]) if inst else None,
            "url": web_page_url(int(inst["frontend_port"])) if inst else None,
        }
    if inst:
        return {
            "running": True,
            "pid": int(inst["pid"]),
            "owned": False,
            "backend_port": int(inst["backend_port"]),
            "url": web_page_url(int(inst["frontend_port"])),
        }
    return {"running": False, "pid": None, "owned": False,
            "backend_port": None, "url": None}


# ---------------------------------------------------------------------------
# 项目扫描 / 切换
# ---------------------------------------------------------------------------

def list_projects() -> List[Dict[str, str]]:
    """扫描 ~/projects 下有效的 mycar 项目（同 tui._find_valid_projects）。"""
    projects = []
    for p in _find_valid_projects():
        projects.append({"path": str(p), "name": p.name})
    return projects


def open_project(path) -> dict:
    """切换 bridge 当前项目目录（chdir + 补 myconfig + 记上次项目）。

    无效项目抛 LaunchError("invalid_project")。
    """
    candidate = Path(os.path.expanduser(str(path).strip()))
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    try:
        candidate = candidate.resolve()
    except OSError as e:
        raise LaunchError("invalid_project", f"路径无法解析: {path} ({e})")
    if not _is_valid_project_dir(candidate):
        raise LaunchError(
            "invalid_project",
            f"不是有效的 mycar 项目（需同时包含 manage.py 和 myconfig.py/config.py）: {candidate}")
    try:
        os.chdir(candidate)
    except OSError as e:
        raise LaunchError("invalid_project", f"切换目录失败: {e}")
    _ensure_myconfig(candidate)  # 缺 myconfig.py 时补模板（同 tui）
    _save_last_project_path(candidate)
    return {"project": str(candidate)}


def register_task(proc):
    """登记本链路 spawn 的通用任务进程（shutdown 时统一清理）。"""
    with _proc_lock:
        _state["tasks"].append(proc)


def unregister_task(proc):
    with _proc_lock:
        try:
            _state["tasks"].remove(proc)
        except ValueError:
            pass


def spawn_cleanup() -> List[str]:
    """杀光本链路 spawn 的全部子进程（进程组口径同 base._terminate_process：
    SIGTERM→5s→SIGKILL），并释放本链路持有的 drive.pid 登记。

    返回被终止的标签列表（"car"/"web"/"task"）。只作用于自己 spawn 的进程。
    """
    stopped = []
    with _proc_lock:
        procs = []
        if _state.get("car") is not None:
            procs.append(("car", _state["car"]))
        if _state.get("web") is not None and _state.get("web_owned"):
            procs.append(("web", _state["web"]))
        for t in list(_state.get("tasks") or []):
            procs.append(("task", t))
        wrote_pids = _state.get("wrote_drive_pids", False)
        for key in ("web", "car", "backend_port", "frontend_port", "project"):
            _state[key] = None
        _state["tasks"] = []
        _state["web_owned"] = False
        _state["car_owned"] = False
        _state["wrote_drive_pids"] = False

    for label, proc in procs:
        try:
            terminate_process_group(proc, sig=signal.SIGTERM, grace=5.0)
            stopped.append(label)
        except Exception:
            pass
    if wrote_pids:
        remove_drive_pid_file()
    return stopped
