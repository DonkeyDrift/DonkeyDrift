"""DD 前端 → launcher（:8090）的 launch 转发路由。

"打开 Kimi Code Web / DeepSeek Harness" 的自动化端点
（POST /api/launch/kimi-code-web、/api/launch/dsh）
实现在 launcher 服务（donkeycar/launcher/server.py，默认 :8090）上；
DD 前端与后端同源，相对路径 POST /api/launch/<端点名> 到达本后端，由
本路由原样转发给 launcher，浏览器侧无跨域问题。launcher 侧的 CORS 头
是为 DC（ESP32 origin 直连 :8090）准备的，与本转发路径无关。

转发时把客户端原始 Host 以 ``X-Forwarded-Host`` 带给 launcher：转发后
launcher 看到的 Host 已变成本机回环，客户端实际用的地址只能靠本后端
显式传递——launcher 据此把返回的入口 URL host 跟随到客户端可达的
地址（见 launcher dsh_web._entry_url_for_client）。

例外——``/drive`` 的本地兜底：Mac 上用 TUI（``donkey`` → 6）启动时不会
拉起 launcher，切「驾驶目标 → 模拟器」后的「重启驾驶生效」转发必然 502。
故 ``/drive`` 转发失败（launcher 不可达）时回退到
``donkeycar.management.launch_ops.launch_drive`` 在本机直接拉起
Web（复用当前实例）+ 车端，行为与 launcher 侧一致；launcher 在跑的
部署机不受影响（转发成功即不回退）。
"""

import asyncio
import json
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

router = APIRouter()

# launcher 服务地址（donkeycar/launcher，与后端同机运行）
LAUNCHER_BASE_URL = "http://localhost:8090"
# kimi 冷启动可达数十秒，launcher 端整体超时 120s，转发超时留足余量
FORWARD_TIMEOUT_S = 125.0

# 本地兜底的项目目录来源：
# 1) Web UI 记录的「上次加载的 mycar 项目」（routers/config.py 写，与前端
#    configPath 同源）——切模拟器时写 sim 配置的项目就是它；
# 2) launcher 约定的 ~/projects/mycar。
_LAST_CAR_PATH_FILE = Path.home() / ".donkeycar_web_loader.json"
_KNOWN_MYCAR_DIR = Path.home() / "projects" / "mycar"


def _post_to_launcher(
    path: str, body: bytes, timeout_s: float = FORWARD_TIMEOUT_S,
    forwarded_host: str | None = None,
) -> tuple[int, bytes]:
    """同步转发 POST 到 launcher，返回 (HTTP 状态码, 响应体)。

    ``forwarded_host``（浏览器访问本后端的原始 Host）非空时加
    ``X-Forwarded-Host`` 头：launcher 用它把入口 URL 的 host 跟随到
    客户端实际用的地址（转发后 launcher 看到的 Host 已是回环地址，
    客户端可达地址只能靠本后端显式传递）。
    """
    headers = {"Content-Type": "application/json"} if body else {}
    if forwarded_host:
        headers["X-Forwarded-Host"] = forwarded_host
    req = urllib.request.Request(
        f"{LAUNCHER_BASE_URL}{path}",
        data=body if body else None,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        # launcher 的业务错误（400/500）同样带 JSON 体，原样透传
        return e.code, e.read()


@router.post("/kimi-code-web")
async def launch_kimi_code_web(request: Request):
    """转发 POST /api/launch/kimi-code-web 到 launcher 并回传其 JSON 响应。"""
    return await _forward_launch(request, "/api/launch/kimi-code-web")


@router.post("/dsh")
async def launch_dsh(request: Request):
    """转发 POST /api/launch/dsh（DeepSeek Harness）到 launcher 并回传其 JSON 响应。"""
    return await _forward_launch(request, "/api/launch/dsh")


@router.post("/zcode")
async def launch_zcode(request: Request):
    """转发 POST /api/launch/zcode（ZCode TUI）到 launcher 并回传其 JSON 响应。"""
    return await _forward_launch(request, "/api/launch/zcode")


@router.post("/zcode-remote")
async def launch_zcode_remote(request: Request):
    """转发 POST /api/launch/zcode-remote（唤醒 Z Code 桌面端）到 launcher。

    唤醒是即时动作（进程在跑直接 ok，不在则后台拉起），不走 launch 类
    端点的 125s 长超时，前端 fire-and-forget 调用。"""
    return await _forward_launch(request, "/api/launch/zcode-remote", timeout_s=10.0)


def _resolve_local_project_dir():
    """本地兜底所需的 mycar 项目目录（无效时返回 None）。

    优先级：Web UI 上次加载的项目 > ``~/projects/mycar``；用 tui 同一套
    判定（manage.py + config.py/myconfig.py）。
    """
    from donkeycar.management.tui import _is_valid_project_dir

    candidates = []
    try:
        last = json.loads(_LAST_CAR_PATH_FILE.read_text(encoding="utf-8")) \
            .get("last_car_path")
        if isinstance(last, str) and last:
            candidates.append(Path(os.path.expanduser(last)))
    except (OSError, ValueError):
        pass
    candidates.append(_KNOWN_MYCAR_DIR)
    for candidate in candidates:
        if _is_valid_project_dir(candidate):
            return candidate
    return None


async def _local_launch_drive() -> JSONResponse:
    """本地兜底：直接在本机拉起 drive 栈（launcher 不可达时）。

    复用 ``donkeycar.management.launch_ops.launch_drive``——与 launcher
    同一套序列（孤儿清扫 → 复用存活 Web 实例 → 起车进程）。响应字段对齐
    前端 ``RestartDrivingResult``：成功 ``status=launched``，失败
    ``status=error``。
    """
    from donkeycar.management import launch_ops
    from donkeycar.management.launch_ops import LaunchError

    project_dir = _resolve_local_project_dir()
    if project_dir is None:
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "error": "无法连接 launcher，且未找到有效的 mycar 项目"
                         "（需含 manage.py/myconfig.py），无法本地启动驾驶",
            },
        )
    try:
        result = await asyncio.to_thread(
            launch_ops.launch_drive, project_dir=project_dir)
    except LaunchError as e:
        logger.error("本地兜底启动 drive 失败: %s", e.message)
        return JSONResponse(status_code=500,
                            content={"status": "error", "error": e.message})
    except Exception as e:  # noqa: BLE001 - 兜底路径，异常转前端可读错误
        logger.exception("本地兜底启动 drive 异常")
        return JSONResponse(
            status_code=500,
            content={"status": "error", "error": f"本地启动驾驶失败: {e}"},
        )
    return JSONResponse(status_code=200, content={
        "status": "launched",
        "url": result.get("url"),
        "backend_port": result.get("backend_port"),
        "project": str(project_dir),
        "warning": None,
    })


@router.post("/drive")
async def launch_drive(request: Request):
    """转发 POST /api/launch/drive（启动/重启驾驶会话）到 launcher 并回传其 JSON 响应。

    launcher 侧 _launch_drive() 先杀旧 manage.py drive 进程（重读 myconfig.py）
    再复用/新起 Web UI 实例；新起实例时等就绪可能耗时较长，沿用默认长超时。
    launcher 不可达（Mac/TUI 场景无 :8090）时回退到本机直接拉起（见模块 docstring）。"""
    return await _forward_launch(
        request, "/api/launch/drive", fallback=_local_launch_drive)


async def _forward_launch(
    request: Request, launcher_path: str, timeout_s: float = FORWARD_TIMEOUT_S,
    fallback=None,
) -> JSONResponse:
    """把 DD 前端的 launch 请求原样转发给 launcher 并回传其 JSON 响应。

    客户端原始 Host 以 ``X-Forwarded-Host`` 传给 launcher（入口 URL 的
    host 跟随客户端实际用的地址，见模块 docstring）。

    ``fallback``（可选 async 无参可调用）仅在 launcher **不可达**（连接
    失败/超时）时调用；launcher 返回的业务错误（4xx/5xx JSON）照原样透传。
    """
    body = await request.body()
    try:
        status, payload = await asyncio.to_thread(
            _post_to_launcher, launcher_path, body, timeout_s,
            request.headers.get("host"),
        )
    except Exception as e:
        if fallback is not None:
            logger.warning("转发 launcher %s 失败（%s），改用本地兜底",
                           launcher_path, e)
            return await fallback()
        logger.error("转发 launcher %s 失败: %s", launcher_path, e)
        return JSONResponse(
            status_code=502,
            content={
                "status": "error",
                "error": f"无法连接 launcher（{LAUNCHER_BASE_URL}），"
                         "请确认 Donkey 菜单页服务已启动",
            },
        )
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JSONResponse(
            status_code=502,
            content={"status": "error", "error": "launcher 返回了非 JSON 响应"},
        )
    return JSONResponse(status_code=status, content=data)
