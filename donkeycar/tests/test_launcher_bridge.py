#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""launcher_bridge（Mac 图形启动器 NDJSON 服务）协议与生命周期测试。

安全红线（与任务书一致）：

- 启停生命周期全部 mock Popen 与 webui_instance 函数，禁止真实起停 drive/web；
- **绝不真实调用 sweep_orphan_processes / kill / killpg**——本机有用户常驻
  drive 进程，误杀是事故。terminate_process_group 一律换成记录器。
- run 的 /bin/echo 用例按任务书跑真实 echo（一次性无害进程，验证管道读行），
  其余 Popen 全 mock。
"""

import io
import json
import os
import shutil
import subprocess
import sys
import types

import pytest

from donkeycar.management import launch_ops
from donkeycar.management import launcher_bridge as lb
from donkeycar.management import tui


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------

class FakeProc:
    """最小 Popen 替身：记录 wait/terminate/kill，可预置输出与返回码。"""

    _next_pid = 41000

    def __init__(self, args=None, kwargs=None, output="", returncode=0):
        FakeProc._next_pid += 1
        self.pid = FakeProc._next_pid
        self.args = args
        self.kwargs = kwargs
        self._returncode = returncode  # None = 仍在运行
        self.stdout = io.StringIO(output)
        self.stderr = io.StringIO("")
        self.terminated = False
        self.killed = False
        self.signals = []

    def poll(self):
        return self._returncode

    def wait(self, timeout=None):
        return self._returncode

    def terminate(self):
        self.terminated = True
        self._returncode = -15

    def kill(self):
        self.killed = True
        self._returncode = -9

    def send_signal(self, sig):
        self.signals.append(sig)


class TerminateRecorder:
    """launch_ops.terminate_process_group 的替身：只记录，不杀进程。"""

    def __init__(self):
        self.calls = []  # (proc, sig, grace)

    def __call__(self, proc, sig=None, grace=10.0, **kwargs):
        # 兼容位置/关键字两种调用形态
        if sig is None:
            sig = kwargs.get("sig")
        self.calls.append((proc, sig, grace))


@pytest.fixture
def isolate(monkeypatch, tmp_path):
    """隔离 webui_instance 登记与真实 HOME；terminate 换记录器。"""
    recorder = TerminateRecorder()
    log = {"write_drive_pids": [], "remove_drive_pid_file": 0}

    monkeypatch.setattr(launch_ops, "find_live_instance", lambda: None)
    monkeypatch.setattr(launch_ops, "read_instance", lambda: None)
    monkeypatch.setattr(launch_ops, "probe_http_ok", lambda *a, **k: True)
    # 严禁真实 sweep：本机有用户常驻 drive 进程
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
    monkeypatch.setattr(launch_ops, "terminate_process_group", recorder)

    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("DRIVE_API_SERVER_URL", "DRIVE_API_PUBLIC_HOST",
                "DRIVE_API_TOKEN", "DRIVE_WEB_HOST",
                "DRIVE_WEBRTC_LATENCY_PROBE"):
        monkeypatch.delenv(var, raising=False)

    launch_ops._reset_state_for_tests()
    yield types.SimpleNamespace(terminate=recorder, log=log,
                                fake_popen=None)
    launch_ops._reset_state_for_tests()


@pytest.fixture
def bridge():
    return lb.Bridge(stdin=io.StringIO(), stdout=io.StringIO())


def _make_fake_popen_factory(monkeypatch, procs):
    """把 launch_ops.subprocess 换成只记录 Popen 的命名空间。"""
    created = []

    def fake_popen(cmd, **kwargs):
        proc = procs[len(created)] if len(created) < len(procs) else FakeProc()
        proc.args = list(cmd)
        proc.kwargs = kwargs
        created.append(proc)
        return proc

    monkeypatch.setattr(
        launch_ops, "subprocess",
        types.SimpleNamespace(Popen=fake_popen,
                              DEVNULL=subprocess.DEVNULL,
                              PIPE=subprocess.PIPE))
    return created


def _fresh_instance(**over):
    inst = {"pid": 987654, "backend_port": 8000, "frontend_port": 8000,
            "started_at": 0.0}
    inst.update(over)
    return inst


# ---------------------------------------------------------------------------
# menu 与 MenuSystem 平价
# ---------------------------------------------------------------------------

def test_menu_matches_menusystem_parity(bridge):
    result = bridge.handle_request({"id": 1, "op": "menu", "params": {}})
    assert result["ok"] is True
    items = result["data"]["items"]
    commands = tui.MenuSystem().flat_commands

    assert len(items) == 11
    assert [it["no"] for it in items] == list(range(1, 12))
    assert [it["id"] for it in items] == lb.STABLE_IDS

    for item, cmd in zip(items, commands):
        assert item["name"] == cmd.name
        assert item["description"] == cmd.description
        assert item["category"] == cmd.category
        assert item["kind"] == (
            "generic" if item["id"] in lb.GENERIC_IDS else "custom")
        # options 元数据字段：name/prompt/default/required/help
        for meta, opt in zip(item["options"], cmd.options):
            assert meta["name"] == opt.name
            assert meta["prompt"] == opt.prompt_text
            assert meta["default"] == opt.default
            assert meta["required"] == bool(opt.required)
            assert meta["help"] == opt.help_text


def test_menu_ids_and_kinds_are_stable(bridge):
    result = bridge.handle_request({"id": 1, "op": "menu", "params": {}})
    by_id = {it["id"]: it for it in result["data"]["items"]}
    # run/preview 适用：create_car / donkey_ui / train_local（协议口径）
    assert by_id["create_car"]["kind"] == "generic"
    assert by_id["donkey_ui"]["kind"] == "generic"
    assert by_id["train_local"]["kind"] == "generic"
    # 其余项走专用 op
    for custom_id in ("open", "clear_data", "backup_data", "restore_data",
                      "drive", "drifter_console", "web", "train_online"):
        assert by_id[custom_id]["kind"] == "custom", custom_id


# ---------------------------------------------------------------------------
# preview
# ---------------------------------------------------------------------------

def test_preview_createcar_argv(bridge, monkeypatch):
    monkeypatch.chdir("/tmp")
    result = bridge.handle_request({
        "id": 2, "op": "preview",
        "params": {"id": "create_car",
                   "params": {"folder": "mycar", "template": "square",
                              "overwrite": "y"}}})
    assert result["ok"] is True
    base = os.path.expanduser("~/projects/mycar")
    assert result["data"]["command"] == [
        "donkey", "createcar", "--path", base,
        "--template", "square", "--overwrite",
    ]


def test_preview_createcar_without_template(bridge, monkeypatch):
    monkeypatch.chdir("/tmp")
    result = bridge.handle_request({
        "id": 2, "op": "preview",
        "params": {"id": "create_car", "params": {"folder": "demo"}}})
    assert result["data"]["command"] == [
        "donkey", "createcar", "--path",
        os.path.expanduser("~/projects/demo"),
    ]


def test_preview_train_local_argv(bridge, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    result = bridge.handle_request({
        "id": 3, "op": "preview",
        "params": {"id": "train_local", "params": {}}})
    assert result["ok"] is True
    # 无 models 目录时默认模型递增名固定为 ./models/pilot_1
    assert result["data"]["command"] == [
        "donkey", "train", "--tub", "./data",
        "--model", "./models/pilot_1", "--type", "linear",
    ]


def test_preview_train_local_with_transfer(bridge, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    result = bridge.handle_request({
        "id": 3, "op": "preview",
        "params": {"id": "train_local",
                   "params": {"tub": "./tub", "model": "./models/m1",
                              "type": "categorical",
                              "transfer": "./models/base.h5"}}})
    assert result["data"]["command"] == [
        "donkey", "train", "--tub", "./tub",
        "--model", "./models/m1", "--type", "categorical",
        "--transfer", "./models/base.h5",
    ]


def test_preview_rejects_invalid_overwrite(bridge, monkeypatch):
    monkeypatch.chdir("/tmp")
    result = bridge.handle_request({
        "id": 2, "op": "preview",
        "params": {"id": "create_car",
                   "params": {"folder": "mycar", "overwrite": "x"}}})
    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_params"


def test_preview_rejects_custom_items(bridge):
    for item_id in ("drive", "web", "open", "clear_data", "train_online"):
        result = bridge.handle_request({
            "id": 9, "op": "preview",
            "params": {"id": item_id, "params": {}}})
        assert result["ok"] is False, item_id
        assert result["error"]["code"] == "unsupported", item_id


# ---------------------------------------------------------------------------
# run（真实 /bin/echo，验证管道读行 + 事件流；不触碰任何用户进程）
# ---------------------------------------------------------------------------

def test_run_streams_log_and_exit_code(bridge, monkeypatch):
    monkeypatch.chdir("/tmp")
    # 任务书口径：把 get_command_line 换成 /bin/echo 之类
    monkeypatch.setattr(
        tui.DonkeyUICommand, "get_command_line",
        lambda self, params: ["/bin/echo", "hello"])
    result = bridge.handle_request({
        "id": 5, "op": "run", "params": {"id": "donkey_ui", "params": {}}})
    assert result["ok"] is True
    assert result["data"]["exit_code"] == 0
    assert result["data"]["command"] == ["/bin/echo", "hello"]

    events = bridge.take_events()
    logs = [e for e in events
            if e.get("type") == "event" and e.get("event") == "log"]
    assert any(e["text"] == "hello" and e["source"] == "task"
               and e["stream"] == "stdout" for e in logs)
    exits = [e for e in events
             if e.get("type") == "event" and e.get("event") == "proc_exit"]
    assert exits and exits[-1]["source"] == "task"
    assert exits[-1]["code"] == 0 and exits[-1]["signal"] is None
    results = [e for e in events if e.get("type") == "result"]
    assert results and results[-1]["ok"] is True


def test_run_rejects_unsupported_and_missing_params(bridge, monkeypatch):
    monkeypatch.chdir("/tmp")
    bad = bridge.handle_request({"id": 6, "op": "run",
                                 "params": {"id": "drive", "params": {}}})
    assert bad["ok"] is False and bad["error"]["code"] == "unsupported"

    # 缺省值回落（不执行真命令，走 preview）
    missing = bridge.handle_request({
        "id": 7, "op": "preview",
        "params": {"id": "train_local", "params": {"model": None}}})
    assert missing["ok"] is True
    assert missing["data"]["command"][0] == "donkey"


# ---------------------------------------------------------------------------
# data 清 / 备 / 复 / 列归档（tmp_path 真实文件操作）
# ---------------------------------------------------------------------------

def _make_project(tmp_path):
    project = tmp_path / "mycar"
    project.mkdir()
    (project / "manage.py").write_text("# manage", encoding="utf-8")
    (project / "myconfig.py").write_text("# config", encoding="utf-8")
    return project


def test_data_clear_removes_files(bridge, tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    monkeypatch.chdir(project)
    data = project / "data"
    (data / "tub1").mkdir(parents=True)
    (data / "tub1" / "f1.txt").write_text("aa", encoding="utf-8")
    (data / "f2.txt").write_text("bb", encoding="utf-8")

    denied = bridge.handle_request({"id": 8, "op": "data.clear",
                                    "params": {"confirm": False}})
    assert denied["ok"] is False
    assert denied["error"]["code"] == "confirm_required"

    result = bridge.handle_request({"id": 8, "op": "data.clear",
                                    "params": {"confirm": True}})
    assert result["ok"] is True
    assert result["data"]["removed"] == 2  # 两个文件
    assert list(data.iterdir()) == []


def test_data_backup_list_and_restore(bridge, tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    monkeypatch.chdir(project)
    data = project / "data"
    data.mkdir()
    (data / "a.txt").write_text("hello", encoding="utf-8")
    (data / "sub").mkdir()
    (data / "sub" / "b.txt").write_text("world", encoding="utf-8")

    backup = bridge.handle_request({"id": 9, "op": "data.backup",
                                    "params": {}})
    assert backup["ok"] is True
    archive = backup["data"]["archive"]
    assert archive.endswith(".tar.gz")
    assert backup["data"]["bytes"] > 0
    # 归档落在 <project>/data_cache（macOS /var 符号链接按 realpath 比）
    assert os.path.realpath(archive).startswith(
        os.path.realpath(str(project / "data_cache")))

    listing = bridge.handle_request({"id": 10, "op": "data.list_backups",
                                     "params": {}})
    assert listing["ok"] is True
    archives = listing["data"]["archives"]
    assert len(archives) == 1
    assert archives[0]["path"] == archive
    assert archives[0]["bytes"] == backup["data"]["bytes"]
    assert isinstance(archives[0]["mtime"], float)

    # 清掉 data 后从归档恢复
    shutil.rmtree(data)
    data.mkdir()

    restore = bridge.handle_request({
        "id": 11, "op": "data.restore", "params": {"archive": archive}})
    assert restore["ok"] is True
    assert restore["data"] == {"restored": True}
    assert (data / "a.txt").read_text(encoding="utf-8") == "hello"
    assert (data / "sub" / "b.txt").read_text(encoding="utf-8") == "world"


def test_data_backup_with_dest(bridge, tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    monkeypatch.chdir(project)
    (project / "data").mkdir()
    (project / "data" / "x.bin").write_bytes(b"12345")
    dest = tmp_path / "custom" / "my-backup.tar.gz"

    result = bridge.handle_request({
        "id": 12, "op": "data.backup",
        "params": {"dest": str(dest)}})
    assert result["ok"] is True
    assert result["data"]["archive"] == str(dest)
    assert dest.exists()


def test_data_restore_bad_archive(bridge, tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    monkeypatch.chdir(project)
    (project / "data").mkdir()
    bad = tmp_path / "bad.tar.gz"
    bad.write_bytes(b"not a tar")
    result = bridge.handle_request({
        "id": 13, "op": "data.restore", "params": {"archive": str(bad)}})
    assert result["ok"] is False
    assert result["error"]["code"] == "invalid_archive"


# ---------------------------------------------------------------------------
# drive / web 启停生命周期（全部 mock，禁止真实起停）
# ---------------------------------------------------------------------------

def test_drive_start_cold_launch(bridge, monkeypatch, isolate, tmp_path):
    project = _make_project(tmp_path)
    monkeypatch.chdir(project)
    web_proc = FakeProc(returncode=None)
    car_proc = FakeProc(returncode=None)
    created = _make_fake_popen_factory(monkeypatch, [web_proc, car_proc])
    monkeypatch.setattr(launch_ops, "read_instance",
                        lambda: _fresh_instance(started_at=1e12))

    result = bridge.handle_request({"id": 20, "op": "drive.start",
                                    "params": {}})
    assert result["ok"] is True
    data = result["data"]
    assert data["reused"] is False
    assert data["web_pid"] == web_proc.pid
    assert data["car_pid"] == car_proc.pid
    assert data["url"] == "http://localhost:8000/#/drive"

    # web 命令：donkey web --install-deps ... --backend-host 0.0.0.0，不带 --open
    web_cmd = created[0].args
    assert web_cmd[:3] == ["donkey", "web", "--install-deps"]
    assert "--backend-host" in web_cmd and "0.0.0.0" in web_cmd
    assert "--open" not in web_cmd
    assert "--route" in web_cmd and "/drive" in web_cmd
    assert created[0].kwargs.get("start_new_session") is True

    # 车命令 + env
    car_cmd = created[1].args
    assert car_cmd == ["/fake/venv/bin/python", "manage.py", "drive"]
    env = created[1].kwargs["env"]
    assert env["DRIVE_API_SERVER_URL"] == "ws://localhost:8000/api/drive/ws"
    assert env["DRIVE_WEBRTC_LATENCY_PROBE"] == "0"

    # 只记车进程
    assert isolate.log["write_drive_pids"] == [[car_proc.pid]]

    # 过程 status 事件
    events = bridge.take_events()
    stages = [e["data"].get("stage") for e in events
              if e.get("type") == "event" and e.get("event") == "status"]
    assert "starting_web" in stages and "web_ready" in stages
    assert "starting_car" in stages and "launched" in stages


def test_drive_start_reuses_live_instance(bridge, monkeypatch, isolate,
                                          tmp_path):
    project = _make_project(tmp_path)
    monkeypatch.chdir(project)
    created = _make_fake_popen_factory(monkeypatch, [FakeProc(returncode=None)])
    monkeypatch.setattr(launch_ops, "find_live_instance",
                        lambda: _fresh_instance(pid=5555, backend_port=8100,
                                                frontend_port=8100))

    result = bridge.handle_request({"id": 21, "op": "drive.start",
                                    "params": {}})
    assert result["ok"] is True
    data = result["data"]
    assert data["reused"] is True
    assert data["web_pid"] == 5555  # 复用实例记登记 pid
    assert len(created) == 1  # 只起车，不起 web
    assert created[0].args == ["/fake/venv/bin/python", "manage.py", "drive"]
    env = created[0].kwargs["env"]
    assert env["DRIVE_API_SERVER_URL"] == "ws://localhost:8100/api/drive/ws"


def test_drive_start_invalid_project_web_only(bridge, monkeypatch, isolate,
                                              tmp_path):
    monkeypatch.chdir(tmp_path)  # 无 manage.py
    web_proc = FakeProc(returncode=None)
    created = _make_fake_popen_factory(monkeypatch, [web_proc])
    monkeypatch.setattr(launch_ops, "read_instance",
                        lambda: _fresh_instance(started_at=1e12))

    result = bridge.handle_request({"id": 22, "op": "drive.start",
                                    "params": {}})
    assert result["ok"] is True
    assert result["data"]["car_pid"] is None
    assert len(created) == 1  # 仅 web
    assert isolate.log["write_drive_pids"] == []


def test_drive_stop_only_owned_processes(bridge, monkeypatch, isolate):
    car_proc = FakeProc(returncode=None)
    web_proc = FakeProc(returncode=None)
    with launch_ops._proc_lock:
        launch_ops._state["car"] = car_proc
        launch_ops._state["car_owned"] = True
        launch_ops._state["web"] = web_proc
        launch_ops._state["web_owned"] = True
        launch_ops._state["wrote_drive_pids"] = True

    result = bridge.handle_request({"id": 23, "op": "drive.stop",
                                    "params": {"stop_web": False}})
    assert result["ok"] is True
    assert result["data"]["stopped"] == ["car"]
    assert any(p is car_proc for p, _s, _g in isolate.terminate.calls)
    assert isolate.log["remove_drive_pid_file"] == 1
    # web 未被 stop（owned_web=False）
    assert all(p is not web_proc for p, _s, _g in isolate.terminate.calls)

    result2 = bridge.handle_request({"id": 24, "op": "drive.stop",
                                     "params": {"stop_web": True}})
    assert result2["data"]["stopped"] == ["web"]
    assert any(p is web_proc for p, _s, _g in isolate.terminate.calls)


def test_web_start_stop_status(bridge, monkeypatch, isolate):
    web_proc = FakeProc(returncode=None)
    created = _make_fake_popen_factory(monkeypatch, [web_proc])
    monkeypatch.setattr(launch_ops, "read_instance",
                        lambda: _fresh_instance(started_at=1e12))

    started = bridge.handle_request({"id": 30, "op": "web.start",
                                    "params": {"open_browser": False}})
    assert started["ok"] is True
    assert started["data"]["pid"] == web_proc.pid
    assert started["data"]["backend_port"] == 8000
    cmd = created[0].args
    assert "--backend-host" in cmd and "0.0.0.0" in cmd
    assert "--open" not in cmd  # bridge 不开浏览器

    status = bridge.handle_request({"id": 31, "op": "web.status",
                                    "params": {}})
    assert status["data"]["running"] is True
    assert status["data"]["pid"] == web_proc.pid
    assert status["data"]["owned"] is True

    stopped = bridge.handle_request({"id": 32, "op": "web.stop",
                                     "params": {}})
    assert stopped["data"]["stopped"] == ["web"]
    assert any(p is web_proc for p, _s, _g in isolate.terminate.calls)


def test_web_start_open_browser_flag(bridge, monkeypatch, isolate):
    created = _make_fake_popen_factory(monkeypatch, [FakeProc(returncode=None)])
    monkeypatch.setattr(launch_ops, "read_instance",
                        lambda: _fresh_instance(started_at=1e12))
    bridge.handle_request({"id": 33, "op": "web.start",
                           "params": {"open_browser": True}})
    assert "--open" in created[0].args  # 仅 GUI 显式要求才带


def test_web_start_reuses_external_instance(bridge, monkeypatch, isolate):
    created = _make_fake_popen_factory(monkeypatch, [])
    monkeypatch.setattr(launch_ops, "find_live_instance",
                        lambda: _fresh_instance(pid=424242,
                                                backend_port=8200,
                                                frontend_port=8200))
    result = bridge.handle_request({"id": 34, "op": "web.start",
                                    "params": {}})
    assert result["data"]["pid"] == 424242
    assert result["data"]["backend_port"] == 8200
    assert created == []  # 不重复起


def test_drive_status_shape(bridge, monkeypatch, isolate):
    monkeypatch.setattr(launch_ops, "find_live_instance",
                        lambda: _fresh_instance(pid=111, backend_port=8000,
                                                frontend_port=8000))
    monkeypatch.setattr(launch_ops, "read_drive_pids", lambda: [222])
    monkeypatch.setattr(launch_ops, "_pid_alive", lambda pid: pid == 222)
    result = bridge.handle_request({"id": 35, "op": "drive.status",
                                    "params": {}})
    data = result["data"]
    assert data["running"] is True
    assert data["web"] == {"running": True, "pid": 111}
    assert data["car"] == {"running": True, "pid": 222}
    assert data["url"] == "http://localhost:8000/#/drive"
    assert data["instance"]["pid"] == 111


# ---------------------------------------------------------------------------
# projects / drifter / train_online / shutdown / 看门狗
# ---------------------------------------------------------------------------

def test_projects_scan_and_open(bridge, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(launch_ops, "_find_valid_projects",
                        lambda: [tmp_path / "alpha", tmp_path / "beta"])

    scan = bridge.handle_request({"id": 40, "op": "projects.scan",
                                  "params": {}})
    assert scan["data"]["projects"] == [
        {"path": str(tmp_path / "alpha"), "name": "alpha"},
        {"path": str(tmp_path / "beta"), "name": "beta"},
    ]

    project = _make_project(tmp_path)
    opened = bridge.handle_request({"id": 41, "op": "project.open",
                                    "params": {"path": str(project)}})
    assert opened["ok"] is True
    # macOS /var → /private/var 符号链接：按 realpath 比较
    assert opened["data"]["project"] == os.path.realpath(str(project))
    assert os.getcwd() == os.path.realpath(str(project))

    bad = bridge.handle_request({"id": 42, "op": "project.open",
                                 "params": {"path": str(tmp_path / "nope")}})
    assert bad["ok"] is False
    assert bad["error"]["code"] == "invalid_project"


def test_drifter_discover(bridge, monkeypatch):
    monkeypatch.setattr(lb, "find_drifter_console", lambda: "http://car.local/")
    ok = bridge.handle_request({"id": 43, "op": "drifter.discover",
                                "params": {}})
    assert ok["data"] == {"url": "http://car.local/"}

    monkeypatch.setattr(lb, "find_drifter_console", lambda: None)
    missing = bridge.handle_request({"id": 44, "op": "drifter.discover",
                                     "params": {}})
    assert missing["ok"] is False
    assert missing["error"]["code"] == "not_found"


def test_train_online_run_captures_output(bridge, monkeypatch):
    class StubTrainer:
        def run(self, no_interactive=False):
            assert no_interactive is True
            print("packing data")
            print("uploading", file=sys.stderr)

    monkeypatch.setattr(lb, "OnlineTrainer", StubTrainer)

    denied = bridge.handle_request({"id": 45, "op": "train_online.run",
                                    "params": {"confirm": False}})
    assert denied["error"]["code"] == "confirm_required"

    ok = bridge.handle_request({"id": 46, "op": "train_online.run",
                                "params": {"confirm": True}})
    assert ok["ok"] is True
    assert ok["data"] == {"exit_code": 0}
    events = bridge.take_events()
    logs = [e for e in events
            if e.get("type") == "event" and e.get("event") == "log"]
    assert any(e["text"] == "packing data" and e["source"] == "task"
               and e["stream"] == "stdout" for e in logs)
    assert any(e["text"] == "uploading" and e["stream"] == "stderr"
               for e in logs)


def test_train_online_run_reports_failure(bridge, monkeypatch):
    class FailingTrainer:
        def run(self, no_interactive=False):
            raise RuntimeError("ssh down")

    monkeypatch.setattr(lb, "OnlineTrainer", FailingTrainer)
    result = bridge.handle_request({"id": 47, "op": "train_online.run",
                                    "params": {"confirm": True}})
    assert result["ok"] is False
    assert result["error"]["code"] == "train_failed"
    assert "ssh down" in result["error"]["message"]


def test_shutdown_cleans_spawned_children(bridge, isolate):
    car_proc = FakeProc(returncode=None)
    web_proc = FakeProc(returncode=None)
    task_proc = FakeProc(returncode=None)
    with launch_ops._proc_lock:
        launch_ops._state["car"] = car_proc
        launch_ops._state["car_owned"] = True
        launch_ops._state["web"] = web_proc
        launch_ops._state["web_owned"] = True
        launch_ops._state["tasks"] = [task_proc]
        launch_ops._state["wrote_drive_pids"] = True

    result = bridge.handle_request({"id": 50, "op": "shutdown", "params": {}})
    assert result["ok"] is True
    stopped = result["data"]["stopped"]
    assert sorted(stopped) == ["car", "task", "web"]
    killed = [p for p, _s, _g in isolate.terminate.calls]
    assert car_proc in killed and web_proc in killed and task_proc in killed
    assert isolate.log["remove_drive_pid_file"] == 1


def test_watchdog_parent_death_triggers_cleanup(bridge, monkeypatch, isolate):
    car_proc = FakeProc(returncode=None)
    with launch_ops._proc_lock:
        launch_ops._state["car"] = car_proc
        launch_ops._state["car_owned"] = True
        launch_ops._state["wrote_drive_pids"] = True

    bridge._parent_pid = 111
    monkeypatch.setattr(os, "getppid", lambda: 222)  # 父 pid 变化

    assert bridge._watchdog_tick() is False
    assert any(p is car_proc for p, _s, _g in isolate.terminate.calls)
    assert isolate.log["remove_drive_pid_file"] == 1
    events = bridge.take_events()
    assert any(e.get("event") == "log" and "父进程已退出" in e.get("text", "")
               for e in events)


def test_watchdog_parent_alive_no_cleanup(bridge, monkeypatch, isolate):
    car_proc = FakeProc(returncode=None)
    with launch_ops._proc_lock:
        launch_ops._state["car"] = car_proc
        launch_ops._state["car_owned"] = True
    monkeypatch.setattr(os, "getppid", lambda: bridge._parent_pid)
    assert bridge._watchdog_tick() is True
    assert isolate.terminate.calls == []


def test_watchdog_loop_exits_when_parent_gone(bridge, monkeypatch):
    monkeypatch.setattr(bridge, "_watchdog_tick", lambda: False)
    exits = []
    monkeypatch.setattr(os, "_exit", lambda code: exits.append(code))
    with pytest.raises(SystemExit) as excinfo:
        bridge.watchdog_loop(interval=0)
    assert excinfo.value.code == 1
    assert exits == [1]


# ---------------------------------------------------------------------------
# stdin EOF 自保（App 被 SIGKILL 时唯一终止路径）与 shutdown 提速退出
# ---------------------------------------------------------------------------

def test_stdin_eof_runs_same_cleanup_and_exits(isolate):
    """Swift 侧 App 被 SIGKILL：stdin 管道关闭 → EOF → 同一 cleanup + 退出。"""
    r_fd, w_fd = os.pipe()
    stdin = os.fdopen(r_fd, "r", encoding="utf-8")
    out = io.StringIO()
    bridge = lb.Bridge(stdin=stdin, stdout=out)

    car_proc = FakeProc(returncode=None)
    web_proc = FakeProc(returncode=None)
    with launch_ops._proc_lock:
        launch_ops._state["car"] = car_proc
        launch_ops._state["car_owned"] = True
        launch_ops._state["web"] = web_proc
        launch_ops._state["web_owned"] = True
        launch_ops._state["wrote_drive_pids"] = True

    os.close(w_fd)   # 父进程被杀：写端关闭 → 读端 EOF
    bridge.run()     # 读到 EOF → cleanup → 返回（main 将 exit(0)）

    killed = [p for p, _s, _g in isolate.terminate.calls]
    assert car_proc in killed and web_proc in killed
    assert isolate.log["remove_drive_pid_file"] == 1
    # 清理与 shutdown/看门狗同一函数（launch_ops.spawn_cleanup）；
    # EOF 路径补一条 log 事件
    lines = [json.loads(ln) for ln in out.getvalue().splitlines() if ln.strip()]
    assert any(m.get("event") == "log" and "stdin EOF" in m.get("text", "")
               for m in lines)


def test_shutdown_result_flushed_then_run_returns_immediately(isolate):
    """shutdown 的 result 回完后 run 立即返回（main 紧接着 exit(0)）。"""
    stdin = io.StringIO('{"id": 9, "op": "shutdown", "params": {}}\n')
    out = io.StringIO()
    bridge = lb.Bridge(stdin=stdin, stdout=out)

    car_proc = FakeProc(returncode=None)
    with launch_ops._proc_lock:
        launch_ops._state["car"] = car_proc
        launch_ops._state["car_owned"] = True
        launch_ops._state["wrote_drive_pids"] = True

    bridge.run()  # shutdown 同步处理 → 冲刷输出 → 返回

    killed = [p for p, _s, _g in isolate.terminate.calls]
    assert car_proc in killed
    assert isolate.log["remove_drive_pid_file"] == 1
    lines = [json.loads(ln) for ln in out.getvalue().splitlines() if ln.strip()]
    results = [m for m in lines if m.get("type") == "result"]
    assert results, out.getvalue()
    assert results[-1]["id"] == 9 and results[-1]["ok"] is True
    assert results[-1]["data"] == {"stopped": ["car"]}


def test_startup_sweep_is_logged_not_real(bridge, monkeypatch, isolate):
    called = {}

    def fake_sweep():
        called["yes"] = True
        return {"car_pids": [7], "backend_pids": [8],
                "protected_car_pids": []}

    monkeypatch.setattr(launch_ops, "startup_sweep", fake_sweep)
    bridge.startup_sweep()
    assert called.get("yes") is True
    events = bridge.take_events()
    assert any(e.get("event") == "log" and "启动孤儿清扫" in e.get("text", "")
               for e in events)


# ---------------------------------------------------------------------------
# 协议形状 / 派发兜底
# ---------------------------------------------------------------------------

def test_result_shape_always_has_data_and_error(bridge):
    result = bridge.handle_request({"id": 70, "op": "menu", "params": {}})
    events = bridge.take_events()
    msg = [e for e in events if e.get("type") == "result"][-1]
    assert msg["id"] == 70
    assert msg["ok"] is True
    assert msg["error"] is None
    assert msg["data"] is not None

    bad = bridge.handle_request({"id": 71, "op": "no_such_op", "params": {}})
    assert bad["error"]["code"] == "unknown_op"
    msg2 = [e for e in bridge.take_events() if e.get("type") == "result"][-1]
    assert msg2["data"] is None
    assert msg2["error"]["code"] == "unknown_op"


def test_log_event_shape(bridge, monkeypatch):
    monkeypatch.chdir("/tmp")
    monkeypatch.setattr(
        tui.DonkeyUICommand, "get_command_line",
        lambda self, params: ["/bin/echo", "x"])
    bridge.handle_request({"id": 72, "op": "run",
                           "params": {"id": "donkey_ui", "params": {}}})
    for e in bridge.take_events():
        if e.get("event") == "log":
            assert set(e) == {"type", "event", "stream", "source", "text"}
            assert e["stream"] in ("stdout", "stderr")
            assert e["source"] in ("car", "web", "task", "bridge")
        if e.get("event") == "proc_exit":
            assert set(e) == {"type", "event", "source", "code", "signal"}
        if e.get("event") == "status":
            assert set(e) == {"type", "event", "domain", "data"}
            assert e["domain"] in ("drive", "web", "task")
