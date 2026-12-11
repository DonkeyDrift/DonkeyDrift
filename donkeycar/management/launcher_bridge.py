#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mac 图形启动器 Python 侧 bridge：NDJSON stdio 服务。

Swift 启动器以 ``python -m donkeycar.management.launcher_bridge`` 拉起本
服务，经 stdin/stdout 逐行 JSON 通信（协议必须逐字遵守，勿改）：

- 请求（Swift→bridge）：``{"id": <int>, "op": "<name>", "params": {}}``
- 结果（bridge→Swift）：``{"id", "type": "result", "ok", "data", "error"}``
- 事件（bridge→Swift）：``{"type": "event", "event": "log"|"status"|"proc_exit", ...}``

设计要点（2026-12-11，与 Swift 侧并行开发约定）：

- **stdout 是协议通道**：启动即把 ``sys.stdout`` 重定向到 stderr，一切
  rich/print 噪声不进协议；NDJSON 由单写线程（线程安全队列）串行输出。
- 子进程输出由 reader 线程逐行转 log 事件；长操作（run/drive/web/train）
  在请求线程里同步完成，主线程只读 stdin 派发，互不阻塞。
- macOS 无 PDEATHSIG：看门狗线程每 2s 轮询 ``os.getppid()``，父进程死亡
  即执行与 shutdown 相同的清理后退出（码 1）。
- **stdin EOF 自保**：App 被 SIGKILL 时发不出 shutdown，stdin 管道关闭
  （EOF）即执行同一 cleanup 并退出——三条终止路径（shutdown op / 父死
  看门狗 / stdin EOF）共用 ``cleanup()``。
- shutdown 的 result 回完后立即 exit(0)（Swift 侧等 bridge 进程退出 ≤10s）。
- 启动时清扫一次真孤儿（launch_ops.startup_sweep：只清无登记车端与游离
  uvicorn，保护 drive.pid 登记的在跑车，不打断 TUI 链路）。
- 只杀自己 spawn 的子进程（进程组），绝不 pkill/宽匹配。
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

from donkeycar.launcher.dc_discovery import find_drifter_console
from donkeycar.management import data_ops
from donkeycar.management import launch_ops
from donkeycar.management.launch_ops import LaunchError
from donkeycar.management.train_online import OnlineTrainer
from donkeycar.management.tui import MenuSystem

# 菜单稳定 id（1-11，与 MenuSystem().flat_commands 顺序一一对应）
STABLE_IDS = [
    "create_car", "open", "clear_data", "backup_data", "restore_data",
    "drive", "drifter_console", "web", "donkey_ui", "train_local",
    "train_online",
]

# TUI 菜单功能名 → 稳定 id
_MENU_NAME_TO_ID = {
    "Create Car": "create_car",
    "Open": "open",
    "Clear Data": "clear_data",
    "Backup Data": "backup_data",
    "Restore Data": "restore_data",
    "Drive": "drive",
    "Drifter Console": "drifter_console",
    "Web": "web",
    "Donkey UI": "donkey_ui",
    "Train Local": "train_local",
    "Train Online": "train_online",
}

# run/preview 适用项（协议口径：create_car/donkey_ui/train_local 走通用
# execute 流程：validator + get_command_line + Popen）；其余项有专用 op。
GENERIC_IDS = ("create_car", "donkey_ui", "train_local")

# 需要串行化的互斥操作（数据/进程资源）；状态查询与 menu/preview 不加锁
_LOCKED_OPS = {
    "run", "data.clear", "data.backup", "data.restore",
    "drive.start", "drive.stop", "web.start", "web.stop",
    "train_online.run", "project.open",
}

# bridge 启动默认 cwd（本机固定环境；project.open 可切换）
DEFAULT_PROJECT_DIR = Path("/Users/hwp/Dev/DKC/mycar")


class BridgeError(RuntimeError):
    """协议级错误；code 映射为 ``error.code``。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class _LineEmitter:
    """file-like：写入按行切开转 log 事件（捕获 rich/OnlineTrainer 输出）。"""

    def __init__(self, emit_line):
        self._emit = emit_line
        self._buf = ""

    def write(self, s):
        if not s:
            return 0
        self._buf += str(s)
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._emit(line.rstrip("\r"))
        return len(s)

    def flush(self):
        if self._buf:
            self._emit(self._buf.rstrip("\r"))
            self._buf = ""

    def isatty(self):
        return False

    def fileno(self):
        raise OSError("fileno unavailable under capture")


class Bridge:
    """NDJSON 服务对象。测试直接调 ``handle_request``；``run()`` 跑服务。"""

    def __init__(self, stdin=None, stdout=None):
        self._stdin = stdin if stdin is not None else sys.stdin
        self._stdout = stdout  # 真 stdout；None 表示稍后取 sys.__stdout__
        self._out_q = queue.Queue()
        self._writer_thread = None
        self._writer_stop = object()
        self._parent_pid = os.getppid()
        self._shutting_down = False
        self._op_lock = threading.RLock()
        self._request_threads = set()
        self._request_threads_lock = threading.Lock()

    # ── 输出（单写线程 + 队列） ─────────────────────────────────────

    def _get_stdout(self):
        if self._stdout is None:
            self._stdout = sys.__stdout__
        return self._stdout

    def emit(self, obj):
        """入队一条消息（线程安全），由写线程串行输出。"""
        self._out_q.put(obj)

    def take_events(self):
        """取出当前队列里全部消息（测试辅助）。"""
        items = []
        while True:
            try:
                items.append(self._out_q.get_nowait())
            except queue.Empty:
                return items

    def _writer_loop(self):
        out = self._get_stdout()
        while True:
            item = self._out_q.get()
            if item is self._writer_stop:
                return
            try:
                line = json.dumps(item, ensure_ascii=False) + "\n"
                out.write(line)
                out.flush()
            except Exception:
                pass

    def start_writer(self):
        if self._writer_thread is None:
            self._writer_thread = threading.Thread(
                target=self._writer_loop, daemon=True)
            self._writer_thread.start()

    def stop_writer(self, timeout: float = 2.0):
        """排队结束标记并等写线程冲刷完（消息不丢）。"""
        if self._writer_thread is None:
            return
        self._out_q.put(self._writer_stop)
        self._writer_thread.join(timeout=timeout)
        self._writer_thread = None

    # ── 事件封装（协议形状） ───────────────────────────────────────

    def _emit_log(self, source, stream, text):
        self.emit({"type": "event", "event": "log",
                   "stream": stream, "source": source, "text": text})

    def _emit_status(self, domain, data):
        self.emit({"type": "event", "event": "status",
                   "domain": domain, "data": data})

    def _emit_proc_exit(self, source, code, signal):
        self.emit({"type": "event", "event": "proc_exit",
                   "source": source, "code": code, "signal": signal})

    def _on_proc_event(self, kind, **fields):
        """launch_ops 的 on_event 回调 → 协议事件。"""
        if kind == "log":
            self._emit_log(fields.get("source", "bridge"),
                           fields.get("stream", "stdout"),
                           fields.get("text", ""))
        elif kind == "status":
            self._emit_status(fields.get("domain", "task"),
                              fields.get("data") or {})
        elif kind == "proc_exit":
            self._emit_proc_exit(fields.get("source", "task"),
                                 fields.get("code"),
                                 fields.get("signal"))

    # ── 看门狗（父进程死亡） ───────────────────────────────────────

    def _watchdog_tick(self) -> bool:
        """True=父进程未变；False=已变（已按 shutdown 口径清理）。"""
        if os.getppid() == self._parent_pid:
            return True
        self._shutting_down = True
        stopped = self.cleanup()
        try:
            self._emit_log("bridge", "stderr",
                           f"父进程已退出（ppid 变化），已清理子进程 {stopped}，退出")
        except Exception:
            pass
        return False

    def watchdog_loop(self, interval: float = 2.0):
        while True:
            time.sleep(interval)
            if not self._watchdog_tick():
                # 按任务口径 sys.exit(1)；看门狗跑在 daemon 线程，SystemExit
                # 只会结束线程，故 finally 硬退进程（父进程已死，无需回写）。
                try:
                    sys.exit(1)
                finally:
                    os._exit(1)

    def cleanup(self):
        """与 shutdown 相同的清理：杀光自己 spawn 的进程树、释放自己
        持有的 drive 登记。返回被终止的标签列表。"""
        return launch_ops.spawn_cleanup()

    # ── 启动清扫 ───────────────────────────────────────────────────

    def startup_sweep(self):
        """启动时清扫一次真孤儿（无登记车端/游离 uvicorn；保护在跑链路）。

        结果记 log 事件。注意与 drive 启动时的全量接管（launch_drive 内的
        sweep_orphan_processes，TUI 同口径）区分：启动清扫绝不打断
        drive.pid 登记的在跑车（TUI 链路）。
        """
        try:
            swept = launch_ops.startup_sweep()
        except Exception as e:
            self._emit_log("bridge", "stderr", f"启动孤儿清扫失败: {e}")
            return {"car_pids": [], "backend_pids": []}
        self._emit_log(
            "bridge", "stdout",
            f"启动孤儿清扫完成: car={swept.get('car_pids')} "
            f"backend={swept.get('backend_pids')} "
            f"protected={swept.get('protected_car_pids')}")
        self._emit_status("drive", {"stage": "startup_sweep",
                                    "car_pids": swept.get('car_pids'),
                                    "backend_pids": swept.get('backend_pids'),
                                    "protected_car_pids":
                                        swept.get('protected_car_pids')})
        return swept

    # ── 请求派发 ───────────────────────────────────────────────────

    def handle_request(self, req: dict) -> dict:
        """处理一条请求：发 result 事件并返回 ``{ok,data,error}``。"""
        req_id = req.get("id") if isinstance(req, dict) else None
        op = (req.get("op") or "").strip() if isinstance(req, dict) else ""
        params = req.get("params") if isinstance(req, dict) else None
        if not isinstance(params, dict):
            params = {}

        try:
            if op == "shutdown":
                self._shutting_down = True
            handler = self._find_handler(op)
            if handler is None:
                raise BridgeError("unknown_op", f"未知 op: {op!r}")
            if op in _LOCKED_OPS:
                with self._op_lock:
                    data = handler(params)
            else:
                data = handler(params)
            result = {"ok": True, "data": data, "error": None}
        except BridgeError as e:
            result = {"ok": False, "data": None,
                      "error": {"code": e.code, "message": e.message}}
        except LaunchError as e:
            result = {"ok": False, "data": None,
                      "error": {"code": e.code, "message": e.message}}
        except Exception as e:  # noqa: BLE001 —— 协议兜底
            result = {"ok": False, "data": None,
                      "error": {"code": "internal_error",
                                "message": f"{type(e).__name__}: {e}"}}

        self.emit({"id": req_id, "type": "result", "ok": result["ok"],
                   "data": result["data"], "error": result["error"]})
        return result

    def _find_handler(self, op):
        return {
            "menu": self._op_menu,
            "preview": self._op_preview,
            "run": self._op_run,
            "projects.scan": self._op_projects_scan,
            "project.open": self._op_project_open,
            "data.clear": self._op_data_clear,
            "data.backup": self._op_data_backup,
            "data.list_backups": self._op_data_list_backups,
            "data.restore": self._op_data_restore,
            "drive.start": self._op_drive_start,
            "drive.status": self._op_drive_status,
            "drive.stop": self._op_drive_stop,
            "web.start": self._op_web_start,
            "web.stop": self._op_web_stop,
            "web.status": self._op_web_status,
            "drifter.discover": self._op_drifter_discover,
            "train_online.run": self._op_train_online_run,
            "shutdown": self._op_shutdown,
        }.get(op)

    # ── menu / preview / run ───────────────────────────────────────

    def _menu_command(self, item_id):
        """按稳定 id 取命令实例（每次新建，动态默认值如 model 路径保持新鲜）。"""
        for cmd in MenuSystem().flat_commands:
            if _MENU_NAME_TO_ID.get(cmd.name) == item_id:
                return cmd
        return None

    @staticmethod
    def _option_meta(opt) -> dict:
        return {
            "name": opt.name,
            "prompt": opt.prompt_text,
            "default": opt.default,
            "required": bool(opt.required),
            "help": opt.help_text,
        }

    def _op_menu(self, params):
        items = []
        for no, cmd in enumerate(MenuSystem().flat_commands, 1):
            item_id = _MENU_NAME_TO_ID.get(cmd.name, f"item_{no}")
            items.append({
                "no": no,
                "id": item_id,
                "category": cmd.category,
                "name": cmd.name,
                "description": cmd.description,
                "kind": "generic" if item_id in GENERIC_IDS else "custom",
                "options": [self._option_meta(o) for o in cmd.options],
            })
        return {"items": items}

    def _resolve_generic(self, params):
        """preview/run 公共：校验参数（validator）+ get_command_line。"""
        item_id = str(params.get("id") or "")
        pparams = params.get("params") or {}
        if not isinstance(pparams, dict):
            pparams = {}
        if item_id not in GENERIC_IDS:
            raise BridgeError(
                "unsupported",
                f"run/preview 仅适用 {list(GENERIC_IDS)}，"
                f"{item_id or '(空)'} 请用专用 op")
        cmd = self._menu_command(item_id)
        if cmd is None:
            raise BridgeError("unknown_item", f"未知菜单项: {item_id}")

        resolved = {}
        for opt in cmd.options:
            val = pparams.get(opt.name, None)
            if val is None or str(val) == "":
                val = opt.default
            if val is None:
                if opt.required:
                    raise BridgeError(
                        "invalid_params", f"缺少必填参数: {opt.name}")
                val = ""
            sval = str(val)
            if sval != "" and opt.validator is not None:
                try:
                    valid = opt.validator(sval)
                except Exception:
                    valid = False
                if not valid:
                    raise BridgeError(
                        "invalid_params",
                        f"参数 {opt.name} 取值无效: {sval}")
            resolved[opt.name] = sval
        command = cmd.get_command_line(resolved)
        return cmd, command, resolved

    def _op_preview(self, params):
        _cmd, command, _resolved = self._resolve_generic(params)
        return {"command": command}

    def _op_run(self, params):
        _cmd, command, _resolved = self._resolve_generic(params)
        try:
            proc = subprocess.Popen(  # noqa: S603 —— 命令来自本仓库命令框架
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(Path.cwd()),
                env=launch_ops.spawn_env(),
                start_new_session=True,
            )
        except Exception as e:
            raise BridgeError("run_failed", f"执行失败: {e}")
        launch_ops.register_task(proc)
        readers = launch_ops.stream_process_output(proc, "task",
                                                   self._on_proc_event)
        try:
            rc = proc.wait()
        finally:
            launch_ops.unregister_task(proc)
            for t in readers:
                t.join(timeout=2.0)
        code, sig = launch_ops._proc_exit_code_signal(rc)
        self._emit_proc_exit("task", code, sig)
        return {"exit_code": int(rc) if rc is not None else -1,
                "command": list(command)}

    # ── 项目 ───────────────────────────────────────────────────────

    def _op_projects_scan(self, params):
        return {"projects": launch_ops.list_projects()}

    def _op_project_open(self, params):
        path = params.get("path")
        if not path:
            raise BridgeError("invalid_params", "缺少 path")
        return launch_ops.open_project(path)

    # ── data 清 / 备 / 复 ──────────────────────────────────────────

    def _op_data_clear(self, params):
        if params.get("confirm") is not True:
            raise BridgeError("confirm_required", "data.clear 需要 confirm:true")
        data_dir = Path.cwd() / "data"
        result = data_ops.clear_data(data_dir)
        if result["status"] == "success":
            return {"removed": int(result["removed"])}
        if result["status"] == "skipped":
            return {"removed": 0}
        detail = "; ".join(result.get("errors") or []) or result.get("reason")
        raise BridgeError(result.get("reason") or "clear_failed",
                          f"data 清空失败: {detail}")

    def _op_data_backup(self, params):
        dest = params.get("dest")
        result = data_ops.backup_data(
            Path.cwd() / "data",
            dest=Path(os.path.expanduser(str(dest))) if dest else None)
        if result["status"] != "success":
            detail = result.get("error") or result.get("reason")
            raise BridgeError(result.get("reason") or "backup_failed",
                              f"data 备份失败: {detail}")
        return {"archive": result["archive"], "bytes": int(result["bytes"])}

    def _op_data_list_backups(self, params):
        return {"archives": data_ops.list_backups()}

    def _op_data_restore(self, params):
        archive = params.get("archive")
        if not archive:
            raise BridgeError("invalid_params", "缺少 archive")
        apath = Path(os.path.expanduser(str(archive)))
        result = data_ops.restore_data(apath, Path.cwd() / "data")
        if result["status"] != "success":
            detail = "; ".join(result.get("errors") or []) or result.get("reason")
            raise BridgeError(result.get("reason") or "restore_failed",
                              f"data 恢复失败: {detail}")
        return {"restored": True}

    # ── drive / web ────────────────────────────────────────────────

    def _op_drive_start(self, params):
        model = params.get("model")
        return launch_ops.launch_drive(
            model=str(model) if model else None,
            on_event=self._on_proc_event)

    def _op_drive_status(self, params):
        return launch_ops.drive_status()

    def _op_drive_stop(self, params):
        return launch_ops.stop_drive(owned_web=bool(params.get("stop_web")))

    def _op_web_start(self, params):
        return launch_ops.launch_web(
            open_browser=bool(params.get("open_browser")),
            on_event=self._on_proc_event)

    def _op_web_stop(self, params):
        return launch_ops.stop_web()

    def _op_web_status(self, params):
        return launch_ops.web_status()

    # ── drifter / train_online / shutdown ──────────────────────────

    def _op_drifter_discover(self, params):
        url = find_drifter_console()
        if not url:
            raise BridgeError(
                "not_found",
                "未找到 Drifter Console（请确认车辆已开机并与本机在同一局域网）")
        return {"url": url}

    def _op_train_online_run(self, params):
        if params.get("confirm") is not True:
            raise BridgeError("confirm_required",
                              "train_online.run 需要 confirm:true")
        out = _LineEmitter(
            lambda line: self._emit_log("task", "stdout", line))
        err = _LineEmitter(
            lambda line: self._emit_log("task", "stderr", line))
        failures = []

        def worker():
            try:
                import contextlib
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(err):
                    # GUI 无终端可答 Prompt：走非交互模式（同 train_online CLI）
                    OnlineTrainer().run(no_interactive=True)
            except BaseException as e:  # noqa: BLE001
                failures.append(e)
            finally:
                out.flush()
                err.flush()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join()
        if failures:
            raise BridgeError("train_failed", str(failures[0]))
        return {"exit_code": 0}

    def _op_shutdown(self, params):
        stopped = self.cleanup()
        return {"stopped": stopped}

    def _dispatch_async(self, req):
        """请求线程：长操作不阻塞 stdin 派发；登记以便退出前统一冲刷结果。"""

        def _run():
            try:
                self.handle_request(req)
            finally:
                with self._request_threads_lock:
                    self._request_threads.discard(threading.current_thread())

        t = threading.Thread(target=_run, daemon=True)
        with self._request_threads_lock:
            self._request_threads.add(t)
        t.start()

    def _drain_request_threads(self, grace: float = 2.0):
        """退出前有界等待在飞请求：避免 result 在写线程冲刷后才入队而丢失。

        上限 grace 秒（Swift 的 shutdown 合同是 result 后紧接着 exit(0)，
        2s 上界兼容其 ≤10s 等待预算）；通常在飞请求毫秒级完成。
        """
        deadline = time.time() + grace
        with self._request_threads_lock:
            pending = list(self._request_threads)
        for t in pending:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            t.join(timeout=remaining)

    # ── 服务主循环 ─────────────────────────────────────────────────

    def run(self):
        """启动清扫 → 写线程/看门狗 → 主线程读 stdin 逐行派发。

        退出路径（三条共用 cleanup()，幂等）：

        - ``shutdown`` op：同步处理（清理在 handler 内完成）→ 冲刷 result →
          返回，main 紧接着 exit(0)；
        - stdin EOF / 关闭：App 被 SIGKILL 时唯一自保路径，清理后返回退出；
        - 父死看门狗：清理后 os._exit(1)（watchdog_loop）。
        """
        self._parent_pid = os.getppid()
        self.start_writer()
        self.startup_sweep()
        threading.Thread(target=self.watchdog_loop,
                         kwargs={"interval": 2.0}, daemon=True).start()

        stdin = self._stdin
        try:
            for line in stdin:
                line = line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except ValueError:
                    self._emit_log("bridge", "stderr",
                                   f"忽略非法 JSON 行: {line[:200]}")
                    continue
                if not isinstance(req, dict):
                    self._emit_log("bridge", "stderr", "忽略非对象 JSON 行")
                    continue
                if req.get("op") == "shutdown":
                    # shutdown 同步处理：先收拢在飞请求的 result（保持按序），
                    # 再清理 + 回 result，回完即退出
                    self._drain_request_threads(grace=2.0)
                    self.handle_request(req)
                    break
                self._dispatch_async(req)
        finally:
            # stdin EOF / 关闭（Swift 被 SIGKILL 时只能靠它自保）：
            # 与 shutdown op、父死看门狗共用同一 cleanup（幂等）
            stopped = self.cleanup()
            if stopped and not self._shutting_down:
                self._emit_log("bridge", "stderr",
                               f"stdin EOF，已清理子进程 {stopped}，退出")
            # 在飞请求的 result 先入队再冲刷，避免写线程停后结果丢失
            self._drain_request_threads(grace=2.0)
            self.stop_writer()


def main():
    # NDJSON 通道保护：一切 print/rich 落 stderr，stdout 只有协议行
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    project_dir = DEFAULT_PROJECT_DIR
    try:
        os.chdir(project_dir)
    except OSError:
        project_dir = Path.cwd()
    bridge = Bridge(stdout=real_stdout)
    if not Path.cwd().samefile(project_dir):
        bridge._emit_log("bridge", "stderr",
                         f"默认项目目录 {DEFAULT_PROJECT_DIR} 不可用，"
                         f"沿用 cwd={Path.cwd()}")
    bridge.run()
    sys.exit(0)


if __name__ == "__main__":
    main()
