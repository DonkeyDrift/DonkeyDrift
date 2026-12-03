"""Harness 下载与一键更新路由（issue #404）。

在 Car Connector（CC）页面提供「Harness 选择与下载 + 一键更新」板块的后端：

1. Harness 目录（4 项：Codex / Claude / DeepSeek Harness / Z-Code），每项
   含 CLI + 桌面端配对（DeepSeek Harness 仅 CLI）、官方下载来源与检测规则
   （PATH 命令、常见安装目录、Windows 注册表尽力而为），返回已装/未装与
   版本检测结果（对标 CC Switch：合并 PATH / 注册表 / 安装器目录等途径探测）。
2. 下载 + 安装：下载到本地-only 目录（~/.donkeycar/downloads，绝不进仓库）；
   npm CLI 走「npm pack」落盘 +「npm install -g」安装；桌面端按官方安装器
   策略尽力实现（Linux .deb 优先，macOS/Windows 结构支持、未实测平台见注释）。
3. 一键更新检查：Harness 版本、DonkeyDrift 本体（对比 GitHub 最新 release/tag）、
   donkeycar 组件（PyPI）、OTA 固件（Firmware 仓库最新 release 的 .bin asset，
   下载到本地-only 目录）；执行安装/OTA 的接口（OTA 复用 Web Console 的
   HTTP /update，及 ArduinoOTA :3232 提示路径）。
4. 后台定期自动检查：asyncio 周期任务（启动后延迟 + 每隔可配置间隔），状态
   持久化到 ~/.donkeycar/harness_updater.json，前端打开即可见「已就绪/已是最新」。
5. 所有网络请求带超时与失败容错，返回友好错误而非 500。

所有检测与网络请求均为 best-effort：失败返回降级结果，不抛 500。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter()

# ─────────────────────────────────────────────────────────────────────────
# 本地-only 目录与状态持久化
# ─────────────────────────────────────────────────────────────────────────

# 下载落地目录：绝不进仓库（与凭据同级，运行时目录）。
DOWNLOAD_DIR = Path.home() / ".donkeycar" / "downloads"
# 后台检查与最近一次结果的持久化文件（本地-only，不含任何凭据）。
STATE_PATH = Path.home() / ".donkeycar" / "harness_updater.json"

# 网络请求统一超时（秒）。
NETWORK_TIMEOUT_S = 15.0
# 子进程（版本探测 / npm / 安装器）统一超时（秒）。
SUBPROCESS_TIMEOUT_S = 60.0
# 项目本体 git fetch / checkout 与前端构建超时（秒）。
PROJECT_GIT_TIMEOUT_S = 180.0
PROJECT_BUILD_TIMEOUT_S = 300.0
# 项目更新仓库根目录默认取本文件向上三级（web_ui/backend/routers → 仓库根）。
# 可用 DONKEYDRIFT_UPDATE_REPO_ROOT 覆盖（隔离验证 / 非标准部署）。
PROJECT_REPO_ROOT = Path(
    os.environ.get(
        "DONKEYDRIFT_UPDATE_REPO_ROOT",
        str(Path(__file__).resolve().parents[3]),
    )
).expanduser()
PROJECT_UPDATE_STATES = ("idle", "checking", "available", "fetching", "staged", "installing", "restarting", "error")
PROJECT_UPDATE_CHANNELS = ("stable", "beta")
# 后台周期检查：启动后延迟首检 + 每隔 24h 再查（可被 env 覆盖，便于测试）。
FIRST_CHECK_DELAY_S = float(os.environ.get("HARNESS_FIRST_CHECK_DELAY_S", "30"))
CHECK_INTERVAL_S = float(os.environ.get("HARNESS_CHECK_INTERVAL_S", str(24 * 3600)))

# 状态里需要被 mask 的敏感 key 子串（本地持久化前统一打码，防止误写凭据）。
_SENSITIVE_KEY_MARKERS = ("token", "key", "secret", "password", "credential")


# ─────────────────────────────────────────────────────────────────────────
# Harness 目录（4 项，每项 CLI + 桌面端配对）
# ─────────────────────────────────────────────────────────────────────────
# install.type 语义：
#   "npm"  —— npm 全局包：download=「npm pack」落盘 .tgz，install=「npm i -g」。
#   "url"  —— 安装器 URL：download=下载到本地-only 目录，install=按平台运行安装器。
#            download_url 为空表示无稳定直链，仅能「打开官网下载」（前端新开标签页）。
# 桌面端检测与安装均跨平台尽力而为；macOS/Windows 路径为官方默认位置，
# 未在本机实测，代码结构支持，真实行为以运行时探测为准。

HARNESS_CATALOG: list[dict] = [
    {
        "id": "codex",
        "name": "Codex",
        "vendor": "OpenAI",
        "remote_default": None,
        "components": [
            {
                "id": "codex-cli",
                "kind": "cli",
                "name": "Codex CLI",
                "detect_commands": ["codex"],
                "detect_paths": [],
                "detect_win_registry": [],
                "version_args": ["--version"],
                "install": {
                    "type": "npm",
                    "package": "@openai/codex",
                    "download_url": None,
                    "linux_deb": None,
                    "doc_url": "https://developers.openai.com/codex/cli",
                },
            },
            {
                "id": "chatgpt-desktop",
                "kind": "desktop",
                "name": "ChatGPT Desktop",
                "detect_commands": [],
                "detect_paths": [
                    "/Applications/ChatGPT.app",          # macOS 官方默认位置
                    "~/Applications/ChatGPT.app",
                    "~/.local/bin/ChatGPT",               # Linux best-effort
                ],
                "detect_win_registry": [],
                "version_args": [],
                "install": {
                    "type": "url",
                    "package": None,
                    # OpenAI 官方下载页（无稳定直链，前端「打开官网」）。
                    "download_url": None,
                    "linux_deb": None,
                    "doc_url": "https://openai.com/chatgpt/download/",
                },
            },
        ],
    },
    {
        "id": "claude",
        "name": "Claude",
        "vendor": "Anthropic",
        "remote_default": None,
        "components": [
            {
                "id": "claude-cli",
                "kind": "cli",
                "name": "Claude Code",
                "detect_commands": ["claude"],
                "detect_paths": [],
                "detect_win_registry": [],
                "version_args": ["--version"],
                "install": {
                    "type": "npm",
                    "package": "@anthropic-ai/claude-code",
                    "download_url": None,
                    "linux_deb": None,
                    "doc_url": "https://claude.com/claude-code",
                },
            },
            {
                "id": "claude-desktop",
                "kind": "desktop",
                "name": "Claude Desktop",
                "detect_commands": [],
                "detect_paths": [
                    "/Applications/Claude.app",           # macOS 官方默认位置
                    "~/Applications/Claude.app",
                    "~/.config/Claude",                   # Linux 配置目录（已装即存在）
                ],
                "detect_win_registry": [
                    # Windows：安装器在卸载表注册（best-effort）。
                    r'reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall" /s /f "Claude"',
                ],
                "version_args": [],
                "install": {
                    "type": "url",
                    "package": None,
                    # 官方下载页；linux_deb 为 Anthropic 官方 Linux .deb（best-effort，
                    # 直链可能随版本更新变化，失败回退到 doc_url 打开官网）。
                    "download_url": "https://claude.com/download",
                    "linux_deb": "https://storage.googleapis.com/osprey-downloads-c02f6a0d-347c-492b-a752-3e0651722e97/nest/Claude-linux-x86_64.deb",
                    "doc_url": "https://claude.com/download",
                },
            },
        ],
    },
    {
        "id": "deepseek",
        "name": "DeepSeek Harness",
        "vendor": "DeepSeek",
        "remote_default": None,
        "components": [
            {
                "id": "dsh-cli",
                "kind": "cli",
                "name": "DeepSeek Harness (dsh)",
                # dsh 可执行文件：PATH 优先，回退到当前 Python 解释器同目录
                # （conda env bin，与 launcher dsh_web.py 的 _resolve_dsh_binary 同款）。
                "detect_commands": ["dsh"],
                "detect_paths": [],
                "detect_win_registry": [],
                "version_args": ["--version"],
                "install": {
                    "type": "npm",
                    "package": "@deepseek-ai/dsh",
                    "download_url": None,
                    "linux_deb": None,
                    "doc_url": "https://github.com/deepseek-ai/deepseek",
                },
            },
        ],
    },
    {
        "id": "zcode",
        "name": "Z-Code",
        "vendor": "z.ai",
        # 项目已集成其 remote 入口（zcode_remote.py 同款默认值）。
        "remote_default": "https://zcode.z.ai/remote/v4",
        "components": [
            {
                "id": "zcode-cli",
                "kind": "cli",
                "name": "Z Code CLI (TUI)",
                "detect_commands": ["zcode"],
                "detect_paths": [],
                "detect_win_registry": [],
                "version_args": ["--version"],
                "install": {
                    "type": "url",
                    "package": None,
                    # z.ai 官网（无稳定直链，前端「打开官网」）。
                    "download_url": None,
                    "linux_deb": None,
                    "doc_url": "https://z.ai/",
                },
            },
            {
                "id": "zcode-desktop",
                "kind": "desktop",
                "name": "Z Code Desktop",
                "detect_commands": [],
                # 与 zcode_remote.py 的 ZCODE_APP_BIN 一致的安装位置。
                "detect_paths": ["~/.zcode-app/zcode"],
                "detect_win_registry": [],
                "version_args": [],
                "install": {
                    "type": "url",
                    "package": None,
                    "download_url": None,
                    "linux_deb": None,
                    "doc_url": "https://z.ai/",
                },
            },
        ],
    },
]


# 依赖的「项目本体 / 组件 / 固件」更新来源常量。
DONKEYDRIFT_REPO = "DonkeyDrift/DonkeyDrift"
DONKEYCAR_PYPI = "donkeycar"
FIRMWARE_REPO = "DonkeyDrift/Firmware"
# 车辆 Web Console 的 HTTP OTA 端点与鉴权（auth 空即一次性鉴权，DEV 模式免鉴权）。
FIRMWARE_OTA_PATH = "/update"
FIRMWARE_OTA_AUTH = ""
# ArduinoOTA 备用通道提示（未直接实现，见 _ota_flash 说明）。
ARDUINO_OTA_PORT = 3232


# ─────────────────────────────────────────────────────────────────────────
# 通用小工具
# ─────────────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _read_json(path: Path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError as e:
        logger.warning("持久化状态失败: %s", e)


def _expand(path: str) -> Path:
    return Path(os.path.expanduser(path))


def parse_version(raw: str | None) -> str | None:
    """从命令输出 / 标签里提取语义化版本号；失败返回 None。"""
    if not raw:
        return None
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(raw)).strip()
    m = re.search(r"(\d+\.\d+(?:\.\d+)?(?:[-.][0-9A-Za-z.-]+)?)", text)
    return m.group(1) if m else None


def is_newer(latest: str | None, installed: str | None) -> bool:
    """latest 是否严格高于 installed；无法比较返回 False（保守：不误报可更新）。"""
    if not latest or not installed:
        return False
    try:
        from packaging.version import Version
        return Version(str(latest)) > Version(str(installed))
    except Exception:
        return False


def _which(cmd: str) -> str | None:
    return shutil.which(cmd)


def _run_capture(argv: list[str], timeout: float = SUBPROCESS_TIMEOUT_S, cwd: Path | None = None) -> tuple[int, str]:
    """运行子进程并返回 (returncode, 去 ANSI 的 stdout+stderr)。失败返回非零 + 空。"""
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd is not None else None,
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        out = re.sub(r"\x1b\[[0-9;]*m", "", out)
        return proc.returncode, out
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


# ─────────────────────────────────────────────────────────────────────────
# 检测：PATH 命令 / 常见安装目录 / Windows 注册表
# ─────────────────────────────────────────────────────────────────────────

def detect_component(component: dict) -> dict:
    """返回 {installed, version, path}；best-effort，任何失败降级为未装。"""
    found_path: str | None = None
    version: str | None = None

    # 1) PATH 命令（CLI 主途径）
    for cmd in component.get("detect_commands") or []:
        p = _which(cmd)
        if p:
            found_path = p
            break

    # 2) 常见安装目录
    if not found_path:
        for raw in component.get("detect_paths") or []:
            p = _expand(raw)
            if p.exists():
                found_path = str(p)
                break

    # 3) Windows 注册表（best-effort，仅 Windows 上执行）
    if not found_path and platform.system() == "Windows":
        for query in component.get("detect_win_registry") or []:
            code, out = _run_capture(["reg", "query"] + _split_reg_query(query), 5.0)
            if code == 0 and out.strip():
                found_path = "registry"
                break

    # 版本探测：对 PATH 里的命令跑 version_args
    version_args = component.get("version_args") or []
    if found_path and version_args and found_path not in ("registry",):
        base = component.get("detect_commands") or []
        if base:
            argv = [base[0]] + list(version_args)
            code, out = _run_capture(argv, 15.0)
            if code == 0:
                version = parse_version(out)
        # 桌面端按安装目录里的可执行文件探测（尽力而为）
        elif component.get("kind") == "desktop":
            exe = _expand(found_path)
            if exe.is_file() and os.access(exe, os.X_OK):
                code, out = _run_capture([str(exe)] + list(version_args), 15.0)
                if code == 0:
                    version = parse_version(out)

    return {"installed": found_path is not None, "version": version, "path": found_path}


def _split_reg_query(query: str) -> list[str]:
    """把注册表查询模板拆成 argv（去掉外层引号，其余按空格拆）。"""
    return [part.strip('"') for part in query.split(" ") if part.strip()]


def _persisted_update_index() -> dict:
    """最近一次更新检查（持久化在 STATE_PATH）里 kind=='harness' 的项，
    按 (harness_id, component_id) 建索引；读盘失败/无记录时容错为空 dict。"""
    index = {}
    for item in load_state().get("updates") or []:
        if isinstance(item, dict) and item.get("kind") == "harness":
            index[(item.get("harness_id"), item.get("component_id"))] = item
    return index


def _catalog_status() -> list[dict]:
    """逐项检测，返回前端可直接渲染的目录状态（含最近一次检查得出的可更新信息）。"""
    update_index = _persisted_update_index()
    result = []
    for harness in HARNESS_CATALOG:
        components = []
        for component in harness["components"]:
            det = detect_component(component)
            upd = update_index.get((harness["id"], component["id"]), {})
            components.append(
                {
                    "id": component["id"],
                    "kind": component["kind"],
                    "name": component["name"],
                    "installed": det["installed"],
                    "version": det["version"],
                    "path": det["path"],
                    # 最近一次检查的可更新信息；无记录（从未检查过）时为 None / False。
                    "latest_version": upd.get("latest_version"),
                    "update_available": bool(upd.get("updateable")),
                    "install": {
                        "type": component["install"]["type"],
                        "package": component["install"].get("package"),
                        "download_url": component["install"].get("download_url"),
                        "linux_deb": component["install"].get("linux_deb"),
                        "doc_url": component["install"].get("doc_url"),
                    },
                }
            )
        result.append(
            {
                "id": harness["id"],
                "name": harness["name"],
                "vendor": harness["vendor"],
                "remote_default": harness["remote_default"],
                "components": components,
            }
        )
    return result


# ─────────────────────────────────────────────────────────────────────────
# 最新版本来源（npm / PyPI / GitHub），全部带超时 + 失败容错
# ─────────────────────────────────────────────────────────────────────────

def _http_json(url: str, timeout: float = NETWORK_TIMEOUT_S) -> dict | list | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "DonkeyDrifter-harness-updater"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, (dict, list)) else None
    except Exception as e:
        logger.info("请求 %s 失败: %s", url, e)
        return None


def npm_latest_version(package: str) -> str | None:
    data = _http_json(f"https://registry.npmjs.org/{urllib.parse.quote(package, safe='@')}/latest")
    return data.get("version") if isinstance(data, dict) else None


def pypi_latest_version(package: str) -> str | None:
    data = _http_json(f"https://pypi.org/pypi/{urllib.parse.quote(package)}/json")
    if not isinstance(data, dict):
        return None
    info = data.get("info") or {}
    return info.get("version")


def github_latest_release(repo: str) -> dict | None:
    """返回 {tag, assets:[{name, browser_download_url}]}；无 release 返回 None。"""
    data = _http_json(f"https://api.github.com/repos/{repo}/releases/latest")
    if not isinstance(data, dict):
        return None
    assets = data.get("assets") or []
    return {
        "tag": data.get("tag_name") or data.get("name") or "",
        "assets": [
            {"name": a.get("name", ""), "browser_download_url": a.get("browser_download_url", "")}
            for a in assets
            if isinstance(a, dict)
        ],
    }


def github_latest_prerelease(repo: str) -> dict | None:
    """返回 semver 最新的 prerelease；GitHub 列表按 created_at 排序不可靠，
    重发布的 draft 可能带旧 created_at，因此必须按 tag 版本排序。"""
    data = _http_json(f"https://api.github.com/repos/{repo}/releases?per_page=30")
    if not isinstance(data, list):
        return None
    candidates: list[tuple[object, str, dict]] = []
    try:
        from packaging.version import Version
    except Exception:
        return None
    for item in data:
        if not isinstance(item, dict) or item.get("draft") or not item.get("prerelease"):
            continue
        tag = item.get("tag_name") or item.get("name") or ""
        parsed = parse_version(tag)
        if not parsed:
            continue
        try:
            candidates.append((Version(parsed), str(tag), item))
        except Exception:
            continue
    if not candidates:
        return None
    _, tag, release = max(candidates, key=lambda entry: entry[0])
    assets = release.get("assets") or []
    return {
        "tag": tag,
        "assets": [
            {"name": a.get("name", ""), "browser_download_url": a.get("browser_download_url", "")}
            for a in assets
            if isinstance(a, dict)
        ],
    }


def github_latest_tag(repo: str) -> str | None:
    """最新 tag（release 不存在时兜底）。"""
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/tags?per_page=1",
            headers={"User-Agent": "DonkeyDrifter-harness-updater"},
        )
        with urllib.request.urlopen(req, timeout=NETWORK_TIMEOUT_S) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, list) and data:
            return data[0].get("name")
    except Exception as e:
        logger.info("请求 %s tags 失败: %s", repo, e)
    return None


# ─────────────────────────────────────────────────────────────────────────
# 下载 + 安装
# ─────────────────────────────────────────────────────────────────────────

def _resolve_install_info(component: dict) -> dict:
    return component.get("install") or {}


def download_component(component: dict) -> dict:
    """把组件安装器下载到本地-only 目录，返回 {status, path|url, message}。"""
    info = _resolve_install_info(component)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    if info.get("type") == "npm" and info.get("package"):
        # npm 包：npm pack 落盘 .tgz 到本地-only 目录（真实安装由 install 走 npm i -g）。
        pkg = info["package"]
        argv = ["npm", "pack", pkg, "--pack-destination", str(DOWNLOAD_DIR)]
        code, out = _run_capture(argv, SUBPROCESS_TIMEOUT_S)
        if code != 0:
            return {"status": "error", "message": f"npm pack 失败: {out.strip()[:300]}"}
        tgz = _find_newest_tgz(DOWNLOAD_DIR, pkg)
        return {"status": "ok", "path": str(tgz), "message": "已下载到本地目录"}

    # url 类型：优先 Linux .deb 直链，否则官方下载页（无稳定直链 → 打开官网）。
    direct = info.get("linux_deb") if platform.system() == "Linux" else info.get("download_url")
    if not direct:
        return {
            "status": "open_url",
            "url": info.get("doc_url") or info.get("download_url"),
            "message": "无稳定直链，请前往官网下载",
        }
    return _download_url_to_dir(direct, info, component)


def _find_newest_tgz(directory: Path, package: str) -> Path:
    """在 downloads 目录里找 package 对应的最新 .tgz（按 mtime）。"""
    prefix = package.split("/")[-1]
    candidates = [p for p in directory.glob(f"{prefix}-*.tgz")]
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else directory / f"{prefix}.tgz"


def _installer_metadata_path(component_id: str) -> Path:
    key = hashlib.sha256(component_id.encode("utf-8")).hexdigest()[:16]
    return DOWNLOAD_DIR / f".installer-{key}.json"


def _download_url_to_dir(url: str, info: dict, component: dict | None = None) -> dict:
    """把 URL 下载到本地-only 目录（文件名从 URL/Content-Disposition 推导）。"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "DonkeyDrifter-harness-updater"})
        with urllib.request.urlopen(req, timeout=NETWORK_TIMEOUT_S * 4) as resp:
            data = resp.read()
        filename = _filename_from_url(url, resp.headers.get("Content-Disposition", ""))
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        target = DOWNLOAD_DIR / filename
        target.write_bytes(data)
        component_id = (component or {}).get("id")
        if component_id:
            metadata = {
                "component_id": component_id,
                "filename": filename,
                "source_url": url,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            _installer_metadata_path(str(component_id)).write_text(
                json.dumps(metadata, ensure_ascii=False), encoding="utf-8"
            )
        return {"status": "ok", "path": str(target), "message": "已下载到本地目录"}
    except Exception as e:
        return {
            "status": "open_url",
            "url": info.get("doc_url") or url,
            "message": f"下载失败（{e}），请前往官网",
        }


def _filename_from_url(url: str, content_disposition: str) -> str:
    def _safe(name: str) -> str:
        # 只留文件名：URL/响应头来源不可信，带目录成分会穿越写出下载目录（#486）
        base = os.path.basename(name.strip().replace("\\", "/"))
        return base if base not in ("", ".", "..") else "installer"

    m = re.search(r'filename="?([^";]+)"?', content_disposition)
    if m:
        return _safe(m.group(1))
    return _safe(urllib.parse.urlparse(url).path)


def install_component(component: dict) -> dict:
    """安装组件（best-effort）。npm 走 npm i -g；url 类型按平台运行安装器。"""
    info = _resolve_install_info(component)
    if info.get("type") == "npm" and info.get("package"):
        argv = ["npm", "install", "-g", f"{info['package']}@latest"]
        code, out = _run_capture(argv, SUBPROCESS_TIMEOUT_S * 3)
        if code != 0:
            return {"status": "error", "message": f"npm install 失败: {out.strip()[:300]}"}
        return {"status": "ok", "message": f"已安装 {info['package']}"}

    # url 类型：定位本地已下载的安装器并运行（按扩展名 / 平台）。
    installer = _find_downloaded_installer(info, component)
    if not installer:
        return {
            "status": "open_url",
            "url": info.get("doc_url") or info.get("download_url"),
            "message": "未找到已下载的安装器，请先下载或前往官网",
        }
    return _run_installer(installer, info)


def _find_downloaded_installer(info: dict, component: dict | None = None) -> Path | None:
    """只选择能证明属于当前组件的安装器；缺失或歧义时交回官网。"""
    if not DOWNLOAD_DIR.is_dir():
        return None
    component_id = str((component or {}).get("id") or "")
    if component_id:
        metadata_path = _installer_metadata_path(component_id)
        if metadata_path.exists():
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                if metadata.get("component_id") != component_id:
                    return None
                filename = metadata.get("filename")
                if not isinstance(filename, str) or Path(filename).name != filename:
                    return None
                candidate = DOWNLOAD_DIR / filename
                if not candidate.is_file() or candidate.is_symlink():
                    return None
                if candidate.parent.resolve() != DOWNLOAD_DIR.resolve():
                    return None
                digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
                return candidate if digest == metadata.get("sha256") else None
            except (OSError, ValueError, TypeError):
                return None

    exts = tuple(ext.lower() for ext in (".deb", ".rpm", ".tar.gz", ".tgz", ".dmg", ".exe", ".appimage", ".msi"))
    ignored = {
        "app", "cli", "desktop", "setup", "install", "installer", "download",
        "linux", "mac", "macos", "windows", "win", "x86", "x86_64", "arm64",
        "deb", "rpm", "dmg", "exe", "msi", "pkg", "tgz", "gz",
    }
    tokens = {
        token
        for token in re.findall(r"[a-z0-9]+", f"{component_id} {(component or {}).get('name', '')}".lower())
        if len(token) >= 3 and token not in ignored
    }
    if not tokens:
        return None
    matches = []
    for path in DOWNLOAD_DIR.iterdir():
        if not path.is_file() or path.is_symlink() or not path.name.lower().endswith(exts):
            continue
        normalized = re.sub(r"[^a-z0-9]+", " ", path.name.lower())
        if any(token in normalized for token in tokens):
            matches.append(path)
    return matches[0] if len(matches) == 1 else None


def _run_installer(installer: Path, info: dict) -> dict:
    """按平台/扩展名运行安装器。macOS/Windows 未实测：只拉起系统安装器并提示。"""
    system = platform.system()
    name = installer.name.lower()
    try:
        if system == "Linux":
            if name.endswith(".deb"):
                code, out = _run_capture(["sudo", "-n", "dpkg", "-i", str(installer)], SUBPROCESS_TIMEOUT_S * 3)
                if code != 0:
                    # sudo -n 无密码时会失败：退回提示手动安装。
                    return {"status": "manual", "path": str(installer), "message": "请手动运行: sudo dpkg -i"}
                return {"status": "ok", "message": "已安装 .deb"}
            if name.endswith(".rpm"):
                code, out = _run_capture(["sudo", "-n", "rpm", "-i", str(installer)], SUBPROCESS_TIMEOUT_S * 3)
                return {"status": "ok" if code == 0 else "manual", "path": str(installer), "message": "已安装 .rpm" if code == 0 else "请手动运行: sudo rpm -i"}
            if name.endswith((".tar.gz", ".tgz")):
                return {"status": "manual", "path": str(installer), "message": "请手动解压安装: tar xzf"}
            return {"status": "manual", "path": str(installer), "message": "请手动运行安装器"}
        if system == "Darwin":
            # macOS：挂载 dmg / 打开 pkg（未实测，结构支持）。
            subprocess.Popen(["open", str(installer)])
            return {"status": "opened", "path": str(installer), "message": "已交给系统安装器"}
        if system == "Windows":
            # Windows：os.startfile 打开安装器（未实测，结构支持）。
            os.startfile(str(installer))  # type: ignore[attr-defined]
            return {"status": "opened", "path": str(installer), "message": "已交给系统安装器"}
        return {"status": "manual", "path": str(installer), "message": "暂不支持该平台自动安装"}
    except Exception as e:
        return {"status": "manual", "path": str(installer), "message": f"自动安装失败（{e}），请手动运行安装器"}


# ─────────────────────────────────────────────────────────────────────────
# 一键更新检查
# ─────────────────────────────────────────────────────────────────────────

def _current_donkeydrifter_version() -> str | None:
    try:
        from donkeycar._version import __version__
        return __version__
    except Exception:
        return None


def _current_donkeycar_version() -> str | None:
    try:
        import importlib.metadata
        return importlib.metadata.version("donkeycar")
    except Exception:
        return None


def _firmware_vehicle_ip() -> str | None:
    """从连接器配置读车端 IP（用于 OTA 目标与当前固件版本查询，best-effort）。"""
    try:
        cfg = _read_json(Path.home() / ".donkeycar_web_connector.json")
        host = (cfg or {}).get("host")
        return host if isinstance(host, str) and host.strip() else None
    except Exception:
        return None


def _firmware_current_version(ip: str | None) -> str | None:
    """查询车辆 Web Console /api/status 的 version= 字段（best-effort）。"""
    if not ip:
        return None
    try:
        with urllib.request.urlopen(f"http://{ip}/api/status", timeout=5.0) as resp:
            text = resp.read().decode("utf-8", errors="ignore")
        m = re.search(r"version=([^\s]+)", text)
        return m.group(1) if m else None
    except Exception:
        return None


def check_harness_updates() -> list[dict]:
    """Harness 组件可更新项（已装且 latest > installed，或未装可下载）。"""
    updates = []
    for harness in HARNESS_CATALOG:
        for component in harness["components"]:
            det = detect_component(component)
            info = component["install"]
            latest = None
            if info.get("type") == "npm" and info.get("package"):
                latest = npm_latest_version(info["package"])
            item = {
                "kind": "harness",
                "harness_id": harness["id"],
                "component_id": component["id"],
                "name": component["name"],
                "installed": det["installed"],
                "installed_version": det["version"],
                "latest_version": latest,
                "updateable": det["installed"] and is_newer(latest, det["version"]),
                "install_type": info.get("type"),
                "package": info.get("package"),
                "doc_url": info.get("doc_url"),
            }
            updates.append(item)
    return updates


def check_project_update(channel: str | None = None) -> dict | None:
    """DonkeyDrift 本体更新（Stable=latest release，Beta=最新 prerelease）。"""
    current = _current_donkeydrifter_version()
    channel = channel or get_project_update_channel()
    release = (
        github_latest_prerelease(DONKEYDRIFT_REPO)
        if channel == "beta"
        else github_latest_release(DONKEYDRIFT_REPO)
    )
    latest_tag = release.get("tag") if release else None
    latest = parse_version(latest_tag) if latest_tag else None
    if not latest and channel == "stable":
        # 兼容旧仓库尚无 GitHub Release 的阶段；正式渠道仍以 Release 为准。
        latest_tag = github_latest_tag(DONKEYDRIFT_REPO)
        latest = parse_version(latest_tag) if latest_tag else None
    if not latest and not current:
        return None
    return {
        "kind": "project",
        "id": "donkeydrift",
        "name": "DonkeyDrifter",
        "installed_version": current,
        "latest_version": latest,
        "tag": latest_tag,
        "channel": channel,
        "updateable": is_newer(latest, current),
    }


def check_donkeycar_update() -> dict | None:
    """donkeycar 组件更新（PyPI 最新 vs 已装）。"""
    current = _current_donkeycar_version()
    latest = pypi_latest_version(DONKEYCAR_PYPI)
    if not current and not latest:
        return None
    return {
        "kind": "component",
        "id": "donkeycar",
        "name": "donkeycar",
        "installed_version": current,
        "latest_version": latest,
        "updateable": is_newer(latest, current),
    }


def check_firmware_update() -> dict | None:
    """OTA 固件更新（Firmware 仓库最新 release 的 .bin asset，下载到本地-only）。"""
    release = github_latest_release(FIRMWARE_REPO)
    if not release:
        return {
            "kind": "firmware",
            "id": "firmware",
            "name": "MUS4 固件",
            "installed_version": _firmware_current_version(_firmware_vehicle_ip()),
            "latest_version": None,
            "asset": None,
            "updateable": False,
            "note": "Firmware 仓库暂无 release 产物",
        }
    bin_asset = next(
        (a for a in release["assets"] if a["name"].lower().endswith((".bin", ".ino.bin"))),
        None,
    )
    asset_path = None
    if bin_asset and bin_asset["browser_download_url"]:
        asset_path = _download_firmware_asset(bin_asset)
    current = _firmware_current_version(_firmware_vehicle_ip())
    latest = parse_version(release["tag"])
    return {
        "kind": "firmware",
        "id": "firmware",
        "name": "MUS4 固件",
        "installed_version": current,
        "latest_version": latest,
        "asset": asset_path,
        "asset_name": bin_asset["name"] if bin_asset else None,
        "vehicle_ip": _firmware_vehicle_ip(),
        "updateable": bin_asset is not None and is_newer(latest, current),
        "note": None,
    }


def _download_firmware_asset(asset: dict) -> str | None:
    """下载固件 .bin 到本地-only 目录，返回本地路径；失败返回 None。"""
    try:
        url = asset["browser_download_url"]
        req = urllib.request.Request(url, headers={"User-Agent": "DonkeyDrifter-harness-updater"})
        with urllib.request.urlopen(req, timeout=NETWORK_TIMEOUT_S * 4) as resp:
            data = resp.read()
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        target = DOWNLOAD_DIR / (asset["name"] or "firmware.bin")
        target.write_bytes(data)
        return str(target)
    except Exception as e:
        logger.info("下载固件失败: %s", e)
        return None


def run_update_check() -> dict:
    """执行一次完整更新检查，返回各类可更新项与版本信息。"""
    updates = []
    errors = []

    try:
        updates.extend(check_harness_updates())
    except Exception as e:
        logger.exception("harness 更新检查失败")
        errors.append(f"harness: {e}")
    try:
        p = check_project_update()
        if p:
            updates.append(p)
            # 发现新版本即自动 fetch 暂存；fetch 失败只反映在 project_update 状态，
            # 不影响其它更新项的检查结果。
            stage_project_update(p)
    except Exception as e:
        logger.exception("project 更新检查失败")
        errors.append(f"project: {e}")
    try:
        c = check_donkeycar_update()
        if c:
            updates.append(c)
    except Exception as e:
        logger.exception("donkeycar 更新检查失败")
        errors.append(f"donkeycar: {e}")
    try:
        f = check_firmware_update()
        if f:
            updates.append(f)
    except Exception as e:
        logger.exception("firmware 更新检查失败")
        errors.append(f"firmware: {e}")

    return {
        "ok": not errors,
        "checked_at": _now_iso(),
        "updates": updates,
        "updateable_count": sum(1 for u in updates if u.get("updateable")),
        "errors": errors,
    }


# ─────────────────────────────────────────────────────────────────────────
# 安装 / OTA 执行
# ─────────────────────────────────────────────────────────────────────────

def _find_component(harness_id: str, component_id: str) -> dict | None:
    for harness in HARNESS_CATALOG:
        if harness["id"] != harness_id:
            continue
        for component in harness["components"]:
            if component["id"] == component_id:
                return component
    return None


def install_update(kind: str, target_id: str) -> dict:
    """按 kind/id 执行安装（harness 组件 / 项目 / 组件）。OTA 走单独接口。"""
    if kind == "harness":
        # target_id 形如 "<harness_id>/<component_id>"
        harness_id, _, component_id = target_id.partition("/")
        component = _find_component(harness_id, component_id)
        if not component:
            return {"status": "error", "message": "未知 Harness 组件"}
        return install_component(component)
    if kind == "project":
        return install_project_update()
    if kind == "component":
        argv = ["pip", "install", "--upgrade", "donkeycar"]
        code, out = _run_capture(argv, SUBPROCESS_TIMEOUT_S * 3)
        if code != 0:
            return {"status": "error", "message": f"pip 更新失败: {out.strip()[:300]}"}
        return {"status": "ok", "message": "donkeycar 已更新"}
    return {"status": "error", "message": f"未知更新类型: {kind}"}


def _post_multipart_file(url: str, field: str, filename: str, data: bytes, timeout: float) -> tuple[int, bytes]:
    """手工构造 multipart/form-data 上传（复用 urllib，无额外依赖）。"""
    boundary = "----DonkeyDriftOta" + uuid4().hex
    body = b"".join(
        [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode(),
            b"Content-Type: application/octet-stream\r\n\r\n",
            data,
            b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
    )
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read()


def ota_flash(ip: str, asset_path: str | None = None) -> dict:
    """把固件 .bin 刷到车辆（HTTP /update 通道；ArduinoOTA :3232 为提示路径）。"""
    from routers.console import _validate_ip  # 复用私网 SSRF 校验

    try:
        _validate_ip(ip)
    except Exception as e:
        return {"status": "error", "message": f"非法车端地址: {e}"}

    if not asset_path:
        # 兜底：找本地-only 目录最新 .bin
        candidates = sorted(DOWNLOAD_DIR.glob("*.bin"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not candidates:
            return {"status": "error", "message": "本地无已下载固件，请先执行一键更新检查下载"}
        asset_path = str(candidates[0])

    path = Path(asset_path).resolve()
    # 固件路径必须位于本地-only 下载目录内：接口无鉴权暴露在局域网，
    # 不限制的话任意调用者可借 asset_path 读本机任意文件外传到指定私网 IP（#486）
    download_root = DOWNLOAD_DIR.resolve()
    if path != download_root and download_root not in path.parents:
        return {"status": "error", "message": f"固件路径必须在 {download_root} 内"}
    if not path.is_file():
        return {"status": "error", "message": f"固件文件不存在: {asset_path}"}

    url = f"http://{ip}{FIRMWARE_OTA_PATH}?auth={FIRMWARE_OTA_AUTH}"
    try:
        status, body = _post_multipart_file(
            url, "update", path.name, path.read_bytes(), 300.0
        )
        text = body.decode("utf-8", errors="replace").strip()
        if status == 200 and "ACK:UPDATE_OK" in text:
            return {"status": "ok", "message": "OTA 成功，设备将自动重启"}
        return {
            "status": "manual",
            "message": f"HTTP OTA 返回异常（HTTP {status}: {text[:200]}），"
                       f"请用 ArduinoOTA（端口 {ARDUINO_OTA_PORT}）刷机",
        }
    except Exception as e:
        return {
            "status": "manual",
            "message": f"HTTP OTA 失败（{e}），请用 ArduinoOTA（端口 {ARDUINO_OTA_PORT}）刷机",
        }


# ─────────────────────────────────────────────────────────────────────────
# 状态持久化（mask 敏感字段）
# ─────────────────────────────────────────────────────────────────────────

def mask_sensitive(data: object) -> object:
    """递归把疑似敏感字段（token/key/secret/password/credential）打码。"""
    if isinstance(data, dict):
        return {
            k: "***" if any(m in str(k).lower() for m in _SENSITIVE_KEY_MARKERS) else mask_sensitive(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [mask_sensitive(v) for v in data]
    return data


def load_state() -> dict:
    return _read_json(STATE_PATH)


def save_state(state: dict) -> None:
    _write_json(STATE_PATH, mask_sensitive(state))


# ─────────────────────────────────────────────────────────────────────────
# 项目本体一键更新（issue #562）：GitHub Releases → git fetch 暂存 → checkout + 重启
#
# 与固件侧 mus4_update 的分阶段语义对齐：
#   available/fetching → staged（只 fetch，不改工作树）→ installing/restarting。
# 用户显式点「重启安装」才 checkout；若用户直接重启设备，下次后端启动时
# apply_pending_project_update_on_start() 自动完成 pending 的 checkout+构建。
# 安装方式固定为 git 检出切换（实车是 git checkout + PYTHONPATH 部署，且
# TONY007 兼任验证机，不能改成 zip/PyPI 部署）。git fetch 无精确字节进度，
# 因此前端 fetching 显示不确定进度动画。
# ─────────────────────────────────────────────────────────────────────────

_project_update_mutex = threading.Lock()
_project_fetch_mutex = threading.Lock()
_RELEASE_TAG_RE = re.compile(r"^v?\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


class ProjectUpdateError(RuntimeError):
    """项目更新失败（仓库不干净、tag 不存在、构建失败等）。"""


def _project_update_defaults() -> dict:
    return {
        "channel": "stable",
        "state": "idle",
        "latest_version": None,
        "target_tag": None,
        "staged_tag": None,
        "installed_version": _current_donkeydrifter_version(),
        "error": None,
        "head_installed": False,
        "updated_at": _now_iso(),
    }


def _project_update_snapshot() -> dict:
    persisted = load_state().get("project_update")
    if not isinstance(persisted, dict):
        return _project_update_defaults()
    merged = _project_update_defaults()
    merged.update(persisted)
    if merged.get("channel") not in PROJECT_UPDATE_CHANNELS:
        merged["channel"] = "stable"
    if merged.get("state") not in PROJECT_UPDATE_STATES:
        merged["state"] = "idle"
    return merged


def _save_project_update(patch: dict) -> dict:
    """合并写 project_update，避免覆盖 harness 检查结果的其它字段。"""
    with _project_update_mutex:
        state = load_state()
        current = _project_update_defaults()
        persisted = state.get("project_update")
        if isinstance(persisted, dict):
            current.update(persisted)
        current.update(patch)
        current["updated_at"] = _now_iso()
        state["project_update"] = current
        save_state(state)
        return current


def get_project_update_channel() -> str:
    return _project_update_snapshot().get("channel", "stable")


def set_project_update_channel(channel: str) -> bool:
    if channel not in PROJECT_UPDATE_CHANNELS:
        return False
    current = _project_update_snapshot()
    patch = {"channel": channel, "error": None}
    if not current.get("staged_tag"):
        patch.update({"state": "idle", "target_tag": None, "latest_version": None})
    _save_project_update(patch)
    return True


def _validate_release_tag(tag: str) -> str:
    tag = str(tag or "").strip()
    if not tag or tag.startswith("-") or not _RELEASE_TAG_RE.fullmatch(tag):
        raise ProjectUpdateError(f"非法 release tag: {tag!r}")
    return tag


def _project_repo_root() -> Path:
    return Path(PROJECT_REPO_ROOT).expanduser().resolve()


def _verify_git_repo(root: Path) -> None:
    code, out = _run_capture(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        timeout=15.0,
    )
    if code != 0 or not out.strip():
        raise ProjectUpdateError(f"项目更新仓库不是有效 git 检出: {root}")
    actual = Path(out.strip()).resolve()
    if actual != root:
        raise ProjectUpdateError(f"项目更新仓库根目录不匹配: {actual} != {root}")


def _ensure_clean_worktree(root: Path) -> None:
    code, out = _run_capture(
        ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=normal"],
        timeout=30.0,
    )
    if code != 0:
        raise ProjectUpdateError("无法检查项目工作树状态")
    if out.strip():
        raise ProjectUpdateError("项目工作树存在未提交改动，已拒绝自动切换版本")


def _verify_tag_commit(root: Path, tag: str) -> str:
    code, out = _run_capture(
        ["git", "-C", str(root), "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"],
        timeout=30.0,
    )
    if code != 0 or not out.strip():
        raise ProjectUpdateError(f"本地缺少 release tag: {tag}")
    return out.strip()


def _checkout_tag(root: Path, tag: str) -> None:
    _ensure_clean_worktree(root)
    _verify_tag_commit(root, tag)
    code, out = _run_capture(
        ["git", "-C", str(root), "checkout", "--detach", tag],
        timeout=PROJECT_GIT_TIMEOUT_S,
    )
    if code != 0:
        raise ProjectUpdateError(f"git checkout {tag} 失败: {out.strip()[:300]}")


def _build_frontend(root: Path) -> None:
    frontend = root / "web_ui" / "frontend"
    if not (frontend / "package.json").is_file():
        return
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        raise ProjectUpdateError("未找到 npm，无法重建前端")
    code, out = _run_capture(
        [npm, "run", "build"],
        timeout=PROJECT_BUILD_TIMEOUT_S,
        cwd=frontend,
    )
    if code != 0:
        raise ProjectUpdateError(f"前端构建失败: {out.strip()[-500:]}")


def _read_repo_version(root: Path) -> str | None:
    try:
        text = (root / "donkeycar" / "_version.py").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", text)
    return match.group(1) if match else None


def stage_project_update(item: dict | None = None) -> dict:
    """发现新版本后自动 fetch tag 到本地（不改工作树），记录 staged 状态。"""
    current = _project_update_snapshot()
    if current.get("state") in ("fetching", "installing", "restarting"):
        return current
    if not item or not item.get("updateable"):
        if current.get("staged_tag"):
            return _save_project_update({"state": "staged", "error": None})
        return _save_project_update(
            {"state": "idle", "target_tag": None, "latest_version": (item or {}).get("latest_version"), "error": None}
        )

    raw_tag = item.get("tag")
    if not raw_tag and item.get("latest_version"):
        raw_tag = "v" + str(item["latest_version"])
    if not raw_tag:
        # 上游返回了 updateable 但没给出可验证 tag：保持 available，不猜版本。
        return _save_project_update(
            {"state": "available", "latest_version": item.get("latest_version"), "error": "release 缺少 tag"}
        )
    tag = _validate_release_tag(raw_tag)
    staged_tag = current.get("staged_tag")
    if staged_tag == tag:
        return _save_project_update(
            {"state": "staged", "target_tag": tag, "latest_version": item.get("latest_version"), "error": None}
        )
    if staged_tag and is_newer(parse_version(staged_tag), parse_version(tag)):
        # 已暂存版本比当前渠道最新版还新：保留，不被旧渠道降级覆盖。
        return _save_project_update({"state": "staged", "error": None})

    with _project_fetch_mutex:
        _save_project_update(
            {
                "state": "fetching",
                "target_tag": tag,
                "latest_version": item.get("latest_version"),
                "error": None,
                "head_installed": False,
            }
        )
        try:
            root = _project_repo_root()
            _verify_git_repo(root)
            code, out = _run_capture(
                ["git", "-C", str(root), "fetch", "--tags", "origin"],
                timeout=PROJECT_GIT_TIMEOUT_S,
            )
            if code != 0:
                raise ProjectUpdateError(f"git fetch 失败: {out.strip()[:300]}")
            _verify_tag_commit(root, tag)
        except ProjectUpdateError as exc:
            _save_project_update({"state": "error", "error": str(exc)})
            return _project_update_snapshot()
        return _save_project_update(
            {
                "state": "staged",
                "staged_tag": tag,
                "target_tag": tag,
                "latest_version": item.get("latest_version"),
                "error": None,
            }
        )


def install_project_update() -> dict:
    """应用已暂存更新：checkout tag + 重建前端，然后由路由安排当前进程重启。"""
    current = _project_update_snapshot()
    tag = current.get("staged_tag") or current.get("target_tag")
    if not tag:
        return {"status": "error", "message": "没有已暂存的 DonkeyDrift 更新"}
    tag = _validate_release_tag(tag)
    _save_project_update(
        {"state": "installing", "target_tag": tag, "staged_tag": tag, "error": None, "head_installed": False}
    )
    try:
        root = _project_repo_root()
        _verify_git_repo(root)
        _checkout_tag(root, tag)
        _build_frontend(root)
        installed = _read_repo_version(root) or parse_version(tag)
    except ProjectUpdateError as exc:
        _save_project_update({"state": "error", "error": str(exc), "staged_tag": tag})
        return {"status": "error", "message": str(exc)}
    _save_project_update(
        {
            "state": "restarting",
            "installed_version": installed,
            "staged_tag": None,
            "target_tag": tag,
            "error": None,
            "head_installed": True,
        }
    )
    return {"status": "ok", "message": f"已切换到 {tag}，正在重启 DonkeyDrifter", "restarting": True}


def apply_pending_project_update_on_start() -> bool:
    """后端启动时自动应用 pending 更新；返回 True 表示需立即 exec 重启。"""
    current = _project_update_snapshot()
    if current.get("state") not in ("staged", "installing", "restarting"):
        return False
    tag = current.get("staged_tag") or current.get("target_tag")
    if not tag:
        _save_project_update({"state": "idle", "error": "pending 更新缺少 tag"})
        return False
    tag = _validate_release_tag(tag)
    try:
        root = _project_repo_root()
        _verify_git_repo(root)
        _ensure_clean_worktree(root)
        tag_commit = _verify_tag_commit(root, tag)
        code, head = _run_capture(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            timeout=30.0,
        )
        head = head.strip() if code == 0 else ""
        if current.get("state") == "restarting" and current.get("head_installed") and head == tag_commit:
            # 上一次 install 已完成 checkout+构建并成功 exec；新进程无需重复构建。
            _save_project_update(
                {
                    "state": "idle",
                    "installed_version": _read_repo_version(root) or parse_version(tag),
                    "target_tag": None,
                    "staged_tag": None,
                    "error": None,
                    "head_installed": False,
                }
            )
            return False
        _save_project_update({"state": "installing", "error": None, "head_installed": False})
        if head != tag_commit:
            _checkout_tag(root, tag)
        _build_frontend(root)
    except ProjectUpdateError as exc:
        _save_project_update({"state": "error", "error": str(exc), "staged_tag": tag})
        return False
    _save_project_update(
        {
            "state": "restarting",
            "installed_version": _read_repo_version(root) or parse_version(tag),
            "staged_tag": None,
            "target_tag": tag,
            "error": None,
            "head_installed": True,
        }
    )
    return True


def _server_option(name: str, env_name: str, default: str) -> str:
    for index, arg in enumerate(sys.argv):
        if arg == name and index + 1 < len(sys.argv):
            return sys.argv[index + 1]
        if arg.startswith(name + "="):
            return arg.split("=", 1)[1]
    return os.environ.get(env_name, "").strip() or default


def restart_backend_process() -> None:
    """用当前 Python 重新 exec uvicorn（保留实际 host/port；不依赖 launcher 新接口）。"""
    backend_dir = Path(__file__).resolve().parents[1]
    os.chdir(str(backend_dir))
    argv = [
        sys.executable,
        "-m",
        "uvicorn",
        "main:app",
        "--host",
        _server_option("--host", "DRIVE_WEB_HOST", "127.0.0.1"),
        "--port",
        _server_option("--port", "DRIVE_WEB_PORT", "8000"),
    ]
    if "--reload" in sys.argv:
        argv.append("--reload")
    os.execv(sys.executable, argv)


def schedule_backend_restart(delay_s: float = 0.75) -> None:
    """先让 HTTP 响应写回，再在守护线程里 exec 当前后端进程。"""
    def _restart_later() -> None:
        time.sleep(max(0.0, delay_s))
        restart_backend_process()

    threading.Thread(target=_restart_later, name="donkeydrifter-update-restart", daemon=True).start()


# ─────────────────────────────────────────────────────────────────────────
# 后台周期检查
# ─────────────────────────────────────────────────────────────────────────

_background_task: asyncio.Task | None = None
_check_requested = asyncio.Event()
_state: dict = {"last_check_at": None, "last_check_ok": None, "updateable_count": None}


def request_project_update_check() -> None:
    """通知后台周期任务立即查一次（渠道切换等场景）。"""
    _check_requested.set()


async def _wait_for_next_check() -> None:
    try:
        await asyncio.wait_for(_check_requested.wait(), timeout=CHECK_INTERVAL_S)
    except asyncio.TimeoutError:
        pass
    finally:
        _check_requested.clear()


async def _periodic_check_loop() -> None:
    """后台周期检查：延迟首检 + 每隔 interval 查一次，结果持久化。"""
    await asyncio.sleep(FIRST_CHECK_DELAY_S)
    while True:
        try:
            result = await asyncio.to_thread(run_update_check)
            _state.update(
                {
                    "last_check_at": result.get("checked_at"),
                    "last_check_ok": result.get("ok"),
                    "updateable_count": result.get("updateable_count"),
                }
            )
            persisted = load_state()
            save_state(
                {
                    "last_check_at": result.get("checked_at"),
                    "last_check_ok": result.get("ok"),
                    "updateable_count": result.get("updateable_count"),
                    "updates": result.get("updates"),
                    **({"project_update": persisted["project_update"]} if "project_update" in persisted else {}),
                }
            )
        except Exception as e:
            logger.exception("后台更新检查失败: %s", e)
        await _wait_for_next_check()


def start_background_check() -> None:
    """幂等启动后台周期检查任务（在应用 lifespan 里调用）。"""
    global _background_task
    if _background_task is None or _background_task.done():
        _background_task = asyncio.create_task(_periodic_check_loop())


async def stop_background_check() -> None:
    global _background_task
    if _background_task is not None:
        _background_task.cancel()
        try:
            await _background_task
        except (asyncio.CancelledError, Exception):
            pass
        _background_task = None


# ─────────────────────────────────────────────────────────────────────────
# 路由
# ─────────────────────────────────────────────────────────────────────────

class DownloadRequest(BaseModel):
    harness_id: str
    component_id: str


class InstallRequest(BaseModel):
    harness_id: str
    component_id: str


class InstallUpdateRequest(BaseModel):
    kind: str
    id: str


class ProjectChannelRequest(BaseModel):
    channel: str


class OtaFlashRequest(BaseModel):
    ip: str
    asset_path: str | None = None


def _component_or_404(harness_id: str, component_id: str) -> dict:
    component = _find_component(harness_id, component_id)
    if not component:
        raise HTTPException(status_code=404, detail="未知 Harness 组件")
    return component


@router.get("/catalog")
async def get_catalog():
    """Harness 目录 + 已装/未装与版本检测结果。"""
    try:
        # CLI 版本探测是 3×15s 超时的阻塞子进程，放工作线程执行，
        # 避免卡住事件循环（drive 控制/WS 心跳全部冻结）
        harnesses = await asyncio.to_thread(_catalog_status)
        return {"ok": True, "harnesses": harnesses, "checked_at": _now_iso()}
    except Exception as e:
        logger.exception("构建 harness 目录失败")
        return JSONResponse(status_code=500, content={"ok": False, "error": f"目录构建失败: {e}"})


@router.post("/download")
async def download(request: DownloadRequest):
    """下载组件安装器到本地-only 目录。"""
    component = _component_or_404(request.harness_id, request.component_id)
    try:
        result = await asyncio.to_thread(download_component, component)
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"下载失败: {e}"})
    return result


@router.post("/install")
async def install(request: InstallRequest):
    """安装组件（npm 全局包或运行已下载安装器）。"""
    component = _component_or_404(request.harness_id, request.component_id)
    try:
        result = await asyncio.to_thread(install_component, component)
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"安装失败: {e}"})
    return result


@router.post("/check")
async def check():
    """一键更新检查（Harness / 项目 / 组件 / OTA 固件）。"""
    try:
        result = await asyncio.to_thread(run_update_check)
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"更新检查失败: {e}"})
    persisted = load_state()
    save_state(
        {
            **result,
            **({"project_update": persisted["project_update"]} if "project_update" in persisted else {}),
        }
    )
    return result


@router.post("/install-update")
async def install_update_route(request: InstallUpdateRequest):
    """执行某个可更新项的安装（harness 组件 / donkeycar 组件 / 项目本体）。"""
    try:
        result = await asyncio.to_thread(install_update, request.kind, request.id)
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"安装失败: {e}"})
    if request.kind == "project" and result.get("status") == "ok" and result.get("restarting"):
        schedule_backend_restart()
    return result


@router.post("/project/channel")
async def set_project_channel(request: ProjectChannelRequest):
    """切换项目本体更新来源（stable/beta），持久化并立即触发后台查新。"""
    if not set_project_update_channel(request.channel):
        raise HTTPException(status_code=400, detail="channel must be stable or beta")
    request_project_update_check()
    return {"ok": True, "channel": get_project_update_channel()}


@router.post("/ota/flash")
async def ota_flash_route(request: OtaFlashRequest):
    """把本地-only 目录的固件刷到车辆（HTTP /update 通道）。"""
    try:
        result = await asyncio.to_thread(ota_flash, request.ip, request.asset_path)
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"OTA 失败: {e}"})
    return result


@router.get("/status")
async def status():
    """后台检查状态 + 最近一次检查结果。"""
    persisted = load_state()

    def _pick(key):
        # 明确区分「无值(None)」与「有值的假值(False/0)」，避免 0 被误判为无值。
        val = persisted.get(key)
        return _state.get(key) if val is None else val

    return {
        "background_enabled": _background_task is not None and not _background_task.done(),
        "interval_s": CHECK_INTERVAL_S,
        "last_check_at": _pick("last_check_at"),
        "last_check_ok": _pick("last_check_ok"),
        "updateable_count": _pick("updateable_count"),
        "updates": persisted.get("updates", []),
        "project_update": _project_update_snapshot(),
    }
