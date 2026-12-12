"""训练环境自动修复（trainer_self_install）测试（Issue #724）。"""
import sys
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import trainer_self_install as tsi


class _FakeSsh:
    """按命令内容返回预设结果的假 SSH 客户端。"""

    def __init__(self, **overrides):
        self.overrides = overrides
        self.commands = []

    def close(self):
        pass

    def exec_command(self, command, timeout=None):
        self.commands.append(command)
        code = 0
        out = b""
        err = b""
        if "uname -s" in command:
            out = b"Darwin\n"
        elif "test -x" in command and "import donkeycar" in command:
            # 幂等检查：venv 已就绪时返回 ok
            if self.overrides.get("venv_ready", False):
                code, out = 0, b"ok\n"
            else:
                code = 1
        elif "command -v" in command or "echo" in command:
            if self.overrides.get("has_base_python", True):
                out = b"/usr/local/bin/python3\n"
            else:
                code = 1
        elif "-m venv" in command:
            code = 0
        elif "pip install" in command:
            if self.overrides.get("pip_ok", True):
                code = 0
            else:
                code, err = 1, b"ERROR: Could not find a version"
        elif "import donkeycar" in command:
            if self.overrides.get("final_import_ok", True):
                code, out = 0, b"ok\n"
            else:
                code, err = 1, b"ModuleNotFoundError"
        chan = _Chan(code)
        return chan, _IO(out, chan), _IO(err, chan)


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


def _run(**overrides):
    fake = _FakeSsh(**overrides)
    with patch.object(tsi, "_open_ssh", return_value=fake):
        code = tsi.self_install_training_env(
            host="192.0.2.10", user="u", password="pw",
            log_queue=None, timeout=120,
        )
        return code, fake.commands


def test_venv_already_ready_is_idempotent():
    code, commands = _run(venv_ready=True)
    assert code == 0
    assert not any("-m venv" in c or "pip install" in c for c in commands)


def test_no_base_python_returns_3():
    code, _ = _run(has_base_python=False)
    assert code == 3


def test_install_success_runs_venv_pip_and_verify():
    code, commands = _run(venv_ready=False, pip_ok=True, final_import_ok=True)
    assert code == 0
    joined = "\n".join(commands)
    assert "-m venv" in joined
    assert "pip install" in joined and "donkeydrifter[pc]" in joined
    assert "import donkeycar" in joined


def test_pip_failure_returns_5():
    code, _ = _run(venv_ready=False, pip_ok=False)
    assert code == 5
