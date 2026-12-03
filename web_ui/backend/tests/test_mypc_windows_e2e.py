"""
mypc（局域网主机）Windows 原生全链路 e2e（Issue #375）。

在 windows-latest runner 上开启本机 OpenSSH Server 后，用真实后端代码对
127.0.0.1 走完整链路：环境探测 → SSH 连接 → tub 打包上传 → 远程 createcar
→ 远程训练 → 模型下载回收。与单测的 mock SSH 不同，这里跑的是真实的
paramiko / sftp / 远端 PowerShell 命令路径。

仅当 MYPC_E2E=1 时启用（由 .github/workflows/mypc-windows-e2e.yml 设置），
本地与 Linux/macOS CI 自动跳过。
"""
import os
import re
import sys

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("MYPC_E2E"),
    reason="需要真实 SSH 目标（由 mypc-windows-e2e.yml 在 windows runner 上运行）",
)


def _env(name, default=""):
    return os.environ.get(name, default)


@pytest.fixture(scope="module")
def mypc_env():
    host = _env("MYPC_E2E_HOST", "127.0.0.1")
    user = _env("MYPC_E2E_USER", "")
    password = _env("MYPC_E2E_PASSWORD", "")
    assert host and user and password, "MYPC_E2E_HOST/USER/PASSWORD 未配置"
    return {
        "host": host,
        "user": user,
        "password": password,
        "python_path": _env("MYPC_E2E_PYTHON", sys.executable),
        "remote_base": _env("MYPC_E2E_REMOTE_BASE", ""),
    }


def _build_tub(tub_path, records=48):
    """在本地造一个最小 tub（tub_v2/manifest 格式）：随机 120x160 图 + 角度/油门。"""
    import numpy as np

    from donkeycar.parts.tub_v2 import Tub

    tub = Tub(
        tub_path,
        inputs=["cam/image_array", "user/angle", "user/throttle"],
        types=["image_array", "float", "float"],
    )
    rng = np.random.default_rng(375)
    for i in range(records):
        img = rng.integers(0, 255, size=(120, 160, 3), dtype=np.uint8)
        tub.write_record({
            "cam/image_array": img,
            "user/angle": float(np.sin(i / 10.0)),
            "user/throttle": 0.5,
        })
    tub.close()
    return tub


def test_probe_windows_mypc_environment(mypc_env):
    """第一步：环境探测。windows 平台 + 可用 Python + donkeycar + donkey CLI。"""
    from mypc_probe import probe_mypc_environment

    result = probe_mypc_environment(
        host=mypc_env["host"],
        user=mypc_env["user"],
        password=mypc_env["password"],
        remote_dir_base=mypc_env["remote_base"],
        python_path=mypc_env["python_path"],
        ssh_timeout=15,
    )
    print("\n=== probe checks ===")
    for check in result.checks:
        print(f"  [{check.status}] {check.name}: {check.message}")
    print("=== probe suggestions ===")
    for suggestion in result.suggestions:
        print(f"  - {suggestion}")
    assert result.platform == "windows", f"platform={result.platform}"
    assert result.python_path, "未找到远程 Python"
    assert result.ok, "探测未通过（见上方 checks）"


def test_mypc_full_chain_probe_upload_train_download(mypc_env, tmp_path):
    """第二~六步：连接 → 工作区 → 上传 → 训练 → 模型回收，全真实链路。"""
    import queue

    from web_online_trainer import WebOnlineTrainer

    log_queue = queue.Queue()

    def _drain():
        while not log_queue.empty():
            msg = log_queue.get_nowait()
            print(f"  [trainer] {msg.get('level')}: {msg.get('line')}", flush=True)

    working_dir = str(tmp_path)
    tub_path = os.path.join(working_dir, "data")
    _build_tub(tub_path)

    conf_path = os.path.join(working_dir, "train_my_pc.conf")
    with open(conf_path, "w", encoding="utf-8") as f:
        f.write(
            "[Remote]\n"
            f"host = {mypc_env['host']}\n"
            f"user = {mypc_env['user']}\n"
            f"remote_dir_base = {mypc_env['remote_base']}\n"
            "model_name = mypc_e2e\n"
            "model_type = linear\n"
            f"python_path = {mypc_env['python_path']}\n"
        )

    trainer = WebOnlineTrainer(
        config_file=conf_path,
        working_dir=working_dir,
        log_queue=log_queue,
        ssh_credentials={
            "host": mypc_env["host"],
            "user": mypc_env["user"],
            "password": mypc_env["password"],
        },
        tub="data",
    )

    # 2. 连接（内部会探测远端 shell 并自动纠正 python 路径）
    trainer.connect_ssh()
    assert trainer.ssh_client is not None
    assert trainer._remote_windows, "远端应为 Windows（cmd shell）"
    _drain()

    # 3. 打包 + 工作区 + 上传
    tar_path, _ = trainer.package_data()
    trainer.setup_remote_workspace()
    assert trainer.remote_work_dir, "远程工作目录未创建"
    remote_tar_path = trainer.upload_data(tar_path, os.path.basename(tar_path))
    _drain()

    # 压低远程训练轮数（真实训练链路，但 1 epoch 足够验证）
    _patch_remote_epochs(trainer, epochs=1)

    # 4. 远程训练（tar 解包 + train.py，流式解析）
    try:
        trainer.run_remote_training(remote_tar_path, "mypc_e2e")
    finally:
        _drain()

    # 5. 模型回收
    local_model_path = trainer.download_model("mypc_e2e")
    assert os.path.exists(local_model_path), f"模型未下载: {local_model_path}"
    assert os.path.getsize(local_model_path) > 0

    # 6. 清理（远端 tar 与 SSH 连接）
    trainer.cleanup(remote_tar_path)


def _patch_remote_epochs(trainer, epochs=1):
    """把远程 createcar 生成的 myconfig.py 的 MAX_EPOCHS 压到 1，加速 CI。"""
    remote_cfg = f"{trainer.remote_work_dir}/myconfig.py"
    with trainer.sftp_client.open(remote_cfg) as f:
        text = f.read().decode("utf-8")
    patched, count = re.subn(
        r"MAX_EPOCHS\s*=\s*\d+", f"MAX_EPOCHS = {epochs}", text
    )
    if count == 0:
        patched = text + f"\nMAX_EPOCHS = {epochs}\n"
    with trainer.sftp_client.open(remote_cfg, "w") as f:
        f.write(patched)
    print(f"patched remote myconfig.py MAX_EPOCHS={epochs}")
