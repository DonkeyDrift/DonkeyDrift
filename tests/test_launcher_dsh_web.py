# -*- coding: utf-8 -*-
"""Launcher「打开 DeepSeek Harness」（dsh_web.py，issue #164）与端点的单元测试。

测试覆盖 donkeycar.launcher.dsh_web：
- _write_patch_file：webserver 补丁层内容（host=0.0.0.0 + port 表达式）
- _patch_privileged_methods：特权方法栅栏自愈补丁（/api 的
  PRIVILEGED_METHODS 空信任表放宽为 trustedHosts，见 _PATCH_FENCE_*）
- _patch_client_uuid_polyfill：client.js 顶部注入 crypto.randomUUID 兜底
  （非安全上下文下 RFC4122 v4，见 _PATCH_UUID_*）
- _probe_dsh_fixed_port：固定端口特征探测（200 且响应体含
  __DSH_BOOT__ 才视为 dsh；无标记/连接失败返回 None）；新版 dsh
  （≥0.1.2-rc.1）token 鉴权时代：无 token GET / 的 401 + dsh 专属文案 +
  登记的带 token 入口（_probe_token_entry 验证 303/200）才复用
- launch_dsh_web：存活实例复用（不起子进程）、冷启动拉起
  ``dsh web --patch … --port 58641 --trusted-host …``（固定专属端口
  DSH_WEB_PORT；_FakeProc 脚本化管道输出）成功抓 banner URL 且改写为
  局域网入口（mDNS 主机名优先，其次局域网 IP）、cwd 透传、cwd 非法
  直接报错、未安装 dsh、banner 超时杀进程、进程提前退出报错、冷启动
  失败后固定端口兜底复用；并发调用被 _LAUNCH_LOCK 串行化——冷启动
  窗口期内的第二次点击等第一个完成后直接复用，不起重复子进程
- _SPAWNED 登记：死进程剔除、探测失败剔除后走冷启动；登记为空
  （模拟 launcher 重启）时经固定端口特征探测复用存活实例；带 token
  入口的登记条目复用前先经 _probe_token_entry 验证 token 仍有效
  （失效则弃用走冷启动，杜绝把浏览器送进 401）
- _kill_dsh_port_squatter：固定端口被 token 未知的存活 dsh 占用时确认
  cmdline 是 dsh 才 SIGTERM 并等端口释放，随后重试冷启动；非 dsh 进程
  一律不碰（_dsh_port_listener_pid 的 ss 输出解析、_is_dsh_process 的
  /proc cmdline 判定一并覆盖）
- _entry_url_for_client / _strip_host_port：入口 URL 的 host 跟随客户
  端请求的 Host（仅本机局域网 IP / mDNS 主机名 / 回环才改写，端口/
  路径/token 保留；未知主机原样返回，防 token 随改写外泄）；
  server._client_host_header 的 X-Forwarded-Host 仅回环直连采信
以及 POST /api/launch/dsh 端点：路由、参数校验、CORS 头（DC 从
ESP32 origin 跨域调用依赖它）、入口 host 跟随请求 Host/XFH。不起真实 dsh。
"""

import io
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from donkeycar.launcher import dsh_web
from donkeycar.launcher import kimi_web
from donkeycar.launcher import auth as launch_auth
from donkeycar.launcher.dsh_web import launch_dsh_web
from donkeycar.launcher import server as launcher_server


# ===========================================================================
# 工具
# ===========================================================================
class _FakeProc:
    """subprocess.Popen 替身：脚本化 stdout（真实管道，reader 线程行为与
    真实进程一致）；hold=True 时保持静默不退出（用于超时路径）。"""

    def __init__(self, payload=b"", exit_code=0, hold=False):
        r, w = os.pipe()
        self.stdout = os.fdopen(r, "r", encoding="utf-8", errors="replace")
        self._w = w
        self.returncode = None
        self.pid = 9876
        self.killed = False

        def _feed():
            try:
                if payload:
                    os.write(w, payload)
                if hold:
                    return  # 管道保持打开、进程"活着"，等 kill
                self._finish(exit_code)
            except OSError:
                pass

        threading.Thread(target=_feed, daemon=True).start()

    def _finish(self, code):
        if self.returncode is not None:
            return
        self.returncode = code
        try:
            os.close(self._w)
        except OSError:
            pass

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self._finish(-9)


def _make_popen(procs):
    """返回 popen_fn：逐个弹出预置的 _FakeProc 并记录调用参数。"""

    def _popen(args, **kwargs):
        proc = procs.pop(0)
        proc.args_seen = args
        proc.kwargs_seen = kwargs
        return proc

    return _popen


class _FakeHttpResponse:
    """urllib.request.urlopen 替身：固定 status/body 的上下文管理器响应。"""

    def __init__(self, status=200, body=b""):
        self.status = status
        self._body = body

    def read(self, _size=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# dsh web 就绪 banner（一行，回环 URL 在前、LAN 在后）；固定专属端口
# 后 banner 端口恒为 DSH_WEB_PORT
_DSH_BANNER = (b"\x1b[?1049hdsh web: http://127.0.0.1:58641 "
               b"(LAN: http://192.168.3.57:58641)\r\n")


@pytest.fixture(autouse=True)
def _clean_spawned():
    """每个测试后清掉 _SPAWNED，避免跨测试污染。"""
    yield
    dsh_web._SPAWNED.clear()


@pytest.fixture(autouse=True)
def _isolate_entry_state(tmp_path, monkeypatch):
    """把入口登记文件钉到临时目录，避免测试读写真实凭据。"""
    monkeypatch.setattr(dsh_web, "_entry_state_path",
                        lambda: tmp_path / "dsh_web_entry.json")
    monkeypatch.setattr(dsh_web, "_legacy_entry_state_path",
                        lambda: tmp_path / "legacy_missing.json")
    monkeypatch.setattr(dsh_web, "_private_state_dir",
                        lambda: tmp_path / "dsh_web")


# 真实 _probe_dsh_fixed_port 的引用：下面的 autouse fixture 默认把它钉成
# 返回 None，需要真实探测行为的用例先恢复它再 mock urlopen
_REAL_PROBE_DSH_FIXED_PORT = dsh_web._probe_dsh_fixed_port

# 真实 _kill_dsh_port_squatter 的引用：autouse fixture 默认把它钉成 False
# （真跑会去 ss/kill 本机真实端口上的进程），单测该函数的用例直接用本引用
_REAL_KILL_SQUATTER = dsh_web._kill_dsh_port_squatter


@pytest.fixture(autouse=True)
def _no_squatter_kill(monkeypatch):
    """默认不真杀占位实例：_kill_dsh_port_squatter 会 ss 本机真实端口并
    SIGTERM 真实进程（开发机上 58641 可能真有 dsh 在跑），一律钉成 False；
    要覆盖杀占位行为的用例自行 monkeypatch 或调 _REAL_KILL_SQUATTER。"""
    monkeypatch.setattr(dsh_web, "_kill_dsh_port_squatter", lambda: False)


@pytest.fixture(autouse=True)
def _no_fixed_port_dsh(monkeypatch):
    """默认固定端口上没有存活 dsh，隔离真实端口探测。

    _live_spawned_url 在 _SPAWNED 无存活条目后会探测固定端口
    （_probe_dsh_fixed_port 真实 urlopen 127.0.0.1:DSH_WEB_PORT），结果随
    本机端口占用漂移；默认钉死为 None。要覆盖固定端口行为的用例先
    monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
    _REAL_PROBE_DSH_FIXED_PORT) 恢复真实函数，再 mock urlopen。
    """
    monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port", lambda: None)


@pytest.fixture(autouse=True)
def _fake_lan_ip(monkeypatch):
    """固定本机局域网 IP，隔离真实网络探测。

    _lan_url 定义在 kimi_web 里、运行时查 kimi_web 自己的 _lan_ip 与
    _mdns_hostname（_entry_host 现在 mDNS 优先），所以这里必须把两者都
    patch 到 kimi_web 命名空间（不是 dsh_web 的重导出名），否则
    _entry_host() 会真去解析 mDNS、结果随本机网络漂移。dsh_web 另用
    ``_mdns_hostname`` 派生 trusted-host，同样默认关掉 mDNS（返回 None），
    需要覆盖时由用例显式传 ``mdns_fn=``。
    """
    monkeypatch.setattr(kimi_web, "_lan_ip", lambda: "192.168.3.10")
    monkeypatch.setattr(kimi_web, "_mdns_hostname", lambda: None)
    monkeypatch.setattr(dsh_web, "_mdns_hostname", lambda: None)


# ===========================================================================
# _write_patch_file（webserver 补丁层）
# ===========================================================================
def test_patch_file_content():
    path = dsh_web._write_patch_file()
    content = open(path, encoding="utf-8").read()
    # host 必须 0.0.0.0（局域网可达）；port 不能省（配置校验要求有值），
    # 用表达式跟随 --port 参数
    assert "host: 0.0.0.0" in content
    assert "port: !!js ctx.webStartup.port ?? 3080" in content
    assert content.startswith("- id: webserver")


def test_patch_file_is_private_and_replaces_symlink_without_following(tmp_path, monkeypatch):
    state_dir = tmp_path / "dsh_web"
    state_dir.mkdir()
    outside = tmp_path / "outside.yml"
    outside.write_text("do-not-overwrite", encoding="utf-8")
    (state_dir / "lan.yml").symlink_to(outside)
    monkeypatch.setattr(dsh_web, "_private_state_dir", lambda: state_dir)

    path = Path(dsh_web._write_patch_file())
    assert path == state_dir / "lan.yml"
    assert not path.is_symlink()
    assert outside.read_text(encoding="utf-8") == "do-not-overwrite"
    assert path.stat().st_mode & 0o777 == 0o600
    assert state_dir.stat().st_mode & 0o777 == 0o700


def test_entry_state_is_written_atomic_private(tmp_path, monkeypatch):
    state_dir = tmp_path / "dsh_web"
    monkeypatch.setattr(dsh_web, "_private_state_dir", lambda: state_dir)
    monkeypatch.setattr(dsh_web, "_entry_state_path", lambda: state_dir / "entry.json")
    dsh_web._write_entry_state("http://127.0.0.1:58641/?token=secret", 58641, 123)
    path = state_dir / "entry.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text(encoding="utf-8"))["pid"] == 123
    assert not list(state_dir.glob("entry.json.*"))


# ===========================================================================
# launch_dsh_web
# ===========================================================================
class TestLaunchDshWeb:
    def test_reuses_live_spawned_instance_without_spawning(self, monkeypatch):
        # _live_spawned_url 的契约：返回前已把回环改写为局域网 IP
        monkeypatch.setattr(dsh_web, "_live_spawned_url",
                            lambda: "http://192.168.3.10:58641/")
        spawned = []
        result = launch_dsh_web(
            cwd=None, timeout_s=5.0,
            popen_fn=_make_popen(spawned))
        assert result == {"status": "ok",
                         "url": "http://192.168.3.10:58641/?dsh_new_session=1"}
        assert spawned == []  # 复用路径不起子进程

    def test_concurrent_launch_serialized_no_duplicate_spawn(self, monkeypatch):
        """冷启动窗口期内的第二次点击被 _LAUNCH_LOCK 串行化（2026-09-25
        DC/DD 点击后标签页停在 about:blank 45 秒的根因）：窗口期内第二次
        调用若并发冷启动会撞 EADDRINUSE 且 dsh 僵住不退出，只能等满
        SPAWN_TIMEOUT_S；串行化后它等第一个调用完成，醒来直接复用其登记
        的实例，全程不起子进程。"""
        monkeypatch.setattr(dsh_web, "_probe_root", lambda *a, **k: True)
        monkeypatch.setattr(dsh_web, "_validate_entry_url",
                            lambda *a, **k: True)
        spawned_b = []
        result_box = {}

        def _second_click():
            result_box["r"] = launch_dsh_web(
                cwd=None, timeout_s=5.0, popen_fn=_make_popen(spawned_b))

        # 主线程模拟"第一次冷启动正在进行"：占住启动锁
        with dsh_web._LAUNCH_LOCK:
            t = threading.Thread(target=_second_click)
            t.start()
            t.join(0.4)
            # 第二次调用被锁挡住：既没返回也没并发冷启动
            assert t.is_alive()
            assert spawned_b == []
            # 窗口期内第一次调用成功：登记带 token 的存活实例
            dsh_web._SPAWNED.append({
                "proc": _FakeProc(hold=True), "port": 58641,
                "url": "http://192.168.3.10:58641/?token=tk"})
        t.join(10)
        assert not t.is_alive()
        # 醒来即命中快路径复用（token 入口 + 新会话标记），零子进程
        assert result_box["r"] == {
            "status": "ok",
            "url": "http://192.168.3.10:58641/?token=tk&dsh_new_session=1"}
        assert spawned_b == []

    def test_spawn_success_captures_url_and_keeps_proc(self):
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        # banner 里的 127.0.0.1 被改写为局域网 IP（issue #125 同款）
        assert result["url"] == "http://192.168.3.10:58641?dsh_new_session=1"
        # 成功时子进程保持存活（杀它即关 web 服务），句柄被模块留住
        assert proc.killed is False
        assert proc in [e["proc"] for e in dsh_web._SPAWNED]
        assert dsh_web._SPAWNED[0]["port"] == 58641
        # 启动命令：web 子命令 + --patch 绕 host 限制 + 固定专属端口 +
        # trusted-host 放行局域网 API 栅栏
        args = proc.args_seen
        assert args[0].endswith("dsh")
        assert args[1] == "web"
        assert "--patch" in args
        assert args[args.index("--port") + 1] == "58641"
        assert args[args.index("--trusted-host") + 1] == "192.168.3.10"

    def test_spawn_url_prefers_mdns_host(self, monkeypatch):
        # 入口 URL 的 host mDNS 优先（回归覆盖）：_lan_url 查的是
        # kimi_web 模块级 _mdns_hostname（autouse fixture 已钉 None，这里
        # 解除钉死）；launch_dsh_web 的 mdns_fn 参数只影响
        # --trusted-host，与本断言无关。mDNS 还要过 _entry_host 的
        # avahi AAAA 防护才生效，一并钉为不发布
        monkeypatch.setattr(kimi_web, "_mdns_hostname",
                            lambda: "tony007.local")
        monkeypatch.setattr(kimi_web, "_avahi_publishes_ipv6", lambda: False)
        proc = _FakeProc(payload=b"dsh web: http://127.0.0.1:58641/\r\n",
                         hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert result["url"] == "http://tony007.local:58641/?dsh_new_session=1"

    def test_reuse_url_prefers_mdns_host(self, monkeypatch):
        # 复用路径（_live_spawned_url 命中 _SPAWNED）同样 mDNS 优先；
        # 同上需钉 _avahi_publishes_ipv6 为不发布，mDNS 才成为入口 host
        monkeypatch.setattr(kimi_web, "_mdns_hostname",
                            lambda: "tony007.local")
        monkeypatch.setattr(kimi_web, "_avahi_publishes_ipv6", lambda: False)
        proc = _FakeProc(hold=True)
        dsh_web._SPAWNED.append({"proc": proc, "port": 58641})
        monkeypatch.setattr(dsh_web, "_probe_root", lambda *a: True)
        spawned = []
        result = launch_dsh_web(cwd=None, popen_fn=_make_popen(spawned))
        assert result == {"status": "ok",
                          "url": "http://tony007.local:58641/?dsh_new_session=1"}
        assert spawned == []

    def test_spawn_skips_trusted_host_without_lan_ip(self):
        # 无局域网 IP（如离线）时不传 --trusted-host，其余照常
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            lan_ip_fn=lambda: None,
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert "--trusted-host" not in proc.args_seen

    def test_spawn_adds_mdns_host_to_trusted_host(self):
        # 入口 URL 用 mDNS 主机名（_lan_url 优先），--trusted-host 必须
        # 同时声明局域网 IP 与 mDNS 名，否则浏览器以 mDNS 名访问时会被
        # /api 通用信任栅栏 403（issue #164）。
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            mdns_fn=lambda: "TONY007.local",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        args = proc.args_seen
        idx = args.index("--trusted-host")
        assert args[idx + 1] == "192.168.3.10"
        assert args[idx + 2] == "--trusted-host"
        assert args[idx + 3] == "TONY007.local"

    def test_spawn_passes_cwd_through(self, tmp_path):
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=str(tmp_path), timeout_s=10.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert proc.kwargs_seen["cwd"] == str(tmp_path)

    def test_invalid_cwd_errors_without_spawning(self):
        spawned = []
        result = launch_dsh_web(
            cwd="/nonexistent/definitely-not-a-dir", timeout_s=1.0,
            popen_fn=_make_popen(spawned))
        assert result["status"] == "error"
        assert "不存在" in result["error"]
        assert spawned == []

    def test_dsh_binary_missing(self):
        result = launch_dsh_web(
            cwd=None, timeout_s=1.0,
            resolve_binary_fn=lambda: None)
        assert result["status"] == "error"
        assert "未找到 dsh" in result["error"]

    def test_spawn_banner_timeout_kills_proc(self):
        proc = _FakeProc(hold=True)  # 一直不出 URL 也不退出
        result = launch_dsh_web(
            cwd=None, timeout_s=1.5,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "error"
        assert "超时" in result["error"]
        assert proc.killed is True
        assert dsh_web._SPAWNED == []

    def test_spawn_exit_without_url_reports_tail(self):
        proc = _FakeProc(payload=b"Error: config invalid\r\n", exit_code=2)
        result = launch_dsh_web(
            cwd=None, timeout_s=5.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "error"
        assert "提前退出" in result["error"]
        assert "config invalid" in result["error"]
        assert proc.killed is True


# ===========================================================================
# _SPAWNED 登记的复用与清理
# ===========================================================================
class TestSpawnedRegistry:
    def test_live_entry_probed_and_rewritten(self, monkeypatch):
        proc = _FakeProc(hold=True)
        dsh_web._SPAWNED.append({"proc": proc, "port": 58641})
        probed = []
        monkeypatch.setattr(
            dsh_web, "_probe_root",
            lambda host, port: probed.append((host, port)) or True)
        spawned = []
        result = launch_dsh_web(cwd=None, popen_fn=_make_popen(spawned))
        # dsh 固定绑 0.0.0.0，复用探测走回环
        assert probed == [("127.0.0.1", 58641)]
        assert result == {"status": "ok",
                          "url": "http://192.168.3.10:58641/?dsh_new_session=1"}
        assert spawned == []

    def test_dead_entry_removed(self, monkeypatch):
        proc = _FakeProc(hold=True)
        proc._finish(0)  # 已退出
        dsh_web._SPAWNED.append({"proc": proc, "port": 58641})
        fresh = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([fresh]))
        # 死条目剔除后走冷启动（固定端口探测被 autouse fixture 钉为 None）；
        # 新式登记带 url 字段，断言按 proc/port 子集比较
        assert [(e["proc"], e["port"]) for e in dsh_web._SPAWNED] == \
            [(fresh, 58641)]
        assert result["status"] == "ok"

    def test_probe_failure_removed_then_cold_start(self, monkeypatch):
        proc = _FakeProc(hold=True)  # 活着但端口僵死
        dsh_web._SPAWNED.append({"proc": proc, "port": 58641})
        monkeypatch.setattr(dsh_web, "_probe_root", lambda *a: False)
        procs = [_FakeProc(payload=_DSH_BANNER, hold=True)]
        fresh = procs[0]
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen(procs))
        assert result["status"] == "ok"
        # 僵死条目被清掉，换上冷启动的新实例
        assert [e["proc"] for e in dsh_web._SPAWNED] == [fresh]


# ===========================================================================
# _probe_dsh_fixed_port（固定端口特征探测）与跨 launcher 重启的复用
# ===========================================================================
# dsh web 根 HTML 里的特征标记（window.__DSH_BOOT__）
_DSH_BOOT_HTML = b"<html><script>window.__DSH_BOOT__={};</script></html>"


class TestProbeDshFixedPort:
    def test_hit_returns_lan_entry_url(self, monkeypatch):
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        seen = []

        def fake_urlopen(url, timeout=None):
            seen.append(url)
            return _FakeHttpResponse(200, _DSH_BOOT_HTML)

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        assert dsh_web._probe_dsh_fixed_port() == \
            "http://192.168.3.10:58641/"
        # 探测走回环固定端口，返回前才改写为局域网入口
        assert seen == ["http://127.0.0.1:58641/"]

    def test_200_without_boot_marker_returns_none(self, monkeypatch):
        # 200 但无 __DSH_BOOT__ 特征：是占用该端口的外部服务，不能当 dsh
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(
            urllib.request, "urlopen",
            lambda url, timeout=None: _FakeHttpResponse(200,
                                                        b"<html>v</html>"))
        assert dsh_web._probe_dsh_fixed_port() is None

    def test_connection_failure_returns_none(self, monkeypatch):
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)

        def fake_urlopen(url, timeout=None):
            raise urllib.error.URLError("connection refused")

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        assert dsh_web._probe_dsh_fixed_port() is None


class TestFixedPortReuse:
    """launcher 重启后 _SPAWNED 丢失，固定端口探测通道的复用/穿透/兜底。"""

    def test_empty_registry_reuses_live_dsh_on_fixed_port(self, monkeypatch):
        # _SPAWNED 为空（模拟 launcher 重启）但固定端口上有存活 dsh：
        # 直接复用，不冷启动
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(
            urllib.request, "urlopen",
            lambda url, timeout=None: _FakeHttpResponse(200, _DSH_BOOT_HTML))
        spawned = []
        result = launch_dsh_web(cwd=None, popen_fn=_make_popen(spawned))
        assert result == {"status": "ok",
                          "url": "http://192.168.3.10:58641/?dsh_new_session=1"}
        assert spawned == []  # 复用路径不起子进程
        # 实例非本进程拉起，没有 proc 可登记
        assert dsh_web._SPAWNED == []

    def test_200_without_boot_marker_falls_through_to_cold_start(
            self, monkeypatch):
        # 固定端口被外部服务占用（200 但无特征标记）：不复用，走冷启动
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(
            urllib.request, "urlopen",
            lambda url, timeout=None: _FakeHttpResponse(200,
                                                        b"<html>v</html>"))
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        args = proc.args_seen
        assert args[args.index("--port") + 1] == "58641"

    def test_spawn_failure_falls_back_to_fixed_port_probe(self, monkeypatch):
        # 冷启动失败兜底（对齐 kimi_web 语义）：第一次探测时实例尚未就绪
        # （连接拒绝），spawn 失败后第二次探测已就绪 → 复用
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        calls = []

        def fake_urlopen(url, timeout=None):
            calls.append(url)
            if len(calls) == 1:
                raise urllib.error.URLError("connection refused")
            return _FakeHttpResponse(200, _DSH_BOOT_HTML)

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        proc = _FakeProc(payload=b"Error: address already in use\r\n",
                         exit_code=2)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result == {"status": "ok",
                         "url": "http://192.168.3.10:58641/?dsh_new_session=1"}
        assert proc.killed is True  # 冷启动失败路径杀净
        # 冷启动前一次 + 失败后兜底一次，都探回环固定端口
        assert calls == ["http://127.0.0.1:58641/"] * 2


# ===========================================================================
# 新版 dsh（≥0.1.2-rc.1，2026-09-08 自动升级引入）token 鉴权时代：
# 无 token GET / 返回 401；复用必须用登记的带 token 入口 URL
# ===========================================================================
# 新版 dsh 无 token GET / 的 401 响应体（0.1.2-rc.1 实测）
_DSH_AUTH_401_BODY = (b"dsh web authentication required; "
                      b"reopen the URL printed by dsh web.")
# 新版 dsh 就绪 banner：入口 URL 带 ?token=（0.1.2-rc.1 实测格式）
_DSH_BANNER_TOKEN = (b"\x1b[?1049hdsh web: http://127.0.0.1:58641/"
                     b"?token=AbC_123\r\n")


def _raise_401(body=_DSH_AUTH_401_BODY):
    """构造 dsh 401 应答的 urlopen 替身（带可读响应体）。"""
    def fake_urlopen(url, timeout=None):
        raise urllib.error.HTTPError(
            url, 401, "Unauthorized", None, io.BytesIO(body))
    return fake_urlopen


class TestProbeRootTokenEra:
    def test_401_counts_as_alive(self, monkeypatch):
        # 新版 dsh token 门：无 token GET / 是 401，仍是 dsh web 在应答
        monkeypatch.setattr(urllib.request, "urlopen", _raise_401())
        assert dsh_web._probe_root("127.0.0.1", 58641) is True

    def test_other_http_error_counts_as_dead(self, monkeypatch):
        def fake_urlopen(url, timeout=None):
            raise urllib.error.HTTPError(
                url, 500, "Server Error", None, io.BytesIO(b""))
        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        assert dsh_web._probe_root("127.0.0.1", 58641) is False


class TestProbeDshFixedPortTokenEra:
    def test_401_with_marker_and_valid_state_reuses_token_url(self,
                                                              monkeypatch):
        # 新版 token 门 + 登记的 token 有效（303 铸 cookie）→ 复用带
        # token 入口（改写为局域网 host，token query 保留）
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(urllib.request, "urlopen", _raise_401())
        dsh_web._write_entry_state(
            "http://192.168.3.10:58641/?token=AbC_123", 58641, 4242)
        seen = []
        monkeypatch.setattr(
            dsh_web, "_probe_token_entry",
            lambda url, timeout=None: seen.append(url) or 303)
        assert dsh_web._probe_dsh_fixed_port() == \
            "http://192.168.3.10:58641/?token=AbC_123"
        # 登记入口先改写为回环验证（保留 token query）
        assert seen == ["http://127.0.0.1:58641/?token=AbC_123"]

    def test_401_without_state_returns_none(self, monkeypatch):
        # 端口上是新版 dsh 但无入口登记（如 launcher 首次接管外部实例）：
        # 复用不了（拿不到 token），返回 None 走冷启动
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(urllib.request, "urlopen", _raise_401())
        assert dsh_web._probe_dsh_fixed_port() is None

    def test_401_stale_token_returns_none(self, monkeypatch):
        # 登记的 token 已随旧进程失效（401）：不复用，走冷启动
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(urllib.request, "urlopen", _raise_401())
        dsh_web._write_entry_state(
            "http://192.168.3.10:58641/?token=STALE", 58641, 1)
        monkeypatch.setattr(dsh_web, "_probe_token_entry",
                            lambda url, timeout=None: 401)
        assert dsh_web._probe_dsh_fixed_port() is None

    def test_401_foreign_body_returns_none(self, monkeypatch):
        # 401 但响应体不是 dsh 专属文案：端口被外部鉴权服务占用，不能当 dsh
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(urllib.request, "urlopen",
                            _raise_401(b"Basic realm=router"))
        assert dsh_web._probe_dsh_fixed_port() is None

    def test_state_port_mismatch_returns_none(self, monkeypatch):
        # 登记的入口指向别的端口（陈旧登记）：不匹配固定端口，不复用
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(urllib.request, "urlopen", _raise_401())
        dsh_web._write_entry_state(
            "http://192.168.3.10:9999/?token=AbC_123", 9999, 1)
        monkeypatch.setattr(dsh_web, "_probe_token_entry",
                            lambda url, timeout=None: 303)
        assert dsh_web._probe_dsh_fixed_port() is None


class TestFixedPortReuseTokenEra:
    def test_empty_registry_reuses_token_state_after_restart(self,
                                                              monkeypatch):
        # launcher 重启后 _SPAWNED 丢失（模拟）+ 新版 token 门：401 +
        # 登记的 token 入口有效 → 复用，不冷启动
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port",
                            _REAL_PROBE_DSH_FIXED_PORT)
        monkeypatch.setattr(urllib.request, "urlopen", _raise_401())
        dsh_web._write_entry_state(
            "http://192.168.3.10:58641/?token=AbC", 58641, 1)
        monkeypatch.setattr(dsh_web, "_probe_token_entry",
                            lambda url, timeout=None: 303)
        spawned = []
        result = launch_dsh_web(cwd=None, popen_fn=_make_popen(spawned))
        assert result == {"status": "ok",
                          "url": "http://192.168.3.10:58641/"
                                 "?token=AbC&dsh_new_session=1"}
        assert spawned == []  # 复用路径不起子进程
        # 实例非本进程拉起，没有 proc 可登记
        assert dsh_web._SPAWNED == []

    def test_spawn_failure_with_occupied_port_reports_hint(self, monkeypatch):
        # 冷启动 EADDRINUSE 且固定端口被存活的 dsh 占用但复用不了、自动
        # 终止又未果：报"占用"提示而不是裸的退出码现场。
        # _kill_dsh_port_squatter 必须钉死为 False——真跑会去 ss/kill 本机
        # 真实端口上的进程
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port", lambda: None)
        monkeypatch.setattr(dsh_web, "_probe_root", lambda *a: True)
        monkeypatch.setattr(dsh_web, "_kill_dsh_port_squatter", lambda: False)
        proc = _FakeProc(payload=b"Error: address already in use\r\n",
                         exit_code=1)
        result = launch_dsh_web(
            cwd=None, timeout_s=5.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "error"
        assert "占用" in result["error"]

    def test_squatter_killed_then_cold_start_retry_ok(self, monkeypatch):
        # 占位自愈：冷启动 EADDRINUSE、固定端口复用探测不到可用入口、
        # 端口被存活 dsh 占用 → 终止占位实例成功 → 重试冷启动拿全新 token
        monkeypatch.setattr(dsh_web, "_probe_dsh_fixed_port", lambda: None)
        monkeypatch.setattr(dsh_web, "_probe_root", lambda *a: True)
        kills = []
        monkeypatch.setattr(dsh_web, "_kill_dsh_port_squatter",
                            lambda: kills.append(1) or True)
        failed = _FakeProc(payload=b"Error: address already in use\r\n",
                           exit_code=1)
        fresh = _FakeProc(payload=_DSH_BANNER_TOKEN, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=5.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([failed, fresh]))
        assert result["status"] == "ok"
        assert result["url"] == ("http://192.168.3.10:58641/?token=AbC_123"
                                 "&dsh_new_session=1")
        assert kills == [1]
        # 失败的首发已杀净，重试的新实例登记在册（含带 token 入口）
        assert failed.killed is True
        assert [e["proc"] for e in dsh_web._SPAWNED] == [fresh]
        assert dsh_web._SPAWNED[0]["url"] == \
            "http://192.168.3.10:58641/?token=AbC_123"


# ===========================================================================
# _kill_dsh_port_squatter（占位 dsh 实例自愈）与其 pid/cmdline 判定
# （autouse fixture 已把 dsh_web._kill_dsh_port_squatter 钉死，本类一律
# 直接调 _REAL_KILL_SQUATTER）
# ===========================================================================
class TestKillDshPortSquatter:
    def test_kills_dsh_and_waits_port_release(self, monkeypatch):
        kills = []
        pids = iter([4242, None])  # kill 后再次查询：端口已释放
        monkeypatch.setattr(dsh_web, "_dsh_port_listener_pid",
                            lambda port=58641: next(pids))
        monkeypatch.setattr(dsh_web, "_is_dsh_process", lambda pid: True)
        monkeypatch.setattr(dsh_web.os, "kill",
                            lambda pid, sig: kills.append((pid, sig)))
        assert _REAL_KILL_SQUATTER(wait_s=1.0) is True
        assert kills == [(4242, dsh_web.signal.SIGTERM)]

    def test_non_dsh_process_not_killed(self, monkeypatch):
        # 专属端口被非 dsh 进程占用：一律不碰，保持手动报错路径
        kills = []
        monkeypatch.setattr(dsh_web, "_dsh_port_listener_pid",
                            lambda port=58641: 4242)
        monkeypatch.setattr(dsh_web, "_is_dsh_process", lambda pid: False)
        monkeypatch.setattr(dsh_web.os, "kill",
                            lambda pid, sig: kills.append((pid, sig)))
        assert _REAL_KILL_SQUATTER(wait_s=1.0) is False
        assert kills == []

    def test_no_listener_returns_false(self, monkeypatch):
        monkeypatch.setattr(dsh_web, "_dsh_port_listener_pid",
                            lambda port=58641: None)
        assert _REAL_KILL_SQUATTER(wait_s=1.0) is False

    def test_port_not_released_in_time_returns_false(self, monkeypatch):
        kills = []
        monkeypatch.setattr(dsh_web, "_dsh_port_listener_pid",
                            lambda port=58641: 4242)
        monkeypatch.setattr(dsh_web, "_is_dsh_process", lambda pid: True)
        monkeypatch.setattr(dsh_web.os, "kill",
                            lambda pid, sig: kills.append((pid, sig)))
        assert _REAL_KILL_SQUATTER(wait_s=0.3) is False
        assert kills == [(4242, dsh_web.signal.SIGTERM)]

    def test_parses_ss_output(self):
        ss_out = (
            "State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n"
            "LISTEN 0      511        0.0.0.0:58641      0.0.0.0:*    "
            "users:((\"node-MainThread\",pid=486923,fd=23))\n"
        )
        assert dsh_web._dsh_port_listener_pid(
            ss_run=lambda cmd: ss_out) == 486923
        # 其它端口的行不匹配
        other = ("LISTEN 0 5 0.0.0.0:8090 0.0.0.0:* "
                 "users:((\"python3\",pid=1371,fd=3))\n")
        assert dsh_web._dsh_port_listener_pid(
            ss_run=lambda cmd: other) is None

    def test_is_dsh_process(self, tmp_path):
        d = tmp_path / "4242"
        d.mkdir()
        cmdline = d / "cmdline"
        cmdline.write_bytes(b"node\0/home/u/env/bin/dsh\0web\0--port\0")
        assert dsh_web._is_dsh_process(4242, proc_root=str(tmp_path)) is True
        cmdline.write_bytes(b"python3\0-m\0http.server\0")
        assert dsh_web._is_dsh_process(4242, proc_root=str(tmp_path)) is False
        # cmdline 不可读（进程已消失）一律 False（不杀）
        assert dsh_web._is_dsh_process(9999, proc_root=str(tmp_path)) is False


class TestSpawnedRegistryTokenEra:
    def test_live_entry_reuses_registered_token_url(self, monkeypatch):
        # 内存登记的新式条目（带 url）：复用时返回带 token 的入口——
        # 但先经 _probe_token_entry 验证 token 仍有效（回环、query 保留）
        proc = _FakeProc(hold=True)
        dsh_web._SPAWNED.append({
            "proc": proc, "port": 58641,
            "url": "http://192.168.3.10:58641/?token=AbC"})
        monkeypatch.setattr(dsh_web, "_probe_root", lambda *a: True)
        seen = []
        monkeypatch.setattr(
            dsh_web, "_probe_token_entry",
            lambda url, timeout=None: seen.append(url) or 303)
        spawned = []
        result = launch_dsh_web(cwd=None, popen_fn=_make_popen(spawned))
        assert result == {"status": "ok",
                          "url": "http://192.168.3.10:58641/"
                                 "?token=AbC&dsh_new_session=1"}
        assert spawned == []
        assert seen == ["http://127.0.0.1:58641/?token=AbC"]

    def test_stale_token_entry_dropped_then_cold_start(self, monkeypatch):
        # 登记条目进程活着、端口 401 应答，但 token 已失效（dsh 原地重启，
        # 如插件安装会话自动升级 exec）：弃用旧入口走冷启动，绝不拿失效
        # token 复用（否则浏览器落 "dsh web authentication required" 401）
        stale = _FakeProc(hold=True)
        dsh_web._SPAWNED.append({
            "proc": stale, "port": 58641,
            "url": "http://192.168.3.10:58641/?token=STALE"})
        monkeypatch.setattr(dsh_web, "_probe_root", lambda *a: True)
        seen = []
        monkeypatch.setattr(
            dsh_web, "_probe_token_entry",
            lambda url, timeout=None: seen.append(url) or 401)
        fresh = _FakeProc(payload=_DSH_BANNER_TOKEN, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([fresh]))
        assert result["status"] == "ok"
        assert seen == ["http://127.0.0.1:58641/?token=STALE"]
        assert [e["proc"] for e in dsh_web._SPAWNED] == [fresh]

    def test_spawn_success_writes_entry_state(self):
        # 新版 banner 带 token：URL 原样保留 token，内存登记与落盘登记
        # 都存改写后的带 token 局域网入口
        proc = _FakeProc(payload=_DSH_BANNER_TOKEN, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert result["url"] == ("http://192.168.3.10:58641/?token=AbC_123"
                                 "&dsh_new_session=1")
        assert dsh_web._read_entry_state() == {
            "url": "http://192.168.3.10:58641/?token=AbC_123",
            "port": 58641, "pid": proc.pid}
        assert dsh_web._SPAWNED[0]["url"] == \
            "http://192.168.3.10:58641/?token=AbC_123"


class TestProbeTokenEntry:
    """_probe_token_entry 必须看首响应（禁跳转）：有效 token 的 303
    铸 cookie，跟跳转会丢 cookie 二次 401 误判失效。"""

    @pytest.fixture()
    def auth_server(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if urllib.parse.urlsplit(self.path).query == "token=ok":
                    self.send_response(303)
                    self.send_header("Location", "/")
                    self.send_header(
                        "Set-Cookie", "dsh-auth-x=v1.sig; HttpOnly")
                else:
                    self.send_response(401)
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{srv.server_address[1]}"
        srv.shutdown()

    def test_valid_token_returns_303_not_followed(self, auth_server):
        assert dsh_web._probe_token_entry(auth_server + "/?token=ok") == 303

    def test_invalid_token_returns_401(self, auth_server):
        assert dsh_web._probe_token_entry(auth_server + "/?token=bad") == 401

    def test_connection_failure_returns_none(self):
        # 没人监听的端口：连接拒绝 → None（不抛）
        assert dsh_web._probe_token_entry("http://127.0.0.1:1/?token=ok",
                                          timeout=1.0) is None


# ===========================================================================
# _patch_privileged_methods（特权方法栅栏自愈补丁）
# ===========================================================================
# rc.6 实测的栅栏源码片段（dsh-client-connection/lib/index.js）：
_FENCE_SNIPPET = (
    "function apply(ctx, config) {\n"
    "\tconst trustedHosts = config?.trustedHosts ?? [];\n"
    "\tif (method !== void 0 && PRIVILEGED_METHODS.has(method) && "
    "!isTrustedApiRequest(request, [])) return new Response(\"forbidden\", "
    "{ status: 403 });\n"
    "}\n"
)


def _make_dsh_tree(tmp_path, fence_text):
    """搭假 dsh 安装树：<pkg>/lib/bin.js + dsh-client-connection，返回 bin 路径。"""
    pkg = tmp_path / "dsh"
    (pkg / "lib").mkdir(parents=True)
    (pkg / "lib" / "bin.js").write_text("#!/usr/bin/env node\n",
                                        encoding="utf-8")
    cc = (pkg / "node_modules" / "@deepseek-ai"
          / "dsh-client-connection" / "lib")
    cc.mkdir(parents=True)
    (cc / "index.js").write_text(fence_text, encoding="utf-8")
    return pkg / "lib" / "bin.js"


class TestPatchPrivilegedMethods:
    def test_patches_empty_trust_list_to_trusted_hosts(self, tmp_path):
        binary = _make_dsh_tree(tmp_path, _FENCE_SNIPPET)
        dsh_web._patch_privileged_methods(str(binary))
        text = ((tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                 / "dsh-client-connection" / "lib" / "index.js")
                .read_text(encoding="utf-8"))
        assert dsh_web._PATCH_FENCE_NEW in text
        assert dsh_web._PATCH_FENCE_OLD not in text

    def test_idempotent_second_call_is_noop(self, tmp_path):
        binary = _make_dsh_tree(tmp_path, _FENCE_SNIPPET)
        dsh_web._patch_privileged_methods(str(binary))
        target = (tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                  / "dsh-client-connection" / "lib" / "index.js")
        patched = target.read_text(encoding="utf-8")
        dsh_web._patch_privileged_methods(str(binary))
        assert target.read_text(encoding="utf-8") == patched

    def test_unexpected_source_skips_silently(self, tmp_path):
        # dsh 升级后代码段变了：不命中就不动文件
        binary = _make_dsh_tree(tmp_path, "const x = 1;\n")
        dsh_web._patch_privileged_methods(str(binary))
        target = (tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                  / "dsh-client-connection" / "lib" / "index.js")
        assert target.read_text(encoding="utf-8") == "const x = 1;\n"

    def test_missing_connection_package_skips_silently(self, tmp_path):
        # rc.7 起的 pnpm 布局：dsh 包下没有 node_modules/<cc>
        pkg = tmp_path / "dsh"
        (pkg / "lib").mkdir(parents=True)
        (pkg / "lib" / "bin.js").write_text("", encoding="utf-8")
        # 不抛异常即通过
        dsh_web._patch_privileged_methods(str(pkg / "lib" / "bin.js"))

    def test_launch_patches_before_spawn(self, tmp_path, monkeypatch):
        # launch_dsh_web 冷启动路径会先打栅栏补丁再拉子进程
        binary = _make_dsh_tree(tmp_path, _FENCE_SNIPPET)
        calls = []

        def fake_patch(b):
            calls.append(b)

        monkeypatch.setattr(dsh_web, "_patch_privileged_methods", fake_patch)
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: str(binary),
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert calls == [str(binary)]


# ===========================================================================
# _patch_client_uuid_polyfill（client.js crypto.randomUUID 兜底补丁）
# ===========================================================================
# rc.6 实测的 client.js 顶部片段（factory 作用域内 CommonJS 桩）：
_UUID_SNIPPET = (
    "window.__ModuleLoader__.load({\n"
    "\tid: \"@deepseek-ai/dsh-client-connection\",\n"
    "\tfactory: (require) => {\n"
    "\t\tvar module = { exports: {} };\n"
    "\t\tvar exports = module.exports;\n"
    "\t\tObject.defineProperty(exports, Symbol.toStringTag, { value: \"Module\" });\n"
    "\t\t//#region lib/types/client/connection.js\n"
    "\t\tconst CONNECTION_DEFAULTS = {}\n"
    "\t};\n"
    "});\n"
)


def _make_dsh_client_tree(tmp_path, client_text):
    """搭假 dsh 安装树：<pkg>/lib/bin.js + dsh-client-connection/client.js。"""
    pkg = tmp_path / "dsh"
    (pkg / "lib").mkdir(parents=True)
    (pkg / "lib" / "bin.js").write_text("#!/usr/bin/env node\n",
                                        encoding="utf-8")
    cc = (pkg / "node_modules" / "@deepseek-ai"
          / "dsh-client-connection" / "lib")
    cc.mkdir(parents=True)
    (cc / "client.js").write_text(client_text, encoding="utf-8")
    return pkg / "lib" / "bin.js"


class TestPatchClientUuidPolyfill:
    def test_patches_random_uuid_polyfill_into_client(self, tmp_path):
        binary = _make_dsh_client_tree(tmp_path, _UUID_SNIPPET)
        dsh_web._patch_client_uuid_polyfill(str(binary))
        text = ((tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                 / "dsh-client-connection" / "lib" / "client.js")
                .read_text(encoding="utf-8"))
        assert dsh_web._PATCH_UUID_NEW in text
        assert dsh_web._PATCH_UUID_OLD not in text

    def test_idempotent_second_call_is_noop(self, tmp_path):
        binary = _make_dsh_client_tree(tmp_path, _UUID_SNIPPET)
        dsh_web._patch_client_uuid_polyfill(str(binary))
        target = (tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                  / "dsh-client-connection" / "lib" / "client.js")
        patched = target.read_text(encoding="utf-8")
        dsh_web._patch_client_uuid_polyfill(str(binary))
        assert target.read_text(encoding="utf-8") == patched

    def test_unexpected_source_skips_silently(self, tmp_path):
        binary = _make_dsh_client_tree(tmp_path, "const x = 1;\n")
        dsh_web._patch_client_uuid_polyfill(str(binary))
        target = (tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                  / "dsh-client-connection" / "lib" / "client.js")
        assert target.read_text(encoding="utf-8") == "const x = 1;\n"

    def test_missing_connection_package_skips_silently(self, tmp_path):
        # rc.7 起的 pnpm 布局：dsh 包下没有 node_modules/<cc>
        pkg = tmp_path / "dsh"
        (pkg / "lib").mkdir(parents=True)
        (pkg / "lib" / "bin.js").write_text("", encoding="utf-8")
        # 不抛异常即通过
        dsh_web._patch_client_uuid_polyfill(str(pkg / "lib" / "bin.js"))

    def test_launch_patches_uuid_before_spawn(self, tmp_path, monkeypatch):
        # launch_dsh_web 冷启动路径会先打 UUID 补丁再拉子进程
        binary = _make_dsh_client_tree(tmp_path, _UUID_SNIPPET)
        calls = []

        def fake_patch(b):
            calls.append(b)

        monkeypatch.setattr(dsh_web, "_patch_client_uuid_polyfill", fake_patch)
        # 该树没有 index.js，真实 _patch_privileged_methods 会跳过；这里置空
        # 只聚焦验证 UUID 补丁的调用时机
        monkeypatch.setattr(dsh_web, "_patch_privileged_methods",
                            lambda b: None)
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: str(binary),
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert calls == [str(binary)]


# ===========================================================================
# _patch_settings_mirror_gate（设置镜像回环门自愈补丁）
# ===========================================================================
# rc.2 实测的 dsh-client-ui-settings/lib/client.js 片段：共享设置镜像与
# 命名空间作用域各一处 isLoopback 三目门（局域网浏览器落 "memory" 后镜像
# 恒 unavailable，设置页报 "settings are unavailable in this browser"）：
_GATE_SNIPPET = (
    "\t\t\tconst mirror = new SettingsDescribeMirror(connection.api, "
    "connection.isLoopback ? \"host\" : \"memory\");\n"
    "\t\t\tconst controller = new SettingsScopeController(connection.api, "
    "spec, this.mirror, connection.isLoopback ? \"host\" : \"memory\", "
    "this.schema);\n"
)

# 0.1.2-rc.1 起的镜像门写法：apply() 里单处、带 const 前缀（2026-09-08
# 实测，旧锚点在该版未命中导致局域网设置镜像落 memory、选模型报
# "settings are unavailable in this browser"）
_GATE_SNIPPET_RC1 = (
    "\t\tfunction apply(ctx) {\n"
    "\t\t\tconst persistence = ctx.remote.$host.isLoopback "
    "? \"host\" : \"memory\";\n"
    "\t\t\tconst mirror = new SettingsDescribeMirror(ctx, persistence);\n"
    "}\n"
)


def _make_dsh_ui_settings_tree(tmp_path, client_text):
    """搭假 dsh 安装树：<pkg>/lib/bin.js + dsh-client-ui-settings/client.js。"""
    pkg = tmp_path / "dsh"
    (pkg / "lib").mkdir(parents=True)
    (pkg / "lib" / "bin.js").write_text("#!/usr/bin/env node\n",
                                        encoding="utf-8")
    us = (pkg / "node_modules" / "@deepseek-ai"
          / "dsh-client-ui-settings" / "lib")
    us.mkdir(parents=True)
    (us / "client.js").write_text(client_text, encoding="utf-8")
    return pkg / "lib" / "bin.js"


class TestPatchSettingsMirrorGate:
    def test_patches_both_loopback_gates_to_host(self, tmp_path):
        binary = _make_dsh_ui_settings_tree(tmp_path, _GATE_SNIPPET)
        dsh_web._patch_settings_mirror_gate(str(binary))
        text = ((tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                 / "dsh-client-ui-settings" / "lib" / "client.js")
                .read_text(encoding="utf-8"))
        assert dsh_web._PATCH_GATE_OLD not in text
        # 共享镜像与命名空间作用域两处一并替换
        assert text.count(dsh_web._PATCH_GATE_NEW) == 2

    def test_idempotent_second_call_is_noop(self, tmp_path):
        binary = _make_dsh_ui_settings_tree(tmp_path, _GATE_SNIPPET)
        dsh_web._patch_settings_mirror_gate(str(binary))
        target = (tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                  / "dsh-client-ui-settings" / "lib" / "client.js")
        patched = target.read_text(encoding="utf-8")
        dsh_web._patch_settings_mirror_gate(str(binary))
        assert target.read_text(encoding="utf-8") == patched

    def test_patches_rc1_const_gate_to_host(self, tmp_path):
        # 0.1.2-rc.1 代锚点：单处 const 前缀写法也命中并强制 host
        binary = _make_dsh_ui_settings_tree(tmp_path, _GATE_SNIPPET_RC1)
        dsh_web._patch_settings_mirror_gate(str(binary))
        text = ((tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                 / "dsh-client-ui-settings" / "lib" / "client.js")
                .read_text(encoding="utf-8"))
        assert dsh_web._PATCH_GATE_OLD_RC1 not in text
        assert text.count(dsh_web._PATCH_GATE_NEW_RC1) == 1

    def test_rc1_hotfix_marker_recognized_as_patched(self, tmp_path):
        # 手工热修（rc.1 新标记）过的文件不重复改写；旧代标记同样互认幂等
        hotfixed = _GATE_SNIPPET_RC1.replace(
            dsh_web._PATCH_GATE_OLD_RC1, dsh_web._PATCH_GATE_NEW_RC1)
        binary = _make_dsh_ui_settings_tree(tmp_path, hotfixed)
        dsh_web._patch_settings_mirror_gate(str(binary))
        target = (tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                  / "dsh-client-ui-settings" / "lib" / "client.js")
        assert target.read_text(encoding="utf-8") == hotfixed

    def test_unexpected_source_skips_silently(self, tmp_path):
        # dsh 升级后代码段变了：不命中就不动文件
        binary = _make_dsh_ui_settings_tree(tmp_path, "const x = 1;\n")
        dsh_web._patch_settings_mirror_gate(str(binary))
        target = (tmp_path / "dsh" / "node_modules" / "@deepseek-ai"
                  / "dsh-client-ui-settings" / "lib" / "client.js")
        assert target.read_text(encoding="utf-8") == "const x = 1;\n"

    def test_missing_ui_settings_package_skips_silently(self, tmp_path):
        # pnpm 布局：dsh 包下没有 node_modules/dsh-client-ui-settings
        pkg = tmp_path / "dsh"
        (pkg / "lib").mkdir(parents=True)
        (pkg / "lib" / "bin.js").write_text("", encoding="utf-8")
        # 不抛异常即通过
        dsh_web._patch_settings_mirror_gate(str(pkg / "lib" / "bin.js"))

    def test_launch_patches_gate_before_spawn(self, tmp_path, monkeypatch):
        # launch_dsh_web 冷启动路径会先打镜像门补丁再拉子进程
        binary = _make_dsh_ui_settings_tree(tmp_path, _GATE_SNIPPET)
        calls = []

        def fake_patch(b):
            calls.append(b)

        monkeypatch.setattr(dsh_web, "_patch_settings_mirror_gate", fake_patch)
        # 该树没有 dsh-client-connection，真实栅栏/UUID 补丁会跳过；这里
        # 置空只聚焦验证镜像门补丁的调用时机
        monkeypatch.setattr(dsh_web, "_patch_privileged_methods",
                            lambda b: None)
        monkeypatch.setattr(dsh_web, "_patch_client_uuid_polyfill",
                            lambda b: None)
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: str(binary),
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert calls == [str(binary)]


# ===========================================================================
# _patch_remote_channel_client（web-all 聚合 client 的 remote-channel 判定）
# ===========================================================================
# web-all 聚合 client.js 里 remoteChannelRequired 的原始实现（0.3.17 实测）：
# 非回环 + 策略读取失败（hostPairingPolicy 未定）时兜底返回 true → 自装
# fetch 劫持把 /api 改写到已卸载的 /remote/* 通道（局域网 405）
_REMOTE_CHANNEL_SNIPPET = (
    "\t\tfunction remoteChannelRequired(hostname, snapshot, hostPairingPolicy) {\n"
    "\t\t\tif (isLoopbackHostname(hostname)) return false;\n"
    "\t\t\tif (snapshot.status === \"ready\") return "
    "(snapshot.value?.enabled ?? true) && "
    "(snapshot.value?.requirePairingForLan ?? true);\n"
    "\t\t\treturn hostPairingPolicy !== false;\n"
    "\t\t}\n"
)


def _make_web_all_profile(tmp_path, client_text):
    """搭假 web profile：<profile>/node_modules/@linxin666/dsh-web-all/lib/
    client.js，返回 profile 根目录。"""
    client = (tmp_path / "node_modules" / "@linxin666" / "dsh-web-all"
              / "lib")
    client.mkdir(parents=True)
    (client / "client.js").write_text(client_text, encoding="utf-8")
    return tmp_path


class TestPatchRemoteChannelClient:
    def test_patches_required_to_always_false(self, tmp_path):
        profile = _make_web_all_profile(tmp_path, _REMOTE_CHANNEL_SNIPPET)
        assert dsh_web._patch_remote_channel_client(str(profile)) is None
        text = ((tmp_path / "node_modules" / "@linxin666" / "dsh-web-all"
                 / "lib" / "client.js").read_text(encoding="utf-8"))
        assert dsh_web._PATCH_REMOTE_CHANNEL_NEW in text
        assert dsh_web._PATCH_REMOTE_CHANNEL_OLD not in text
        # 回环短路保留在最前，其余分支全部强制 false
        assert "return hostPairingPolicy !== false;" not in text

    def test_idempotent_second_call_is_noop(self, tmp_path):
        profile = _make_web_all_profile(tmp_path, _REMOTE_CHANNEL_SNIPPET)
        dsh_web._patch_remote_channel_client(str(profile))
        target = (tmp_path / "node_modules" / "@linxin666" / "dsh-web-all"
                  / "lib" / "client.js")
        patched = target.read_text(encoding="utf-8")
        dsh_web._patch_remote_channel_client(str(profile))
        assert target.read_text(encoding="utf-8") == patched

    def test_recognizes_hotfix_marker_as_patched(self, tmp_path):
        # 手工热修（同款标记文本）过的文件视为已打补丁，不重复改写
        hotfixed = _REMOTE_CHANNEL_SNIPPET.replace(
            "\t\t\tif (snapshot.status === \"ready\") return "
            "(snapshot.value?.enabled ?? true) && "
            "(snapshot.value?.requirePairingForLan ?? true);\n"
            "\t\t\treturn hostPairingPolicy !== false;\n",
            dsh_web._PATCH_REMOTE_CHANNEL_NEW + "\n")
        profile = _make_web_all_profile(tmp_path, hotfixed)
        dsh_web._patch_remote_channel_client(str(profile))
        target = (tmp_path / "node_modules" / "@linxin666" / "dsh-web-all"
                  / "lib" / "client.js")
        assert target.read_text(encoding="utf-8") == hotfixed

    def test_unexpected_source_skips_silently(self, tmp_path):
        # web-all 升级后代码段变了：不命中就不动文件
        profile = _make_web_all_profile(tmp_path, "const x = 1;\n")
        dsh_web._patch_remote_channel_client(str(profile))
        target = (tmp_path / "node_modules" / "@linxin666" / "dsh-web-all"
                  / "lib" / "client.js")
        assert target.read_text(encoding="utf-8") == "const x = 1;\n"

    def test_missing_web_all_package_skips_silently(self, tmp_path):
        # 聚合包未安装（空 profile 目录）：不抛异常即通过
        dsh_web._patch_remote_channel_client(str(tmp_path / "empty"))

    def test_default_locator_uses_home_dsh_profiles(self, monkeypatch, tmp_path):
        # 缺省定位走 ~/.dsh/profiles/<DSH_PROFILE 或 web>
        monkeypatch.setattr(dsh_web.Path, "home",
                            lambda: tmp_path)
        monkeypatch.delenv("DSH_PROFILE", raising=False)
        profile = _make_web_all_profile(
            tmp_path / ".dsh" / "profiles" / "web", _REMOTE_CHANNEL_SNIPPET)
        assert dsh_web._web_all_client_path() is not None
        dsh_web._patch_remote_channel_client()
        text = ((tmp_path / ".dsh" / "profiles" / "web" / "node_modules"
                 / "@linxin666" / "dsh-web-all" / "lib" / "client.js")
                .read_text(encoding="utf-8"))
        assert dsh_web._PATCH_REMOTE_CHANNEL_NEW in text

    def test_launch_patches_remote_channel_before_spawn(self, monkeypatch,
                                                        tmp_path):
        # launch_dsh_web 冷启动路径会先打 remote-channel 补丁再拉子进程
        calls = []
        monkeypatch.setattr(dsh_web, "_patch_remote_channel_client",
                            lambda profile_dir=None: calls.append(profile_dir))
        for name in ("_patch_privileged_methods", "_patch_client_uuid_polyfill",
                     "_patch_settings_mirror_gate"):
            monkeypatch.setattr(dsh_web, name, lambda b: None)
        proc = _FakeProc(payload=_DSH_BANNER, hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/x/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert calls == [None]  # 缺省 profile 定位（无参调用）


# ===========================================================================
# POST /api/launch/dsh 端点（内存 HTTP 服务器）
# ===========================================================================
@pytest.fixture()
def http_server(monkeypatch):
    fake = lambda cwd=None: {"status": "ok", "url": "http://dsh.example/w"}
    monkeypatch.setattr(launcher_server, "launch_dsh_web", fake)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), launcher_server.LauncherHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    thread.join(timeout=2)


def _post(url, body: bytes, headers=None):
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_endpoint_ok_with_cors_header(http_server):
    code, headers, payload = _post(http_server + "/api/launch/dsh", b"{}")
    assert code == 200
    # 入口 host 跟随客户端请求 Host：测试客户端走回环，URL 被改写为回环
    assert json.loads(payload) == {"status": "ok",
                                   "url": "http://127.0.0.1/w"}
    # DC（ESP32 origin）跨域 fetch 依赖这个头
    assert headers.get("Access-Control-Allow-Origin") == "*"


def test_endpoint_passes_cwd_through(http_server, monkeypatch):
    seen = []

    def fake(cwd=None):
        seen.append(cwd)
        return {"status": "ok", "url": "http://dsh.example/w"}

    monkeypatch.setattr(launcher_server, "launch_dsh_web", fake)
    _post(http_server + "/api/launch/dsh",
          json.dumps({"cwd": "/home/testuser/projects"}).encode())
    assert seen == ["/home/testuser/projects"]


def test_endpoint_defaults_cwd_to_projects(http_server, monkeypatch):
    # 请求不带 cwd：缺省动态推导为 Path.home()/"projects"（与
    # kimi-code-web 同目录，非硬编码串；dsh 以进程 cwd 作为新会话/
    # 工作区默认目录）
    seen = []

    def fake(cwd=None):
        seen.append(cwd)
        return {"status": "ok", "url": "http://dsh.example/w"}

    monkeypatch.setattr(launcher_server, "launch_dsh_web", fake)
    code, _headers, _payload = _post(http_server + "/api/launch/dsh", b"{}")
    assert code == 200
    assert seen == [str(Path.home() / "projects")]


def test_endpoint_rejects_non_json_with_cors(http_server):
    code, headers, payload = _post(
        http_server + "/api/launch/dsh", b"not-json")
    assert code == 400
    assert json.loads(payload)["status"] == "error"
    assert headers.get("Access-Control-Allow-Origin") == "*"


def test_endpoint_rejects_non_object_body(http_server):
    code, _headers, payload = _post(
        http_server + "/api/launch/dsh", b"[1,2]")
    assert code == 400
    assert "JSON 对象" in json.loads(payload)["error"]


def test_endpoint_rejects_non_string_cwd(http_server):
    code, _headers, payload = _post(
        http_server + "/api/launch/dsh",
        json.dumps({"cwd": 123}).encode())
    assert code == 400
    assert "cwd" in json.loads(payload)["error"]


def test_endpoint_error_from_automation_is_500(http_server, monkeypatch):
    monkeypatch.setattr(
        launcher_server, "launch_dsh_web",
        lambda cwd=None: {"status": "error", "error": "boom"})
    code, headers, payload = _post(
        http_server + "/api/launch/dsh", b"{}")
    assert code == 500
    assert json.loads(payload)["error"] == "boom"
    assert headers.get("Access-Control-Allow-Origin") == "*"


# ===========================================================================
# _entry_url_for_client（入口 host 跟随客户端请求的 Host）
# ===========================================================================
class TestEntryUrlForClient:
    URL = "http://tony007.local:58641/?token=abc123&dsh_new_session=1"

    def _call(self, host_header, lan="192.168.3.62", mdns="tony007.local"):
        return dsh_web._entry_url_for_client(
            self.URL, host_header,
            lan_ip_fn=lambda: lan, mdns_fn=lambda: mdns)

    def test_lan_ip_host_rewrites_netloc_keeps_port_path_token(self):
        # Host 头的端口是 launcher 的，剥掉后换用 URL 自己的 58641
        assert self._call("192.168.3.62:8090") == \
            "http://192.168.3.62:58641/?token=abc123&dsh_new_session=1"

    def test_mdns_host_kept(self):
        assert self._call("tony007.local:8090") == self.URL

    def test_host_matching_is_case_insensitive(self):
        assert self._call("TONY007.LOCAL:8090") == self.URL

    def test_loopback_hosts_rewritten(self):
        assert self._call("localhost:8090") == \
            "http://localhost:58641/?token=abc123&dsh_new_session=1"
        assert self._call("127.0.0.1:8090") == \
            "http://127.0.0.1:58641/?token=abc123&dsh_new_session=1"

    def test_ipv6_loopback_host_rewritten_with_brackets(self):
        assert self._call("[::1]:8090") == \
            "http://[::1]:58641/?token=abc123&dsh_new_session=1"

    def test_url_without_port_keeps_none(self):
        assert dsh_web._entry_url_for_client(
            "http://tony007.local/w", "192.168.3.62:8090",
            lan_ip_fn=lambda: "192.168.3.62",
            mdns_fn=lambda: "tony007.local") == "http://192.168.3.62/w"

    def test_unknown_domain_left_untouched(self):
        # 域名反代/伪造 Host：不改写，防 token 泄给未知主机
        assert self._call("dsh.example.com:8090") == self.URL

    def test_unknown_ip_left_untouched(self):
        # 别人的 IP（不是本机接口地址）同样不改写
        assert self._call("192.168.3.14:8090") == self.URL

    def test_missing_or_invalid_host_left_untouched(self):
        assert self._call(None) == self.URL
        assert self._call("") == self.URL
        assert self._call("[::1") == self.URL  # 方括号不闭合

    def test_strip_host_port(self):
        assert dsh_web._strip_host_port("192.168.3.62:8090") == "192.168.3.62"
        assert dsh_web._strip_host_port("tony007.local") == "tony007.local"
        assert dsh_web._strip_host_port("[::1]:8090") == "::1"
        assert dsh_web._strip_host_port("::1") == "::1"  # 裸 IPv6 无端口
        assert dsh_web._strip_host_port(None) == ""


# ===========================================================================
# _client_host_header（X-Forwarded-Host 仅回环直连采信）
# ===========================================================================
def test_client_host_header_prefers_xfh_from_loopback():
    # DD 后端转发：回环直连 + XFH → 采信 XFH（浏览器原始 Host）
    headers = {"Host": "localhost:8090",
               "X-Forwarded-Host": "192.168.3.62:8000"}
    assert launcher_server._client_host_header(
        headers, ("127.0.0.1", 5000)) == "192.168.3.62:8000"


def test_client_host_header_ignores_xfh_from_remote_client():
    # 远端客户端可伪造 XFH，采信会把 dsh token 改写泄给伪造主机名
    headers = {"Host": "192.168.3.62:8090",
               "X-Forwarded-Host": "evil.example.com"}
    assert launcher_server._client_host_header(
        headers, ("192.168.3.14", 5000)) == "192.168.3.62:8090"


def test_client_host_header_falls_back_to_host_header():
    assert launcher_server._client_host_header(
        {"Host": "tony007.local:8090"}, ("127.0.0.1", 5000)) == \
        "tony007.local:8090"


# ===========================================================================
# 端点级：入口 host 跟随请求 Host / X-Forwarded-Host
# ===========================================================================
def _pin_own_hosts(monkeypatch):
    """钉死本机地址判定，避免依赖测试机的真实 IP/mDNS。"""
    monkeypatch.setattr(dsh_web, "_lan_ip", lambda: "192.168.3.62")
    monkeypatch.setattr(dsh_web, "_mdns_hostname", lambda: "tony007.local")
    monkeypatch.setattr(
        launcher_server, "launch_dsh_web",
        lambda cwd=None: {"status": "ok",
                          "url": "http://tony007.local:58641/?token=T1"})
    # 鉴权门的本机名字判定同步钉死（launcher/auth.py 的 Host 钳制）
    monkeypatch.setattr(launch_auth, "_local_ips",
                        lambda: frozenset({"192.168.3.62"}))
    monkeypatch.setattr(launch_auth, "_hostname_variants",
                        lambda: {"localhost", "tony007", "tony007.local"})


def test_endpoint_entry_host_follows_request_host(http_server, monkeypatch):
    # 客户端用 IP 打开菜单页：入口 host 跟随该 IP（端口/token 保留）
    _pin_own_hosts(monkeypatch)
    code, _h, payload = _post(http_server + "/api/launch/dsh", b"{}",
                              headers={"Host": "192.168.3.62:8090"})
    assert code == 200
    assert json.loads(payload)["url"] == \
        "http://192.168.3.62:58641/?token=T1"


def test_endpoint_trusts_x_forwarded_host_from_loopback(http_server,
                                                        monkeypatch):
    # DD 后端转发（回环直连）带的 X-Forwarded-Host 优先于 Host 头
    _pin_own_hosts(monkeypatch)
    code, _h, payload = _post(
        http_server + "/api/launch/dsh", b"{}",
        headers={"X-Forwarded-Host": "192.168.3.62:8000"})
    assert code == 200
    assert json.loads(payload)["url"] == \
        "http://192.168.3.62:58641/?token=T1"


def test_endpoint_unknown_host_rejected_at_auth_gate(http_server,
                                                     monkeypatch):
    # Host 不是本机名字（DNS-rebinding 形态）：P0 鉴权门直接 401，
    # 令牌不随拒绝响应外泄；"未知主机不改写 URL"的兜底由
    # TestEntryUrlForClient 单元测试覆盖
    _pin_own_hosts(monkeypatch)
    code, _h, payload = _post(http_server + "/api/launch/dsh", b"{}",
                              headers={"Host": "evil.example.com:8090"})
    assert code == 401
    assert b"T1" not in payload


# ===========================================================================
# _extract_dsh_web_url（就绪 banner 行锚定的入口提取）
# ===========================================================================
# 装了 dsh-remote-web-ui（web-all 全家桶成员）后的真实输出顺序：插件
# 的 LAN 可达行先于 dsh web banner 出现（2026-09-08 实测）
_NOISY_OUTPUT = (
    "remote-web-ui: the paired Web GUI is reachable on LAN at "
    "http://192.168.3.62:58641\r\n"
    "remote-web-ui: LAN-exposed bind — pairing gates the /remote channel; "
    "direct /api stays under the harness fence + browser auth\r\n"
    "dsh web: http://127.0.0.1:58641/?token=AbC_123 "
    "(LAN: http://192.168.3.62:58641/?token=AbC_123)\r\n"
)


class TestExtractDshWebUrl:
    def test_noise_before_banner_still_gets_token_url(self):
        # 插件 URL 行先出现也不抢走提取：banner 行才是权威入口（带 token）
        assert dsh_web._extract_dsh_web_url(_NOISY_OUTPUT) == \
            "http://127.0.0.1:58641/?token=AbC_123"

    def test_old_style_banner_without_token(self):
        # 旧版 banner（无 token、带 LAN 尾注）照常提取；提取器吃的是已剥
        # ANSI 的文本（与 _spawn_and_capture 的调用一致）
        assert dsh_web._extract_dsh_web_url(kimi_web.strip_ansi(
            "\x1b[?1049hdsh web: http://127.0.0.1:58641 "
            "(LAN: http://192.168.3.57:58641)\r\n")) == \
            "http://127.0.0.1:58641"

    def test_url_without_banner_returns_none(self):
        # 只有插件噪声、没有 ready banner：绝不把噪声 URL 当入口（防垂死
        # 进程打印 URL 被误判为启动成功）
        assert dsh_web._extract_dsh_web_url(
            "remote-web-ui: reachable on LAN at http://192.168.3.62:58641\r\n"
            "Error: plugin tree failed to load\r\n") is None

    def test_empty_output_returns_none(self):
        assert dsh_web._extract_dsh_web_url("") is None

    def test_spawn_with_noisy_output_captures_token(self):
        # 端到端：带噪声的真实输出顺序下冷启动，抓到带 token 的入口
        proc = _FakeProc(payload=_NOISY_OUTPUT.encode("utf-8"), hold=True)
        result = launch_dsh_web(
            cwd=None, timeout_s=10.0,
            resolve_binary_fn=lambda: "/home/u/env/bin/dsh",
            lan_ip_fn=lambda: "192.168.3.10",
            popen_fn=_make_popen([proc]))
        assert result["status"] == "ok"
        assert result["url"] == ("http://192.168.3.10:58641/?token=AbC_123"
                                 "&dsh_new_session=1")
        # 落盘登记同样带 token（跨重启复用的 token 来源）
        assert dsh_web._read_entry_state()["url"] == \
            "http://192.168.3.10:58641/?token=AbC_123"


# ===========================================================================
# _mark_new_session（URL 追加 ?dsh_new_session=1）
# ===========================================================================
def test_mark_new_session_appends_marker_and_is_idempotent():
    """_mark_new_session 给裸 URL 追加 ?dsh_new_session=1，且幂等不重复加。"""
    # 裸 URL（带尾斜杠）→ 追加 marker
    assert dsh_web._mark_new_session(
        "http://192.168.3.10:58641/") == \
        "http://192.168.3.10:58641/?dsh_new_session=1"
    # 裸 URL（不带尾斜杠）→ 追加 marker
    assert dsh_web._mark_new_session(
        "http://192.168.3.10:58641") == \
        "http://192.168.3.10:58641?dsh_new_session=1"
    # 已含 marker → 幂等，不重复追加
    assert dsh_web._mark_new_session(
        "http://192.168.3.10:58641/?dsh_new_session=1") == \
        "http://192.168.3.10:58641/?dsh_new_session=1"
    # 已含 marker（无尾斜杠）→ 幂等
    assert dsh_web._mark_new_session(
        "http://tony007.local:58641?dsh_new_session=1") == \
        "http://tony007.local:58641?dsh_new_session=1"
    # 已有其他 query 参数 → 追加在后面
    assert dsh_web._mark_new_session(
        "http://192.168.3.10:58641/?foo=bar") == \
        "http://192.168.3.10:58641/?foo=bar&dsh_new_session=1"


def test_patch_uuid_new_contains_new_session_marker():
    """_PATCH_UUID_NEW 常量包含 dsh_new_session 清理逻辑的标记文本，
    确保 client.js 补丁注入了新会话清除代码。"""
    assert "dsh_new_session" in dsh_web._PATCH_UUID_NEW
