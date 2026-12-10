"""DonkeyDrifter Web Launcher 服务端模块。

基于 Python 标准库 http.server 实现，提供浏览器端的 TUI 菜单复刻和
一键启动 donkey web + manage.py drive 的能力。
仅依赖标准库，无需 Flask/FastAPI 等第三方框架。
"""

import concurrent.futures
import http.server
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
import urllib.request
from urllib.parse import urlparse, quote, parse_qs, parse_qsl, urlencode

from donkeycar._version import __version__
from donkeycar import findcar
from donkeycar.launcher.dc_discovery import find_drifter_console
from donkeycar.launcher.kimi_web import _entry_host, launch_kimi_code_web
from donkeycar.launcher.dsh_web import _entry_url_for_client, launch_dsh_web
from donkeycar.launcher.terminal import handle_terminal_ws, kill_session
from donkeycar.launcher import auth as launch_auth
from donkeycar.deployment import collect_deployment_warnings
from donkeycar.webui_instance import (
    probe_http_ok,
    find_live_instance,
    read_instance,
    read_drive_model,
    write_drive_pids,
    remove_drive_pid_file,
    kill_previous_car_processes,
    select_car_python,
)


# ── 图标静态文件 ────────────────────────────────────────────────────

# URL 路径 → (文件名, Content-Type)，文件位于本模块同目录。
# favicon.svg 是 Safari 固定标签页的 mask-icon（单色头盔描摹自 logo.png），
# apple-touch-icon 用于 Safari 收藏/书签，favicon.ico 兼容旧路径请求。
_ICON_FILES = {
    "/favicon.png": ("donkey_favicon.png", "image/png"),
    "/favicon.ico": ("donkey_favicon.ico", "image/x-icon"),
    "/favicon.svg": ("donkey_favicon.svg", "image/svg+xml"),
    "/apple-touch-icon.png": ("donkey_touch_icon.png", "image/png"),
}

# 上位机终端（/terminal）静态资源目录与白名单：URL 路径段 → (文件名, Content-Type)。
# xterm.js / addon-fit.js 为 MIT 许可的 vendored 依赖（LICENSE-xterm.txt）。
_TERMINAL_STATIC_DIR = Path(__file__).parent / "terminal_static"
_TERMINAL_STATIC_FILES = {
    "xterm.js": ("xterm.js", "text/javascript; charset=utf-8"),
    "xterm.css": ("xterm.css", "text/css; charset=utf-8"),
    "addon-fit.js": ("addon-fit.js", "text/javascript; charset=utf-8"),
    "LICENSE-xterm.txt": ("LICENSE-xterm.txt", "text/plain; charset=utf-8"),
    "zcode.png": ("zcode.png", "image/png"),
}


# ── 项目查找与端口选择 ──────────────────────────────────────────────

def _is_valid_project_dir(project_path):
    """检查目录是否为有效的 mycar 项目。"""
    project_path = Path(project_path)
    return (project_path / "manage.py").exists() and \
           (project_path / "myconfig.py").exists()


def _find_mycar_project():
    """查找 mycar 项目路径：先检查 CWD，再搜索已知路径。"""
    # 检查当前工作目录
    cwd = Path.cwd()
    if _is_valid_project_dir(cwd):
        return cwd
    # 搜索 ~/projects/mycar（按运行用户家目录展开）
    known_path = Path.home() / "projects" / "mycar"
    if _is_valid_project_dir(known_path):
        return known_path
    return None


def _get_bundled_web_ui_path():
    """获取随源码仓库提供的 Web UI 目录。

    server.py 位于 donkeycar/launcher/server.py，
    parents[2] 即仓库根目录。
    """
    web_ui_path = Path(__file__).resolve().parents[2] / "web_ui"
    if (web_ui_path / "frontend").is_dir() and \
       (web_ui_path / "backend").is_dir():
        return web_ui_path
    return None


def _choose_available_backend_port(preferred_port=8100):
    """从 preferred_port 开始寻找可用端口，最多尝试 100 个。"""
    port = preferred_port
    while port < preferred_port + 100:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("0.0.0.0", port))
                return port
            except OSError:
                port += 1
    return preferred_port


# ── 进程跟踪 ──────────────────────────────────────────────────────

_proc_lock = threading.Lock()
_processes = {
    "web": None,
    "car": None,
    "backend_port": None,
    "frontend_port": None,
    "project": None,
}

# issue #134：donkey web 就绪等待（实例登记 + 前端 HTTP 探测）总超时（秒）。
# 首次启动可能触发 npm 依赖检查/安装，取宽裕值。
WEB_READY_TIMEOUT_S = 90.0


def _wait_for_web_ready(web_proc, frontend_port, backend_port,
                        timeout=None):
    """等 donkey web 就绪，返回 (实际 frontend_port, 实际 backend_port, warning)。

    issue #134：`donkey web` 在后端端口可连后才写实例登记
    （~/.donkeycar/webui.json），登记里是 vite/uvicorn 实际监听的端口——
    即使端口被占二次改选，这里也能回读到正确值。两级等待：

    1. 等出现 started_at 不早于本函数调用时刻的新登记（即本次启动写入，
       覆盖 pid 匹配与并发链路代写两种情况）；
    2. GET 实际 frontend_port 的 / 直到通（vite 冷启动完成、真正可服务
       页面）。

    web 进程提前退出（依赖缺失等）或任一级超时：不抛错，带 warning
    返回入参端口，让跳转照常进行、用户可见提示。
    """
    if timeout is None:
        timeout = WEB_READY_TIMEOUT_S
    started_after = time.time()
    deadline = started_after + timeout
    inst = None
    while time.time() < deadline:
        inst = read_instance()
        if inst and float(inst.get("started_at") or 0.0) >= started_after:
            break
        if web_proc.poll() is not None:
            return (frontend_port, backend_port,
                    "donkey web 进程提前退出，页面可能加载失败")
        time.sleep(0.5)
    else:
        return (frontend_port, backend_port,
                f"Web UI 在 {timeout:.0f}s 内未就绪，页面可能仍在启动")

    actual_frontend = int(inst["frontend_port"])
    actual_backend = int(inst["backend_port"])
    while time.time() < deadline:
        if probe_http_ok(actual_frontend, "/"):
            return (actual_frontend, actual_backend, None)
        time.sleep(0.5)
    return (actual_frontend, actual_backend,
            "前端端口已登记但 HTTP 探测未通过，页面可能仍在启动")


def _drive_web_token() -> str:
    """Web 后端访问令牌（跳转 URL 带 ?token= 过后端鉴权门用）。

    只读 ``DRIVE_API_TOKEN`` 环境变量 / ``~/.donkeycar/drive_api.token``，
    绝不生成——令牌由后端（web_ui/backend/auth.py）生成落盘，避免两进程
    竞态各生成一把互相不认。取不到返回 ""（后端关闭鉴权时的常态）。
    """
    token = os.environ.get("DRIVE_API_TOKEN", "").strip()
    if token:
        return token
    try:
        return (Path.home() / ".donkeycar" / "drive_api.token").read_text(
            encoding="utf-8").strip()
    except OSError:
        return ""


def _launch_drive():
    """启动 donkey web + manage.py drive，返回结果字典。

    issue #127：先只杀上一次的车进程（manage.py drive，释放摄像头等
    硬件），再探测存活的 Web UI 实例（~/.donkeycar/webui.json）——
    存活则复用、只起新车进程；没有才用默认端口（8000/5188）新起
    `donkey web`（由其自行登记实例）。不再 pkill 互杀、不再端口漂移。

    issue #134：新起 web 时等它就绪（实例登记出现 + 前端 HTTP 探测
    通过）才返回 launched，并回读登记里的实际端口——跳转页重定向的
    端口一定是 vite 真正监听的端口；车进程也改在就绪后启动，连接
    实际后端端口。探测超时不报错，返回 warning 提示照常跳转。
    """
    with _proc_lock:
        # 只杀上一次的车进程；web 前后端进程保留复用
        kill_previous_car_processes()

        # 查找 mycar 项目
        project_path = _find_mycar_project()
        if project_path is None:
            return {
                "status": "error",
                "error": "未找到有效的 mycar 项目"
                         "（需包含 manage.py 和 myconfig.py）",
            }

        # 探测存活的 Web UI 实例（donkey web / donkey drive 启动时登记）
        inst = find_live_instance()

        # 部署诊断（Tony 部署守护）：找到项目后计算一次，复用/新起 Web
        # 都保留；顺带写安全日志（只输出警告文本，绝不含令牌/带令牌 URL）
        deployment_warnings = collect_deployment_warnings(
            car_path=project_path, web_instance=inst)
        for deploy_warning in deployment_warnings:
            print(f"[launcher] 部署警告: {deploy_warning}")

        creationflags = (
            subprocess.CREATE_NEW_PROCESS_GROUP
            if sys.platform == "win32" else 0
        )

        if inst:
            # 复用已有实例：只启动车进程，连回已有后端
            backend_port = inst["backend_port"]
            frontend_port = inst["frontend_port"]
            web_proc = None
            print(f"[launcher] 复用运行中的 Web UI 实例 "
                  f"(backend=:{backend_port} frontend=:{frontend_port})")
        else:
            # 无实例：用默认端口新起 donkey web（不再从 8100 漂移），
            # web 进程启动成功后自行登记实例
            backend_port = _choose_available_backend_port(8000)
            frontend_port = _choose_available_backend_port(5188)
            web_ui_path = _get_bundled_web_ui_path()
            # 首次启动常见前后端依赖未完整安装；交给 donkey web 自恢复，
            # 避免 launcher 只给出提示却仍直接进入构建失败。
            web_cmd = ["donkey", "web", "--install-deps"]
            if web_ui_path is not None:
                web_cmd.extend(["--path", str(web_ui_path)])
            web_cmd.extend(["--backend-port", str(backend_port)])
            web_cmd.extend(["--frontend-port", str(frontend_port)])
            # 实车部署显式对外监听（P0 安全默认只绑 127.0.0.1）：遥控浏览器
            # 在局域网另一台设备上，须能直连后端；非本机访问由后端令牌鉴权
            # 把守（web_ui/backend/auth.py），跳转 URL 携带 ?token= 交接。
            web_cmd.extend(["--backend-host", "0.0.0.0"])

        # 启动 web 进程（复用实例时不起）
        warning = None
        try:
            if inst is None:
                web_proc = subprocess.Popen(
                    web_cmd,
                    stdin=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
        except FileNotFoundError:
            return {
                "status": "error",
                "error": "未找到 donkey 命令，请确认 donkeycar 已正确安装",
            }
        except Exception as e:
            return {
                "status": "error",
                "error": f"启动进程失败: {e}",
            }

        # issue #134：新起 web 时等它真正就绪再继续——等 donkey web 写入
        # 实例登记（内含 vite/uvicorn 实际监听的端口，覆盖端口被占二次
        # 改选的情况），并探测前端 HTTP 可访问；跳转页拿到 launched 时
        # 前端已能服务页面。车进程也改在就绪后启动，使其连接实际后端。
        if inst is None:
            frontend_port, backend_port, warning = _wait_for_web_ready(
                web_proc, frontend_port, backend_port,
            )
            if warning is not None:
                # web 进程提前退出（前端构建失败/依赖缺失等）必然失败：
                # 兜底端口（入参 5188）在生产模式下从不监听，照常跳转只会
                # 把用户带去死端口（Safari 报"无法连接服务器"）——改报
                # error，让跳转页显示原因而不是重定向。
                if web_proc.poll() is not None:
                    return {
                        "status": "error",
                        "error": f"Web UI 启动失败：{warning}，"
                                 "详情见 launcher 日志"
                                 "（journalctl --user -u "
                                 "donkeydrifter-launcher）",
                    }
                # 仍在启动中但超时：登记未出现时兜底返回的是入参 5188——
                # 生产模式（bundled web ui）前端由后端端口托管（#135），
                # 5188 从不监听，修正为后端端口，避免跳转目标必死。
                if (web_ui_path is not None
                        and frontend_port != backend_port
                        and read_instance() is None):
                    frontend_port = backend_port

        # 构建 car 命令（DRIVE_API_SERVER_URL 用实际后端端口）
        car_cmd = [select_car_python(), "manage.py", "drive"]

        # issue #003：附加 web_ui 选定的自动驾驶模型（持久化于
        # ~/.donkeycar/drive_model.json）；记录指向的文件已不存在时
        # 回退为无模型启动，避免 manage.py 加载失败反复退出。
        selected = read_drive_model()
        if selected is not None:
            selected_path = selected["model"]
            if os.path.exists(selected_path):
                car_cmd.extend(["--model", selected_path])
                if selected.get("model_type"):
                    car_cmd.extend(["--type", selected["model_type"]])
            else:
                print(f"[launcher] 选定模型文件不存在，按无模型启动: "
                      f"{selected_path}")

        # 设置环境变量
        car_env = os.environ.copy()
        car_env["DRIVE_API_SERVER_URL"] = \
            f"ws://localhost:{backend_port}/api/drive/ws"

        # 启动车进程
        try:
            car_proc = subprocess.Popen(
                car_cmd,
                cwd=str(project_path),
                env=car_env,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except FileNotFoundError:
            return {
                "status": "error",
                "error": f"未找到 {car_cmd[0]}，无法启动车进程",
            }
        except Exception as e:
            return {
                "status": "error",
                "error": f"启动进程失败: {e}",
            }

        # 写入 PID 文件（复用实例时 web 进程不归本链路管，只记车进程）
        if web_proc is not None:
            write_drive_pids([web_proc.pid, car_proc.pid])
        else:
            write_drive_pids([car_proc.pid])

        # 记录进程信息
        _processes["web"] = web_proc
        _processes["car"] = car_proc
        _processes["backend_port"] = backend_port
        _processes["frontend_port"] = frontend_port
        _processes["project"] = str(project_path)

        # 跳转 URL 的 ?token= 必须放在 # 之前：查询串是发给服务器过鉴权门的
        #（种 Cookie + 302 后浏览器保留 #fragment），# 之后是 HashRouter
        # 路由，服务器看不见。
        entry = f"http://localhost:{frontend_port}/"
        token = _drive_web_token()
        if token:
            entry += f"?token={token}"
        entry += "#/drive"

        # 部署警告合并进就绪警告（不覆盖）："\n" 连接，前端原样展示
        all_warnings = ([warning] if warning else []) + deployment_warnings
        return {
            "status": "launched",
            "url": entry,
            "backend_port": backend_port,
            "frontend_port": frontend_port,
            "project": str(project_path),
            "warning": "\n".join(all_warnings) if all_warnings else None,
        }


def _get_status():
    """获取当前进程状态。

    issue #127：launcher 本次会话未跟踪进程时，优先读实例登记
    （~/.donkeycar/webui.json）——其它链路（donkey web/drive、TUI）启动
    的 Web UI 也算 running，避免状态显示"未运行"导致重复拉起。
    """
    with _proc_lock:
        web_proc = _processes["web"]
        car_proc = _processes["car"]
        backend_port = _processes["backend_port"]
        frontend_port = _processes["frontend_port"]
        running = web_proc is not None and web_proc.poll() is None

        if not running:
            inst = find_live_instance()
            if inst:
                running = True
                backend_port = inst["backend_port"]
                frontend_port = inst["frontend_port"]
                web_proc = None

        project = _processes["project"]
        return {
            "running": running,
            "project": project or str(
                _find_mycar_project() or Path.cwd()
            ),
            "backend_port": backend_port,
            "frontend_port": frontend_port,
            "url": f"http://localhost:{frontend_port}/#/drive" if frontend_port else None,
            "web_pid": web_proc.pid if web_proc else None,
            "car_pid": car_proc.pid if car_proc else None,
            "car_running": (
                car_proc is not None and car_proc.poll() is None
            ),
        }


# ── 菜单动作后端（issue #126：接线 1-5、8-10 号菜单项；7 号 DC 见
#    /api/launch/dc 端点） ───────────────────────────────────────────
# 行为对齐 donkeycar/management/tui.py 的 TUI 版本，但实现独立：
# launcher 仅依赖标准库，不 import tui（后者顶部连带 rich/prompt_toolkit/
# paramiko 等重型依赖，会把它们拉进 launcher 进程）。

# 项目根目录（与 TUI CreateCar/Open 一致：~/projects）
_PROJECTS_ROOT = Path("~/projects").expanduser()

# createcar 项目名白名单（防路径注入：禁止分隔符、.. 等）
_FOLDER_NAME_RE = re.compile(r"^[A-Za-z0-9_\-]+$")

# data_cache 备份文件名规范（与 TUI _get_next_backup_path/_list_backup_archives 一致）
_BACKUP_NAME_RE = re.compile(r"^data-\d{6}-\d{3}\.tar\.gz$")


def _current_project():
    """当前项目：launcher 已选中的优先，否则复用 mycar 查找逻辑。"""
    return _processes.get("project") or _find_mycar_project()


def _find_valid_projects_local():
    """扫描 ~/projects 一层子目录中的有效项目（对齐 TUI _find_valid_projects）。"""
    if not _PROJECTS_ROOT.is_dir():
        return []
    return sorted(
        p for p in _PROJECTS_ROOT.iterdir()
        if p.is_dir() and _is_valid_project_dir(p)
    )


def _save_last_project_path_local(project_path):
    """持久化 last_project_path（对齐 TUI _save_last_project_path，失败静默）。"""
    try:
        from donkeycar.management.rc_file_handler import rc_handler
        if rc_handler is None:
            return
        rc_handler.data["last_project_path"] = str(project_path)
        rc_handler.write_file()
    except Exception as e:
        print(f"[launcher] 保存上次项目失败: {e}")


def _create_car(folder, template=None, overwrite=False):
    """创建新项目（菜单 1）：donkey createcar --path ~/projects/<folder>。

    对齐 TUI CreateCarCommand；folder 必须是白名单内的简单目录名。
    """
    if not isinstance(folder, str) or not _FOLDER_NAME_RE.match(folder):
        return {
            "status": "error",
            "error": "项目名称只能包含字母、数字、下划线和连字符",
        }, 400

    target = _PROJECTS_ROOT / folder
    if target.exists() and not overwrite:
        return {
            "status": "error",
            "error": f"目录已存在：{target}（如需覆盖请选择 overwrite）",
        }, 409

    cmd = ["donkey", "createcar", "--path", str(target)]
    if template:
        cmd.extend(["--template", str(template)])
    if overwrite:
        cmd.append("--overwrite")

    try:
        _PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except FileNotFoundError:
        return {
            "status": "error",
            "error": "未找到 donkey 命令，请确认 donkeycar 已正确安装",
        }, 500
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "createcar 执行超时（>300s）"}, 500
    except Exception as e:
        return {"status": "error", "error": f"执行失败: {e}"}, 500

    if proc.returncode != 0:
        stderr_tail = (proc.stderr or proc.stdout or "").strip()[-500:]
        return {
            "status": "error",
            "error": f"createcar 失败（exit {proc.returncode}）：{stderr_tail}",
        }, 500

    # 成功后切换当前项目（对齐 TUI on_success）
    with _proc_lock:
        _processes["project"] = str(target)
    _save_last_project_path_local(target)
    return {"status": "ok", "path": str(target)}, 200


def _open_project(path):
    """打开已有项目（菜单 2）：校验有效后更新当前项目并持久化。"""
    if not isinstance(path, str) or not path:
        return {"status": "error", "error": "path 必须是非空字符串"}, 400
    project = Path(path)
    # 只允许打开 ~/projects 下的项目（与 TUI Open 的扫描范围一致）
    try:
        project.resolve().relative_to(_PROJECTS_ROOT.resolve())
    except ValueError:
        return {
            "status": "error",
            "error": f"只能打开 {_PROJECTS_ROOT} 下的项目",
        }, 400
    if not _is_valid_project_dir(project):
        return {
            "status": "error",
            "error": "不是有效的 DonkeyCar 项目（缺 manage.py 或 myconfig.py）",
        }, 400
    with _proc_lock:
        _processes["project"] = str(project)
    _save_last_project_path_local(project)
    return {"status": "ok", "path": str(project)}, 200


def _scan_dir_stats(path):
    """统计目录文件数与总字节数（对齐 TUI _scan_directory）。"""
    file_count = 0
    total_size = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total_size += (Path(root) / name).stat().st_size
            except OSError:
                pass
            file_count += 1
    return file_count, total_size


def _move_dir_contents(src_dir, dst_dir):
    """把 src_dir 一层内容 move 到 dst_dir（对齐 TUI _move_items_to_trash），
    返回 (moved, errors)。"""
    moved, errors = [], []
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in src_dir.iterdir():
        target = dst_dir / item.name
        try:
            shutil.move(str(item), str(target))
            moved.append(target)
        except Exception as e:
            errors.append(f"{item}: {e}")
    return moved, errors


def _restore_dir_contents(src_dir, dst_dir):
    """把 trash 内容移回（对齐 TUI _restore_from_trash），返回 errors。"""
    errors = []
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in src_dir.iterdir():
        target = dst_dir / item.name
        try:
            shutil.move(str(item), str(target))
        except Exception as e:
            errors.append(f"{item}: {e}")
    return errors


def _clear_data(backup=False):
    """清空当前项目 data 目录（菜单 3，对齐 TUI ClearDataCommand）。

    data 不存在/为空 → skipped；可选 zip 备份到 data_backups/；
    先 move 到 .data_trash_<ts> 再删，失败回滚。
    """
    project = _current_project()
    if project is None:
        return {"status": "error", "error": "未找到有效的 mycar 项目"}, 400
    data_dir = Path(project) / "data"
    if not data_dir.is_dir():
        return {"status": "skipped", "reason": "data 目录不存在"}
    if not any(data_dir.iterdir()):
        return {"status": "skipped", "reason": "data 目录为空"}

    backup_path = None
    if backup:
        backup_dir = Path(project) / "data_backups"
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            archive_base = backup_dir / (
                "data_backup_" + datetime.now().strftime("%Y%m%d_%H%M%S")
            )
            backup_path = shutil.make_archive(
                str(archive_base), "zip", root_dir=data_dir
            )
        except Exception as e:
            return {
                "status": "error",
                "error": f"备份失败，已中止清空：{e}",
            }, 500

    trash_dir = data_dir.parent / (
        ".data_trash_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    )
    moved, move_errors = _move_dir_contents(data_dir, trash_dir)
    if move_errors:
        _restore_dir_contents(trash_dir, data_dir)
        shutil.rmtree(trash_dir, ignore_errors=True)
        return {
            "status": "error",
            "error": "移动数据失败，已回滚：" + "; ".join(move_errors[:5]),
        }, 500

    try:
        shutil.rmtree(trash_dir)
    except Exception as e:
        # 删除失败：回滚保护数据
        _restore_dir_contents(trash_dir, data_dir)
        shutil.rmtree(trash_dir, ignore_errors=True)
        return {
            "status": "error",
            "error": f"删除数据失败，已回滚：{e}",
        }, 500

    return {
        "status": "ok",
        "files_cleared": len(moved),
        "backup_path": backup_path,
    }


def _data_cache_dir(project):
    return Path(project) / "data_cache"


def _backup_data():
    """备份当前项目 data 目录（菜单 4，对齐 TUI BackupDataCommand）。

    tar.gz 到 <project>/data_cache/data-<YYMMDD>-<NNN>.tar.gz，
    归档成员为 data 内相对路径（不带 data/ 前缀）；磁盘空间不足则拒绝。
    """
    project = _current_project()
    if project is None:
        return {"status": "error", "error": "未找到有效的 mycar 项目"}, 400
    data_dir = Path(project) / "data"
    if not data_dir.is_dir():
        return {"status": "error", "error": "data 目录不存在，无法备份"}, 400

    cache_dir = _data_cache_dir(project)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return {"status": "error", "error": f"无法创建备份目录：{e}"}, 500

    _, total_size = _scan_dir_stats(data_dir)
    try:
        usage = shutil.disk_usage(cache_dir)
        if usage.free < int(total_size * 1.1) + 1024 * 1024:
            return {
                "status": "error",
                "error": (
                    f"磁盘空间不足：需要约 {int(total_size * 1.1 / 1048576) + 1} MB，"
                    f"可用 {usage.free // 1048576} MB"
                ),
            }, 507
    except Exception as e:
        return {"status": "error", "error": f"无法检查磁盘空间：{e}"}, 500

    date_str = datetime.now().strftime("%y%m%d")
    max_idx = 0
    for item in cache_dir.glob(f"data-{date_str}-*.tar.gz"):
        m = re.match(rf"^data-{date_str}-(\d{{3}})\.tar\.gz$", item.name)
        if m:
            max_idx = max(max_idx, int(m.group(1)))
    archive_path = cache_dir / f"data-{date_str}-{max_idx + 1:03d}.tar.gz"

    try:
        with tarfile.open(archive_path, "w:gz") as tar:
            for root, dirs, files in os.walk(data_dir):
                for name in dirs:
                    dir_path = Path(root) / name
                    tar.add(dir_path, arcname=str(
                        dir_path.relative_to(data_dir)), recursive=False)
                for name in files:
                    file_path = Path(root) / name
                    tar.add(file_path, arcname=str(
                        file_path.relative_to(data_dir)))
    except Exception as e:
        archive_path.unlink(missing_ok=True)
        return {"status": "error", "error": f"备份失败：{e}"}, 500

    return {
        "status": "ok",
        "file": archive_path.name,
        "size": archive_path.stat().st_size,
    }


def _list_backups():
    """列出当前项目 data_cache 下的备份（菜单 5 列表）。"""
    project = _current_project()
    if project is None:
        return {"status": "error", "error": "未找到有效的 mycar 项目"}, 400
    items = []
    cache_dir = _data_cache_dir(project)
    if cache_dir.is_dir():
        for item in sorted(cache_dir.glob("data-??????-???.tar.gz")):
            if not item.is_file() or not _BACKUP_NAME_RE.match(item.name):
                continue
            try:
                size = item.stat().st_size
            except OSError:
                size = 0
            items.append({
                "name": item.name,
                "date": item.name[5:11],
                "seq": item.name[12:15],
                "size": size,
            })
    return {"status": "ok", "backups": items, "project": str(project)}


def _is_valid_archive_local(path):
    """tar.gz 完整性校验（对齐 TUI _is_valid_archive）。"""
    try:
        if not tarfile.is_tarfile(path):
            return False
        with tarfile.open(path, "r:gz") as tar:
            tar.next()
        return True
    except Exception:
        return False


def _is_safe_member_local(member, extract_path=None):
    """仅允许普通文件/目录，拒绝链接/特殊成员与路径穿越。"""
    if not (member.isfile() or member.isdir()):
        return False
    member_path = Path(member.name)
    if member_path.is_absolute() or ".." in member_path.parts:
        return False
    if extract_path is not None:
        root = extract_path.resolve()
        target = (root / member_path).resolve()
        if target != root and root not in target.parents:
            return False
    return True


def _restore_data(name):
    """从备份恢复 data 目录（菜单 5，对齐 TUI RestoreDataCommand）。

    name 必须是 data_cache 下规范的 data-*.tar.gz 文件名（白名单校验，
    防路径穿越）；现有 data 先 move 到 .data_restore_trash_<ts>，解压
    失败回滚。兼容带/不带 data/ 前缀两种归档。
    """
    project = _current_project()
    if project is None:
        return {"status": "error", "error": "未找到有效的 mycar 项目"}, 400
    if not isinstance(name, str) or not _BACKUP_NAME_RE.match(name):
        return {"status": "error", "error": "备份文件名不合法"}, 400

    archive = _data_cache_dir(project) / name
    if not archive.is_file():
        return {"status": "error", "error": f"备份不存在：{name}"}, 404
    if not _is_valid_archive_local(archive):
        return {"status": "error", "error": f"备份文件损坏或格式无效：{name}"}, 500

    data_dir = Path(project) / "data"

    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            total_size = sum(
                m.size for m in members if m.isfile())
    except Exception as e:
        return {"status": "error", "error": f"无法读取备份：{e}"}, 500

    try:
        usage = shutil.disk_usage(data_dir.parent)
        if usage.free < int(total_size * 1.1) + 1024 * 1024:
            return {
                "status": "error",
                "error": (
                    f"磁盘空间不足：需要约 {int(total_size * 1.1 / 1048576) + 1} MB，"
                    f"可用 {usage.free // 1048576} MB"
                ),
            }, 507
    except Exception as e:
        return {"status": "error", "error": f"无法检查磁盘空间：{e}"}, 500

    # 先在独立 staging 目录解压并校验，成功后才动原 data。失败时只删
    # staging，原数据完全不被触碰，也不会出现「旧 tub 被嵌进新 tub」。
    staging_root = Path(tempfile.mkdtemp(
        prefix=".data_restore_staging_", dir=str(data_dir.parent)))
    try:
        with tarfile.open(archive, "r:gz") as tar:
            has_data_prefix = bool(members) and all(
                m.name == "data" or m.name.startswith("data/")
                for m in members
            )
            extract_path = staging_root
            for member in members:
                if not _is_safe_member_local(member, extract_path):
                    raise RuntimeError(f"归档内含不安全成员：{member.name}")
                if member.isdir():
                    (extract_path / member.name).mkdir(
                        parents=True, exist_ok=True)
                else:
                    tar.extract(member, extract_path)
        staged_data = staging_root / "data" if has_data_prefix else staging_root
        if not staged_data.is_dir():
            raise RuntimeError("归档内没有可恢复的 data 目录")
    except Exception as e:
        shutil.rmtree(staging_root, ignore_errors=True)
        return {"status": "error", "error": f"恢复失败，原数据未修改：{e}"}, 500

    data_dir.mkdir(parents=True, exist_ok=True)
    trash_dir = data_dir.parent / (
        ".data_restore_trash_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    )
    try:
        if any(data_dir.iterdir()):
            _, move_errors = _move_dir_contents(data_dir, trash_dir)
            if move_errors:
                _restore_dir_contents(trash_dir, data_dir)
                shutil.rmtree(trash_dir, ignore_errors=True)
                return {
                    "status": "error",
                    "error": "移动现有 data 失败，已回滚："
                             + "; ".join(move_errors[:5]),
                }, 500

        # 移走旧内容后 data_dir 为空；用 staging 内容整体替换。
        for item in staged_data.iterdir():
            shutil.move(str(item), str(data_dir / item.name))
        shutil.rmtree(trash_dir, ignore_errors=True)
    except Exception as e:
        # 旧内容已在 trash（或原本为空）；先清掉半成品，避免旧目录被嵌进新目录。
        for item in list(data_dir.iterdir()):
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
        if trash_dir.exists():
            _restore_dir_contents(trash_dir, data_dir)
        shutil.rmtree(trash_dir, ignore_errors=True)
        return {"status": "error", "error": f"替换 data 失败，已回滚：{e}"}, 500
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)

    return {"status": "ok", "restored": name}, 200


def _next_train_model():
    """下一个本地训练模型路径（菜单 9）：./models/pilot_N 自动递增。

    对齐 TUI TrainLocalCommand：扫描 models/ 下 pilot_<数字> 取 max+1。
    """
    project = _current_project()
    if project is None:
        return {"status": "error", "error": "未找到有效的 mycar 项目"}, 400
    models_dir = Path(project) / "models"
    max_idx = 0
    if models_dir.is_dir():
        for item in models_dir.iterdir():
            m = re.match(r"^pilot_(\d+)(?:\..+)?$", item.name)
            if m:
                max_idx = max(max_idx, int(m.group(1)))
    return {"status": "ok", "model": f"./models/pilot_{max_idx + 1}"}


# ── HOSTIP 上报（让 ESP32 /api/status 输出 host_ip） ──────────────────
#
# 首选 WiFi：Linux 主机不需要串口/USB 线。launcher 扫描本机 /24 网段找到
# 本车 ESP32（/api/status 里 mdns_host="tony-esp"），POST 本机当前 IP；
# 主机 DHCP 地址变化时 30s 内自动刷新，DC 的 DonkeyDrifter 按钮随动。
# 串口 HOSTIP| 帧保留为兜底（老固件/无网络时）。

# ESP32 配网串口（Serial2）候选设备：车上上位机经 UART 直连为 /dev/ttyS6，
# 其余为 USB 线直连 ESP32 时的常见设备名
_HOSTIP_SERIAL_PORTS = ("/dev/ttyS6", "/dev/ttyACM0", "/dev/ttyACM1",
                        "/dev/ttyUSB0")
# 与固件 Serial2 波特率（BAUD_RATE_1）一致
_HOSTIP_SERIAL_BAUD = 115200

# WiFi HOSTIP 发现参数
_HOSTIP_WIFI_PATH = "/api/hostip"
_HOSTIP_WIFI_TIMEOUT_SECONDS = 3.0
_HOSTIP_SCAN_TIMEOUT_SECONDS = 3.0
_HOSTIP_PORT_TIMEOUT_SECONDS = 1.0
_HOSTIP_SCAN_WORKERS = 32
_HOSTIP_SCAN_CACHE_SECONDS = 300.0
_HOSTIP_SCAN_RETRY_SECONDS = 60.0
_HOSTIP_ESP32_ENV = "DONKEY_ESP32_HOST"

_hostip_wifi_cache = {"ip": "", "at": 0.0}
_hostip_scan_attempt_at = 0.0

try:
    import termios
except ImportError:  # 非 POSIX 平台无串口上报
    termios = None  # type: ignore[assignment]


def _get_local_ip():
    """获取本机局域网 IP（复用配网模块的 VPN/TUN 感知探测）。"""
    try:
        from donkeycar.parts.provisioning import detect_lan_ip
        return detect_lan_ip()
    except Exception:
        return None


def _esp32_status_matches(text):
    """判断 /api/status 文本是否为本车 ESP32（mdns_host 或固件状态特征）。"""
    if 'mdns_host="tony-esp"' in text:
        return True
    return (
        "version=v1." in text
        and "wifi_frames=" in text
        and "sta_ip=" in text
        and "ota_window=" in text
    )


def _port_open(host):
    """快速探测主机 80 端口是否开放；开放返回 host，否则 None。"""
    try:
        with socket.create_connection(
            (host, 80), timeout=_HOSTIP_PORT_TIMEOUT_SECONDS
        ):
            return host
    except OSError:
        return None


def _probe_esp32(host):
    """探测单个主机是否为 ESP32 Web Console。"""
    try:
        url = f"http://{host}/api/status"
        with urllib.request.urlopen(
            url, timeout=_HOSTIP_SCAN_TIMEOUT_SECONDS
        ) as response:
            if response.status != 200:
                return False
            text = response.read(4096).decode("utf-8", "replace")
    except Exception:
        return False
    return _esp32_status_matches(text)


def _scan_for_esp32():
    """扫描本机 /24 网段，找到本车 ESP32 的当前 IP。

    仅在本机 IP 为 IPv4 时执行；扫描失败静默返回 None。扫描结果缓存
    5 分钟，避免 reporter 每 30s 重复扫全网段。
    """
    global _hostip_scan_attempt_at
    now = time.monotonic()
    if now - _hostip_scan_attempt_at < _HOSTIP_SCAN_RETRY_SECONDS:
        return None
    _hostip_scan_attempt_at = now
    local_ip = _get_local_ip()
    if not local_ip:
        return None
    parts = local_ip.split(".")
    if len(parts) != 4:
        return None
    prefix = ".".join(parts[:3])
    hosts = [
        f"{prefix}.{index}"
        for index in range(1, 255)
        if f"{prefix}.{index}" != local_ip
    ]
    # 先做 80 端口快速探测，只对开放端口的主机请求 /api/status：
    # ESP32 的 HTTP 响应在部分主机上可达 2s+，直接对 254 个地址做 HTTP
    # 探测会拖慢扫描；TCP 握手则快得多。
    port_pool = concurrent.futures.ThreadPoolExecutor(
        max_workers=_HOSTIP_SCAN_WORKERS
    )
    candidates = []
    try:
        port_futures = {
            port_pool.submit(_port_open, host): host for host in hosts
        }
        for future in concurrent.futures.as_completed(port_futures):
            try:
                host = future.result()
            except Exception:
                continue
            if host:
                candidates.append(host)
    finally:
        port_pool.shutdown(wait=False, cancel_futures=True)
    if not candidates:
        return None

    probe_pool = concurrent.futures.ThreadPoolExecutor(
        max_workers=_HOSTIP_SCAN_WORKERS
    )
    try:
        probe_futures = {
            probe_pool.submit(_probe_esp32, host): host
            for host in candidates
        }
        for future in concurrent.futures.as_completed(probe_futures):
            try:
                matched = future.result()
            except Exception:
                continue
            if matched:
                found = probe_futures[future]
                _hostip_wifi_cache["ip"] = found
                _hostip_wifi_cache["at"] = time.monotonic()
                return found
    finally:
        probe_pool.shutdown(wait=False, cancel_futures=True)
    return None


def _resolve_esp32_host():
    """解析 ESP32 地址：环境变量 > 缓存 > 局域网扫描。"""
    override = os.environ.get(_HOSTIP_ESP32_ENV, "").strip()
    if override:
        return override
    cached = _hostip_wifi_cache["ip"]
    if (
        cached
        and time.monotonic() - _hostip_wifi_cache["at"]
        < _HOSTIP_SCAN_CACHE_SECONDS
    ):
        return cached
    return _scan_for_esp32()


def _report_hostip_over_wifi(local_ip):
    """通过 WiFi 向 ESP32 上报本机当前 IP（POST /api/hostip?ip=...）。"""
    host = _resolve_esp32_host()
    if not host:
        return False
    url = f"http://{host}{_HOSTIP_WIFI_PATH}?{urlencode({'ip': local_ip, 'key': 'donkey-hostip'})}"
    request = urllib.request.Request(
        url,
        data=b"",
        method="POST",
        headers={"X-Donkey-Hostip": "1"},
    )
    try:
        with urllib.request.urlopen(
            request, timeout=_HOSTIP_WIFI_TIMEOUT_SECONDS
        ) as response:
            ok = response.status == 200
    except Exception:
        ok = False
    if not ok:
        # 主机（ESP32）IP 可能已变化：清缓存并允许下一轮立即重扫。
        global _hostip_scan_attempt_at
        _hostip_wifi_cache["ip"] = ""
        _hostip_wifi_cache["at"] = 0.0
        _hostip_scan_attempt_at = 0.0
    return ok


def _report_hostip_over_serial(local_ip):
    """通过串口向 ESP32 报告本机 IP（HOSTIP|<ipv4> 帧）。

    每次发送都重新打开端口并显式 tcsetattr 波特率：ModemManager 等外部
    进程探测串口会把 termios 改掉（实测车上 ttyS6 被改成 9600），若在
    进程启动时只配置一次，被篡改后发出的帧对固件而言全是乱码；每次发送
    前重设可在下一个周期自愈。
    """
    frame = f"HOSTIP|{local_ip}\n".encode("ascii")
    for port in _HOSTIP_SERIAL_PORTS:
        try:
            fd = os.open(port, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            if termios is not None:
                attrs = termios.tcgetattr(fd)
                attrs[4] = attrs[5] = termios.B115200  # ispeed/ospeed
                # 8N1、无校验，使能接收与本地连接（无视载波）
                attrs[2] &= ~(termios.CSIZE | termios.PARENB
                              | termios.CSTOPB)
                attrs[2] |= termios.CS8 | termios.CLOCAL | termios.CREAD
                attrs[1] &= ~termios.ONLCR  # 关闭输出换行翻译
                termios.tcsetattr(fd, termios.TCSANOW, attrs)
            os.write(fd, frame)
            if termios is not None:
                termios.tcdrain(fd)  # 等字节真正移位发出再关闭
            break  # 成功写入一个即可
        except OSError:
            pass
        finally:
            try:
                os.close(fd)
            except OSError:
                pass


def _report_hostip_to_esp32():
    """向 ESP32 报告本机 IP：优先 WiFi，失败回退串口。"""
    local_ip = _get_local_ip()
    if not local_ip:
        return
    if _report_hostip_over_wifi(local_ip):
        return
    _report_hostip_over_serial(local_ip)


def _hostip_reporter_loop():
    """后台线程：定期向 ESP32 报告本机 IP。"""
    while True:
        try:
            _report_hostip_to_esp32()
        except Exception:
            pass
        threading.Event().wait(30)


def _start_hostip_reporter():
    """启动 HOSTIP 报告后台线程（daemon）。"""
    t = threading.Thread(target=_hostip_reporter_loop, daemon=True)
    t.start()


# ── Find DKC 主机心跳（findcar）────────────────────────────────────
# 主机（type=dd）上报挂在常驻 launcher 上：只要开机、本服务在跑，Find DKC
# （https://find-dkc.pages.dev/）就能找到本机——不再依赖按需启动的 DD Web。
# 上报端口动态取值：DD Web 实例存活时报其实际端口（点 IP 直达 DD 控制台），
# 否则报 launcher 自身端口（点 IP 落到本菜单页，可一键「打开 DonkeyDrifter」）。

def _findcar_report_once(port_fallback):
    """向 Find DKC 上报一次主机心跳。

    返回 True/False 表示上报成败（循环据此决定是否快速补跳）；
    未配置时返回 None（不算失败，按正常间隔走）。
    """
    cfg = findcar.load_config()
    if not findcar.is_configured(cfg):
        return None
    inst = find_live_instance()
    port = inst["backend_port"] if inst else port_fallback
    return findcar.report_once(cfg, port)


def _findcar_reporter_loop(port_fallback):
    """后台线程：启动立即上报一次，随后按配置间隔周期上报。

    每轮重新读配置：网页 /api/findcar/config 改了开关/地址/间隔后
    无需重启 launcher，下一跳即生效。

    上报失败时不睡满整个间隔，按 findcar.RETRY_INTERVAL_SECONDS（30s）
    快速补跳——DNS/网络抖动期间也能在恢复后半分钟内重新上线，而不是
    干等 150s 间隔，避免 Find DKC 网页上「主机其实在、却显示离线」。
    """
    while True:
        interval = findcar.DEFAULT_INTERVAL_SECONDS
        try:
            ok = _findcar_report_once(port_fallback)
            cfg = findcar.load_config()
            if cfg.interval_seconds > 0:
                interval = cfg.interval_seconds
            if ok is False:
                interval = min(findcar.RETRY_INTERVAL_SECONDS, interval)
        except Exception:
            pass
        threading.Event().wait(interval)


def _start_findcar_reporter(port_fallback):
    """启动 Find DKC 主机心跳后台线程（daemon）。"""
    t = threading.Thread(
        target=_findcar_reporter_loop, args=(port_fallback,), daemon=True
    )
    t.start()


def _report_findcar_offline(port):
    """服务关停时向 Find DKC 补发下线标记（尽力而为，绝不卡住关停）。"""
    try:
        findcar.report_offline(port=port)
    except Exception:
        pass


def _sigterm_raise_keyboard_interrupt(signum, frame):
    """SIGTERM 处理器：抛 KeyboardInterrupt，让 run_server 走统一退出路径。

    systemd stop / 关机关的是 SIGTERM 而非 SIGINT；不接管的话进程直接终止，
    Find DKC 下线标记发不出去，网页要等在线窗口走完才显示「离线」。
    """
    raise KeyboardInterrupt


# ── HTTP 请求处理 ──────────────────────────────────────────────────

# /api/launch/kimi-code-web 等 launch 类端点的 CORS 响应头：DC 页面由 ESP32
# 提供服务，浏览器从 ESP32 的 origin 跨域 fetch 上位机 :8090（空体 POST，
# simple request，无预检）；没有 Access-Control-Allow-Origin 浏览器会拦截
# 响应，DC 按钮永远失败。仅 launch 类端点放行，不扩散到其它端点。
_KIMI_WEB_CORS_HEADERS = (("Access-Control-Allow-Origin", "*"),)

# Z Code 桌面端（Electron AppImage 解包目录）二进制路径：动态推导 home，
# 避免硬编码本机路径入库
_ZCODE_DESKTOP_BIN = Path.home() / ".zcode-app" / "zcode"


def _zcode_desktop_running(proc_root: str = "/proc") -> bool:
    """扫 /proc 判断 Z Code 桌面端进程是否在运行（不依赖 pgrep 路径）。

    proc_root 可替换（测试用假 /proc 目录）；目录不可读（非 Linux）返回
    False，单个进程 cmdline 读不出（竞争退出/权限）跳过不误判。
    """
    needle = ".zcode-app/zcode"
    try:
        pids = os.listdir(proc_root)
    except OSError:
        return False
    for pid in pids:
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(proc_root, pid, "cmdline"), "rb") as f:
                cmdline = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if needle in cmdline:
            return True
    return False


# launcher 拉起 Z Code 桌面端时也带 CDP 调试口：候选端口与端口文件路径和
# web_ui/backend/routers/zcode_remote.py 保持一致，DD /api/zcode-remote/link
# 才能经 CDP 取活链/代开远控（9222 常被浏览器自动化占用，不能硬编码）。
_ZCODE_CDP_PORT_CANDIDATES = (9333, 9334, 9335, 9336)
_ZCODE_CDP_PORT_FILE_NAME = "dd-zcode-cdp.json"


def _pick_free_cdp_port() -> int | None:
    """挑一个空闲的 CDP 调试端口（绑定测试即代表无进程占用）。"""
    for port in _ZCODE_CDP_PORT_CANDIDATES:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    return None


def _write_cdp_port(port: int) -> None:
    """把选中的 CDP 端口写进端口文件（与 zcode_remote.py 同路径）。"""
    try:
        base = os.environ.get("ZCODE_DATA_BASE_DIR", "").strip() or str(Path.home())
        v2 = Path(base) / ".zcode" / "v2"
        v2.mkdir(parents=True, exist_ok=True)
        (v2 / _ZCODE_CDP_PORT_FILE_NAME).write_text(
            json.dumps({"port": port}), encoding="utf-8"
        )
    except OSError:
        pass


def _client_host_header(headers, client_address):
    """launch 类端点回给客户端的入口 URL 应跟随的 Host 值。

    DD 后端转发（web_ui/backend/routers/launch.py）时把浏览器原始 Host
    放进 ``X-Forwarded-Host``；它仅在直连客户端是回环（本机 DD 后端）
    时才采信——远端客户端可伪造 XFH，采信会把 dsh 入口 token 改写泄给
    伪造的主机名。其余情况用请求的 Host 头（客户端能到达 launcher 即
    证明该地址对它可达）。
    """
    client_ip = client_address[0] if client_address else ""
    if client_ip in ("127.0.0.1", "::1"):
        forwarded = headers.get("X-Forwarded-Host")
        if forwarded:
            return forwarded
    return headers.get("Host")


# 走浏览器地址栏的 HTML 页面路径：合法 ?token= 命中时种 Cookie + 302 去查询串
_PAGE_PATHS = ("/", "/index.html", "/launch/drive",
               "/terminal", "/terminal/index.html")

# 非本机访问被拒时的提示页：只讲怎么带令牌，不回显令牌本身
_AUTH_REQUIRED_HTML = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>401 · DonkeyDrifter</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",sans-serif;margin:0;background:#101318;color:#e8edf2;display:flex;justify-content:center;align-items:center;min-height:100vh}
.box{max-width:520px;padding:0 24px}
h1{font-size:20px;margin:0 0 12px}
p{line-height:1.7;color:#aab7c4;font-size:14px}
code{background:#1b222c;border-radius:4px;padding:2px 6px;color:#5cc8ff;font-size:13px}
.hint{margin-top:16px;font-size:13px;color:#7a8896}
</style>
</head>
<body>
<div class="box">
<h1>需要访问令牌 / Token required</h1>
<p>从非本机设备访问 DonkeyDrifter 需要在 URL 后携带令牌，例如
<code>http://&lt;主机&gt;:8090/?token=你的令牌</code>，成功后浏览器会保存
Cookie，之后访问无需再带。</p>
<p>令牌见上位机启动日志，或本机文件
<code>~/.donkeycar/launcher.token</code>（也可由环境变量
<code>DONKEY_LAUNCHER_TOKEN</code> 指定）。</p>
<p>Remote access requires a token appended to the URL. The token is printed
at service startup and stored in <code>~/.donkeycar/launcher.token</code>.</p>
<p class="hint">本机访问无需令牌。如果你在可信局域网上想恢复免密（不推荐），
可在启动环境设 <code>DONKEY_LAUNCHER_AUTH=off</code>。</p>
</div>
</body>
</html>
"""


class LauncherHandler(http.server.BaseHTTPRequestHandler):
    """Launcher HTTP 请求处理器。"""

    def do_GET(self):
        """处理 GET 请求。"""
        parsed = urlparse(self.path)
        if not self._authorize(parsed, is_get=True):
            return
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._serve_html()
        elif path in _ICON_FILES:
            self._serve_icon(path)
        elif path == "/launch/drive":
            self._serve_launch_drive_page()
        elif path == "/terminal" or path == "/terminal/index.html":
            self._serve_terminal_page()
        elif path.startswith("/terminal/static/"):
            self._serve_terminal_static(path)
        elif path == "/terminal/ws":
            # WebSocket 升级：连接被终端桥接管，直到断开后才返回
            handle_terminal_ws(self)
        elif path == "/terminal/kill":
            # 终端页 pagehide 的 sendBeacon 走 POST；GET 留作 curl 验证通道
            self._handle_terminal_kill(parsed)
        elif path == "/api/status":
            self._serve_json(_get_status())
        elif path == "/api/projects":
            self._serve_json({
                "status": "ok",
                "projects": [str(p) for p in _find_valid_projects_local()],
                "current": str(_current_project() or ""),
            })
        elif path == "/api/data/backups":
            result = _list_backups()
            code = 200 if result.get("status") != "error" else 500
            self._serve_json(result, code=code)
        elif path == "/api/train/next-model":
            result = _next_train_model()
            code = 200 if result.get("status") != "error" else 500
            self._serve_json(result, code=code)
        else:
            self._serve_json({"error": "not found"}, code=404)

    def do_POST(self):
        """处理 POST 请求。"""
        parsed = urlparse(self.path)
        if not self._authorize(parsed, is_get=False):
            return
        path = parsed.path

        if path == "/terminal/kill":
            # 终端页标签页/iframe 关闭时 navigator.sendBeacon 发来（POST）
            self._handle_terminal_kill(parsed)
        elif path == "/api/launch/drive":
            # 读取并丢弃请求体（如有）
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length > 0:
                self.rfile.read(content_length)
            result = _launch_drive()
            code = 200 if result.get("status") != "error" else 500
            self._serve_json(result, code=code)
        elif path == "/api/launch/dc":
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length > 0:
                self.rfile.read(content_length)
            url = find_drifter_console()
            if url:
                self._serve_json({"status": "ok", "url": url})
            else:
                self._serve_json({"status": "not_found"})
        elif path == "/api/launch/kimi-code-web":
            self._handle_launch_kimi_code_web()
        elif path == "/api/launch/dsh":
            self._handle_launch_dsh()
        elif path == "/api/launch/zcode":
            self._handle_launch_zcode()
        elif path == "/api/launch/zcode-remote":
            self._handle_launch_zcode_remote()
        elif path == "/api/createcar":
            body, err = self._read_json_body()
            if err is not None:
                self._serve_json(err[0], code=400)
                return
            folder = body.get("folder")
            template = body.get("template")
            overwrite = body.get("overwrite", False)
            if template is not None and not isinstance(template, str):
                self._serve_json(
                    {"status": "error", "error": "template 必须是字符串"},
                    code=400)
                return
            if not isinstance(overwrite, bool):
                self._serve_json(
                    {"status": "error", "error": "overwrite 必须是布尔值"},
                    code=400)
                return
            result, code = _create_car(
                folder, template=template, overwrite=overwrite)
            self._serve_json(result, code=code)
        elif path == "/api/projects/open":
            body, err = self._read_json_body()
            if err is not None:
                self._serve_json(err[0], code=400)
                return
            result, code = _open_project(body.get("path"))
            self._serve_json(result, code=code)
        elif path == "/api/data/clear":
            body, err = self._read_json_body()
            if err is not None:
                self._serve_json(err[0], code=400)
                return
            backup = body.get("backup", False)
            if not isinstance(backup, bool):
                self._serve_json(
                    {"status": "error", "error": "backup 必须是布尔值"},
                    code=400)
                return
            result = _clear_data(backup=backup)
            if isinstance(result, tuple):
                result, code = result
            else:
                code = 200
            self._serve_json(result, code=code)
        elif path == "/api/data/backup":
            result = _backup_data()
            if isinstance(result, tuple):
                result, code = result
            else:
                code = 200
            self._serve_json(result, code=code)
        elif path == "/api/data/restore":
            body, err = self._read_json_body()
            if err is not None:
                self._serve_json(err[0], code=400)
                return
            result, code = _restore_data(body.get("name"))
            self._serve_json(result, code=code)
        else:
            self._serve_json({"error": "not found"}, code=404)

    def _read_json_body(self):
        """读取可选 JSON 请求体。

        返回 (dict, None)；无 body 或 body 为空时返回 ({}, None)；
        解析失败返回 (None, (错误响应,))，调用方直接以 400 返回。
        """
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length <= 0:
            return {}, None
        raw = self.rfile.read(content_length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, ({"status": "error",
                           "error": "请求体不是合法 JSON"},)
        if not isinstance(body, dict):
            return None, ({"status": "error",
                           "error": "请求体必须是 JSON 对象"},)
        return body, None

    def _handle_launch_kimi_code_web(self):
        """POST /api/launch/kimi-code-web：启动/复用 kimi web，回 URL。

        请求体可选 JSON {"cwd": "/abs/path"} 指定 kimi 运行目录，缺省为
        Projects 工作区（``Path.home() / "projects"`` 动态推导，避免
        硬编码本机路径入库；issue #168：DC 按钮空体 POST 不带 cwd，
        之前落到用户主目录，打开的 KCW 进的是工作区列表而非 Projects；
        DD 菜单同样不传 cwd，走同一缺省）；cwd 不存在
        直接报错，绝不回退到其它目录。复用路径只复用运行目录匹配的
        存活实例，冷启动绑固定端口（origin 稳定，localStorage 偏好不
        丢），详见 kimi_web.py。
        返回的 URL 已改写为上位机局域网 IP（issue #125，远程浏览器可达）。
        长请求：kimi 冷启动可达数十秒，服务端整体超时 120s，
        客户端超时必须 ≥120s。所有响应带 CORS 头（DC 跨域调用，
        见 _KIMI_WEB_CORS_HEADERS）。
        """
        content_length = int(self.headers.get("Content-Length", 0))
        cwd = None
        if content_length > 0:
            raw = self.rfile.read(content_length)
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._serve_json(
                    {"status": "error", "error": "请求体不是合法 JSON"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
            if not isinstance(body, dict):
                self._serve_json(
                    {"status": "error", "error": "请求体必须是 JSON 对象"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
            cwd = body.get("cwd")
            if cwd is not None and not isinstance(cwd, str):
                self._serve_json(
                    {"status": "error", "error": "cwd 必须是字符串"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
        # 缺省 cwd：Projects 工作区（issue #168），不落回用户主目录；
        # Path.home() 动态推导，避免硬编码本机路径入库
        # （与 _handle_launch_zcode 的写法同款）
        if cwd is None:
            cwd = str(Path.home() / "projects")
        result = launch_kimi_code_web(cwd=cwd)
        code = 200 if result.get("status") == "ok" else 500
        self._serve_json(result, code=code,
                         extra_headers=_KIMI_WEB_CORS_HEADERS)

    def _handle_launch_dsh(self):
        """POST /api/launch/dsh：启动/复用 dsh web（DeepSeek Harness），回 URL。

        请求体可选 JSON {"cwd": "/abs/path"} 指定 dsh 运行目录，缺省为
        Projects 工作区（``Path.home() / "projects"`` 动态推导，与
        kimi-code-web 同目录；dsh 以进程 cwd 作为新会话/工作区默认目录，
        见 dsh-host-apiproxy 的 process.cwd()）；
        cwd 不存在直接报错，绝不回退到其它目录。
        返回的 URL 已改写为上位机局域网 IP（issue #125 同款处理），入口
        host 再跟随客户端请求实际用的 Host（可达性优先——客户端网络
        解析不了 mDNS 名时会落到别处的 dsh 401 页；见
        dsh_web._entry_url_for_client 与 _client_host_header）。
        长请求：dsh 冷启动数秒，服务端整体超时 60s，
        客户端超时必须 ≥60s。响应带 CORS 头（与 kimi-code-web 端点
        同款，供 DC 页面跨域调用）。
        """
        content_length = int(self.headers.get("Content-Length", 0))
        cwd = None
        if content_length > 0:
            raw = self.rfile.read(content_length)
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._serve_json(
                    {"status": "error", "error": "请求体不是合法 JSON"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
            if not isinstance(body, dict):
                self._serve_json(
                    {"status": "error", "error": "请求体必须是 JSON 对象"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
            cwd = body.get("cwd")
            if cwd is not None and not isinstance(cwd, str):
                self._serve_json(
                    {"status": "error", "error": "cwd 必须是字符串"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
        if cwd is None:
            # 缺省与 kimi-code-web 同目录（Path.home() 动态推导，避免
            # 硬编码本机路径入库）；dsh 以进程 cwd 作为新会话/工作区
            # 默认目录（dsh-host-apiproxy 的 process.cwd()）
            cwd = str(Path.home() / "projects")
        result = launch_dsh_web(cwd=cwd)
        if result.get("status") == "ok" and isinstance(result.get("url"), str):
            # 入口 host 跟随客户端实际用的地址（X-Forwarded-Host 仅回环
            # 直连采信）：客户端网络解析不了默认 mDNS 名时，不改写会把
            # 浏览器送到不可达地址或别台 dsh 的 401 页
            result["url"] = _entry_url_for_client(
                result["url"],
                _client_host_header(self.headers, self.client_address))
        code = 200 if result.get("status") == "ok" else 500
        self._serve_json(result, code=code,
                         extra_headers=_KIMI_WEB_CORS_HEADERS)

    def _handle_launch_zcode(self):
        """POST /api/launch/zcode：在网页终端运行 zcode（TUI coding agent），回 URL。

        请求体可选 JSON {"cwd": "/abs/path"} 指定 zcode 运行目录，缺省为
        当前用户主目录（动态推导，避免硬编码本机路径入库）。cwd 不存在
        直接报错，绝不回退到其它目录。
        返回 launcher 自身的 /terminal?cmd=...&title=...&icon=... URL，
        由浏览器侧 xterm.js 打开并自动执行命令。响应带 CORS 头
        （供 DC 页面跨域调用）。
        """
        content_length = int(self.headers.get("Content-Length", 0))
        cwd = None
        if content_length > 0:
            raw = self.rfile.read(content_length)
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._serve_json(
                    {"status": "error", "error": "请求体不是合法 JSON"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
            if not isinstance(body, dict):
                self._serve_json(
                    {"status": "error", "error": "请求体必须是 JSON 对象"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
            cwd = body.get("cwd")
            if cwd is not None and not isinstance(cwd, str):
                self._serve_json(
                    {"status": "error", "error": "cwd 必须是字符串"},
                    code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
                )
                return
        if cwd is None:
            cwd = str(Path.home())
        if not Path(cwd).expanduser().is_dir():
            self._serve_json(
                {"status": "error", "error": f"cwd 目录不存在: {cwd}"},
                code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
            )
            return
        cmd = f"cd {shlex.quote(cwd)} && zcode"
        url = f"http://{_entry_host()}:8090/terminal?cmd={quote(cmd, safe='')}&title=ZCode&icon=zcode.png"
        self._serve_json(
            {"status": "ok", "url": url},
            extra_headers=_KIMI_WEB_CORS_HEADERS,
        )

    def _handle_launch_zcode_remote(self):
        """POST /api/launch/zcode-remote：确保 Z Code 桌面端在线（不在则拉起）。

        DC/DD 的「ZCode」按钮点击时调用（只有点击才发这个请求）：远控链接
        只有在桌面端 Web 远控会话在线时才有效，否则 z.ai 页面显示
        "手机连接已失效"；桌面端 App 启动时会恢复上次开启的远控会话，
        所以这里只需保证桌面端进程在跑。响应带 CORS 头（供 DC 页面跨域调用）。
        """
        # 读取并丢弃请求体（如有）
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > 0:
            self.rfile.read(content_length)
        if _zcode_desktop_running():
            self._serve_json(
                {"status": "ok", "running": True, "started": False},
                extra_headers=_KIMI_WEB_CORS_HEADERS,
            )
            return
        if not _ZCODE_DESKTOP_BIN.is_file():
            self._serve_json(
                {"status": "error", "error": f"Z Code 桌面端不存在: {_ZCODE_DESKTOP_BIN}"},
                code=400, extra_headers=_KIMI_WEB_CORS_HEADERS,
            )
            return
        try:
            env = dict(os.environ)
            env.setdefault("DISPLAY", ":0")
            port = _pick_free_cdp_port()
            cmd = [str(_ZCODE_DESKTOP_BIN), "--no-sandbox"]
            if port:
                cmd.append(f"--remote-debugging-port={port}")
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=env,
            )
            if port:
                _write_cdp_port(port)
        except OSError as e:
            self._serve_json(
                {"status": "error", "error": f"拉起 Z Code 桌面端失败: {e}"},
                code=500, extra_headers=_KIMI_WEB_CORS_HEADERS,
            )
            return
        self._serve_json(
            {"status": "ok", "running": False, "started": True},
            extra_headers=_KIMI_WEB_CORS_HEADERS,
        )

    def _serve_html(self):
        """提供菜单 HTML 页面。"""
        html = MENU_HTML.replace("{{CWD}}", str(Path.cwd()))
        html = html.replace("{{VERSION}}", __version__)
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_icon(self, path):
        """提供图标静态文件（favicon PNG/ICO/SVG、apple-touch-icon）。"""
        filename, content_type = _ICON_FILES[path]
        icon_path = Path(__file__).parent / filename
        if icon_path.exists():
            body = icon_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-cache")
            self.send_header(
                "Last-Modified",
                self.date_time_string(icon_path.stat().st_mtime)
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def _serve_launch_drive_page(self):
        """提供启动 DonkeyDrifter 的跳转页面（GET /launch/drive）。

        返回一个极简 HTML 页面，页面加载后自动 POST /api/launch/drive
        （同源请求，无需 CORS），拿到 drive URL 后重定向当前标签页。
        """
        body = LAUNCH_DRIVE_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_terminal_page(self):
        """提供上位机终端页面（GET /terminal）。

        页面加载 /terminal/static/ 下的 xterm.js 并连接 /terminal/ws，
        内容由 Drifter Console 的 Serial 目标以 iframe 嵌入，也可直接
        在浏览器新标签页打开。每次实时读取文件，便于前端迭代免重启。
        """
        page = _TERMINAL_STATIC_DIR / "terminal.html"
        if not page.exists():
            self._serve_json({"error": "terminal not installed"}, code=404)
            return
        body = page.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_terminal_static(self, path):
        """提供终端页面依赖的静态资源（白名单，防路径穿越）。

        xterm.js 等库文件内容随版本固定，可长缓存。
        """
        name = path[len("/terminal/static/"):]
        filename, content_type = _TERMINAL_STATIC_FILES.get(
            name, (None, None))
        if filename is None:
            self._serve_json({"error": "not found"}, code=404)
            return
        asset = _TERMINAL_STATIC_DIR / filename
        if not asset.exists():
            self._serve_json({"error": "not found"}, code=404)
            return
        body = asset.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "max-age=86400")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_terminal_kill(self, parsed):
        """/terminal/kill?session=<sid>：立即销毁指定终端会话（杀 bash PTY）。

        终端页在 pagehide（标签页/iframe 关闭、整页刷新）时用
        navigator.sendBeacon 调本端点（POST），让上位机立即杀掉对应会话，
        不再等 15 分钟宽限期——宽限期只面向网络闪断/锁屏等异常断线
        （issue #173）；WS close 帧路径是浏览器未发 beacon 时的兜底。
        同时支持 GET，便于 curl 手工验证。命中返回 200；未命中（sid 为
        空/不存在/已销毁）返回 404，幂等。
        """
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > 0:
            self.rfile.read(content_length)  # 丢弃请求体，保持连接整洁
        sid = (parse_qs(parsed.query).get("session") or [""])[0]
        if kill_session(sid):
            self._serve_json({"status": "ok", "killed": sid})
        else:
            self._serve_json(
                {"status": "error", "error": "session not found"}, code=404)

    def _authorize(self, parsed, is_get):
        """鉴权门（P0 安全补强，2026-10-12）。返回 True 继续分发；False 表示
        响应已写出（401 或 302）。

        页面 GET 带合法 ``?token=`` 时种 Cookie 并 302 去掉查询串（令牌不
        留在地址栏/历史/日志）；WS 握手与 /api/* 不跳转，令牌直接可用。
        其余判定见 launcher/auth.py 策略注释。
        """
        query = parse_qs(parsed.query)
        is_ws = (self.headers.get("Upgrade") or "").lower() == "websocket"
        if (
            is_get
            and not is_ws
            and parsed.path in _PAGE_PATHS
            and launch_auth.query_token_valid(query)
        ):
            self._redirect_with_token_cookie(parsed)
            return False
        if launch_auth.is_authorized(self.headers, query, self.client_address):
            return True
        self._serve_auth_required(parsed.path, is_ws=is_ws)
        return False

    def _redirect_with_token_cookie(self, parsed):
        """合法 ?token= 的页面 GET：种 HttpOnly Cookie 后 302 回干净 URL。

        之后同源请求凭 Cookie 通行；Cookie 不带 Secure——launcher 走明文
        HTTP，Secure 标记会让非 https 的车机页面直接存不下 Cookie。
        """
        token = launch_auth.load_or_create_token()
        kept = [
            (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if k != launch_auth.QUERY_KEY
        ]
        target = parsed.path
        if kept:
            target += "?" + urlencode(kept)
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header(
            "Set-Cookie",
            f"{launch_auth.COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax",
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _serve_auth_required(self, path, is_ws=False):
        """未授权响应：/api/* 返回 JSON 401，页面返回 HTML 401 提示页，
        WS 握手直接 401 短响应。任何分支都不回显令牌本身。"""
        if is_ws:
            body = b"401 unauthorized"
            self.send_response(401)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/api/"):
            self._serve_json(
                {
                    "error": "unauthorized",
                    "hint": (
                        "非本机访问需携带令牌：?token= / "
                        "Authorization: Bearer / X-Donkey-Token / Cookie"
                    ),
                },
                code=401,
            )
            return
        body = _AUTH_REQUIRED_HTML.encode("utf-8")
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_json(self, data, code=200, extra_headers=None):
        """提供 JSON 响应。extra_headers 为额外的响应头名值对序列（如
        _KIMI_WEB_CORS_HEADERS），仅需要跨域放行的端点使用。"""
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header(
            "Content-Type", "application/json; charset=utf-8"
        )
        for header_name, header_value in extra_headers or ():
            self.send_header(header_name, header_value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        """简化日志输出。"""
        sys.stderr.write(
            f"[launcher] {self.address_string()} - {format % args}\n"
        )


def _is_loopback_bind(host) -> bool:
    """监听地址是否只对本机可达。"""
    host = str(host or "")
    return host in ("127.0.0.1", "localhost", "::1") or host.startswith("127.")


def resolve_bind_host(host=None) -> str:
    """解析监听地址：显式参数 > ``DONKEY_LAUNCHER_HOST`` 环境变量 > 127.0.0.1。

    P0 安全补强前默认 0.0.0.0（局域网任意设备都能摸到无鉴权面板）；现默认
    仅回环，对外监听必须显式传 ``--host 0.0.0.0`` 或设环境变量（实车部署
    模板 donkeydrifter-launcher.service 即为显式对外）。
    """
    if host:
        return host
    return os.environ.get(launch_auth.HOST_ENV, "").strip() or "127.0.0.1"


def _print_auth_banner(host, port):
    """启动横幅：鉴权状态、令牌来源、对外监听时的带令牌远程入口。"""
    if not launch_auth.auth_enabled():
        if not _is_loopback_bind(host):
            print(
                "!! 警告：已关闭鉴权且监听非回环地址，局域网内任何设备都"
                "能完全控制本机（启动 drive、开终端、删数据）。仅建议在"
                "隔离网络/调试环境使用。"
            )
        return
    if os.environ.get(launch_auth.TOKEN_ENV, "").strip():
        source = f"环境变量 {launch_auth.TOKEN_ENV}"
    else:
        source = f"文件 {launch_auth.TOKEN_FILE}"
    print(f"访问令牌已启用（来源: {source}）")
    if not _is_loopback_bind(host):
        entry_host = _get_local_ip() or host
        print(f"远程入口: http://{entry_host}:{port}/?token={launch_auth.load_or_create_token()}")
        print("（首次打开自动存 Cookie，之后免输；本机访问无需令牌）")


def run_server(host=None, port=8090):
    """启动 Launcher HTTP 服务器。"""
    host = resolve_bind_host(host)
    # 启动 HOSTIP 报告后台线程
    _start_hostip_reporter()
    # 启动 Find DKC 主机心跳后台线程（无存活 DD Web 实例时上报 launcher 自身端口）
    _start_findcar_reporter(port)
    server = http.server.ThreadingHTTPServer(
        (host, port), LauncherHandler
    )
    print(f"DonkeyDrifter Launcher 服务已启动: http://{host}:{port}")
    print(f"当前工作目录: {Path.cwd()}")
    _print_auth_banner(host, port)
    # 接管 SIGTERM（systemd stop / 关机），走统一退出路径补发下线标记；
    # signal 只能在主线程注册，测试在子线程起服务时跳过（保留默认行为）
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, _sigterm_raise_keyboard_interrupt)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止服务...")
        server.shutdown()
    finally:
        _report_findcar_offline(port)


# ── 菜单 HTML 页面（嵌入为字符串常量） ──────────────────────────────

LAUNCH_DRIVE_HTML = r"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<link rel="icon" type="image/png" href="/favicon.png">
<link rel="mask-icon" href="/favicon.svg" color="#5cc8ff">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<title>DonkeyDrifter</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif,"Apple Color Emoji","Segoe UI Emoji";margin:0;background:#101318;color:#e8edf2;display:flex;justify-content:center;align-items:center;min-height:100vh}
.box{text-align:center}
.spinner{width:40px;height:40px;border:3px solid #2b3441;border-top-color:#5cc8ff;border-radius:50%;animation:spin 1s linear infinite;margin:0 auto 16px}
@keyframes spin{to{transform:rotate(360deg)}}
.text{font-size:16px}
.error{color:#ff6b6b;margin-top:12px;font-size:14px}
</style>
</head>
<body>
<div class="box">
<div class="spinner" id="spinner"></div>
<div class="text" id="text">正在启动 DonkeyDrifter...</div>
<div class="error" id="error"></div>
</div>
<script>
// 语言：显式存储选择优先，否则跟随浏览器语言（zh* → 中文，其余 → 英文）
var uiLang=(function(){try{var v=localStorage.getItem('donkeydrifter.ui.lang');if(v==='zh'||v==='en')return v;}catch(e){}try{return String(navigator.language||'').toLowerCase().indexOf('zh')===0?'zh':'en';}catch(e){return 'zh';}})();
var T={
  zh:{starting:'正在启动 DonkeyDrifter...',waiting:'正在等待 Web UI 就绪...',failed:'启动失败',notready:'Web UI 未就绪，未跳转（可稍后重试）。',unknown:'未知错误',network:'网络错误: '},
  en:{starting:'Starting DonkeyDrifter...',waiting:'Waiting for Web UI to be ready...',failed:'Launch failed',notready:'Web UI not ready, redirect skipped (retry later).',unknown:'Unknown error',network:'Network error: '}
};
function t(k){return (T[uiLang]&&T[uiLang][k])||T.zh[k]||k;}
document.documentElement.lang=uiLang==='zh'?'zh-CN':'en';
document.getElementById('text').textContent=t('starting');
(async function(){
  try{
    var r=await fetch('/api/launch/drive',{method:'POST'});
    var d=await r.json();
    if(d.status==='launched'){
      var url=d.url.replace('localhost',window.location.hostname);
      // 就绪轮询（30 次 × 1s）：后端带 warning（仍启动中/探测未过）或跳转
      // 目标尚未监听时，立即重定向会撞上死端口（Safari 报"无法连接服务
      // 器"）——轮询目标可连后才跳，不通则停下显示提示，不盲目跳转。
      var ready=false;
      for(var i=0;i<30;i++){
        try{
          await fetch(url,{mode:'no-cors'});
          ready=true;break;
        }catch(e){
          document.getElementById('text').textContent=t('waiting')+' ('+(i+1)+'/30)';
          await new Promise(function(res){setTimeout(res,1000);});
        }
      }
      if(ready){window.location.href=url;}
      else{
        document.getElementById('spinner').style.display='none';
        document.getElementById('text').textContent=t('failed');
        document.getElementById('error').textContent=t('notready')+(d.warning||'');
      }
    }else{
      document.getElementById('spinner').style.display='none';
      document.getElementById('text').textContent=t('failed');
      document.getElementById('error').textContent=d.error||t('unknown');
    }
  }catch(e){
    document.getElementById('spinner').style.display='none';
    document.getElementById('text').textContent=t('failed');
    document.getElementById('error').textContent=t('network')+e.message;
  }
})();
</script>
</body>
</html>
"""

MENU_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <script>
    // 首屏防闪烁：渲染前按系统深浅色（prefers-color-scheme）直接解析，不读任何存储；
    // 因此每次进入/刷新都会重新跟随系统。matchMedia 不可用时回退深色。
    (function(){try{var r=(window.matchMedia&&window.matchMedia('(prefers-color-scheme: light)').matches)?'light':'dark';document.documentElement.dataset.theme=r}catch(e){}})();
    </script>
    <link rel="icon" type="image/png" href="/favicon.png">
    <link rel="mask-icon" href="/favicon.svg" color="#5cc8ff">
    <link rel="apple-touch-icon" href="/apple-touch-icon.png">
    <title>Donkey</title>
    <style>
        *{margin:0;padding:0;box-sizing:border-box}
        html{color-scheme:dark}
        body{
            background:#101318;color:#e8edf2;
            font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif,"Apple Color Emoji","Segoe UI Emoji";
            margin:12px;min-height:100vh;
        }
        .container{width:100%;margin:0}

        /* DC headerRow（整行垂直居中：logo/标题/GitHub/版本号/两个切换胶囊） */
        .headerRow{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:0 0 10px}
        .headerLogo{width:32px;height:32px;border-radius:8px;border:1px solid #2b3441}
        .logoLink{display:inline-flex}
        /* 标题文字链接（Issue #179）：继承标题颜色、无下划线，行为对齐 logoLink */
        .titleLink{color:inherit;text-decoration:none}
        .headerRow h1{font-size:22px;margin:0}
        /* DD GitHubLink / VersionBadge */
        .ghLink{display:inline-flex;align-items:center;color:#8fa1b5}
        .ghLink:hover{color:#5cc8ff}
        .versionBadge{color:#6b7d90;font-size:12px;text-transform:uppercase;letter-spacing:.05em;display:inline-block}

        /* 主题/语言静音式单按钮（顶栏 32×32 圆形）：配色对齐 DC/D 主题按钮
           （.themeButton）渲染值——深色 #111820 底 + #344154 边框 + inset 1px
           #2b3441 内圈、字色 #b9c5d3 → hover #e8edf2；浅色 #f4f6f9 + #ccd5df +
           #d5dce4 内圈、字色 #3f4f63 → hover #1a2330；字体栈沿用 DD index.css
           :root（含 font-synthesis/text-rendering/font-smoothing） */
        .langBtn{display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;min-width:0;padding:0;border-radius:9999px;background:#111820;border:1px solid #344154;box-shadow:inset 0 0 0 1px #2b3441;color:#b9c5d3;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif,"Apple Color Emoji","Segoe UI Emoji";font-synthesis:none;text-rendering:optimizeLegibility;-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;font-size:12px;font-weight:600;line-height:1;cursor:pointer;transition:color .15s cubic-bezier(.4,0,.2,1),background-color .15s cubic-bezier(.4,0,.2,1)}
        .langBtn:hover{color:#e8edf2}
        /* 主题按钮：颜色与 .langBtn 基类一致（语言按钮已对齐主题按钮配色，
           此处 ID 覆盖仅保留布局与图标尺寸） */
        #themeBtn{margin-left:auto;background:#111820;border-color:#344154;box-shadow:inset 0 0 0 1px #2b3441;color:#b9c5d3}
        #themeBtn:hover{color:#e8edf2}
        #themeBtn svg{width:16px;height:16px}
        /* 图标反映当前生效主题：浅色显太阳，深色显月亮（无"跟随系统"显示器图标） */
        #themeBtn .icon-sun{display:none}
        html[data-theme="light"] #themeBtn .icon-sun{display:block}
        html[data-theme="light"] #themeBtn .icon-moon{display:none}
        .headerBreak{display:none}

        /* 手机版顶栏两行：第一行 图标/标题/GitHub/版本号（与电脑版一致），
           第二行 主题切换(最左) + 中英文切换(最右) */
        @media (max-width:640px){
            .headerBreak{display:block;width:100%;height:0}
            #themeBtn{margin-left:0}
            #langBtn{margin-left:auto}
            /* CWD 栏两行：第一行 标签（+内嵌时移入的版本号），第二行长路径
               独占整行 —— 标签不折行、路径不被版本号挤压、长路径在自身行内
               break-all 换行不横向溢出；桌面（>640px）仍为单行不动 */
            .cwdBar{flex-wrap:wrap}
            .cwdBar .label{flex:none;white-space:nowrap}
            .cwdBar .path{order:2;flex-basis:100%;min-width:0}
        }

        /* DC panel */
        .panel{background:#171c24;border:1px solid #2b3441;border-radius:8px;padding:10px}

        /* DC section title */
        .sectionTitle{font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:#d6deea;margin-bottom:8px}

        /* DC label */
        .label{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:#8fa1b5}

        /* CWD bar */
        .cwdBar{background:#111820;border:1px solid #2b3441;border-radius:10px;padding:10px 12px;margin-bottom:10px;display:flex;align-items:center;gap:8px}
        .cwdBar .path{font-family:Consolas,monospace;color:#5cc8ff;font-size:13px;word-break:break-all}

        /* Menu items as DC state cards */
        .menuGrid{display:grid;gap:8px}
        .menuItem{
            background:linear-gradient(135deg,#1c2430,#121821);
            border:1px solid #344154;border-radius:10px;padding:12px;
            cursor:pointer;transition:.25s;
            display:flex;align-items:center;gap:12px;
        }
        .menuItem:hover{border-color:#5cc8ff;background:linear-gradient(135deg,#1c2430,#151f2a)}
        .menuItem.selected{border-color:#5cc8ff;box-shadow:0 0 12px rgba(92,200,255,.2)}
        .menuItem.placeholder{cursor:default;opacity:.45;border-style:dashed}
        .menuItem.placeholder:hover{border-color:#344154;background:linear-gradient(135deg,#1c2430,#121821)}
        .menuItem.placeholder .menuNo{color:#8fa1b5}

        /* Number badge (monospace cyan) */
        .menuNo{flex:none;width:32px;height:32px;display:flex;align-items:center;justify-content:center;font:800 16px Consolas,monospace;color:#5cc8ff;background:#0d1219;border:1px solid #2b3441;border-radius:8px}

        /* Category pill (DC semantic colors) */
        .catPill{flex:none;display:inline-flex;align-items:center;padding:3px 10px;border-radius:999px;font-size:11px;font-weight:800;letter-spacing:.05em}
        .cat-manage{background:rgba(92,200,255,.12);color:#5cc8ff;border:1px solid rgba(92,200,255,.3)}
        .cat-data{background:rgba(57,217,138,.12);color:#39d98a;border:1px solid rgba(57,217,138,.3)}
        .cat-drive{background:rgba(255,204,102,.12);color:#ffcc66;border:1px solid rgba(255,204,102,.3)}
        .cat-filter{background:rgba(217,107,255,.12);color:#d96bff;border:1px solid rgba(217,107,255,.3)}
        .cat-train{background:rgba(255,107,107,.12);color:#ff6b6b;border:1px solid rgba(255,107,107,.3)}

        /* 英文版分类标签等宽：中文均为二字天然等宽，英文 Manage/Data/Drive/Filter/Train
           宽度不一导致各行标题错位，固定宽度后标题左对齐（电脑版与手机版同效） */
        html[lang="en"] .catPill{width:70px;justify-content:center}

        /* Menu item content */
        .menuContent{flex:1;min-width:0}
        .menuName{font-size:15px;font-weight:700;color:#e8edf2}
        .menuName .favorite{color:#d96bff;font-size:11px;margin-left:4px}
        .menuDesc{font-size:12px;color:#8fa1b5;margin-top:2px}

        /* DC reconnect overlay */
        .reconnectOverlay{position:fixed;inset:0;background:rgba(16,19,24,.88);display:none;align-items:center;justify-content:center;z-index:100}
        .reconnectOverlay.show{display:flex}
        .reconnectBox{text-align:center;color:#e8edf2}
        .reconnectSpinner{width:48px;height:48px;border:4px solid #2b3441;border-top-color:#5cc8ff;border-radius:50%;animation:spin 1s linear infinite;margin:0 auto 16px}
        .reconnectText{font-size:16px;line-height:1.6}
        .reconnectError{color:#ff6b6b;margin-top:8px;font-size:14px}
        @keyframes spin{to{transform:rotate(360deg)}}

        /* DC FAB（右下角帮助小点，逐字对齐 WebConsoleAssets.h） */
        .fabToggle{position:fixed;right:24px;bottom:24px;width:18px;height:18px;min-width:0;padding:0;border-radius:50%;background:#8bdcff;border:1px solid #8bdcff;z-index:17;box-shadow:0 0 18px #5cc8ff,0 0 36px rgba(92,200,255,.55);cursor:pointer;transition:transform .18s}
        .fabToggle:hover,.fabToggle:focus-visible,.fabToggle:active{background:#8bdcff;border-color:#8bdcff;transform:scale(1.18);box-shadow:0 0 22px #8bdcff,0 0 44px rgba(92,200,255,.72)}
        .fabActions{position:fixed;right:18px;bottom:18px;z-index:17;pointer-events:none}
        .fabActions .helpFab{position:absolute;right:0;bottom:0;opacity:0;transform:scale(.55);pointer-events:none;transition:opacity .18s,transform .18s;display:flex;align-items:center;justify-content:center;cursor:pointer}
        .fabActions.show .helpFab{opacity:1;transform:translateX(-56px) scale(1);pointer-events:auto}
        .fabActions .helpFab{width:46px;height:46px;min-width:0;padding:0;border-radius:50%;background:rgba(92,200,255,.62);color:#061019;border:1px solid rgba(92,200,255,.72);font-size:24px;font-weight:900;line-height:1;box-shadow:0 8px 22px rgba(0,0,0,.22);backdrop-filter:blur(4px)}
        .fabActions .helpFab:hover,.fabActions .helpFab:focus-visible{background:#8bdcff;border-color:#8bdcff;box-shadow:0 12px 32px rgba(0,0,0,.35)}

        /* DC 帮助面板（锚定右下角 FAB 簇上方） */
        .helpOverlay{position:fixed;inset:0;display:none;background:rgba(5,7,10,.45);z-index:18}
        .helpOverlay.show{display:block}
        .helpModal{position:fixed;right:18px;bottom:74px;width:min(340px,calc(100vw - 36px));max-height:calc(100vh - 100px);overflow-y:auto;display:none;background:linear-gradient(135deg,#1c2430,#121821);border:1px solid #5cc8ff;border-radius:14px;padding:14px;box-shadow:0 18px 60px rgba(0,0,0,.45);color:#dbeafe;z-index:19}
        .helpModal.show{display:block}
        .helpHead{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:8px}
        .helpHead h2{margin:0;font-size:16px;font-weight:700;color:#e8edf2}
        .helpClose{min-width:0;width:28px;height:28px;padding:0;border:none;border-radius:50%;background:transparent;color:#a1a1aa;font-size:20px;line-height:1;cursor:pointer}
        .helpClose:hover{background:#27272a;color:#f4f4f5}
        .helpSection{margin-bottom:16px}
        .helpSection:last-child{margin-bottom:0}
        .helpSection h3{margin:0 0 8px;font-size:12px;font-weight:500;text-transform:uppercase;letter-spacing:.05em;color:#8fa1b5}
        .helpList{margin:0;padding-left:18px;color:#dbeafe;font-size:13px;line-height:1.55}
        .helpList li{margin:0 0 8px}

        /* ── 浅色主题（逐字对齐 DC WebConsoleAssets.h / DD theme-light.css 浅色版） ── */
        html[data-theme="light"]{color-scheme:light}
        html[data-theme="light"] body{background:#eef1f5;color:#1a2330}
        html[data-theme="light"] .headerLogo{border-color:#d5dce4}
        html[data-theme="light"] .ghLink{color:#5b6b7d}
        html[data-theme="light"] .ghLink:hover{color:#0c9bd6}
        html[data-theme="light"] .versionBadge{color:#7c8da0}
        html[data-theme="light"] .panel{background:#fff;border-color:#d5dce4}
        html[data-theme="light"] .sectionTitle{color:#3f4f63}
        html[data-theme="light"] .label{color:#5b6b7d}
        html[data-theme="light"] .cwdBar{background:#f4f6f9;border-color:#d5dce4}
        html[data-theme="light"] .cwdBar .path{color:#0c9bd6}
        html[data-theme="light"] .menuItem{background:linear-gradient(135deg,#fff,#edf1f6);border-color:#ccd5df;box-shadow:0 1px 3px rgba(15,23,42,.08)}
        html[data-theme="light"] .menuItem:hover{border-color:#0c9bd6;background:linear-gradient(135deg,#fff,#e8f4fb)}
        html[data-theme="light"] .menuItem.selected{border-color:#0c9bd6;box-shadow:0 0 12px rgba(12,155,214,.18)}
        html[data-theme="light"] .menuNo{color:#0c9bd6;background:#eef1f6;border-color:#d5dce4}
        html[data-theme="light"] .menuItem.placeholder:hover{border-color:#ccd5df;background:linear-gradient(135deg,#fff,#edf1f6)}
        html[data-theme="light"] .menuItem.placeholder .menuNo{color:#7c8da0}
        html[data-theme="light"] .cat-manage{background:rgba(12,155,214,.12);color:#0c9bd6;border-color:rgba(12,155,214,.3)}
        html[data-theme="light"] .cat-data{background:rgba(31,174,107,.12);color:#1fae6b;border-color:rgba(31,174,107,.3)}
        html[data-theme="light"] .cat-drive{background:rgba(217,154,23,.12);color:#b57d0e;border-color:rgba(217,154,23,.3)}
        html[data-theme="light"] .cat-filter{background:rgba(177,74,224,.12);color:#b14ae0;border-color:rgba(177,74,224,.3)}
        html[data-theme="light"] .cat-train{background:rgba(229,72,77,.12);color:#e5484d;border-color:rgba(229,72,77,.3)}
        html[data-theme="light"] .menuName{color:#1a2330}
        html[data-theme="light"] .menuName .favorite{color:#b14ae0}
        html[data-theme="light"] .menuDesc{color:#5b6b7d}
        html[data-theme="light"] .reconnectOverlay{background:rgba(15,23,42,.45)}
        html[data-theme="light"] .reconnectBox{color:#1a2330}
        html[data-theme="light"] .reconnectSpinner{border-color:#d5dce4;border-top-color:#0c9bd6}
        html[data-theme="light"] .reconnectError{color:#e5484d}
        /* DD theme-light 胶囊变体（theme-light.css 重映射值）：
           容器 #f4f6f9 + border #ccd5df + 内描边 #d5dce4，文字 #5b6b7d、
           hover #1a2330；激活态深浅一致（#5cc8ff/#061019/800）无需覆盖 */
        html[data-theme="light"] .langBtn{background:#f4f6f9;border-color:#ccd5df;box-shadow:inset 0 0 0 1px #d5dce4;color:#3f4f63}
        html[data-theme="light"] .langBtn:hover{color:#1a2330}
        /* 主题按钮浅色变体（DD theme-light 渲染值，见上方 #themeBtn 注释） */
        html[data-theme="light"] #themeBtn{background:#f4f6f9;border-color:#ccd5df;box-shadow:inset 0 0 0 1px #d5dce4;color:#3f4f63}
        html[data-theme="light"] #themeBtn:hover{color:#1a2330}
        html[data-theme="light"] .fabToggle{background:#5cc8ff;border-color:#5cc8ff}
        html[data-theme="light"] .fabToggle:hover,html[data-theme="light"] .fabToggle:focus-visible,html[data-theme="light"] .fabToggle:active{background:#3aa8dd;border-color:#3aa8dd}
        html[data-theme="light"] .fabActions .helpFab{box-shadow:0 8px 22px rgba(15,23,42,.16)}
        html[data-theme="light"] .helpOverlay{background:rgba(15,23,42,.3)}
        html[data-theme="light"] .helpModal{background:linear-gradient(135deg,#fff,#edf1f6);border-color:#0c9bd6;color:#1f3a52;box-shadow:0 18px 60px rgba(15,23,42,.18)}
        html[data-theme="light"] .helpHead h2{color:#1c2733}
        html[data-theme="light"] .helpClose{color:#6b7280}
        html[data-theme="light"] .helpClose:hover{background:#e5e7eb;color:#111827}
        html[data-theme="light"] .helpSection h3{color:#5b6b7d}
        html[data-theme="light"] .helpList{color:#1f3a52}
    </style>
</head>
<body>
    <div class="container">
        <div class="headerRow">
            <a class="logoLink" href="https://www.donkeydrift.com" target="_blank" rel="noopener"><img class="headerLogo" src="/favicon.png" alt="Donkey"></a>
            <h1><a class="titleLink" href="https://www.donkeydrift.com" target="_blank" rel="noopener">Donkey</a></h1>
            <a class="ghLink" href="https://github.com/DonkeyDrift/DonkeyDrift" target="_blank" rel="noopener noreferrer" aria-label="DonkeyDrift on GitHub" title="DonkeyDrift on GitHub">
                <svg viewBox="0 0 16 16" width="20" height="20" fill="currentColor" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/></svg>
            </a>
            <span class="versionBadge">v{{VERSION}}</span>
            <div class="headerBreak"></div>
            <button type="button" id="themeBtn" class="langBtn" aria-label="主题" title="主题">
                <svg class="icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>
                <svg class="icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>
            </button>
            <button type="button" id="langBtn" class="langBtn" aria-label="语言" data-i18n-aria="language.title">中</button>
        </div>

        <div class="cwdBar">
            <span class="label" data-i18n="cwd.label">当前工作目录</span>
            <span class="path" id="cwd-path">{{CWD}}</span>
        </div>

        <div class="panel">
            <div class="sectionTitle" data-i18n="menu.section">菜单</div>
            <div class="menuGrid" id="menu-grid"></div>
        </div>
    </div>

    <!-- DC FAB 帮助小点（发光小点 + 语言球 + 帮助球） -->
    <button id="fabToggle" class="fabToggle" aria-label="快捷入口" data-i18n-aria="fab.quick"></button>
    <div id="fabActions" class="fabActions">
        <button id="helpFab" class="helpFab" aria-label="帮助" data-i18n-aria="fab.help">?</button>
    </div>

    <!-- DC 帮助面板 -->
    <div id="helpOverlay" class="helpOverlay"></div>
    <div id="helpModal" class="helpModal" role="dialog" aria-modal="true" aria-labelledby="helpTitle">
        <div class="helpHead">
            <h2 id="helpTitle" data-i18n="help.title">帮助</h2>
            <button class="helpClose" id="helpClose" aria-label="关闭帮助" data-i18n-aria="help.close">×</button>
        </div>
        <section class="helpSection">
            <h3 data-i18n="help.groupKeys">键盘操作</h3>
            <ul class="helpList">
                <li data-i18n="help.keyNumbers">数字键 1-12：选择对应菜单项</li>
            </ul>
        </section>
    </div>

    <!-- DC reconnect overlay -->
    <div class="reconnectOverlay" id="overlay">
        <div class="reconnectBox">
            <div class="reconnectSpinner"></div>
            <div class="reconnectText" id="overlay-text">正在启动 DonkeyDrifter...</div>
            <div class="reconnectError" id="overlay-error"></div>
        </div>
    </div>

    <script>
        // ── i18n（与 DD/DC 同一套 data-i18n 模式与交互） ──
        const LANG_STORAGE_KEY = 'donkeydrifter.ui.lang';

        const I18N = {
            zh: {
                'language.title': '语言',
                'theme.title': '主题',
                'theme.toggleLight': '切换到浅色主题',
                'theme.toggleDark': '切换到深色主题',
                'fab.quick': '快捷入口',
                'fab.help': '帮助',
                'cwd.label': '当前工作目录',
                'menu.section': '菜单',
                'menu.favorite': '「常用」',
                'help.title': '帮助',
                'help.close': '关闭帮助',
                'help.groupKeys': '键盘操作',
                'help.keyNumbers': '数字键 1-12：选择对应菜单项',
                'overlay.findingDc': '正在查找 Drifter Console...',
                'overlay.dcNotFound': '未找到 Drifter Console（请确认车辆已开机并联网）',
                'overlay.starting': '正在启动 DonkeyDrifter...',
                'overlay.startingKimiWeb': '正在启动 Kimi Code Web（kimi 启动较慢，请耐心等待）...',
                'overlay.startingDshWeb': '正在启动 DeepSeek Harness...',
                'overlay.failed': '启动失败',
                'overlay.success': '启动成功！正在跳转...',
                'overlay.slow': '前端服务启动较慢，正在跳转...',
                'overlay.networkError': '网络错误',
                'overlay.unknownError': '未知错误',
                'overlay.notImplemented': '该功能暂未在浏览器中实现，请使用终端',
                'overlay.working': '正在处理...',
                'overlay.done': '操作完成',
                'overlay.cancelled': '已取消',
                'menu.createcar.prompt': '项目名称（将在 ~/projects/ 下创建）：',
                'menu.createcar.exists': '目录已存在，是否覆盖？（覆盖不可恢复）',
                'menu.open.prompt': '输入要打开的项目编号（0 取消）：\n',
                'menu.open.none': '~/projects 下未找到有效的 DonkeyCar 项目',
                'menu.clear.confirm': '即将清空当前项目的 data 目录，删除不可恢复！\n是否先创建 zip 备份（推荐）？\n确定=备份并清空，取消=直接清空',
                'menu.clear.confirmNoBackup': '即将不备份直接清空 data 目录，删除不可恢复！确认继续？',
                'menu.train.openTerminal': '正在打开终端并启动训练（可在终端中查看进度与交互）...',
                'menu.donkeyui.openTerminal': '正在打开终端并启动 Donkey UI...',
            },
            en: {
                'language.title': 'Language',
                'theme.title': 'Theme',
                'theme.toggleLight': 'Switch to light theme',
                'theme.toggleDark': 'Switch to dark theme',
                'fab.quick': 'Quick actions',
                'fab.help': 'Help',
                'cwd.label': 'Current Working Directory',
                'menu.section': 'Menu',
                'menu.favorite': '「Common」',
                'help.title': 'Help',
                'help.close': 'Close help',
                'help.groupKeys': 'Keyboard',
                'help.keyNumbers': 'Number keys 1-12: select the corresponding menu item',
                'overlay.findingDc': 'Locating Drifter Console...',
                'overlay.dcNotFound': 'Drifter Console not found (make sure the car is powered on and connected)',
                'overlay.starting': 'Starting DonkeyDrifter...',
                'overlay.startingKimiWeb': 'Starting Kimi Code Web (kimi starts slowly, please wait)...',
                'overlay.startingDshWeb': 'Starting DeepSeek Harness...',
                'overlay.failed': 'Launch failed',
                'overlay.success': 'Started! Redirecting...',
                'overlay.slow': 'Frontend is slow to start, redirecting...',
                'overlay.networkError': 'Network error',
                'overlay.unknownError': 'Unknown error',
                'overlay.notImplemented': 'This feature is not available in the browser yet; please use the terminal',
                'overlay.working': 'Working...',
                'overlay.done': 'Done',
                'overlay.cancelled': 'Cancelled',
                'menu.createcar.prompt': 'Project name (will be created under ~/projects/):',
                'menu.createcar.exists': 'Directory already exists. Overwrite? (cannot be undone)',
                'menu.open.prompt': 'Enter the number of the project to open (0 to cancel):\n',
                'menu.open.none': 'No valid DonkeyCar projects found under ~/projects',
                'menu.clear.confirm': 'The data directory of the current project will be cleared and cannot be undone!\nCreate a zip backup first (recommended)?\nOK = backup and clear, Cancel = clear without backup',
                'menu.clear.confirmNoBackup': 'Clear the data directory WITHOUT backup? This cannot be undone! Continue?',
                'menu.train.openTerminal': 'Opening a terminal and starting training (watch progress there)...',
                'menu.donkeyui.openTerminal': 'Opening a terminal and starting Donkey UI...',
            },
        };

        let uiLang = 'zh';
        let uiTheme = 'system';

        function normalizeLanguage(lang) { return lang === 'en' ? 'en' : 'zh'; }
        // 浏览器语言自动检测（zh* → 中文，其余 → 英文），仅在没有显式存储选择时生效；
        // 一旦用户手动切换，localStorage 中的显式选择优先并跨重启保持（与 DD web_ui 同语义）
        function detectBrowserLanguage() {
            try { return String(navigator.language || '').toLowerCase().indexOf('zh') === 0 ? 'zh' : 'en'; }
            catch (e) { return 'zh'; }
        }
        // 内嵌在 DonkeyDrifter（:8000）时，父页通过 iframe src 的 ?lang= 参数
        // 传入其当前语言；该参数优先级最高，确保首次加载即与 DD 语言一致，
        // 不因跨源 localStorage（:8000 vs :8090）各自为政而出现中英不齐。
        function readUrlLanguage() {
            try {
                const m = /[?&]lang=(zh|en)(?:&|$)/.exec(window.location.search);
                if (m) return m[1];
            } catch (e) {}
            return null;
        }
        // 内嵌在 DonkeyDrifter（:8000）时父页会经 iframe src 的 ?embedded=1
        // 传入标记；仅内嵌模式下 7/11/12 才显示为“已并入顶栏”的占位行，
        // 单独打开 Donkey（:8090）时仍保留完整可点击入口。
        function readEmbedded() {
            try {
                return /[?&]embedded=1(?:&|$)/.test(window.location.search);
            } catch (e) { return false; }
        }
        const isEmbedded = readEmbedded();
        // 内嵌于 DonkeyDrifter（?embedded=1）时，隐藏与 DD 顶栏/标题重复的
        // chrome：Donkey 图标、GitHub 图标、深浅色切换、中英文切换、
        // 「Donkey」标题（连同整个 headerRow，去掉其下边距）、「菜单」标题；
        // 菜单外层 panel 与「当前工作目录」bar 只去框（背景/边框/内边距清零），
        // 文字内容（menu-grid / cwd label+路径）保留；再去掉 body 上边距，让
        // 「当前工作目录」贴近 DD 标题栏；版本号移到「当前工作目录」右侧。
        // 单独打开 Donkey（:8090）时全部保留。
        if (isEmbedded) {
            document.querySelectorAll('.logoLink, .ghLink, .headerRow, .sectionTitle').forEach(function(el) {
                el.style.display = 'none';
            });
            ['themeBtn', 'langBtn'].forEach(function(id) {
                var el = document.getElementById(id);
                if (el) el.style.display = 'none';
            });
            ['panel', 'cwdBar'].forEach(function(sel) {
                var box = document.querySelector('.' + sel);
                if (box) {
                    box.style.background = 'none';
                    box.style.border = 'none';
                    box.style.padding = '0';
                }
            });
            // 去掉 body 上边距（页面级 12px），让「当前工作目录」贴近 DD 标题栏
            document.body.style.marginTop = '0';
            // 版本号移到「当前工作目录」右侧（cwdBar 末尾）
            var badge = document.querySelector('.versionBadge');
            var cwdBar = document.querySelector('.cwdBar');
            if (badge && cwdBar) {
                cwdBar.appendChild(badge);
            }
        }
        function readStoredLanguage() {
            const fromUrl = readUrlLanguage();
            if (fromUrl) return fromUrl;
            try {
                const v = localStorage.getItem(LANG_STORAGE_KEY);
                if (v === 'zh' || v === 'en') return v;
            } catch (e) {}
            return detectBrowserLanguage();
        }
        function t(key) {
            return (I18N[uiLang] && I18N[uiLang][key]) || I18N.zh[key] || key;
        }
        function applyLanguage(lang) {
            uiLang = normalizeLanguage(lang);
            document.documentElement.lang = uiLang === 'zh' ? 'zh-CN' : 'en';
            document.querySelectorAll('[data-i18n]').forEach(function(el) {
                el.textContent = t(el.dataset.i18n);
            });
            document.querySelectorAll('[data-i18n-aria]').forEach(function(el) {
                el.setAttribute('aria-label', t(el.dataset.i18nAria));
            });
            document.querySelectorAll('[data-i18n-title]').forEach(function(el) {
                el.title = t(el.dataset.i18nTitle);
            });
            var langBtn = document.getElementById('langBtn');
            if (langBtn) {
                langBtn.textContent = uiLang === 'zh' ? '中' : 'EN';
                langBtn.title = t('language.title');
            }
            renderThemeBtn();
            renderMenu();
        }
        function setLanguage(lang) {
            try { localStorage.setItem(LANG_STORAGE_KEY, normalizeLanguage(lang)); } catch (e) {}
            applyLanguage(lang);
        }
        function toggleLanguage() {
            setLanguage(uiLang === 'zh' ? 'en' : 'zh');
        }

        // ── 主题：静音式单按钮，深/浅两态互切；默认跟随浏览器
        //    prefers-color-scheme（'system' 默认态经 matchMedia 实时解析并监听），
        //    手动单击只在当前页面视图内切换（仅内存，不持久化），每次进入/刷新重新跟随系统 ──
        function systemTheme() {
            try {
                return window.matchMedia('(prefers-color-scheme: light)').matches
                    ? 'light' : 'dark';
            } catch (e) { return 'dark'; }
        }
        function renderThemeBtn() {
            var btn = document.getElementById('themeBtn');
            if (!btn) return;
            var effective = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
            var label = t(effective === 'light' ? 'theme.toggleDark' : 'theme.toggleLight');
            btn.setAttribute('aria-label', label);
            btn.title = label;
        }
        function applyTheme(mode) {
            uiTheme = (mode === 'light' || mode === 'dark' || mode === 'system') ? mode : 'system';
            document.documentElement.dataset.theme =
                uiTheme === 'system' ? systemTheme() : uiTheme;
            renderThemeBtn();
        }
        function setTheme(mode) {
            applyTheme(mode);
        }
        function toggleTheme() {
            var effective = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
            setTheme(effective === 'light' ? 'dark' : 'light');
        }
        function initTheme() {
            applyTheme('system');
            try {
                var mq = window.matchMedia('(prefers-color-scheme: light)');
                var onChange = function() { if (uiTheme === 'system') applyTheme('system'); };
                if (mq.addEventListener) mq.addEventListener('change', onChange);
                else if (mq.addListener) mq.addListener(onChange);
            } catch (e) {}
        }

        // ── DC FAB 帮助小点 ──
        function toggleFabActions(e) {
            if (e) e.stopPropagation();
            document.getElementById('fabActions').classList.toggle('show');
        }
        function collapseFabActions() {
            document.getElementById('fabActions').classList.remove('show');
        }
        function openHelpModal() {
            document.getElementById('fabActions').classList.add('show');
            document.getElementById('helpOverlay').classList.add('show');
            document.getElementById('helpModal').classList.add('show');
        }
        function closeHelpModal() {
            document.getElementById('helpOverlay').classList.remove('show');
            document.getElementById('helpModal').classList.remove('show');
        }

        // 菜单项数据（条目与 tui.py 保持一致，desc/catLabel 双语；
        // issue #164：新增 12 号 DeepSeek Harness（常用）；
        // 用户指示：原 0 号「Drifter Console」移到 7 号、删掉 0 号位；
        // 6 号改名 DonkeyDrifter（小字「打开 DonkeyDrifter」），编号 1-12
        const menuItems = [
            {no: 1,  cat: "manage", name: "Create Car",   descZh: "创建新的 DonkeyCar 项目",                descEn: "Create a new DonkeyCar project",                 favorite: false},
            {no: 2,  cat: "manage", name: "Open",         descZh: "打开已有 DonkeyCar 项目",                descEn: "Open an existing DonkeyCar project",             favorite: false},
            {no: 3,  cat: "data",   name: "Clear Data",   descZh: "清空当前项目 data 目录",                 descEn: "Clear the current project's data directory",     favorite: false},
            {no: 4,  cat: "data",   name: "Backup Data",  descZh: "备份当前项目 data 目录",                 descEn: "Back up the current project's data directory",   favorite: false},
            {no: 5,  cat: "data",   name: "Restore Data", descZh: "从备份恢复 data 目录",                   descEn: "Restore the data directory from a backup",       favorite: false},
            {no: 6,  cat: "drive",  name: "DonkeyDrifter", descZh: "打开 DonkeyDrifter",                    descEn: "Open DonkeyDrifter",                            favorite: true,  ddTopbarOnly: true, phDescZh: "当前已在 DonkeyDrifter 内", phDescEn: "Already inside DonkeyDrifter"},
            {no: 7,  cat: "drive",  name: "Drifter Console", descZh: "打开 Drifter Console",                descEn: "Open Drifter Console",                          favorite: true,  ddTopbarOnly: true},
            {no: 8,  cat: "filter", name: "Donkey UI",    descZh: "启动数据筛选工具（Windows下需要WSL来运行）", descEn: "Start the data filtering tool (requires WSL on Windows)", favorite: true},
            {no: 9,  cat: "train",  name: "Train Local",  descZh: "本地训练",                               descEn: "Train locally",                                favorite: true},
            {no: 10, cat: "train",  name: "Train Online", descZh: "云端训练（train_online.conf）",          descEn: "Cloud training (train_online.conf)",             favorite: true},
            {no: 11, cat: "manage", name: "Kimi Code Web", descZh: "打开 Kimi Code Web",                     descEn: "Open Kimi Code Web",                            favorite: true,  ddHidden: true},
            {no: 12, cat: "manage", name: "DeepSeek Harness", descZh: "打开 DeepSeek Harness（DSH）",        descEn: "Open DeepSeek Harness (DSH)",                   favorite: true,  ddHidden: true},
        ];
        const catLabels = {
            manage: {zh: "管理", en: "Manage"},
            data:   {zh: "数据", en: "Data"},
            drive:  {zh: "驾驶", en: "Drive"},
            filter: {zh: "筛选", en: "Filter"},
            train:  {zh: "训练", en: "Train"},
        };

        let selectedNo = null;
        let pendingDigit1 = null;

        // 渲染菜单（DC state card 风格）
        function renderMenu() {
            const grid = document.getElementById('menu-grid');
            grid.innerHTML = '';
            menuItems.forEach(item => {
                if (isEmbedded && item.ddHidden) {
                    // DD 内嵌时 11/12 号彻底删除：整行（含序号）都不渲染；
                    // 单独打开 Donkey 时仍为完整入口。
                    return;
                }
                const div = document.createElement('div');
                const isPlaceholder = item.placeholder || (isEmbedded && item.ddTopbarOnly);
                div.className = isPlaceholder
                    ? 'menuItem placeholder' : 'menuItem';
                div.dataset.no = item.no;
                if (isPlaceholder) {
                    // 占位行：DD 内嵌时与顶栏重复（7/11/12）或自身即 DD（6）的
                    // 入口不再出现在 Donkey 菜单，不可点击、无分类 pill、无常用标、
                    // 样式置灰；仅在 ?embedded=1 时生效，单独打开 Donkey 时完整显示。
                    div.onclick = null;
                    div.innerHTML =
                        '<div class="menuNo">' + item.no + '</div>' +
                        '<div class="menuContent">' +
                            '<div class="menuName">' + item.name + '</div>' +
                            '<div class="menuDesc">' +
                                (uiLang === 'en'
                                    ? (item.phDescEn || 'Merged into DonkeyDrifter top bar')
                                    : (item.phDescZh || '已并入 DonkeyDrifter 顶栏')) +
                            '</div>' +
                        '</div>';
                    grid.appendChild(div);
                    return;
                }
                div.onclick = () => selectItem(item.no);
                const favMark = item.favorite
                    ? ' <span class="favorite">' + t('menu.favorite') + '</span>' : '';
                const catLabel = catLabels[item.cat][uiLang];
                const desc = uiLang === 'en' ? item.descEn : item.descZh;
                div.innerHTML =
                    '<div class="menuNo">' + item.no + '</div>' +
                    '<div class="catPill cat-' + item.cat + '">' + catLabel + '</div>' +
                    '<div class="menuContent">' +
                        '<div class="menuName">' + item.name + favMark + '</div>' +
                        '<div class="menuDesc">' + desc + '</div>' +
                    '</div>';
                grid.appendChild(div);
            });
        }

        // 高亮选中项
        function highlightRow(no) {
            document.querySelectorAll('#menu-grid .menuItem').forEach(el => {
                el.classList.toggle(
                    'selected', parseInt(el.dataset.no) === no
                );
            });
            selectedNo = no;
        }

        // 选择菜单项（issue #126：全部菜单项已接线）。6/7 在内嵌于
        // DonkeyDrifter（?embedded=1）时为占位行（数字键/点击只给轻提示），
        // 11/12 在内嵌时彻底删除（数字键无响应）；单独打开 Donkey 时
        // 6/7/11/12 均恢复为完整入口（DonkeyDrifter / Drifter Console /
        // Kimi Code Web / DeepSeek Harness）。
        function selectItem(no) {
            const item = menuItems.find(m => m.no === no);
            if (!item) return;
            if (isEmbedded && item.ddHidden) {
                return;
            }
            if (item.placeholder || (isEmbedded && item.ddTopbarOnly)) {
                showError(uiLang === 'en'
                    ? (item.phDescEn || 'Merged into DonkeyDrifter top bar')
                    : (item.phDescZh || '已并入 DonkeyDrifter 顶栏'));
                return;
            }
            highlightRow(no);

            if (no === 1) {
                createCar();
            } else if (no === 2) {
                openProject();
            } else if (no === 3) {
                clearData();
            } else if (no === 4) {
                backupData();
            } else if (no === 5) {
                restoreData();
            } else if (no === 6) {
                launchDrive();
            } else if (no === 7) {
                openDrifterConsole();
            } else if (no === 8) {
                launchInTerminal('donkey ui', t('menu.donkeyui.openTerminal'));
            } else if (no === 9) {
                launchTrainLocal();
            } else if (no === 10) {
                launchTrainOnline();
            } else if (no === 11) {
                launchKimiCodeWeb();
            } else if (no === 12) {
                launchDshWeb();
            }
        }

        // 打开 Drifter Console（ESP32 Web Console，服务端局域网发现）
        async function openDrifterConsole() {
            const overlay = document.getElementById('overlay');
            const overlayText = document.getElementById('overlay-text');
            const overlayError = document.getElementById('overlay-error');
            overlay.classList.add('show');
            overlayText.textContent = t('overlay.findingDc');
            overlayError.textContent = '';

            try {
                const resp = await fetch('/api/launch/dc', {
                    method: 'POST'
                });
                const data = await resp.json();
                if (data.status === 'ok' && data.url) {
                    overlayText.textContent = t('overlay.success');
                    window.location.href = data.url;
                } else {
                    showError(t('overlay.dcNotFound'));
                }
            } catch (e) {
                showError(t('overlay.networkError') + ': ' + e.message);
            }
        }

        // 启动驾驶
        async function launchDrive() {
            const overlay = document.getElementById('overlay');
            const overlayText = document.getElementById('overlay-text');
            const overlayError = document.getElementById('overlay-error');
            overlay.classList.add('show');
            overlayText.textContent = t('overlay.starting');
            overlayError.textContent = '';

            try {
                const resp = await fetch('/api/launch/drive', {
                    method: 'POST'
                });
                const data = await resp.json();

                if (data.status === 'launched' ||
                    data.status === 'already_running') {
                    const url = data.url.replace(
                        'localhost', window.location.hostname
                    );
                    // 轮询等待前端 vite 就绪后再跳转（最多 30 次 × 1s = 30s）
                    var ready = false;
                    for (var i = 0; i < 30; i++) {
                        try {
                            await fetch(url, {mode: 'no-cors'});
                            ready = true;
                            break;
                        } catch (e) {
                            overlayText.textContent =
                                t('overlay.starting') + ' (' + (i + 1) + '/30)';
                            await new Promise(function(res) {
                                setTimeout(res, 1000);
                            });
                        }
                    }
                    if (ready) {
                        overlayText.textContent = t('overlay.success');
                        window.location.href = url;
                    } else {
                        overlayText.textContent = t('overlay.slow');
                        setTimeout(function() {
                            window.location.href = url;
                        }, 1000);
                    }
                } else if (data.status === 'error') {
                    overlayText.textContent = t('overlay.failed');
                    overlayError.textContent =
                        data.error || t('overlay.unknownError');
                    setTimeout(function() {
                        overlay.classList.remove('show');
                    }, 3000);
                }
            } catch (e) {
                overlayText.textContent = t('overlay.failed');
                overlayError.textContent =
                    t('overlay.networkError') + ': ' + e.message;
                setTimeout(function() {
                    overlay.classList.remove('show');
                }, 3000);
            }
        }

        // 打开 Kimi Code Web（菜单 11 号）：POST /api/launch/kimi-code-web，
        // 不传 cwd（空 JSON 体），由服务端缺省为 Projects 工作区（Path.home()
        // 动态推导，不硬编码本机路径；issue 要求先进入 projects 主文件夹再
        // 执行 kimi；目录不存在服务端会报错）。kimi 冷启动可达数十秒，
        // 服务端整体超时 120s，浏览器 fetch 默认无超时、耐心等待即可；
        // 拿到 URL 后当前标签页跳转。
        async function launchKimiCodeWeb() {
            const overlay = document.getElementById('overlay');
            const overlayText = document.getElementById('overlay-text');
            const overlayError = document.getElementById('overlay-error');
            overlay.classList.add('show');
            overlayText.textContent = t('overlay.startingKimiWeb');
            overlayError.textContent = '';

            try {
                const resp = await fetch('/api/launch/kimi-code-web', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({})
                });
                const data = await resp.json();
                if (resp.ok && data.status === 'ok' && data.url) {
                    overlayText.textContent = t('overlay.success');
                    window.location.href = data.url;
                } else {
                    overlayText.textContent = t('overlay.failed');
                    overlayError.textContent =
                        data.error || t('overlay.unknownError');
                    setTimeout(function() {
                        overlay.classList.remove('show');
                    }, 3000);
                }
            } catch (e) {
                overlayText.textContent = t('overlay.failed');
                overlayError.textContent =
                    t('overlay.networkError') + ': ' + e.message;
                setTimeout(function() {
                    overlay.classList.remove('show');
                }, 3000);
            }
        }

        // 打开 DeepSeek Harness（菜单 12 号，issue #164）：POST
        // /api/launch/dsh，不传 cwd（空 JSON 体），由服务端缺省为
        // Projects 工作区（与 kimi 同目录，Path.home() 动态推导）。
        // 服务端整体超时 60s，浏览器 fetch 默认无超时、耐心等待即可；
        // 拿到 URL 后当前标签页跳转。
        async function launchDshWeb() {
            const overlay = document.getElementById('overlay');
            const overlayText = document.getElementById('overlay-text');
            const overlayError = document.getElementById('overlay-error');
            overlay.classList.add('show');
            overlayText.textContent = t('overlay.startingDshWeb');
            overlayError.textContent = '';

            try {
                const resp = await fetch('/api/launch/dsh', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({})
                });
                const data = await resp.json();
                if (resp.ok && data.status === 'ok' && data.url) {
                    overlayText.textContent = t('overlay.success');
                    window.location.href = data.url;
                } else {
                    overlayText.textContent = t('overlay.failed');
                    overlayError.textContent =
                        data.error || t('overlay.unknownError');
                    setTimeout(function() {
                        overlay.classList.remove('show');
                    }, 3000);
                }
            } catch (e) {
                overlayText.textContent = t('overlay.failed');
                overlayError.textContent =
                    t('overlay.networkError') + ': ' + e.message;
                setTimeout(function() {
                    overlay.classList.remove('show');
                }, 3000);
            }
        }

        // ── 菜单 1-5、8-10（issue #126；7 号 DC 由 openDrifterConsole 处理） ──
        // 通用 overlay 工具
        function showOverlayMsg(msgKey) {
            document.getElementById('overlay').classList.add('show');
            document.getElementById('overlay-text').textContent = t(msgKey);
            document.getElementById('overlay-error').textContent = '';
        }
        function hideOverlaySoon(ms) {
            setTimeout(function() {
                document.getElementById('overlay')
                    .classList.remove('show');
            }, ms);
        }
        async function postJson(url, body) {
            const resp = await fetch(url, {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(body || {})
            });
            return {resp: resp, data: await resp.json()};
        }
        function showResultError(data) {
            document.getElementById('overlay-text').textContent =
                t('overlay.failed');
            document.getElementById('overlay-error').textContent =
                (data && data.error) || t('overlay.unknownError');
            hideOverlaySoon(4000);
        }
        function showResultDone(msg) {
            document.getElementById('overlay-text').textContent =
                msg || t('overlay.done');
            document.getElementById('overlay-error').textContent = '';
            hideOverlaySoon(2500);
        }

        // 菜单 1：创建新项目（folder 必填；已存在时问是否覆盖）
        async function createCar() {
            const folder = prompt(t('menu.createcar.prompt'));
            if (folder === null) return;
            const name = folder.trim();
            if (!name) { showError(t('menu.createcar.prompt')); return; }
            let overwrite = false;
            try {
                const probe = await fetch('/api/projects');
                const pj = await probe.json();
                if ((pj.projects || []).some(function(p) {
                    return p.endsWith('/' + name);
                })) {
                    if (!confirm(t('menu.createcar.exists'))) return;
                    overwrite = true;
                }
            } catch (e) { /* 探测失败交给服务端校验 */ }
            showOverlayMsg('overlay.working');
            try {
                const r = await postJson('/api/createcar',
                    {folder: name, overwrite: overwrite});
                if (r.resp.ok && r.data.status === 'ok') {
                    showResultDone('✓ ' + r.data.path);
                    fetchStatus();
                } else {
                    showResultError(r.data);
                }
            } catch (e) {
                showResultError({error: t('overlay.networkError') +
                    ': ' + e.message});
            }
        }

        // 菜单 2：打开已有项目（列出 ~/projects 下有效项目，按编号选择）
        async function openProject() {
            let projects;
            try {
                const resp = await fetch('/api/projects');
                const data = await resp.json();
                projects = data.projects || [];
            } catch (e) {
                showError(t('overlay.networkError') + ': ' + e.message);
                return;
            }
            if (!projects.length) {
                showError(t('menu.open.none'));
                return;
            }
            const lines = projects.map(function(p, i) {
                var slash = p.lastIndexOf('/');
                return (i + 1) + '. ' +
                    (slash >= 0 ? p.slice(slash + 1) : p);
            });
            const choice = prompt(
                t('menu.open.prompt') + lines.join('\n'));
            if (choice === null) return;
            const idx = parseInt(choice, 10);
            if (!(idx >= 1 && idx <= projects.length)) return;
            showOverlayMsg('overlay.working');
            try {
                const r = await postJson('/api/projects/open',
                    {path: projects[idx - 1]});
                if (r.resp.ok && r.data.status === 'ok') {
                    showResultDone('✓ ' + r.data.path);
                    fetchStatus();
                } else {
                    showResultError(r.data);
                }
            } catch (e) {
                showResultError({error: t('overlay.networkError') +
                    ': ' + e.message});
            }
        }

        // 菜单 3：清空 data（confirm 二次确认；可选 zip 备份）
        async function clearData() {
            const backup = confirm(t('menu.clear.confirm'));
            if (!backup && !confirm(t('menu.clear.confirmNoBackup'))) {
                return;
            }
            showOverlayMsg('overlay.working');
            try {
                const r = await postJson('/api/data/clear',
                    {backup: backup});
                if (r.resp.ok && r.data.status === 'ok') {
                    showResultDone('✓ data');
                } else if (r.data.status === 'skipped') {
                    showResultDone(r.data.reason);
                } else {
                    showResultError(r.data);
                }
            } catch (e) {
                showResultError({error: t('overlay.networkError') +
                    ': ' + e.message});
            }
        }

        // 菜单 4：备份 data 到 data_cache/data-<日期>-<序号>.tar.gz
        async function backupData() {
            showOverlayMsg('overlay.working');
            try {
                const r = await postJson('/api/data/backup', {});
                if (r.resp.ok && r.data.status === 'ok') {
                    showResultDone('✓ ' + r.data.file + ' (' +
                        Math.max(1, Math.round(r.data.size / 1048576)) +
                        ' MB)');
                } else {
                    showResultError(r.data);
                }
            } catch (e) {
                showResultError({error: t('overlay.networkError') +
                    ': ' + e.message});
            }
        }

        // 菜单 5：从备份恢复 data（列出备份，按编号选择 + 确认）
        async function restoreData() {
            let backups;
            try {
                const resp = await fetch('/api/data/backups');
                const data = await resp.json();
                if (!resp.ok) {
                    showError(data.error || t('overlay.unknownError'));
                    return;
                }
                backups = data.backups || [];
            } catch (e) {
                showError(t('overlay.networkError') + ': ' + e.message);
                return;
            }
            if (!backups.length) {
                showError(uiLang === 'en'
                    ? 'No backups found in data_cache/'
                    : 'data_cache/ 下没有备份');
                return;
            }
            const lines = backups.map(function(b, i) {
                return (i + 1) + '. ' + b.name + ' (' +
                    Math.max(1, Math.round(b.size / 1048576)) + ' MB)';
            });
            const choice = prompt(
                (uiLang === 'en'
                    ? 'Enter the number of the backup to restore (0 to cancel):\n'
                    : '输入要恢复的备份编号（0 取消）：\n') +
                lines.join('\n'));
            if (choice === null) return;
            const idx = parseInt(choice, 10);
            if (!(idx >= 1 && idx <= backups.length)) return;
            if (!confirm(uiLang === 'en'
                    ? 'Restore ' + backups[idx - 1].name +
                      '? Current data will be replaced!'
                    : '从 ' + backups[idx - 1].name +
                      ' 恢复？当前 data 将被替换！')) {
                return;
            }
            showOverlayMsg('overlay.working');
            try {
                const r = await postJson('/api/data/restore',
                    {name: backups[idx - 1].name});
                if (r.resp.ok && r.data.status === 'ok') {
                    showResultDone('✓ ' + r.data.restored);
                } else {
                    showResultError(r.data);
                }
            } catch (e) {
                showResultError({error: t('overlay.networkError') +
                    ': ' + e.message});
            }
        }

        // 在新标签页的终端里自动执行命令（菜单 8/10 及 9 复用）：
        // /terminal?cmd=<encodeURIComponent(...)>，terminal.html 连上
        // WebSocket 后把命令作为首行输入发出
        function launchInTerminal(cmd, msgKey) {
            showOverlayMsg(msgKey || 'overlay.working');
            window.open('/terminal?cmd=' + encodeURIComponent(cmd),
                        '_blank');
            hideOverlaySoon(1500);
        }

        // 菜单 8：donkey ui（终端交互式 TUI，需在项目目录下运行）
        async function launchDonkeyUI() {
            launchInTerminal(
                "cd '" + currentProjectPath() + "' && donkey ui",
                'menu.donkeyui.openTerminal');
        }

        // 菜单 9：本地训练（pilot_N 由服务端递增分配）
        async function launchTrainLocal() {
            let model = './models/pilot_1';
            try {
                const resp = await fetch('/api/train/next-model');
                const data = await resp.json();
                if (resp.ok && data.model) model = data.model;
            } catch (e) { /* 用默认值 */ }
            launchInTerminal(
                "cd '" + currentProjectPath() +
                "' && donkey train --tub ./data --model " + model +
                " --type linear",
                'menu.train.openTerminal');
        }

        // 菜单 10：云端训练（train_online.conf）
        async function launchTrainOnline() {
            launchInTerminal(
                "cd '" + currentProjectPath() +
                "' && python -m donkeycar.management.train_online",
                'menu.train.openTerminal');
        }

        // 当前项目路径：fetchStatus 已缓存的 cwd-path（初始值由服务端渲染
        // 为 launcher 当前目录，正常不为空）；兜底 '.' 即终端会话当前目录
        // （terminal.py _default_cwd()：~/projects，不存在时 ~），不硬编码
        // 本机路径
        function currentProjectPath() {
            const p = document.getElementById('cwd-path').textContent;
            return (p && p.trim()) || '.';
        }

        // 显示错误提示
        function showError(msg) {
            const overlay = document.getElementById('overlay');
            const overlayText = document.getElementById('overlay-text');
            const overlayError = document.getElementById('overlay-error');
            overlay.classList.add('show');
            overlayText.textContent = '';
            overlayError.textContent = msg;
            setTimeout(function() {
                overlay.classList.remove('show');
            }, 2500);
        }

        // 键盘事件
        document.addEventListener('keydown', function(e) {
            const key = e.key;

            // ESC 关闭弹窗
            if (key === 'Escape') {
                closeHelpModal();
                document.getElementById('overlay')
                    .classList.remove('show');
                return;
            }

            // 帮助面板打开时，仅响应 ? 和 0 关闭
            if (document.getElementById('helpModal')
                .classList.contains('show')) {
                if (key === '?' || key === '0') {
                    closeHelpModal();
                }
                return;
            }

            // 遮罩打开时不处理菜单导航
            if (document.getElementById('overlay')
                .classList.contains('show')) {
                return;
            }

            // Handle "10"-"12" input: press 1 first, then within 400ms press 0 to select 10, 1 to select 11, 2 to select 12
            if (pendingDigit1 !== null) {
                clearTimeout(pendingDigit1.timer);
                pendingDigit1 = null;
                if (key === '0') {
                    selectItem(10);
                    return;
                }
                if (key === '1') {
                    selectItem(11);
                    return;
                }
                if (key === '2') {
                    selectItem(12);
                    return;
                }
            }

            if (key === '1') {
                pendingDigit1 = {
                    timer: setTimeout(function() {
                        pendingDigit1 = null;
                        selectItem(1);
                    }, 400)
                };
            } else if (key >= '2' && key <= '9') {
                selectItem(parseInt(key));
            } else if (key === '?') {
                openHelpModal();
            }
        });

        // 页面加载时获取状态
        async function fetchStatus() {
            try {
                const resp = await fetch('/api/status');
                const data = await resp.json();
                if (data.project) {
                    document.getElementById('cwd-path').textContent =
                        data.project;
                }
            } catch (e) {
                // 忽略错误，使用默认路径
            }
        }

        // 控件事件绑定
        document.getElementById('fabToggle')
            .addEventListener('click', toggleFabActions);
        document.getElementById('langBtn')
            .addEventListener('click', toggleLanguage);
        document.getElementById('helpFab')
            .addEventListener('click', function(e) {
                if (e) e.stopPropagation();
                openHelpModal();
            });
        document.getElementById('helpOverlay')
            .addEventListener('click', closeHelpModal);
        document.getElementById('helpClose')
            .addEventListener('click', closeHelpModal);
        document.getElementById('themeBtn')
            .addEventListener('click', toggleTheme);
        document.addEventListener('click', collapseFabActions);
        window.addEventListener('scroll', collapseFabActions, {passive: true});
        window.addEventListener('touchmove', collapseFabActions, {passive: true});

        // 初始化
        initTheme();
        applyLanguage(readStoredLanguage());
        fetchStatus();
        // 检测 #drive hash 自动启动 DonkeyDrifter
        if (location.hash === '#drive') {
            launchDrive();
        }
    </script>
</body>
</html>"""
