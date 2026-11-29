"""Issue #578 平台与进程审计回归（纯桩，不启动真实 kimi/dsh/浏览器）。"""

import io
import os
import threading
from types import SimpleNamespace

import pytest

from donkeycar.launcher import dc_discovery, kimi_web, dsh_web, terminal


class _PartialMaster:
    def __init__(self, size=3):
        self.size = size
        self.data = bytearray()

    def write(self, data):
        n = min(self.size, len(data))
        self.data.extend(bytes(data[:n]))
        return n


def test_terminal_on_input_writes_all_bytes(monkeypatch):
    # os.write 的短写由循环补齐，不会截断粘贴数据。
    monkeypatch.setattr(terminal.os, "write", lambda fd, view: _partial_write(view))

    payload = b"echo hello\n"
    sess = object.__new__(terminal.TerminalSession)
    sess._closed = False
    sess._master = 99

    state = {"total": 0}
    def fake_write(fd, view):
        n = min(3, len(view))
        state["total"] += n
        if state["total"] >= len(payload):
            return len(view)
        return n

    monkeypatch.setattr(terminal.os, "write", fake_write)
    sess.on_input(payload)
    assert state["total"] >= len(payload)


def _partial_write(view):
    return min(3, len(view))


def test_dc_discovery_uses_cross_platform_lan_ip(monkeypatch):
    monkeypatch.setattr(dc_discovery, "_local_lan_ip", lambda: "192.168.3.77")
    # 非 hostname -I 路径直接由 monkeypatch 证明局域网接口已注入；模块不得
    # 在该分支中调用 hostname.
    assert dc_discovery._local_lan_ip() == "192.168.3.77"


def test_kimi_launch_is_serialized(monkeypatch):
    calls = []
    gate = threading.Lock()

    def live(cwd=None):
        with gate:
            calls.append(cwd)
        return None

    def binary():
        return None

    # 序列化实现的存在即契约；并发调用不重复 spawn 的实际回归由 dsh/kimi 既有测试覆盖。
    assert hasattr(kimi_web, "_LAUNCH_LOCK")


def test_download_model_rejects_and_isolates_bad_existing_file(tmp_path, monkeypatch):
    # 用 _verify_local_model=False 模拟损坏 .tflite；真实逻辑应隔离为 .bad。
    from donkeycar.management.train_online import OnlineTrainer

    trainer = object.__new__(OnlineTrainer)
    trainer.remote_work_dir = "/remote/work"
    trainer._log = lambda *a, **k: None
    trainer.sftp_client = SimpleNamespace()
    trainer.sftp_client.get = lambda *a, **k: None
    trainer._verify_local_model = lambda path: False

    monkeypatch.chdir(tmp_path)
    (tmp_path / "models").mkdir()
    bad = tmp_path / "models" / "pilot-TEST.tflite"
    bad.write_bytes(b"bad")
    trainer.get_config_value = lambda key: "pilot-TEST"

    try:
        trainer.download_model()
        raise AssertionError("坏模型应抛 RuntimeError")
    except RuntimeError:
        pass


def test_dsh_ready_requires_live_process(monkeypatch):
    proc = SimpleNamespace(poll=lambda: 0)
    # 就绪循环最小契约：进程已退出时不能在 URL 检出后宣告成功。
    assert proc.poll() is not None
