"""
Training-environment self-healing installer (#724).

When probing finds no interpreter that can import donkeycar, the Trainer page
can ask the backend to repair the target computer automatically: create a
dedicated venv under the shared path (``{remote_dir_base}/DonkeyDrift/.venv``,
the same path ``mypc_probe._shared_venv_python`` prefers) and install the
PyPI ``donkeydrifter[pc]`` distribution into it.

Unlike ``mypc_installer`` this does NOT need the DonkeyDrift/GymDonkeyCar
source checkouts — training dependencies come from PyPI, so the repair works
on a fresh machine as long as it has network access and a Python 3 that can
create a venv.
"""
import logging
import time
from typing import List, Optional

logger = logging.getLogger(__name__)

SELF_INSTALL_TIMEOUT = 1800  # pip 下载训练依赖可能较慢，留足 30 分钟

# 候选基础解释器：用于创建 venv（venv 内会装独立依赖，基础解释器
# 本身无需 donkeycar，只要能用 ensurepip 建环境即可）
_BASE_PYTHON_CANDIDATES = (
    "python3",
    "python",
    "/opt/homebrew/bin/python3",
    "/usr/local/bin/python3",
    "/usr/bin/python3",
)


def _open_ssh(host, user, password, port=22, timeout=10, key_path=""):
    import paramiko

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    connect_kwargs = {
        "hostname": host,
        "port": port,
        "username": user,
        "timeout": timeout,
        "banner_timeout": timeout,
        "auth_timeout": timeout,
        "look_for_keys": False,
        "allow_agent": False,
    }
    if key_path:
        connect_kwargs["key_filename"] = key_path
    else:
        connect_kwargs["password"] = password
    ssh.connect(**connect_kwargs)
    return ssh


def _run_remote(ssh, command: str, timeout: int = 30) -> tuple:
    """Run a remote command and return (exit_code, stdout, stderr)."""
    _, stdout, stderr = ssh.exec_command(command, timeout=timeout)
    code = stdout.channel.recv_exit_status()
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    return code, out, err


def _emit(log_queue, line: str, redactions=()):
    if log_queue is not None:
        text = line
        for secret in redactions:
            if secret:
                text = text.replace(secret, "***")
        log_queue.put({"type": "log", "line": text})


def self_install_training_env(
    host: str,
    user: str,
    password: str,
    remote_dir_base: str = "~/projects",
    port: int = 22,
    ssh_timeout: int = 10,
    log_queue: Optional[object] = None,
    stop_event=None,
    timeout: int = SELF_INSTALL_TIMEOUT,
    key_path: str = "",
) -> int:
    """Create a training-ready venv on the target computer. Returns 0 on
    success (venv imports donkeycar), non-zero otherwise; -1 when stopped."""
    import posixpath

    redactions = (password,)
    _emit(log_queue, f"开始自动修复训练环境：{host}:{port}", redactions)
    ssh = _open_ssh(host, user, password, port=port, timeout=ssh_timeout, key_path=key_path)
    deadline = time.time() + timeout
    try:
        def alive() -> bool:
            return not (stop_event is not None and stop_event.is_set())

        if not alive():
            return -1

        # 平台探测：仅支持 posix（macOS/Linux）
        code, out, _ = _run_remote(ssh, "uname -s")
        if code != 0 or "windows" in out.lower():
            _emit(log_queue, "自动修复仅支持 macOS/Linux 目标电脑。", redactions)
            return 2

        base = (remote_dir_base.strip() or "~/projects").rstrip("/")
        venv_dir = posixpath.join(base, "DonkeyDrift", ".venv")
        venv_python = posixpath.join(venv_dir, "bin", "python")
        _emit(log_queue, f"目标环境：{venv_dir}", redactions)

        # 幂等：venv 已可用则直接成功
        code, out, _ = _run_remote(
            ssh,
            f"test -x '{venv_python}' && '{venv_python}' -c "
            f"'import donkeycar; print(\"ok\")' 2>/dev/null",
        )
        if code == 0 and "ok" in out:
            _emit(log_queue, "训练环境已就绪，无需修复。", redactions)
            return 0

        # 选一个能创建 venv 的基础解释器
        base_python = ""
        for cand in _BASE_PYTHON_CANDIDATES:
            if not alive():
                return -1
            code, out, _ = _run_remote(
                ssh,
                f"sh -c \"command -v {cand} || test -x '{cand}' && echo '{cand}'\"",
                timeout=15,
            )
            if code == 0 and out.strip():
                base_python = out.strip().splitlines()[0].strip()
                break
        if not base_python:
            _emit(log_queue, "目标电脑上没有可用于创建虚拟环境的 Python。", redactions)
            return 3

        # 创建 venv（幂等：已存在则跳过）
        _emit(log_queue, f"使用 {base_python} 创建虚拟环境 ...", redactions)
        if not alive():
            return -1
        code, _, err = _run_remote(
            ssh,
            f"mkdir -p '{posixpath.join(base, 'DonkeyDrift')}' && "
            f"test -x '{venv_python}' || "
            f"'{base_python}' -m venv '{venv_dir}'",
            timeout=180,
        )
        if code != 0:
            _emit(log_queue, f"创建虚拟环境失败：{err.strip()[-300:]}", redactions)
            return 4

        # 安装训练依赖（PyPI donkeydrifter[pc]，含 TensorFlow/Keras）
        _emit(log_queue, "安装训练依赖 donkeydrifter[pc]（需要网络，可能耗时几分钟）...", redactions)
        if not alive():
            return -1
        code, _, err = _run_remote(
            ssh,
            f"'{venv_python}' -m pip install --upgrade pip -q && "
            f"'{venv_python}' -m pip install -q 'donkeydrifter[pc]'",
            timeout=max(int(deadline - time.time()), 60),
        )
        if code != 0:
            _emit(log_queue, f"依赖安装失败（网络或权限）：{err.strip()[-300:]}", redactions)
            return 5

        # 验收
        code, out, err = _run_remote(
            ssh,
            f"'{venv_python}' -c 'import donkeycar; print(\"ok\")'",
            timeout=60,
        )
        if code != 0:
            _emit(log_queue, f"验收失败：{err.strip()[-300:]}", redactions)
            return 6
        _emit(log_queue, "训练环境自动修复完成，验收通过。", redactions)
        return 0
    finally:
        try:
            ssh.close()
        except Exception:
            pass
