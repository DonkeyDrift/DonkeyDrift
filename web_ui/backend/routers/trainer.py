"""
Trainer API Router - exposes training configuration, job management, and SSE log streaming.
"""
import asyncio
import configparser
import io
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import zipfile
from datetime import datetime
from pathlib import PurePosixPath
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from trainer_engine import job_manager
from mypc_history import load_known_hosts, save_known_host
from mypc_probe import probe_mypc_environment
router = APIRouter()

# ------------------------------------------------------------------
# Pydantic models
# ------------------------------------------------------------------
class TrainerConfig(BaseModel):
    host: str
    user: str
    remote_dir_base: str
    model_name: str
    python_path: str
    model_type: str = "linear"


class SSHCredentials(BaseModel):
    """SSH 连接凭据，仅在训练请求会话内传递，不落盘、不入库。"""
    host: Optional[str] = None
    user: Optional[str] = None
    password: Optional[str] = None
    key_filename: Optional[str] = None


class LocalTrainRequest(BaseModel):
    tub: str = "./data"
    model: str
    model_type: str = "linear"
    transfer: Optional[str] = None
    working_dir: Optional[str] = None
    # 只训练选中的录制会话（_session_id 列表）；None/空列表 = 不筛选（向后兼容）
    session_ids: Optional[List[str]] = None
    # 按 tub 分组的会话筛选 {tub绝对路径: [session_id, ...]}：跨 tub 撞名的
    # session_id 必须带 tub 维度；不在映射中的 tub 整体排除。优先于 session_ids
    session_filter: Optional[Dict[str, List[str]]] = None


class OnlineTrainRequest(BaseModel):
    config_file: str = "train_online.conf"
    working_dir: Optional[str] = None
    ssh: Optional[SSHCredentials] = None
    tub: Optional[str] = None


class MyPcTrainRequest(BaseModel):
    config_file: str = "train_my_pc.conf"
    working_dir: Optional[str] = None
    ssh: Optional[SSHCredentials] = None
    tub: Optional[str] = None


class MyPcProbeRequest(BaseModel):
    host: str
    user: str
    password: str = ""
    port: int = 22
    remote_dir_base: str = "~/projects"
    python_path: str = ""
    key_path: str = ""


class MyPcInstallRequest(BaseModel):
    """一键配置共享 uv 环境；python_path 仅用于兼容旧客户端。"""
    host: str
    user: str
    password: str = ""
    port: int = 22
    repo_path: str
    gym_path: str
    python_path: str = ""
    key_path: str = ""


class MyPcSelfInstallRequest(BaseModel):
    """训练环境自动修复（#724）：建共享 venv + 装 PyPI donkeydrifter[pc]。"""
    host: str
    user: str
    password: str = ""
    port: int = 22
    remote_dir_base: str = "~/projects"
    key_path: str = ""


class AimoConvertRequest(BaseModel):
    """AIMO 云端 NPU 转换请求（.onnx/.tflite/.pb/.pt/.pth/saved_model → .aidem）。

    model_path 为待转换源模型路径；calib_tubs 为逗号分隔的 tub 路径（取
    images/ 帧做量化校准，留空则用内置数据集）；AIMO API Key 不经过本接口
    ——转换子进程在后端机器上自行从环境变量/密钥文件读取。
    """
    model_path: str
    out_dir: str = "./models"
    working_dir: Optional[str] = None
    precision: str = "INT8"
    calib_tubs: Optional[str] = None
    calib_max: int = 100
    calib_mix_synth: int = 30
    calib_dataset: str = "imagenet"
    timeout_s: int = 3600


class StopRequest(BaseModel):
    pass


class MyPcClientInfoRequest(BaseModel):
    """一键获取本机信息：密码仅用于 SSH 验证用户名。

    走 POST body 而非 GET query——query 会进访问日志，密码绝不能落日志。
    用户手填的 username 可选：提供时直接用该用户名验证，
    不再用主机名推导候选。
    """
    password: str = ""
    username: str = ""


# ------------------------------------------------------------------
# Config endpoints
# ------------------------------------------------------------------
@router.get("/config")
async def get_trainer_config(config_file: str = "train_online.conf"):
    """Read train_online.conf and return as JSON."""
    path = os.path.abspath(config_file)
    if not os.path.exists(path):
        # Auto-create default config using OnlineTrainer logic
        from donkeycar.management.train_online import OnlineTrainer
        # Temporarily instantiate to trigger file creation
        _ = OnlineTrainer(config_file=path)

    config = configparser.ConfigParser()
    config.read(path)
    if "Remote" not in config.sections():
        raise HTTPException(status_code=500, detail="Invalid config file: missing [Remote] section")

    return {
        "path": path,
        "host": config["Remote"].get("host", ""),
        "user": config["Remote"].get("user", ""),
        # 密码不再返回给前端：凭据仅会话内传递，不落盘、不入库。
        "password": "",
        "remote_dir_base": config["Remote"].get("remote_dir_base", "~/projects"),
        "model_name": config["Remote"].get("model_name", "model"),
        "python_path": config["Remote"].get("python_path", "~/miniconda3/envs/donkey/bin/python"),
        "model_type": config["Remote"].get("model_type", "linear"),
    }


@router.post("/config")
async def set_trainer_config(cfg: TrainerConfig, config_file: str = "train_online.conf"):
    """Write train_online.conf from JSON payload."""
    path = os.path.abspath(config_file)
    config = configparser.ConfigParser()
    if os.path.exists(path):
        config.read(path)
    if "Remote" not in config.sections():
        config.add_section("Remote")

    config.set("Remote", "host", cfg.host)
    config.set("Remote", "user", cfg.user)
    config.set("Remote", "remote_dir_base", cfg.remote_dir_base)
    config.set("Remote", "model_name", cfg.model_name)
    config.set("Remote", "python_path", cfg.python_path)
    config.set("Remote", "model_type", cfg.model_type)

    with open(path, "w") as f:
        config.write(f)

    return {"status": True, "path": path}


@router.post("/mypc/probe")
async def probe_mypc(request: MyPcProbeRequest):
    """Pre-flight check for 'Lan Host' (mypc) training.

    Connects to the user's computer over SSH and reports whether the target
    OS, Python interpreter, and donkeycar environment are ready, returning
    actionable fix hints for anything that is missing or misconfigured.
    Runs in a worker thread because Paramiko is blocking.
    """
    result = await asyncio.to_thread(
        probe_mypc_environment,
        host=request.host,
        user=request.user,
        password=request.password,
        remote_dir_base=request.remote_dir_base,
        python_path=request.python_path,
        port=request.port,
        key_path=request.key_path,
    )
    try:
        # SSH answered — remember this computer so the UI can pre-fill it.
        if any(c.name == "ssh" and c.status == "ok" for c in result.checks):
            identity = await asyncio.to_thread(_reverse_resolve, request.host)
            save_known_host(request.host, request.user, result.python_path,
                            request.remote_dir_base,
                            password=request.password, identity=identity)
    except Exception:
        pass
    return {
        "ok": result.ok,
        "platform": result.platform,
        "shell": result.shell,
        "python_path": result.python_path,
        "checks": [
            {
                "name": c.name,
                "status": c.status,
                "message": c.message,
                "hint": c.hint,
            }
            for c in result.checks
        ],
        "suggestions": result.suggestions,
    }


@router.post("/mypc/install")
async def install_mypc(request: MyPcInstallRequest):
    """Create a mypc_install job; logs keep using the shared SSE endpoint."""
    if not request.repo_path.strip() or not request.gym_path.strip():
        raise HTTPException(
            status_code=400,
            detail="DonkeyDrift 和 GymDonkeyCar 仓库路径不能为空。",
        )

    job = job_manager.create_job("mypc_install")
    asyncio.create_task(
        job_manager.run_mypc_install(
            job,
            host=request.host,
            user=request.user,
            password=request.password,
            repo_path=request.repo_path,
            gym_path=request.gym_path,
            python_path=request.python_path,
            port=request.port,
            key_path=request.key_path,
        )
    )

    return {"job_id": job.id, "status": job.status}


@router.post("/mypc/self-install")
async def self_install_mypc(request: MyPcSelfInstallRequest):
    """训练环境自动修复：在目标电脑建共享 venv 并安装 PyPI 训练依赖。"""
    job = job_manager.create_job("mypc_install")
    asyncio.create_task(
        job_manager.run_self_install(
            job,
            host=request.host,
            user=request.user,
            password=request.password,
            remote_dir_base=request.remote_dir_base,
            port=request.port,
            key_path=request.key_path,
        )
    )
    return {"job_id": job.id, "status": job.status}


# ------------------------------------------------------------------
# MyPC known hosts (history + SSH port reachability)
# ------------------------------------------------------------------
def _ssh_port_open(host: str, port: int = 22, timeout: float = 1.5) -> bool:
    """Best-effort TCP connect check for the SSH port. Never raises."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


@router.get("/mypc/known-hosts")
async def get_mypc_known_hosts():
    """Return remembered 'This Computer' hosts (most recently used first),
    each annotated with a `reachable` flag from a concurrent port-22 probe.
    Never fails: an empty/unreadable history just yields an empty list."""
    hosts = await asyncio.to_thread(load_known_hosts)
    flags = await asyncio.gather(
        *(asyncio.to_thread(_ssh_port_open, entry["host"]) for entry in hosts)
    )
    return {
        "hosts": [
            {**entry, "reachable": reachable}
            for entry, reachable in zip(hosts, flags)
        ]
    }


# ------------------------------------------------------------------
# MyPC client info (browser source) for host/user auto-fill
# ------------------------------------------------------------------
_DEVICE_WORDS = {
    "macbook", "mac", "imac", "mini", "pro", "air", "studio",
    "pc", "desktop", "laptop", "notebook", "windows", "win",
}


def _mdns_name_for_ip(ip: str, timeout: float = 2.5) -> str:
    """Resolve a LAN IP to a device name by browsing mDNS services.

    Browses common Bonjour service types (SSH, companion-link, SMB, ...)
    for `timeout` seconds, collecting (type, name) pairs only — the
    listener callbacks run on the zeroconf engine thread, so the blocking
    get_service_info calls happen afterwards on this thread instead.
    Returns the instance name (service suffix stripped) of the first
    service whose IPv4 addresses contain `ip`.
    zeroconf is imported lazily so the backend still starts without it.
    Never raises; returns "" on any failure.
    """
    try:
        from zeroconf import IPVersion, ServiceBrowser, ServiceListener, Zeroconf
    except Exception:
        return ""

    service_types = [
        "_ssh._tcp.local.",
        "_companion-link._tcp.local.",
        "_device-info._tcp.local.",
        "_smb._tcp.local.",
        "_afpovertcp._tcp.local.",
        "_airdrop._tcp.local.",
    ]

    found = []
    browse_done = threading.Event()

    class _Collector(ServiceListener):
        # Runs on the zeroconf engine thread: collect only, never block.
        def add_service(self, zc, type_, name):
            found.append((type_, name))
            # 首个发现后再收 0.5s 突发即提前结束等待；browse_done 原本从不
            # set()，每个 client-info 请求都白等满整个 2.5s 超时
            if not browse_done.is_set():
                threading.Timer(0.5, browse_done.set).start()

        def remove_service(self, zc, type_, name):
            pass

        def update_service(self, zc, type_, name):
            pass

    zc = None
    try:
        zc = Zeroconf()
        browser = ServiceBrowser(zc, service_types, _Collector())
        browse_done.wait(timeout)
        try:
            browser.cancel()
        except Exception:
            pass
        for type_, name in found:
            try:
                info = zc.get_service_info(type_, name, timeout=1000)
            except Exception:
                continue
            if not info:
                continue
            try:
                addrs = info.ip_addresses_by_version(IPVersion.V4Only)
            except Exception:
                continue
            if any(str(addr) == ip for addr in addrs):
                # "Daniel's MacBook Pro._ssh._tcp.local." -> "Daniel's MacBook Pro"
                return re.sub(
                    r"(\._[a-z0-9-]+\._(tcp|udp)\.local\.)+$",
                    "", name, flags=re.IGNORECASE,
                )
    except Exception:
        return ""
    finally:
        if zc is not None:
            try:
                zc.close()
            except Exception:
                pass
    return ""


def _reverse_resolve(ip: str) -> str:
    """Best-effort reverse resolution of a LAN IP to a hostname.

    Prefers mDNS service browsing via zeroconf (resolves Macs on the LAN
    even without avahi and where NSS mdns4_minimal cannot do reverse PTR
    for 192.0.2.x-style LAN addresses); falls back to avahi-resolve-address,
    then getent hosts. Blocking — must be run via asyncio.to_thread.
    Never raises; returns "" on any failure.
    """
    try:
        name = _mdns_name_for_ip(ip)
        if name:
            return name
        if shutil.which("avahi-resolve-address"):
            proc = subprocess.run(
                ["avahi-resolve-address", "-a", ip],
                capture_output=True, text=True, timeout=2,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                # Output: "<ip>\t<hostname>"
                return proc.stdout.splitlines()[0].split()[-1].strip()
        elif shutil.which("getent"):
            proc = subprocess.run(
                ["getent", "hosts", ip],
                capture_output=True, text=True, timeout=2,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                # Output: "<ip>  <hostname> [aliases...]"
                parts = proc.stdout.splitlines()[0].split()
                if len(parts) >= 2:
                    return parts[1].strip()
    except Exception:
        pass
    return ""


def _guess_username(hostname: str) -> str:
    """Guess a login username from a hostname like 'Daniels-MacBook-Pro'.

    Pure-digit tokens (e.g. the '(2)' suffix macOS appends on mDNS name
    conflicts) can never be a login username and are skipped.
    """
    name = hostname.lower()
    if name.endswith(".local"):
        name = name[:-len(".local")]
    for token in re.split(r"[^a-z0-9]+", name):
        if not token or token in _DEVICE_WORDS or token.isdigit():
            continue
        if token.endswith("s") and len(token) > 3:
            # macOS default naming uses the possessive ('Daniels-MacBook-Pro')
            token = token[:-1]
        return token
    return ""


def _username_candidates(hostname: str, guess: str) -> List[str]:
    """Build an ordered, de-duplicated list of candidate login usernames.

    `guess` (the possessive-stripped _guess_username result) comes first;
    `raw` is the first non-device token of the hostname (lowercased,
    split on non-alphanumerics, .local stripped) without possessive
    stripping. Pure-digit tokens are never usernames and are skipped.
    Empty entries are dropped.
    """
    raw = ""
    name = hostname.lower()
    if name.endswith(".local"):
        name = name[:-len(".local")]
    for token in re.split(r"[^a-z0-9]+", name):
        if token and token not in _DEVICE_WORDS and not token.isdigit():
            raw = token
            break
    candidates: List[str] = []
    for cand in (guess, raw):
        if cand and cand not in candidates:
            candidates.append(cand)
    return candidates


def _verify_username_via_ssh(ip: str, candidates: List[str], password: str) -> tuple:
    """Really SSH-login to `ip` with each candidate username + password.

    Returns (verified_username, ssh_status) where ssh_status is one of
    'ok' / 'auth_failed' / 'unreachable'. On success the authoritative
    username is the remote `whoami` output. Authentication failures try
    the next candidate; any connection-level error aborts immediately
    as 'unreachable'. Blocking — must be run via asyncio.to_thread.
    paramiko is imported lazily so the backend still starts without it.
    """
    import paramiko

    for cand in candidates[:3]:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                ip, port=22, username=cand, password=password,
                timeout=4, banner_timeout=4, auth_timeout=4,
                look_for_keys=False, allow_agent=False,
            )
            _, stdout, _ = client.exec_command("whoami", timeout=3)
            name = stdout.read().decode(errors="replace").strip()
            return (name or cand, "ok")
        except paramiko.AuthenticationException:
            continue
        except Exception:
            return ("", "unreachable")
        finally:
            try:
                client.close()
            except Exception:
                pass
    return ("", "auth_failed")


@router.post("/mypc/client-info")
async def get_mypc_client_info(request: Request, body: MyPcClientInfoRequest):
    """Return the browser client's IP, reverse-resolved hostname, and a
    best-effort username guess for the Trainer page 'This Computer' mode
    auto-fill. Never fails: resolution is capped at 6s overall and any
    error just yields empty strings.

    POST with a JSON body (not GET query) so the optional `password` never
    lands in access logs. When `password` is given (and the client is not
    loopback), candidate usernames are verified by real SSH login:
    `verified` is True only on success (username then comes from remote
    `whoami`), and `ssh` reports 'ok' / 'auth_failed' / 'unreachable'
    ('' when not attempted). A user-provided `username` takes precedence
    over hostname-derived candidates, and a successful verification is
    remembered via save_known_host so later one-click fills hit the
    connection memory.
    """
    password = body.password
    provided_username = body.username.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
    elif request.client:
        ip = request.client.host
    else:
        ip = ""

    is_loopback = ip in ("127.0.0.1", "::1", "localhost")

    hostname = ""
    if ip and not is_loopback:
        try:
            hostname = await asyncio.wait_for(
                asyncio.to_thread(_reverse_resolve, ip), timeout=6.0
            )
        except Exception:
            hostname = ""

    username = _guess_username(hostname) if hostname else ""
    verified = False
    ssh = ""

    if provided_username:
        candidates = [provided_username]
    else:
        candidates = _username_candidates(hostname, username) if hostname else []
    if password and ip and not is_loopback and candidates:
        try:
            verified_name, ssh = await asyncio.wait_for(
                asyncio.to_thread(_verify_username_via_ssh, ip, candidates, password),
                timeout=15.0,
            )
            if ssh == "ok" and verified_name:
                username = verified_name
                verified = True
                # 验证通过即记住这台电脑（含密码与主机名身份），
                # 之后一键获取/换 IP 后直接命中连接记忆自动填充。
                save_known_host(ip, verified_name, password=password,
                                identity=hostname)
        except Exception:
            verified = False
            ssh = ""

    return {
        "ip": ip,
        "is_loopback": is_loopback,
        "hostname": hostname,
        "username": username,
        "verified": verified,
        "ssh": ssh,
    }


# ------------------------------------------------------------------
# Model / Backup listing
# ------------------------------------------------------------------
def _get_dir_size(path: str) -> int:
    """Recursively calculate total size of a directory."""
    total = 0
    for dirpath, _, filenames in os.walk(path):
        for f in filenames:
            fp = os.path.join(dirpath, f)
            if os.path.isfile(fp):
                total += os.path.getsize(fp)
    return total


@router.get("/tubs")
async def list_tubs(working_dir: Optional[str] = None):
    """List candidate tub directories for local training.

    Scans <working_dir>/data itself plus every subdirectory of it that has a
    manifest.json (covers data/tub_xxx unpacked archives), and sibling
    <working_dir>/data* directories. Returns relative (./data style) and
    absolute paths plus the currently loaded tub path, so the Trainer page
    can pre-select the right tub automatically.
    """
    cwd = working_dir or os.getcwd()
    tubs: List[dict] = []

    def _add_tub(full_path: str):
        rel = os.path.relpath(full_path, cwd)
        display = "./" + rel if not rel.startswith(".") else rel
        # Windows 下 os.path 用反斜杠，统一为正斜杠保证前端展示与测试断言一致
        display = display.replace(os.sep, "/")
        tubs.append({
            "name": os.path.basename(full_path) or full_path,
            "relative_path": display,
            "absolute_path": os.path.abspath(full_path),
        })

    def _is_tub(path: str) -> bool:
        return os.path.isfile(os.path.join(path, "manifest.json"))

    candidates: List[str] = []
    data_dir = os.path.join(cwd, "data")
    if os.path.isdir(data_dir):
        candidates.append(data_dir)
        try:
            for name in sorted(os.listdir(data_dir)):
                sub = os.path.join(data_dir, name)
                if os.path.isdir(sub):
                    candidates.append(sub)
        except OSError:
            pass
    if os.path.isdir(cwd):
        try:
            for name in sorted(os.listdir(cwd)):
                full = os.path.join(cwd, name)
                if name != "data" and name.startswith("data") and os.path.isdir(full):
                    candidates.append(full)
        except OSError:
            pass

    seen = set()
    for path in candidates:
        if _is_tub(path):
            key = os.path.abspath(path)
            if key not in seen:
                seen.add(key)
                _add_tub(path)

    from routers.tub import current_tub_path

    return {
        "tubs": tubs,
        "current_tub_path": current_tub_path,
    }


@router.get("/models")
async def list_models(working_dir: Optional[str] = None):
    """List local models in ./models directory.

    Shows .tflite / .h5 model files and TensorFlow SavedModel directories
    (``<name>.savedmodel/``). AIMO NPU artifacts (``*.aidem``) are listed too
    so the Drive page can hot-load them. Training loss charts (.png) are
    hidden from the list but linked to their corresponding model via previewPath.
    """
    cwd = working_dir or os.getcwd()
    models_dir = os.path.join(cwd, "models")
    items: List[dict] = []
    if not os.path.isdir(models_dir):
        return {"models": items}

    # Build a set of existing .png files for quick lookup
    png_files = {
        n for n in os.listdir(models_dir)
        if n.endswith(".png") and os.path.isfile(os.path.join(models_dir, n))
    }

    for name in sorted(os.listdir(models_dir)):
        full = os.path.join(models_dir, name)
        is_savedmodel_dir = os.path.isdir(full) and name.lower().endswith(".savedmodel")
        is_model_file = os.path.isfile(full) and name.lower().endswith(
            (".tflite", ".h5", ".aidem", ".ckpt"))
        if not (is_model_file or is_savedmodel_dir):
            continue

        stem = name[: -len(".savedmodel")] if is_savedmodel_dir else os.path.splitext(name)[0]
        preview_name = f"{stem}.png"
        preview_path = (
            os.path.abspath(os.path.join(models_dir, preview_name))
            if preview_name in png_files
            else None
        )

        # Read loss metadata if available
        meta_path = os.path.join(models_dir, f"{stem}_meta.json")
        loss_info = {}
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, "r") as f:
                    loss_info = json.load(f)
            except Exception:
                pass

        stat = os.stat(full)
        items.append({
            "name": name,
            "type": "dir" if is_savedmodel_dir else "file",
            "size": _get_dir_size(full) if is_savedmodel_dir else stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "path": os.path.abspath(full),
            "previewPath": preview_path,
            "finalLoss": loss_info.get("final_loss"),
            "bestLoss": loss_info.get("best_loss"),
        })
        continue

    def _add_subdir_aidem(subdir: str, display_prefix: str):
        """AIMO zip 解压产物目录（<zip 名>/）：透出车端用的 .ctx.bin.aidem。

        npu_pilot 要求 qnn_model_info.json 与 .aidem 同目录且文件名固定，
        因此每次转换的产物集是自包含子目录；列表以 <目录>/<文件名> 展示，
        load_model 相对路径 ./models/<目录>/<文件名> 同样可用。x86 模拟器
        变体（lib*.x86.so.aidem）不上列表。
        """
        try:
            entries = sorted(os.listdir(subdir))
        except OSError:
            return
        for f in entries:
            low = f.lower()
            if not low.endswith(".aidem") or ".x86." in low:
                continue
            fpath = os.path.join(subdir, f)
            if not os.path.isfile(fpath):
                continue
            stat = os.stat(fpath)
            items.append({
                "name": f"{display_prefix}/{f}",
                "type": "file",
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "path": os.path.abspath(fpath),
                "previewPath": None,
                "finalLoss": None,
                "bestLoss": None,
            })

    for dname in sorted(os.listdir(models_dir)):
        dpath = os.path.join(models_dir, dname)
        if os.path.isdir(dpath) and not dname.lower().endswith(".savedmodel"):
            _add_subdir_aidem(dpath, dname)

    # 最新修改的排最上（Issue #744）：按文件名字母序会让新训练的
    # pilot_…/2026.12.14-… 沉在旧模型下面，列表稍长就被截在可视区外，
    # 用户误以为训练产物丢失
    items.sort(key=lambda item: item["modified"], reverse=True)
    return {"models": items}


@router.get("/models/preview")
async def get_model_preview(path: str = Query(..., description="Absolute path to the .png preview image")):
    """Serve a model training loss chart (.png) for preview in the UI."""
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Preview file not found")
    if not path.lower().endswith(".png"):
        raise HTTPException(status_code=400, detail="Only .png previews are supported")
    return FileResponse(path, media_type="image/png")


@router.get("/models/download")
async def download_model(path: str = Query(..., description="Absolute path to the model file")):
    """Download a model file as attachment."""
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Model file not found")
    if not path.lower().endswith((".tflite", ".h5")):
        raise HTTPException(status_code=400, detail="Only .tflite/.h5 model files are supported")
    filename = os.path.basename(path)
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=filename,
    )


@router.delete("/models")
async def delete_model(path: str = Query(..., description="Absolute path to the model file or .savedmodel directory")):
    """Delete a model and its associated preview image and metadata."""
    is_savedmodel_dir = os.path.isdir(path) and path.lower().endswith(".savedmodel")
    if not is_savedmodel_dir and not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Model file not found")
    if not is_savedmodel_dir and not path.lower().endswith((".tflite", ".h5")):
        raise HTTPException(status_code=400, detail="Only .tflite/.h5 model files or .savedmodel directories are supported")

    # Remove the main model file (or SavedModel directory tree)
    if is_savedmodel_dir:
        shutil.rmtree(path)
    else:
        os.remove(path)

    # Remove associated files (preview .png and _meta.json) if they exist
    stem = path[: -len(".savedmodel")] if is_savedmodel_dir else os.path.splitext(path)[0]
    for suffix in (".png", "_meta.json"):
        associated_path = f"{stem}{suffix}"
        if os.path.isfile(associated_path):
            try:
                os.remove(associated_path)
            except Exception:
                pass

    return {"status": True, "path": path}


def _extract_savedmodel_zip(payload: bytes, dest: str) -> int:
    """Extract a SavedModel zip bundle into `dest`, returning total bytes.

    Requires the archive to contain a saved_model.pb (a single common
    top-level directory, e.g. "foo.savedmodel/", is stripped). Rejects
    unsafe entries (absolute paths / "..") and non-SavedModel archives.
    Raises HTTPException on any validation failure; never leaves a partial
    `dest` behind.
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Invalid zip file")

    entries = [info for info in archive.infolist() if not info.is_dir()]
    if not entries:
        raise HTTPException(status_code=400, detail="Empty zip archive")
    for info in entries:
        parts = PurePosixPath(info.filename).parts
        if info.filename.startswith("/") or ".." in parts:
            raise HTTPException(status_code=400, detail="Unsafe path in zip archive")

    # Strip a single common top-level directory, if all entries share one
    prefix = ""
    roots = {PurePosixPath(info.filename).parts[0] for info in entries}
    if len(roots) == 1 and all(len(PurePosixPath(info.filename).parts) > 1 for info in entries):
        prefix = next(iter(roots)) + "/"

    rel_names = [info.filename[len(prefix):] for info in entries]
    if "saved_model.pb" not in rel_names:
        raise HTTPException(
            status_code=400,
            detail="Zip does not contain a SavedModel (saved_model.pb missing)",
        )

    os.makedirs(dest)
    size = 0
    try:
        for info in entries:
            target = os.path.join(dest, info.filename[len(prefix):])
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            size += info.file_size
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return size


def _normalize_loss_png(filename: str, data: bytes) -> bytes:
    """Convert a loss chart upload to PNG bytes (JPEG re-encoded in memory).

    The preview endpoint only serves image/png under a <stem>.png name, so a
    JPEG upload is converted via Pillow; a PNG upload passes through as-is.
    """
    ext = os.path.splitext(filename)[1].lower()
    if ext == ".png":
        return data
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid loss image: {exc}")


def _save_loss_image(models_dir: str, stem: str, filename: str, data: bytes) -> str:
    """Save a loss chart upload as <stem>.png, returning the dest path."""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg"):
        raise HTTPException(status_code=400, detail="Loss image must be a PNG or JPG file")
    if not data:
        raise HTTPException(status_code=400, detail="Loss image is empty")
    dest = os.path.join(models_dir, f"{stem}.png")
    with open(dest, "wb") as out:
        out.write(_normalize_loss_png(filename, data))
    return dest


def _save_loss_meta(models_dir: str, stem: str, data: bytes) -> dict:
    """Save training metadata upload as <stem>_meta.json, returning the dict."""
    try:
        meta = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Loss metadata must be valid JSON")
    if not isinstance(meta, dict):
        raise HTTPException(status_code=400, detail="Loss metadata must be a JSON object")
    dest = os.path.join(models_dir, f"{stem}_meta.json")
    with open(dest, "w") as out:
        json.dump(meta, out)
    return meta


@router.post("/models/import")
async def import_model(
    file: UploadFile = File(...),
    working_dir: Optional[str] = Form(None),
    loss_image: Optional[UploadFile] = File(None),
    meta_json: Optional[UploadFile] = File(None),
):
    """Import (upload) a model into <working_dir>/models.

    Accepts .tflite / .h5 single files, and .zip bundles holding a
    TensorFlow SavedModel which are extracted into a ``<name>.savedmodel/``
    directory. Mirrors list_models' working_dir resolution so the uploaded
    model lands in exactly the directory the Trainer page lists. Rejects
    unsupported types and duplicate names (no silent overwrite).

    Optionally accepts a loss chart image (loss_image, PNG/JPG) and training
    metadata (meta_json, JSON with final_loss/best_loss) saved as <stem>.png /
    <stem>_meta.json so list_models links them automatically (issue #407).
    """
    filename = os.path.basename(file.filename or "")
    if not filename:
        raise HTTPException(status_code=400, detail="No file selected")
    lower = filename.lower()
    if not lower.endswith((".tflite", ".h5", ".zip")):
        raise HTTPException(
            status_code=400,
            detail="Only .tflite, .h5 or .zip (SavedModel) model files are supported",
        )

    stem = os.path.splitext(filename)[0]
    cwd = working_dir or os.getcwd()
    models_dir = os.path.join(cwd, "models")
    os.makedirs(models_dir, exist_ok=True)

    if lower.endswith(".zip"):
        name = f"{stem}.savedmodel"
        dest = os.path.join(models_dir, name)
        if os.path.exists(dest):
            raise HTTPException(status_code=409, detail=f"Model already exists: {name}")
        payload = await file.read()
        size = _extract_savedmodel_zip(payload, dest)
    else:
        name = filename
        dest = os.path.join(models_dir, name)
        if os.path.exists(dest):
            raise HTTPException(status_code=409, detail=f"Model already exists: {name}")
        size = 0
        with open(dest, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                size += len(chunk)

    # Save optional loss artifacts (loss chart + training metadata) so
    # list_models links them to the imported model automatically (issue #407).
    preview_path = None
    final_loss = None
    best_loss = None
    if loss_image is not None and (loss_image.filename or "").strip():
        loss_data = await loss_image.read()
        preview_path = _save_loss_image(models_dir, stem, loss_image.filename or "", loss_data)
    if meta_json is not None and (meta_json.filename or "").strip():
        meta = _save_loss_meta(models_dir, stem, await meta_json.read())
        final_loss = meta.get("final_loss")
        best_loss = meta.get("best_loss")

    return {
        "status": True,
        "name": name,
        "path": os.path.abspath(dest),
        "size": size,
        "previewPath": os.path.abspath(preview_path) if preview_path else None,
        "finalLoss": final_loss,
        "bestLoss": best_loss,
    }


@router.post("/models/{name}/loss")
async def upload_model_loss(
    name: str,
    working_dir: Optional[str] = Form(None),
    loss_image: Optional[UploadFile] = File(None),
    meta_json: Optional[UploadFile] = File(None),
):
    """Upload loss chart & metadata for an existing imported model (issue #407).

    Models imported without training artifacts have no loss preview. This
    endpoint attaches a <stem>.png and <stem>_meta.json afterwards so
    list_models links them exactly like locally trained models.
    """
    if loss_image is None and meta_json is None:
        raise HTTPException(status_code=400, detail="Provide loss_image and/or meta_json")

    safe_name = os.path.basename(name)
    if not safe_name or safe_name != name:
        raise HTTPException(status_code=400, detail="Invalid model name")

    cwd = working_dir or os.getcwd()
    models_dir = os.path.join(cwd, "models")
    full = os.path.join(models_dir, safe_name)
    is_savedmodel_dir = os.path.isdir(full) and safe_name.lower().endswith(".savedmodel")
    is_model_file = os.path.isfile(full) and safe_name.lower().endswith((".tflite", ".h5"))
    if not (is_model_file or is_savedmodel_dir):
        raise HTTPException(status_code=404, detail="Model not found")

    stem = safe_name[: -len(".savedmodel")] if is_savedmodel_dir else os.path.splitext(safe_name)[0]

    preview_path = None
    final_loss = None
    best_loss = None
    if loss_image is not None and (loss_image.filename or "").strip():
        loss_data = await loss_image.read()
        preview_path = _save_loss_image(models_dir, stem, loss_image.filename or "", loss_data)
    if meta_json is not None and (meta_json.filename or "").strip():
        meta = _save_loss_meta(models_dir, stem, await meta_json.read())
        final_loss = meta.get("final_loss")
        best_loss = meta.get("best_loss")

    return {
        "status": True,
        "name": safe_name,
        "previewPath": os.path.abspath(preview_path) if preview_path else None,
        "finalLoss": final_loss,
        "bestLoss": best_loss,
    }


@router.get("/backups")
async def list_backups(working_dir: Optional[str] = None):
    """List data backup archives in ./data_cache."""
    cwd = working_dir or os.getcwd()
    cache_dir = os.path.join(cwd, "data_cache")
    items: List[dict] = []
    if os.path.isdir(cache_dir):
        for name in sorted(os.listdir(cache_dir)):
            if name.endswith(".tar.gz"):
                full = os.path.join(cache_dir, name)
                stat = os.stat(full)
                items.append({
                    "name": name,
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    "path": os.path.abspath(full),
                })
    return {"backups": items}


# ------------------------------------------------------------------
# Job management
# ------------------------------------------------------------------
def _expand_family_tub_paths(tub: str, base_dir: Optional[str] = None) -> str:
    """训练前把 tub 路径展开为「家族成员 tub」逗号分隔绝对路径。

    donkeycar train --tub 对逗号分隔路径逐个加载（pipeline/training.py），
    不做子 tub 展开：家族布局（data/ 自身是 tub 且含 tub_序号_日期 子目录）下
    只训根 tub，漏掉全部子 tub，「默认全部训练」名不副实。相对路径按训练
    子进程的工作目录（working_dir，缺省后端 cwd）取绝对，保证展开结果与
    CLI 解析 tub 的基准一致。发现异常或成员为空时回退原样透传，绝不因
    展开失败让训练挂掉。
    """
    try:
        from routers.tub import _discover_family_tubs
        base = base_dir or os.getcwd()
        anchor = os.path.abspath(os.path.join(base, os.path.expanduser(tub)))
        members = _discover_family_tubs(anchor)
        if members:
            return ",".join(members)
    except Exception:
        pass
    return tub


@router.post("/train/local")
async def start_local_train(request: LocalTrainRequest):
    job = job_manager.create_job("local")
    asyncio.create_task(
        job_manager.run_local(
            job,
            tub=_expand_family_tub_paths(request.tub, request.working_dir),
            model=request.model,
            model_type=request.model_type,
            transfer=request.transfer,
            working_dir=request.working_dir,
            session_ids=request.session_ids,
            session_filter=request.session_filter,
        )
    )
    return {"job_id": job.id, "status": job.status}


@router.post("/train/online")
async def start_online_train(request: OnlineTrainRequest):
    job = job_manager.create_job("online")
    asyncio.create_task(
        job_manager.run_online(
            job,
            config_file=request.config_file,
            working_dir=request.working_dir,
            ssh_credentials=request.ssh.model_dump() if request.ssh else None,
            tub=request.tub,
        )
    )
    return {"job_id": job.id, "status": job.status}


async def _remember_mypc_host(request: MyPcTrainRequest) -> None:
    """开始/续训成功后记住这台电脑，供前端下次自动填充。

    python_path / remote_dir_base 从 conf 读（与 get_trainer_config 同一路径
    解析方式）；password 与 identity（mDNS 反解主机名）一并入库——密码用于
    下次自动填充（用户要求），identity 用于目标电脑换 IP 后仍能匹配旧记录。
    mypc_known_hosts.json 在 .gitignore 中、不跨机复制。任何失败都吞掉，
    绝不影响训练主流程。
    """
    try:
        if not request.ssh or not request.ssh.host:
            return
        python_path = ""
        remote_dir_base = ""
        conf_path = os.path.abspath(request.config_file)
        if os.path.exists(conf_path):
            conf = configparser.ConfigParser()
            conf.read(conf_path)
            if "Remote" in conf.sections():
                python_path = conf["Remote"].get("python_path", "")
                remote_dir_base = conf["Remote"].get("remote_dir_base", "")
        identity = await asyncio.to_thread(_reverse_resolve, request.ssh.host)
        save_known_host(
            request.ssh.host,
            request.ssh.user or "",
            python_path,
            remote_dir_base,
            password=request.ssh.password or "",
            identity=identity,
        )
    except Exception:
        pass


@router.post("/train/mypc")
async def start_mypc_train(request: MyPcTrainRequest):
    """Train on the user's own computer via SSH callback (train_my_pc.conf)."""
    job = job_manager.create_job("mypc")
    asyncio.create_task(
        job_manager.run_mypc(
            job,
            config_file=request.config_file,
            working_dir=request.working_dir,
            ssh_credentials=request.ssh.model_dump() if request.ssh else None,
            tub=request.tub,
        )
    )
    await _remember_mypc_host(request)
    return {"job_id": job.id, "status": job.status}


@router.post("/train/mypc/resume")
async def start_mypc_resume_train(request: MyPcTrainRequest):
    """mypc 断点续训：从上次训练留下的最优权重继续训练（train_my_pc.conf）。

    请求体与响应结构与 /train/mypc 完全一致；没有可续训的历史训练
    （或训练数据已变化）时自动回退为全新训练。
    """
    job = job_manager.create_job("mypc")
    asyncio.create_task(
        job_manager.run_mypc_resume(
            job,
            config_file=request.config_file,
            working_dir=request.working_dir,
            ssh_credentials=request.ssh.model_dump() if request.ssh else None,
            tub=request.tub,
        )
    )
    await _remember_mypc_host(request)
    return {"job_id": job.id, "status": job.status}


@router.post("/train/aimo")
async def start_aimo_convert(request: AimoConvertRequest):
    """Start an AIMO cloud NPU conversion job (.aidem artifact).

    Reuses the training job infrastructure: status via
    /train/{job_id}/status, live logs via /train/{job_id}/logs (SSE),
    stop via /train/{job_id}/stop.
    """
    if not request.model_path.strip():
        raise HTTPException(status_code=400, detail="model_path is required")
    if request.precision not in ("INT8", "INT16", "FP16"):
        raise HTTPException(status_code=400, detail="precision must be INT8, INT16 or FP16")
    job = job_manager.create_job("aimo")
    asyncio.create_task(
        job_manager.run_aimo_convert(
            job,
            model_path=request.model_path,
            out_dir=request.out_dir,
            precision=request.precision,
            calib_tubs=request.calib_tubs or None,
            calib_max=request.calib_max,
            calib_mix_synth=request.calib_mix_synth,
            calib_dataset=request.calib_dataset,
            timeout_s=request.timeout_s,
            working_dir=request.working_dir,
        )
    )
    return {"job_id": job.id, "status": job.status}


@router.get("/aimo/key-status")
async def get_aimo_key_status():
    """AIMO 云转前置条件检查：SDK 是否安装、API Key 是否已配置。

    只返回布尔与来源，绝不返回 key 本身。刻意不在本进程 import
    donkeycar（会连带加载 TF）：SDK 用 find_spec 探测，key 判定与
    donkeycar/tools/aimo_npu_convert.py 的 load_api_key 优先级保持一致。
    """
    sdk_ok = False
    try:
        import importlib.util
        sdk_ok = importlib.util.find_spec("aplux_aimo") is not None
    except Exception:
        sdk_ok = False

    key_env_var = "AIMO_API_KEY"
    key_file_env_var = "AIMO_KEY_FILE"
    default_key_file = os.path.expanduser("~/.aidlux_cred/aimo_api_key")
    key_configured = False
    key_source = None
    if (os.environ.get(key_env_var) or "").strip():
        key_configured, key_source = True, "env"
    else:
        key_file = os.environ.get(key_file_env_var) or default_key_file
        if key_file and os.path.isfile(key_file):
            key_configured, key_source = True, "file"
    return {"sdk": sdk_ok, "key": key_configured, "keySource": key_source}


@router.get("/train/{job_id}/status")
async def get_job_status(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": job.id,
        "mode": job.mode,
        "status": job.status,
        "progress": {
            "currentEpoch": job.progress.current_epoch,
            "totalEpochs": job.progress.total_epochs,
            "currentStep": job.progress.current_step,
            "totalSteps": job.progress.total_steps,
            "loss": job.progress.loss,
            "globalPercent": job.progress.global_percent,
        },
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "error": job.error_message,
        "result_path": job.result_path,
    }


@router.post("/train/{job_id}/stop")
async def stop_train(job_id: str):
    job_manager.stop_job(job_id)
    return {"job_id": job_id, "status": "stopped"}


# ------------------------------------------------------------------
# SSE log streaming
# ------------------------------------------------------------------
async def _sse_event_generator(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        yield f"data: {json.dumps({'type': 'error', 'message': 'Job not found'})}\n\n"
        return

    # 先订阅再发初始状态，尽量缩小订阅前的事件丢失窗口（#502 多订阅者扇出；
    # 旧单 log_queue 已删除，必须 subscribe 注册本连接专属队列，否则 AttributeError
    # 直接打断流，训练页收不到任何日志/进度/终态事件）
    sub = job.subscribe()
    try:
        # Yield initial status（带 error：断线重连后到达终态时前端才能显示失败原因）
        yield f"data: {json.dumps({'type': 'status', 'status': job.status, 'error': job.error_message})}\n\n"

        while True:
            try:
                msg = await asyncio.wait_for(sub.get(), timeout=1.0)
                yield f"data: {json.dumps(msg)}\n\n"
                if msg.get("type") == "status" and msg.get("status") in ("completed", "failed", "stopped"):
                    break
            except asyncio.TimeoutError:
                # Send keep-alive heartbeat
                yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
                # If job finished while we were waiting, exit
                if job.status in ("completed", "failed", "stopped"):
                    break
    finally:
        job.unsubscribe(sub)


@router.get("/train/{job_id}/logs")
async def stream_logs(job_id: str):
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    return StreamingResponse(
        _sse_event_generator(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
