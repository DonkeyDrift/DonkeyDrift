import asyncio
import importlib
import io
import json
import sys
import urllib.error
from pathlib import Path

from conftest import collect_route_paths

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class _FakeRequest:
    """starlette Request 替身：_forward_launch 用到 await request.body()
    与 request.headers.get("host")（后者以 X-Forwarded-Host 传给 launcher）。"""

    def __init__(self, body: bytes = b"{}", host: str = "testserver"):
        self._body = body
        self.headers = {"host": host} if host else {}

    async def body(self):
        return self._body


def test_main_registers_launch_router():
    main = importlib.import_module("main")
    routes = collect_route_paths(main.app.routes)
    assert "/api/launch/kimi-code-web" in routes
    assert "/api/launch/dsh" in routes
    assert "/api/launch/zcode" in routes
    assert "/api/launch/zcode-remote" in routes
    assert "/api/launch/drive" in routes


def test_post_to_launcher_posts_body_and_preserves_timeout(monkeypatch):
    launch = importlib.import_module("routers.launch")
    captured = {}

    class FakeResponse:
        status = 200

        def read(self):
            return b'{"status":"ok","url":"http://x:8081/"}'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["method"] = req.get_method()
        captured["body"] = req.data
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(launch.urllib.request, "urlopen", fake_urlopen)

    status, payload = launch._post_to_launcher("/api/launch/kimi-code-web", b"{}")

    assert status == 200
    assert payload == b'{"status":"ok","url":"http://x:8081/"}'
    assert captured["url"] == launch.LAUNCHER_BASE_URL + "/api/launch/kimi-code-web"
    assert captured["method"] == "POST"
    assert captured["body"] == b"{}"
    assert captured["timeout"] == launch.FORWARD_TIMEOUT_S


def test_post_to_launcher_passthrough_launcher_business_error(monkeypatch):
    # launcher 的业务错误（400/500）同样带 JSON 体，原样透传
    launch = importlib.import_module("routers.launch")

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url, 500, "Internal Server Error", {},
            io.BytesIO(b'{"status":"error","error":"boom"}'))

    monkeypatch.setattr(launch.urllib.request, "urlopen", fake_urlopen)

    status, payload = launch._post_to_launcher("/api/launch/dsh", b"{}")
    assert status == 500
    assert payload == b'{"status":"error","error":"boom"}'


def test_forward_launch_kimi_code_web_returns_launcher_json(monkeypatch):
    launch = importlib.import_module("routers.launch")
    captured = {}

    def fake_post(path, body, timeout_s, forwarded_host=None):
        captured["path"] = path
        captured["body"] = body
        return 200, json.dumps(
            {"status": "ok", "url": "http://localhost:8081/"}).encode()

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)

    resp = asyncio.run(launch.launch_kimi_code_web(_FakeRequest()))

    assert captured["path"] == "/api/launch/kimi-code-web"
    assert captured["body"] == b"{}"
    assert resp.status_code == 200
    assert json.loads(resp.body) == {
        "status": "ok", "url": "http://localhost:8081/"}


def test_forward_launch_zcode_returns_launcher_json(monkeypatch):
    launch = importlib.import_module("routers.launch")
    captured = {}

    def fake_post(path, body, timeout_s, forwarded_host=None):
        captured["path"] = path
        captured["body"] = body
        return 200, json.dumps(
            {"status": "ok",
             "url": "http://192.0.2.10:8090/terminal?cmd=zcode"}).encode()

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)

    resp = asyncio.run(launch.launch_zcode(_FakeRequest()))

    assert captured["path"] == "/api/launch/zcode"
    assert captured["body"] == b"{}"
    assert resp.status_code == 200
    assert json.loads(resp.body) == {
        "status": "ok", "url": "http://192.0.2.10:8090/terminal?cmd=zcode"}


def test_forward_launch_zcode_remote_uses_short_timeout(monkeypatch):
    # zcode-remote 是即时唤醒动作：转发走独立的短超时，不用 125s 长超时
    launch = importlib.import_module("routers.launch")
    captured = {}

    def fake_post(path, body, timeout_s, forwarded_host=None):
        captured["path"] = path
        captured["body"] = body
        captured["timeout_s"] = timeout_s
        return 200, json.dumps(
            {"status": "ok", "running": True, "started": False}).encode()

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)

    resp = asyncio.run(launch.launch_zcode_remote(_FakeRequest()))

    assert captured["path"] == "/api/launch/zcode-remote"
    assert captured["timeout_s"] < launch.FORWARD_TIMEOUT_S
    assert resp.status_code == 200
    assert json.loads(resp.body) == {
        "status": "ok", "running": True, "started": False}


def test_forward_launch_drive_returns_launcher_json(monkeypatch):
    # launcher _launch_drive() 成功响应：status=launched，带 url/端口/warning
    launch = importlib.import_module("routers.launch")
    captured = {}

    def fake_post(path, body, timeout_s, forwarded_host=None):
        captured["path"] = path
        captured["body"] = body
        captured["timeout_s"] = timeout_s
        return 200, json.dumps(
            {"status": "launched",
             "url": "http://localhost:8000/#/drive",
             "backend_port": 8000,
             "frontend_port": 8000,
             "project": "/home/user/mycar",
             "warning": None}).encode()

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)

    resp = asyncio.run(launch.launch_drive(_FakeRequest()))

    assert captured["path"] == "/api/launch/drive"
    assert captured["body"] == b"{}"
    # 新起 Web UI 实例时等就绪耗时较长，沿用默认长超时
    assert captured["timeout_s"] == launch.FORWARD_TIMEOUT_S
    assert resp.status_code == 200
    assert json.loads(resp.body) == {
        "status": "launched",
        "url": "http://localhost:8000/#/drive",
        "backend_port": 8000,
        "frontend_port": 8000,
        "project": "/home/user/mycar",
        "warning": None}


def test_forward_launch_drive_passthrough_launcher_error(monkeypatch):
    # launcher 业务错误（如未找到 mycar 项目，500）原样透传状态码与 JSON
    launch = importlib.import_module("routers.launch")

    def fake_post(path, body, timeout_s, forwarded_host=None):
        return 500, json.dumps(
            {"status": "error",
             "error": "未找到有效的 mycar 项目（需包含 manage.py 和 myconfig.py）"}
        ).encode()

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)

    resp = asyncio.run(launch.launch_drive(_FakeRequest()))

    assert resp.status_code == 500
    assert json.loads(resp.body) == {
        "status": "error",
        "error": "未找到有效的 mycar 项目（需包含 manage.py 和 myconfig.py）"}


def test_forward_launch_drive_falls_back_to_local_when_launcher_unreachable(
    monkeypatch, tmp_path
):
    # Mac/TUI 场景无 launcher(:8090)：/drive 转发连接失败时本机直接拉起兜底
    launch = importlib.import_module("routers.launch")

    def fake_post(path, body, timeout_s, forwarded_host=None):
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)
    monkeypatch.setattr(launch, "_resolve_local_project_dir", lambda: tmp_path)

    captured = {}

    def fake_launch_drive(project_dir=None, model=None, on_event=None):
        captured["project_dir"] = project_dir
        return {"url": "http://192.0.2.10:8001/#/drive", "reused": True,
                "web_pid": 1, "car_pid": 2, "backend_port": 8001}

    monkeypatch.setattr(
        "donkeycar.management.launch_ops.launch_drive", fake_launch_drive)

    resp = asyncio.run(launch.launch_drive(_FakeRequest()))

    assert captured["project_dir"] == tmp_path
    assert resp.status_code == 200
    data = json.loads(resp.body)
    assert data["status"] == "launched"
    assert data["url"] == "http://192.0.2.10:8001/#/drive"
    assert data["backend_port"] == 8001
    assert data["project"] == str(tmp_path)


def test_forward_launch_drive_local_fallback_without_project_returns_error(
    monkeypatch
):
    # 兜底时找不到有效 mycar 项目：报错而非静默只起 Web
    launch = importlib.import_module("routers.launch")

    def fake_post(path, body, timeout_s, forwarded_host=None):
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)
    monkeypatch.setattr(launch, "_resolve_local_project_dir", lambda: None)

    resp = asyncio.run(launch.launch_drive(_FakeRequest()))

    assert resp.status_code == 500
    data = json.loads(resp.body)
    assert data["status"] == "error"
    assert "mycar" in data["error"]


def test_forward_launch_drive_local_fallback_maps_launch_error(monkeypatch,
                                                              tmp_path):
    # launch_ops 抛 LaunchError（如 web 就绪超时）：转成前端可读 error
    launch = importlib.import_module("routers.launch")
    from donkeycar.management.launch_ops import LaunchError

    def fake_post(path, body, timeout_s, forwarded_host=None):
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)
    monkeypatch.setattr(launch, "_resolve_local_project_dir", lambda: tmp_path)

    def fake_launch_drive(project_dir=None, model=None, on_event=None):
        raise LaunchError("web_timeout", "Web UI 在 60s 内未就绪")

    monkeypatch.setattr(
        "donkeycar.management.launch_ops.launch_drive", fake_launch_drive)

    resp = asyncio.run(launch.launch_drive(_FakeRequest()))

    assert resp.status_code == 500
    assert json.loads(resp.body) == {
        "status": "error", "error": "Web UI 在 60s 内未就绪"}


def test_resolve_local_project_dir_prefers_last_car_path(monkeypatch, tmp_path):
    # 优先用 Web UI 记录的 last_car_path（与前端 configPath 同源）
    launch = importlib.import_module("routers.launch")
    project = tmp_path / "mycar"
    project.mkdir()
    (project / "manage.py").write_text("")
    (project / "myconfig.py").write_text("")
    state = tmp_path / "loader.json"
    state.write_text(json.dumps({"last_car_path": str(project)}))

    monkeypatch.setattr(launch, "_LAST_CAR_PATH_FILE", state)
    monkeypatch.setattr(launch, "_KNOWN_MYCAR_DIR", tmp_path / "nope")

    assert launch._resolve_local_project_dir() == project


def test_resolve_local_project_dir_returns_none_when_no_valid_project(
    monkeypatch, tmp_path
):
    launch = importlib.import_module("routers.launch")
    monkeypatch.setattr(launch, "_LAST_CAR_PATH_FILE", tmp_path / "missing.json")
    monkeypatch.setattr(launch, "_KNOWN_MYCAR_DIR", tmp_path / "nope")

    assert launch._resolve_local_project_dir() is None


def test_forward_launch_launcher_unreachable_returns_502(monkeypatch):
    launch = importlib.import_module("routers.launch")

    def fake_post(path, body, timeout_s, forwarded_host=None):
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)

    resp = asyncio.run(launch.launch_dsh(_FakeRequest()))

    assert resp.status_code == 502
    assert json.loads(resp.body)["status"] == "error"
    assert "无法连接 launcher" in json.loads(resp.body)["error"]


def test_forward_launch_non_json_response_returns_502(monkeypatch):
    launch = importlib.import_module("routers.launch")
    monkeypatch.setattr(
        launch, "_post_to_launcher",
        lambda path, body, timeout_s, forwarded_host=None: (200, b"not-json"))

    resp = asyncio.run(launch.launch_kimi_code_web(_FakeRequest()))

    assert resp.status_code == 502
    assert json.loads(resp.body)["error"] == "launcher 返回了非 JSON 响应"


def test_post_to_launcher_sends_x_forwarded_host(monkeypatch):
    # 浏览器原始 Host 以 X-Forwarded-Host 传给 launcher（入口 URL 的 host
    # 跟随客户端实际用的地址）；为空则不加该头
    launch = importlib.import_module("routers.launch")
    captured = {}

    class FakeResponse:
        status = 200

        def read(self):
            return b'{"status":"ok"}'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=None):
        captured["headers"] = dict(req.header_items())
        return FakeResponse()

    monkeypatch.setattr(launch.urllib.request, "urlopen", fake_urlopen)

    launch._post_to_launcher("/api/launch/dsh", b"{}",
                             forwarded_host="192.168.3.62:8000")
    # urllib 把自定义头键名规范为首字母大写（"X-forwarded-host"）
    assert captured["headers"].get("X-forwarded-host") == "192.168.3.62:8000"

    launch._post_to_launcher("/api/launch/dsh", b"{}")
    assert "X-forwarded-host" not in captured["headers"]


def test_forward_launch_passes_client_host_as_x_forwarded_host(monkeypatch):
    launch = importlib.import_module("routers.launch")
    captured = {}

    def fake_post(path, body, timeout_s, forwarded_host=None):
        captured["forwarded_host"] = forwarded_host
        return 200, b'{"status":"ok","url":"http://192.168.3.62:58641/"}'

    monkeypatch.setattr(launch, "_post_to_launcher", fake_post)

    resp = asyncio.run(launch.launch_dsh(_FakeRequest(host="192.168.3.62:8000")))

    assert captured["forwarded_host"] == "192.168.3.62:8000"
    assert resp.status_code == 200
