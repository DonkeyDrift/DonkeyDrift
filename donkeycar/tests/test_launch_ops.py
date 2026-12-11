#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""launch_ops（非交互启停核心）单元测试。

红线同 test_launcher_bridge.py：进程终止路径一律 mock os.killpg/proc，
**绝不真实 kill/killpg/sweep**（本机有用户常驻 drive 进程）。
"""

import signal
import socket
import types

import pytest

from donkeycar.management import launch_ops
from donkeycar.management.launch_ops import LaunchError


class FakeProc:
    _next_pid = 42000

    def __init__(self, returncode=None, wait_raises=None):
        FakeProc._next_pid += 1
        self.pid = FakeProc._next_pid
        self._returncode = returncode
        self._wait_raises = wait_raises
        self.wait_calls = []
        self.terminated = False
        self.killed = False

    def poll(self):
        return self._returncode

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        if self._wait_raises is not None:
            raise self._wait_raises
        return self._returncode

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True
        self._returncode = -9


@pytest.fixture
def isolate(monkeypatch, tmp_path):
    log = {"write_drive_pids": [], "remove_drive_pid_file": 0}

    monkeypatch.setattr(launch_ops, "find_live_instance", lambda: None)
    monkeypatch.setattr(launch_ops, "read_instance", lambda: None)
    monkeypatch.setattr(launch_ops, "probe_http_ok", lambda *a, **k: True)
    monkeypatch.setattr(
        launch_ops, "sweep_orphan_processes",
        lambda: {"car_pids": [], "backend_pids": []})
    monkeypatch.setattr(
        launch_ops, "write_drive_pids",
        lambda pids: log["write_drive_pids"].append(list(pids)))
    monkeypatch.setattr(
        launch_ops, "remove_drive_pid_file",
        lambda: log.__setitem__("remove_drive_pid_file",
                                log["remove_drive_pid_file"] + 1))
    monkeypatch.setattr(launch_ops, "read_drive_pids", lambda: [])
    monkeypatch.setattr(launch_ops, "_pid_alive", lambda pid: False)
    monkeypatch.setattr(launch_ops, "select_car_python",
                        lambda: "/fake/venv/bin/python")
    monkeypatch.setattr(launch_ops, "_lan_host", lambda: "localhost")
    monkeypatch.setattr(launch_ops, "_drive_page_url",
                        lambda host, port: f"http://{host}:{port}/#/drive")
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("DRIVE_API_SERVER_URL", "DRIVE_API_PUBLIC_HOST",
                "DRIVE_API_TOKEN", "DRIVE_WEB_HOST"):
        monkeypatch.delenv(var, raising=False)

    launch_ops._reset_state_for_tests()
    yield types.SimpleNamespace(log=log)
    launch_ops._reset_state_for_tests()


# ---------------------------------------------------------------------------
# terminate_process_group（killpg 全 mock）
# ---------------------------------------------------------------------------

def test_terminate_process_group_killpg_sigterm_then_sigkill(monkeypatch):
    import subprocess as sp
    killed = []
    monkeypatch.setattr(
        launch_ops.os, "killpg",
        lambda pgid, sig: killed.append((pgid, sig)))
    proc = FakeProc(returncode=None,
                    wait_raises=sp.TimeoutExpired(cmd="x", timeout=1))

    launch_ops.terminate_process_group(proc, sig=signal.SIGINT, grace=1.0)

    assert killed == [(proc.pid, signal.SIGINT), (proc.pid, signal.SIGKILL)]
    assert proc.wait_calls == [1.0, 5.0]


def test_terminate_process_group_skips_exited(monkeypatch):
    killed = []
    monkeypatch.setattr(
        launch_ops.os, "killpg",
        lambda pgid, sig: killed.append((pgid, sig)))
    proc = FakeProc(returncode=0)
    launch_ops.terminate_process_group(proc)
    assert killed == []
    assert proc.wait_calls == []


def test_terminate_process_group_killpg_missing_falls_back(monkeypatch):
    import subprocess as sp
    monkeypatch.setattr(
        launch_ops.os, "killpg",
        lambda pgid, sig: (_ for _ in ()).throw(OSError("no such pgid")))
    proc = FakeProc(returncode=None,
                    wait_raises=sp.TimeoutExpired(cmd="x", timeout=1))
    launch_ops.terminate_process_group(proc, sig=signal.SIGTERM, grace=0.0)
    assert proc.terminated is True   # killpg 失败 → proc.terminate()
    assert proc.killed is True       # 宽限超时 → SIGKILL 兜底


# ---------------------------------------------------------------------------
# 命令构造 / 端口 / URL
# ---------------------------------------------------------------------------

def test_web_command_defaults(monkeypatch, tmp_path):
    cmd = launch_ops.web_command(backend_port=8000)
    assert cmd[:3] == ["donkey", "web", "--install-deps"]
    assert "--backend-host" in cmd and "0.0.0.0" in cmd
    assert "--backend-port" in cmd and "8000" in cmd
    assert "--open" not in cmd  # bridge 不开浏览器


def test_web_command_open_browser_only_when_requested():
    cmd = launch_ops.web_command(backend_port=8000, open_browser=True)
    assert "--open" in cmd


def test_choose_available_backend_port_skips_busy(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("0.0.0.0", 0))
        listener.listen()
        busy = listener.getsockname()[1]
        port = launch_ops.choose_available_backend_port(busy)
        assert port != busy
        assert port == busy + 1 or port > busy


def test_drive_api_server_url_env_overrides(monkeypatch):
    monkeypatch.setenv("DRIVE_API_SERVER_URL",
                       "ws://192.168.3.96:8000/api/drive/ws")
    assert launch_ops.get_drive_api_server_url(8123) == \
        "ws://192.168.3.96:8000/api/drive/ws"

    monkeypatch.delenv("DRIVE_API_SERVER_URL")
    monkeypatch.setenv("DRIVE_API_PUBLIC_HOST", "192.168.3.96")
    assert launch_ops.get_drive_api_server_url(8123) == \
        "ws://192.168.3.96:8123/api/drive/ws"

    monkeypatch.delenv("DRIVE_API_PUBLIC_HOST")
    assert launch_ops.get_drive_api_server_url(8123) == \
        "ws://localhost:8123/api/drive/ws"


# ---------------------------------------------------------------------------
# launch_drive / drive_status / stop_drive（Popen 全 mock）
# ---------------------------------------------------------------------------

def _fake_popen(monkeypatch, procs):
    created = []

    def fake(cmd, **kwargs):
        proc = procs[len(created)] if len(created) < len(procs) else FakeProc()
        proc.args = list(cmd)
        proc.kwargs = kwargs
        created.append(proc)
        return proc

    monkeypatch.setattr(
        launch_ops, "subprocess",
        types.SimpleNamespace(Popen=fake, DEVNULL=-3, PIPE=-1))
    return created


def test_launch_drive_invalid_project_web_only(isolate, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # 无 manage.py
    web_proc = FakeProc(returncode=None)
    created = _fake_popen(monkeypatch, [web_proc])
    monkeypatch.setattr(launch_ops, "read_instance",
                        lambda: {"pid": 1, "backend_port": 8000,
                                 "frontend_port": 8000, "started_at": 1e12})

    result = launch_ops.launch_drive()
    assert result["car_pid"] is None
    assert result["web_pid"] == web_proc.pid
    assert result["reused"] is False
    assert len(created) == 1
    assert created[0].kwargs.get("start_new_session") is True
    assert "--open" not in created[0].args


def test_launch_drive_reuse_sets_web_pid_to_registry(isolate, monkeypatch,
                                                     tmp_path):
    (tmp_path / "manage.py").write_text("x", encoding="utf-8")
    (tmp_path / "myconfig.py").write_text("y", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    car_proc = FakeProc(returncode=None)
    created = _fake_popen(monkeypatch, [car_proc])
    monkeypatch.setattr(launch_ops, "find_live_instance",
                        lambda: {"pid": 777, "backend_port": 8100,
                                 "frontend_port": 8100, "started_at": 1.0})

    events = []
    result = launch_ops.launch_drive(
        model="./models/m.tflite",
        on_event=lambda kind, **f: events.append((kind, f)))
    assert result["reused"] is True
    assert result["web_pid"] == 777
    assert result["car_pid"] == car_proc.pid
    assert created[0].args == ["/fake/venv/bin/python", "manage.py", "drive",
                              "--model", "./models/m.tflite"]
    env = created[0].kwargs["env"]
    assert env["DRIVE_API_SERVER_URL"] == "ws://localhost:8100/api/drive/ws"
    assert env["PYTHONUNBUFFERED"] == "1"
    assert isolate.log["write_drive_pids"] == [[car_proc.pid]]
    kinds = [k for k, _ in events]
    assert "status" in kinds and "log" in kinds


def test_launch_drive_web_timeout_raises(isolate, monkeypatch, tmp_path):
    (tmp_path / "manage.py").write_text("x", encoding="utf-8")
    (tmp_path / "myconfig.py").write_text("y", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    web_proc = FakeProc(returncode=None)
    created = _fake_popen(monkeypatch, [web_proc])

    def boom(_proc, timeout=None):
        raise LaunchError("web_timeout", "Web UI 在 60s 内未就绪")

    monkeypatch.setattr(launch_ops, "wait_for_web_ready", boom)
    with pytest.raises(LaunchError) as excinfo:
        launch_ops.launch_drive()
    assert excinfo.value.code == "web_timeout"
    assert len(created) == 1  # web 已起，车进程未起


def test_drive_status_reads_registry_and_pid_file(isolate, monkeypatch):
    monkeypatch.setattr(launch_ops, "find_live_instance",
                        lambda: {"pid": 111, "backend_port": 8000,
                                 "frontend_port": 8000, "started_at": 1.0})
    monkeypatch.setattr(launch_ops, "read_drive_pids", lambda: [222])
    monkeypatch.setattr(launch_ops, "_pid_alive", lambda pid: pid == 222)

    status = launch_ops.drive_status()
    assert status["running"] is True
    assert status["web"] == {"running": True, "pid": 111}
    assert status["car"] == {"running": True, "pid": 222}
    assert status["url"] == "http://localhost:8000/#/drive"
    assert status["instance"]["pid"] == 111


def test_drive_status_nothing_running(isolate):
    status = launch_ops.drive_status()
    assert status["running"] is False
    assert status["web"]["running"] is False
    assert status["car"] == {"running": False, "pid": None}
    assert status["url"] is None


def test_stop_drive_only_stops_own_car(isolate, monkeypatch):
    car_proc = FakeProc(returncode=None)
    web_proc = FakeProc(returncode=None)
    with launch_ops._proc_lock:
        launch_ops._state["car"] = car_proc
        launch_ops._state["car_owned"] = True
        launch_ops._state["web"] = web_proc
        launch_ops._state["web_owned"] = False  # 复用的外部 web
        launch_ops._state["wrote_drive_pids"] = True

    terminated = []
    monkeypatch.setattr(
        launch_ops, "terminate_process_group",
        lambda proc, sig=None, grace=10.0, **kw: terminated.append(proc))

    result = launch_ops.stop_drive(owned_web=True)
    assert result["stopped"] == ["car"]   # 外部 web 不停
    assert terminated == [car_proc]
    assert launch_ops._state["car"] is None
    assert isolate.log["remove_drive_pid_file"] == 1


# ---------------------------------------------------------------------------
# 项目扫描 / 切换
# ---------------------------------------------------------------------------

def test_list_projects_maps_path_and_name(isolate, monkeypatch):
    monkeypatch.setattr(launch_ops, "_find_valid_projects",
                        lambda: [__import__("pathlib").Path("/data/mycar")])
    assert launch_ops.list_projects() == [
        {"path": "/data/mycar", "name": "mycar"}]


def test_open_project_valid_and_invalid(isolate, monkeypatch, tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    (project / "manage.py").write_text("x", encoding="utf-8")
    (project / "myconfig.py").write_text("y", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    result = launch_ops.open_project(str(project))
    assert result["project"].endswith("proj")

    with pytest.raises(LaunchError) as excinfo:
        launch_ops.open_project(str(tmp_path / "missing"))
    assert excinfo.value.code == "invalid_project"


def test_spawn_env_prepends_venv_and_unbuffered(isolate):
    import shutil
    import sys as _sys
    from pathlib import Path as _Path

    env = launch_ops.spawn_env()
    # PATH 前置的是 venv 的 bin（sys.prefix/bin），不是解析符号链接后的
    # 基础解释器目录——resolve() 跳出 venv 会让 donkey 解析不到。
    venv_bin = _Path(launch_ops._venv_bin_dir())
    assert env["PATH"].startswith(str(venv_bin))
    assert env["PYTHONUNBUFFERED"] == "1"
    # 回归锚点：子进程环境里必须能解析到 donkey CLI
    if venv_bin.name == "bin" and (venv_bin / "donkey").exists():
        assert shutil.which("donkey", path=env["PATH"]) == str(venv_bin / "donkey")


# ---------------------------------------------------------------------------
# startup_sweep（App 启动清扫：保护在跑链路，只清真孤儿）
# ---------------------------------------------------------------------------

def test_startup_sweep_protects_registered_alive_cars(isolate, monkeypatch):
    """drive.pid 登记且存活的车必须进 exclude_pids，不被启动清扫接管。"""
    calls = {}

    monkeypatch.setattr(launch_ops, "read_drive_pids", lambda: [111, 222])
    monkeypatch.setattr(launch_ops, "_pid_alive", lambda pid: pid == 111)

    def fake_takeover(exclude_pids=None):
        calls["exclude"] = exclude_pids
        return [333]

    monkeypatch.setattr(launch_ops, "takeover_car_processes", fake_takeover)
    monkeypatch.setattr(launch_ops, "find_live_instance", lambda: None)
    monkeypatch.setattr(
        launch_ops, "find_webui_backend_processes",
        lambda protected_pids=None: calls.setdefault("web_protected",
                                                     protected_pids) or [])
    monkeypatch.setattr(launch_ops, "_terminate_processes",
                        lambda pids, grace_s: None)

    result = launch_ops.startup_sweep()

    # 仅存活的 111 受保护；222 是死登记，不排除
    assert calls["exclude"] == [111]
    assert result["car_pids"] == [333]
    assert result["protected_car_pids"] == [111]


def test_startup_sweep_protects_live_instance_tree(isolate, monkeypatch):
    """webui.json 登记实例的进程树受 uvicorn 清扫保护。"""
    calls = {}

    monkeypatch.setattr(launch_ops, "read_drive_pids", lambda: [])
    monkeypatch.setattr(launch_ops, "_pid_alive", lambda pid: False)
    monkeypatch.setattr(launch_ops, "takeover_car_processes",
                        lambda exclude_pids=None: [])
    monkeypatch.setattr(
        launch_ops, "find_live_instance",
        lambda: {"pid": 1000, "backend_port": 8000, "frontend_port": 8000})
    monkeypatch.setattr(launch_ops, "_run_ps_snapshot", lambda: [])
    monkeypatch.setattr(launch_ops, "_descendant_pids",
                        lambda pid, snapshot: [1001, 1002])
    monkeypatch.setattr(
        launch_ops, "find_webui_backend_processes",
        lambda protected_pids=None: calls.setdefault("protected",
                                                     protected_pids) or [])
    monkeypatch.setattr(launch_ops, "_terminate_processes",
                        lambda pids, grace_s: None)

    launch_ops.startup_sweep()

    assert calls["protected"] == [1000, 1001, 1002]
