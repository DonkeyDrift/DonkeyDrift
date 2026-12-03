"""Harness 下载与一键更新路由（routers/harness_updater.py）的契约测试（issue #404）。

覆盖：路由注册、目录构建、版本解析/比较、下载 URL 解析（mock 网络）、
masked 存储、更新检查逻辑（mock gh/pip/npm）、安装路由分发、OTA 上传构造。
所有网络/子进程依赖均被 monkeypatch 隔离，测试不触网。
"""

import importlib
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import collect_route_paths

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture()
def hu(monkeypatch, tmp_path):
    """导入模块并把本地-only 目录 / 状态路径重定向到临时目录。"""
    mod = importlib.import_module("routers.harness_updater")
    mod = importlib.reload(mod)
    monkeypatch.setattr(mod, "DOWNLOAD_DIR", tmp_path / "downloads")
    monkeypatch.setattr(mod, "STATE_PATH", tmp_path / "harness_updater.json")
    return mod


def _client(hu):
    app = FastAPI()
    app.include_router(hu.router, prefix="/api/harness")
    return TestClient(app)


# ─────────────────────────────────────────────────────────────────────────
# 路由注册
# ─────────────────────────────────────────────────────────────────────────

def test_main_registers_harness_router():
    main = importlib.import_module("main")
    routes = collect_route_paths(main.app.routes)
    assert "/api/harness/catalog" in routes
    assert "/api/harness/check" in routes
    assert "/api/harness/status" in routes
    assert "/api/harness/ota/flash" in routes


# ─────────────────────────────────────────────────────────────────────────
# 版本解析 / 比较
# ─────────────────────────────────────────────────────────────────────────

def test_parse_version_variants(hu):
    assert hu.parse_version("v1.8.74") == "1.8.74"
    assert hu.parse_version("0.2.3 (Claude Code)") == "0.2.3"
    assert hu.parse_version("codex 0.5.1\n") == "0.5.1"
    assert hu.parse_version("\x1b[31m1.0.0-rc.1\x1b[0m") == "1.0.0-rc.1"
    assert hu.parse_version("no version here") is None
    assert hu.parse_version(None) is None


def test_is_newer_semver(hu):
    assert hu.is_newer("1.0.0", "0.9.9") is True
    assert hu.is_newer("0.1.2", "0.1.1-rc.2") is True
    assert hu.is_newer("0.1.1", "0.1.2") is False
    assert hu.is_newer(None, "1.0") is False
    assert hu.is_newer("1.0", None) is False
    assert hu.is_newer("garbage", "0.1") is False  # 无法比较 → 保守 False


# ─────────────────────────────────────────────────────────────────────────
# 目录构建（检测结构）
# ─────────────────────────────────────────────────────────────────────────

def test_catalog_has_four_harnesses(hu):
    cat = hu._catalog_status()
    ids = [h["id"] for h in cat]
    assert ids == ["codex", "claude", "deepseek", "zcode"]
    # 每项含 components，且含 install 结构
    for h in cat:
        assert isinstance(h["components"], list) and h["components"]
        for c in h["components"]:
            assert "installed" in c and "version" in c
            assert c["install"]["type"] in ("npm", "url")


def test_catalog_endpoint_returns_harnesses(hu):
    client = _client(hu)
    resp = client.get("/api/harness/catalog")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert len(data["harnesses"]) == 4


def test_catalog_merges_persisted_update_info(hu, monkeypatch):
    """目录应合并最近一次检查的可更新信息（按 harness_id/component_id 匹配）。"""
    monkeypatch.setattr(
        hu,
        "detect_component",
        lambda component: {"installed": True, "version": "1.2.3", "path": "/usr/bin/x"},
    )
    hu.save_state(
        {
            "updates": [
                {
                    "kind": "harness",
                    "harness_id": "codex",
                    "component_id": "codex-cli",
                    "installed_version": "1.2.3",
                    "latest_version": "1.3.0",
                    "updateable": True,
                },
                # 非 harness 项不参与组件匹配
                {"kind": "project", "id": "donkeydrift", "updateable": True},
            ]
        }
    )
    cat = hu._catalog_status()
    codex = next(h for h in cat if h["id"] == "codex")
    cli = next(c for c in codex["components"] if c["id"] == "codex-cli")
    assert cli["latest_version"] == "1.3.0"
    assert cli["update_available"] is True
    # 无检查记录的组件：null / false
    desktop = next(c for c in codex["components"] if c["id"] == "chatgpt-desktop")
    assert desktop["latest_version"] is None
    assert desktop["update_available"] is False


def test_catalog_update_info_defaults_without_state(hu, monkeypatch):
    """从未检查过（无持久化状态）时按无更新处理：latest_version=None / update_available=False。"""
    monkeypatch.setattr(
        hu,
        "detect_component",
        lambda component: {"installed": True, "version": "1.2.3", "path": "/usr/bin/x"},
    )
    cat = hu._catalog_status()
    for h in cat:
        for c in h["components"]:
            assert c["latest_version"] is None
            assert c["update_available"] is False


def test_catalog_update_info_tolerates_corrupt_state(hu, monkeypatch):
    """状态文件损坏时目录构建容错降级为无更新信息，不抛异常。"""
    monkeypatch.setattr(
        hu,
        "detect_component",
        lambda component: {"installed": True, "version": "1.2.3", "path": "/usr/bin/x"},
    )
    hu.STATE_PATH.write_text("not-json", encoding="utf-8")
    cat = hu._catalog_status()
    for h in cat:
        for c in h["components"]:
            assert c["latest_version"] is None
            assert c["update_available"] is False


# ─────────────────────────────────────────────────────────────────────────
# 下载 URL 解析（mock 网络）
# ─────────────────────────────────────────────────────────────────────────

def test_filename_from_url_and_disposition(hu):
    assert hu._filename_from_url("https://x.com/a/Claude.deb", "") == "Claude.deb"
    assert (
        hu._filename_from_url(
            "https://x.com/download",
            'attachment; filename="MUS4_FW.ino.bin"',
        )
        == "MUS4_FW.ino.bin"
    )
    assert hu._filename_from_url("https://x.com/", "") == "installer"


class _FakeResp:
    def __init__(self, data, headers=None, status=200):
        self._data = data
        self.headers = headers or {}
        self.status = status

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_download_url_to_dir(hu, monkeypatch, tmp_path):
    monkeypatch.setattr(hu, "DOWNLOAD_DIR", tmp_path / "downloads")
    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        return _FakeResp(b"fake-deb-bytes", {"Content-Disposition": 'attachment; filename="pkg.deb"'})

    monkeypatch.setattr(hu.urllib.request, "urlopen", fake_urlopen)
    result = hu._download_url_to_dir("https://example.com/pkg.deb", {"doc_url": "https://example.com"})
    assert result["status"] == "ok"
    assert result["path"].endswith("pkg.deb")
    assert captured["url"] == "https://example.com/pkg.deb"
    assert Path(result["path"]).read_bytes() == b"fake-deb-bytes"


def test_find_downloaded_installer_requires_component_identity(hu):
    hu.DOWNLOAD_DIR.mkdir(parents=True)
    matching = hu.DOWNLOAD_DIR / "Claude-linux-x86_64.deb"
    matching.write_bytes(b"claude")
    unrelated = hu.DOWNLOAD_DIR / "unrelated-newer.deb"
    unrelated.write_bytes(b"other")
    os.utime(matching, (100, 100))
    os.utime(unrelated, (200, 200))

    installer = hu._find_downloaded_installer(
        {"type": "url"},
        {"id": "claude-desktop", "name": "Claude Desktop"},
    )
    assert installer == matching


def test_find_downloaded_installer_rejects_ambiguous_matches(hu):
    hu.DOWNLOAD_DIR.mkdir(parents=True)
    (hu.DOWNLOAD_DIR / "Claude-old.deb").write_bytes(b"old")
    (hu.DOWNLOAD_DIR / "Claude-new.deb").write_bytes(b"new")

    assert hu._find_downloaded_installer(
        {"type": "url"},
        {"id": "claude-desktop", "name": "Claude Desktop"},
    ) is None


def test_downloaded_installer_metadata_pins_component_and_hash(hu, monkeypatch):
    component = {"id": "claude-desktop", "name": "Claude Desktop"}
    monkeypatch.setattr(
        hu.urllib.request,
        "urlopen",
        lambda req, timeout=None: _FakeResp(
            b"claude-deb",
            {"Content-Disposition": 'attachment; filename="Claude-linux-x86_64.deb"'},
        ),
    )
    result = hu._download_url_to_dir(
        "https://example.com/Claude-linux-x86_64.deb",
        {"type": "url"},
        component,
    )
    downloaded = Path(result["path"])
    (hu.DOWNLOAD_DIR / "unrelated-newer.deb").write_bytes(b"other")

    assert hu._find_downloaded_installer({"type": "url"}, component) == downloaded

    downloaded.write_bytes(b"tampered")
    assert hu._find_downloaded_installer({"type": "url"}, component) is None


# ─────────────────────────────────────────────────────────────────────────
# masked 存储
# ─────────────────────────────────────────────────────────────────────────

def test_mask_sensitive_recursive(hu):
    data = {
        "name": "ok",
        "api_key": "secret-value",
        "nested": {"token": "x", "list": [{"password": "y"}, {"safe": "z"}]},
    }
    masked = hu.mask_sensitive(data)
    assert masked["api_key"] == "***"
    assert masked["nested"]["token"] == "***"
    assert masked["nested"]["list"][0]["password"] == "***"
    assert masked["nested"]["list"][1]["safe"] == "z"
    assert masked["name"] == "ok"


def test_save_state_masks_sensitive(hu, monkeypatch, tmp_path):
    monkeypatch.setattr(hu, "STATE_PATH", tmp_path / "state.json")
    hu.save_state({"last_check_at": "2026-01-01", "api_token": "real-token"})
    raw = json.loads(Path(tmp_path / "state.json").read_text())
    assert raw["api_token"] == "***"


# ─────────────────────────────────────────────────────────────────────────
# 更新检查逻辑（mock gh/pip/npm）
# ─────────────────────────────────────────────────────────────────────────

def test_check_project_update(hu, monkeypatch):
    monkeypatch.setattr(hu, "_current_donkeydrifter_version", lambda: "0.1.2")
    monkeypatch.setattr(
        hu, "github_latest_release", lambda repo: {"tag": "v0.2.0", "assets": []}
    )
    item = hu.check_project_update()
    assert item["kind"] == "project"
    assert item["installed_version"] == "0.1.2"
    assert item["latest_version"] == "0.2.0"
    assert item["updateable"] is True


def test_check_donkeycar_update(hu, monkeypatch):
    monkeypatch.setattr(hu, "_current_donkeycar_version", lambda: "5.1.0")
    monkeypatch.setattr(hu, "pypi_latest_version", lambda pkg: "5.2.0")
    item = hu.check_donkeycar_update()
    assert item["kind"] == "component"
    assert item["updateable"] is True


def test_check_firmware_update_no_release(hu, monkeypatch):
    monkeypatch.setattr(hu, "github_latest_release", lambda repo: None)
    monkeypatch.setattr(hu, "_firmware_vehicle_ip", lambda: None)
    monkeypatch.setattr(hu, "_firmware_current_version", lambda ip: None)
    item = hu.check_firmware_update()
    assert item["kind"] == "firmware"
    assert item["updateable"] is False
    assert "暂无 release" in item["note"]


def test_check_firmware_update_with_asset(hu, monkeypatch, tmp_path):
    monkeypatch.setattr(hu, "github_latest_release", lambda repo: {
        "tag": "v1.8.75",
        "assets": [{"name": "MUS4_FW.ino.bin", "browser_download_url": "https://example.com/fw.bin"}],
    })
    monkeypatch.setattr(hu, "_firmware_vehicle_ip", lambda: "192.168.4.1")
    monkeypatch.setattr(hu, "_firmware_current_version", lambda ip: "v1.8.74")
    monkeypatch.setattr(hu, "_download_firmware_asset", lambda asset: "/tmp/fw.bin")
    item = hu.check_firmware_update()
    assert item["latest_version"] == "1.8.75"
    assert item["installed_version"] == "v1.8.74"
    assert item["updateable"] is True
    assert item["asset"] == "/tmp/fw.bin"


def test_run_update_check_aggregates(hu, monkeypatch):
    monkeypatch.setattr(hu, "check_harness_updates", lambda: [{"updateable": True}])
    monkeypatch.setattr(hu, "check_project_update", lambda: {"updateable": True})
    monkeypatch.setattr(hu, "check_donkeycar_update", lambda: {"updateable": False})
    monkeypatch.setattr(hu, "check_firmware_update", lambda: {"updateable": False})
    result = hu.run_update_check()
    assert result["ok"] is True
    assert result["updateable_count"] == 2
    assert len(result["updates"]) == 4


# ─────────────────────────────────────────────────────────────────────────
# 安装路由分发
# ─────────────────────────────────────────────────────────────────────────

def test_install_update_component(hu, monkeypatch):
    captured = {}

    def fake_run(argv, timeout=None):
        captured["argv"] = argv
        return 0, ""

    monkeypatch.setattr(hu, "_run_capture", fake_run)
    result = hu.install_update("component", "donkeycar")
    assert result["status"] == "ok"
    assert captured["argv"][:2] == ["pip", "install"]


def test_install_update_project_uses_staged_git_update(hu, monkeypatch):
    monkeypatch.setattr(
        hu,
        "install_project_update",
        lambda: {"status": "ok", "message": "staged", "restarting": True},
    )
    result = hu.install_update("project", "donkeydrift")
    assert result["status"] == "ok"
    assert result["restarting"] is True


def test_install_update_unknown_harness_component(hu):
    result = hu.install_update("harness", "codex/does-not-exist")
    assert result["status"] == "error"


# ─────────────────────────────────────────────────────────────────────────
# OTA 上传构造
# ─────────────────────────────────────────────────────────────────────────

def test_post_multipart_file_body(hu, monkeypatch):
    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["body"] = req.data
        captured["headers"] = req.headers
        return _FakeResp(b"ACK:UPDATE_OK")

    monkeypatch.setattr(hu.urllib.request, "urlopen", fake_urlopen)
    status, body = hu._post_multipart_file("http://1.2.3.4/update", "update", "fw.bin", b"BIN", 10.0)
    assert status == 200
    assert b'name="update"' in captured["body"]
    assert b'filename="fw.bin"' in captured["body"]
    assert b"BIN" in captured["body"]
    content_type = next(v for k, v in captured["headers"].items() if k.lower() == "content-type")
    assert "multipart/form-data" in content_type


def test_ota_flash_rejects_public_ip(hu):
    result = hu.ota_flash("8.8.8.8")
    assert result["status"] == "error"
    assert "非法" in result["message"]


def test_ota_flash_rejects_asset_path_outside_downloads(hu, monkeypatch, tmp_path):
    """#486：asset_path 必须位于本地-only 下载目录内，杜绝任意文件读取外传。"""
    # 确保拦截在上传之前：伪造 urlopen，若被调用即失败
    monkeypatch.setattr(
        hu.urllib.request, "urlopen",
        lambda *a, **k: pytest.fail("非法路径不应发起上传"),
    )
    secret = tmp_path / "id_rsa"
    secret.write_bytes(b"SECRET")

    for bad in ("/etc/passwd", str(secret), str(tmp_path / "downloads" / ".." / "evil.bin")):
        result = hu.ota_flash("192.168.3.46", asset_path=bad)
        assert result["status"] == "error", bad
        assert "下载目录" in result["message"] or "内" in result["message"], bad


def test_ota_flash_accepts_asset_path_inside_downloads(hu, monkeypatch, tmp_path):
    """#486：下载目录内的合法固件路径正常放行（含 .. 归一化后仍在目录内的形式）。"""
    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["body"] = req.data
        return _FakeResp(b"ACK:UPDATE_OK")

    monkeypatch.setattr(hu.urllib.request, "urlopen", fake_urlopen)
    fw = tmp_path / "downloads" / "fw.ino.bin"
    fw.parent.mkdir(parents=True, exist_ok=True)
    fw.write_bytes(b"BINFIRMWARE")

    result = hu.ota_flash("192.168.3.46", asset_path=str(fw))
    assert result["status"] == "ok"
    assert b"BINFIRMWARE" in captured["body"]

    # .. 形式但归一化后仍在目录内：放行（resolve 后 == 目录内路径）
    result2 = hu.ota_flash(
        "192.168.3.46",
        asset_path=str(tmp_path / "downloads" / "." / "fw.ino.bin"),
    )
    assert result2["status"] == "ok"


def test_filename_from_url_strips_directory_components(hu):
    """#486：URL/Content-Disposition 文件名只留 basename，防穿越写出下载目录。"""
    assert hu._filename_from_url(
        "https://x/y", 'attachment; filename="../../evil.deb"'
    ) == "evil.deb"
    assert hu._filename_from_url(
        "https://x/a/b/c/pkg.deb", ""
    ) == "pkg.deb"
    # 纯目录成分被剥离后为空 → installer 兜底
    assert hu._filename_from_url("https://x/", 'attachment; filename="../.."') == "installer"


# ─────────────────────────────────────────────────────────────────────────
# 项目本体一键更新（issue #562）
# ─────────────────────────────────────────────────────────────────────────

def test_github_latest_prerelease_uses_semver_not_list_order(hu, monkeypatch):
    monkeypatch.setattr(
        hu,
        "_http_json",
        lambda url, timeout=15: [
            {"tag_name": "v0.2.0", "prerelease": True, "draft": False, "assets": []},
            {"tag_name": "v0.10.0", "prerelease": True, "draft": False, "assets": []},
            {"tag_name": "v0.3.0", "prerelease": False, "draft": False, "assets": []},
            {"tag_name": "v9.0.0", "prerelease": True, "draft": True, "assets": []},
        ],
    )
    release = hu.github_latest_prerelease("DonkeyDrift/DonkeyDrift")
    assert release["tag"] == "v0.10.0"


def test_project_channel_persists_and_rejects_invalid(hu):
    assert hu.get_project_update_channel() == "stable"
    assert hu.set_project_update_channel("beta") is True
    assert hu.get_project_update_channel() == "beta"
    assert hu.set_project_update_channel("nightly") is False
    assert hu.get_project_update_channel() == "beta"


def test_check_project_update_beta_uses_prerelease(hu, monkeypatch):
    monkeypatch.setattr(hu, "_current_donkeydrifter_version", lambda: "0.1.2")
    hu.set_project_update_channel("beta")
    monkeypatch.setattr(
        hu,
        "github_latest_prerelease",
        lambda repo: {"tag": "v0.2.0-beta.1", "assets": []},
    )
    item = hu.check_project_update()
    assert item["channel"] == "beta"
    assert item["tag"] == "v0.2.0-beta.1"
    assert item["updateable"] is True


def test_stage_project_update_fetches_tag_without_checkout(hu, monkeypatch, tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(hu, "PROJECT_REPO_ROOT", root)
    calls = []

    def fake_run(argv, timeout=60.0, cwd=None):
        calls.append(argv)
        if "rev-parse" in argv and "--show-toplevel" in argv:
            return 0, str(root)
        if "fetch" in argv:
            return 0, ""
        if "rev-parse" in argv and "--verify" in argv:
            return 0, "abc123"
        raise AssertionError(f"unexpected command: {argv}")

    monkeypatch.setattr(hu, "_run_capture", fake_run)
    state = hu.stage_project_update(
        {"updateable": True, "tag": "v0.2.0", "latest_version": "0.2.0"}
    )
    assert state["state"] == "staged"
    assert state["staged_tag"] == "v0.2.0"
    assert any("fetch" in argv for argv in calls)
    assert not any("checkout" in argv for argv in calls)


def test_install_project_update_refuses_dirty_worktree(hu, monkeypatch, tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(hu, "PROJECT_REPO_ROOT", root)
    hu._save_project_update({"state": "staged", "staged_tag": "v0.2.0", "target_tag": "v0.2.0"})

    def fake_run(argv, timeout=60.0, cwd=None):
        if "rev-parse" in argv and "--show-toplevel" in argv:
            return 0, str(root)
        if "status" in argv:
            return 0, " M donkeycar/_version.py\n"
        raise AssertionError(f"unexpected command: {argv}")

    monkeypatch.setattr(hu, "_run_capture", fake_run)
    result = hu.install_project_update()
    assert result["status"] == "error"
    assert "未提交改动" in result["message"]
    state = hu._project_update_snapshot()
    assert state["state"] == "error"
    assert state["staged_tag"] == "v0.2.0"


def test_install_project_update_checks_out_builds_and_marks_restarting(hu, monkeypatch, tmp_path):
    root = tmp_path / "repo"
    (root / "donkeycar").mkdir(parents=True)
    (root / "donkeycar" / "_version.py").write_text("__version__ = '0.2.0'\n", encoding="utf-8")
    monkeypatch.setattr(hu, "PROJECT_REPO_ROOT", root)
    hu._save_project_update({"state": "staged", "staged_tag": "v0.2.0", "target_tag": "v0.2.0"})
    calls = []

    def fake_run(argv, timeout=60.0, cwd=None):
        calls.append(argv)
        if "rev-parse" in argv and "--show-toplevel" in argv:
            return 0, str(root)
        if "status" in argv:
            return 0, ""
        if "rev-parse" in argv and "--verify" in argv:
            return 0, "abc123"
        if "checkout" in argv:
            return 0, ""
        raise AssertionError(f"unexpected command: {argv}")

    monkeypatch.setattr(hu, "_run_capture", fake_run)
    built = []
    monkeypatch.setattr(hu, "_build_frontend", lambda repo: built.append(str(repo)))
    result = hu.install_project_update()
    assert result["status"] == "ok"
    assert result["restarting"] is True
    assert built == [str(root)]
    assert any("checkout" in argv for argv in calls)
    state = hu._project_update_snapshot()
    assert state["state"] == "restarting"
    assert state["head_installed"] is True
    assert state["installed_version"] == "0.2.0"


def test_startup_applies_pending_once_then_clears_restarting(hu, monkeypatch, tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(hu, "PROJECT_REPO_ROOT", root)
    hu._save_project_update({"state": "staged", "staged_tag": "v0.2.0", "target_tag": "v0.2.0"})
    calls = []

    def fake_run(argv, timeout=60.0, cwd=None):
        calls.append(argv)
        if "rev-parse" in argv and "--show-toplevel" in argv:
            return 0, str(root)
        if "status" in argv:
            return 0, ""
        if "rev-parse" in argv and "--verify" in argv:
            return 0, "abc123"
        if argv[-1] == "HEAD":
            return 0, "old123"
        if "checkout" in argv:
            return 0, ""
        raise AssertionError(f"unexpected command: {argv}")

    monkeypatch.setattr(hu, "_run_capture", fake_run)
    monkeypatch.setattr(hu, "_build_frontend", lambda repo: None)
    monkeypatch.setattr(hu, "_read_repo_version", lambda repo: "0.2.0")
    assert hu.apply_pending_project_update_on_start() is True
    assert hu._project_update_snapshot()["state"] == "restarting"

    # 新进程启动时 HEAD 已是目标 tag：清掉 restarting，不再重复 checkout/构建。
    def fake_run_after_restart(argv, timeout=60.0, cwd=None):
        if "rev-parse" in argv and "--show-toplevel" in argv:
            return 0, str(root)
        if "status" in argv:
            return 0, ""
        if "rev-parse" in argv and "--verify" in argv:
            return 0, "abc123"
        if argv[-1] == "HEAD":
            return 0, "abc123"
        raise AssertionError(f"unexpected command: {argv}")

    monkeypatch.setattr(hu, "_run_capture", fake_run_after_restart)
    assert hu.apply_pending_project_update_on_start() is False
    state = hu._project_update_snapshot()
    assert state["state"] == "idle"
    assert state["target_tag"] is None


def test_project_channel_route_and_status_expose_state(hu, monkeypatch):
    client = _client(hu)
    monkeypatch.setattr(hu, "request_project_update_check", lambda: None)
    response = client.post("/api/harness/project/channel", json={"channel": "beta"})
    assert response.status_code == 200
    assert response.json()["channel"] == "beta"
    assert client.post("/api/harness/project/channel", json={"channel": "nightly"}).status_code == 400
    status = client.get("/api/harness/status").json()
    assert status["project_update"]["channel"] == "beta"


def test_restart_backend_process_preserves_host_port(hu, monkeypatch):
    captured = {}

    def fake_execv(path, argv):
        captured["path"] = path
        captured["argv"] = argv

    monkeypatch.setattr(hu.os, "execv", fake_execv)
    monkeypatch.setattr(hu.sys, "argv", ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8123"])
    hu.restart_backend_process()
    assert captured["path"] == hu.sys.executable
    assert captured["argv"][:4] == [hu.sys.executable, "-m", "uvicorn", "main:app"]
    assert captured["argv"][captured["argv"].index("--host") + 1] == "0.0.0.0"
    assert captured["argv"][captured["argv"].index("--port") + 1] == "8123"
