"""
Known-hosts history for 'This Computer' (mypc) training.

Remembers the computers that were successfully probed or used to start a
mypc training job, so the Trainer page can pre-fill the most recently used
connection. The history file (mypc_known_hosts.json) lives next to
train_my_pc.conf — the same directory get_trainer_config() resolves the
conf file to (os.path.abspath of the relative config filename, i.e. the
backend working directory).

存储约定（2026-12-10 用户要求保存密码后修订）：历史文件存连接信息
host / user / python_path / remote_dir_base / last_used_at，以及
password 与 identity（mDNS 反解主机名，用于换 IP 后仍按设备身份匹配）。
mypc_known_hosts.json 在 .gitignore 中、属凭据例外文件，不进 git、不跨机
复制。配置文件（train_my_pc.conf / train_online.conf）仍不写密码。

All I/O is best-effort: any read/write error is swallowed (empty list /
no-op) so history bookkeeping can never break probing or training.
"""
import json
import os
import time
from typing import List

# Keep at most this many remembered computers; oldest are dropped first.
MAX_KNOWN_HOSTS = 10


def _history_path() -> str:
    """Absolute path of mypc_known_hosts.json, next to train_my_pc.conf."""
    conf_dir = os.path.dirname(os.path.abspath("train_my_pc.conf"))
    return os.path.join(conf_dir, "mypc_known_hosts.json")


def load_known_hosts() -> List[dict]:
    """Read the history file and return entries sorted by last_used_at desc.

    Each entry is {host, user, python_path, remote_dir_base, last_used_at,
    password, identity}. Never raises — returns [] on any error or if the
    file does not exist.
    """
    try:
        path = _history_path()
        if not os.path.isfile(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return []
        entries = []
        for item in data:
            if not isinstance(item, dict) or not item.get("host"):
                continue
            entries.append({
                "host": str(item.get("host") or ""),
                "user": str(item.get("user") or ""),
                "python_path": str(item.get("python_path") or ""),
                "remote_dir_base": str(item.get("remote_dir_base") or ""),
                "last_used_at": float(item.get("last_used_at") or 0),
                "password": str(item.get("password") or ""),
                "identity": str(item.get("identity") or ""),
            })
        entries.sort(key=lambda e: e["last_used_at"], reverse=True)
        return entries
    except Exception:
        return []


def save_known_host(host: str, user: str, python_path: str = "",
                    remote_dir_base: str = "", password: str = "",
                    identity: str = "") -> None:
    """Upsert one computer into the history.

    Keyed by host; when the host is new but ``identity`` (mDNS hostname)
    matches an existing entry, that entry is updated in place — the target
    computer kept its name but changed IP, so password / python_path /
    remote_dir_base carry over. Empty password / identity / python_path /
    remote_dir_base keep the previously stored values. last_used_at is set
    to now. At most MAX_KNOWN_HOSTS entries are kept (oldest dropped).
    The write is atomic: a temp file is written first, then os.replace()ed
    over the history file. Never raises.
    """
    tmp_path = ""
    try:
        if not host:
            return
        old_entries = load_known_hosts()
        old = next((e for e in old_entries if e["host"] == host), None)
        if old is None and identity:
            old = next((e for e in old_entries if e["identity"] == identity), None)
        if old is None:
            old = {}
        if not python_path:
            python_path = old.get("python_path", "")
        if not remote_dir_base:
            remote_dir_base = old.get("remote_dir_base", "")
        if not password:
            password = old.get("password", "")
        if not identity:
            identity = old.get("identity", "")
        entries = [
            e for e in old_entries
            if e["host"] != host and not (identity and e["identity"] == identity)
        ]
        entries.append({
            "host": host,
            "user": user,
            "python_path": python_path,
            "remote_dir_base": remote_dir_base,
            "last_used_at": time.time(),
            "password": password,
            "identity": identity,
        })
        entries.sort(key=lambda e: e["last_used_at"], reverse=True)
        entries = entries[:MAX_KNOWN_HOSTS]

        path = _history_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp_path = f"{path}.{os.getpid()}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            if tmp_path and os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
