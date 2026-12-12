"""mypc_probe 开发目录 venv 扫描层测试（Issue #724 自愈 A）。"""
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import mypc_probe


class _Chan:
    def __init__(self, code):
        self._code = code

    def recv_exit_status(self):
        return self._code


class _IO:
    def __init__(self, data, channel):
        self._data = data
        self.channel = channel

    def read(self):
        return self._data


class _FakeSsh:
    """按命令返回预设结果：conda 层全空，只有开发目录 find 层有产出。"""

    def __init__(self):
        self.commands = []

    def close(self):
        pass

    def exec_command(self, command, timeout=None):
        self.commands.append(command)
        code, out = 1, b""
        if "find" in command and ".venv" in command:
            code, out = 0, (
                b"/Users/u/Projects/Donkey/Car/DonkeyDrift/.venv/bin/python\n"
                b"/Users/u/projects/DonkeyDrift/.venv/bin/python3\n"
            )
        chan = _Chan(code)
        return chan, _IO(out, chan), _IO(b"", chan)


def test_discover_includes_dev_dir_venvs():
    fake = _FakeSsh()
    with patch.object(mypc_probe, "_run_remote",
                      side_effect=lambda ssh, cmd, timeout=20: _call(ssh, cmd, timeout)):
        found = mypc_probe._discover_env_pythons(fake)

    assert "/Users/u/Projects/Donkey/Car/DonkeyDrift/.venv/bin/python" in found
    assert "/Users/u/projects/DonkeyDrift/.venv/bin/python3" in found
    # 必须发出过开发目录 find 扫描命令
    assert any("find" in c and ".venv" in c for c in fake.commands)


def _call(ssh, cmd, timeout=20):
    _, out, err = ssh.exec_command(cmd, timeout=timeout)
    code = out.channel.recv_exit_status()
    return code, out.read().decode("utf-8", errors="replace"), err.read().decode("utf-8", errors="replace")
