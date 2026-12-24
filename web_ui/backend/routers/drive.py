"""
Drive API Router - 实车驾驶控制、摄像头回传、参数管理
"""
import os
import io
import asyncio
import time
import json
import logging
import uuid
from collections import deque
from pathlib import Path
from typing import Optional, List, Dict, Literal, Any, Callable
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import auth as web_auth
from drift_engine import drift_engine

logger = logging.getLogger(__name__)

router = APIRouter()

# 驾驶客户端停发超过该秒数即释放驾驶权（页面隐藏/关闭后不再独占）
DRIVER_RELEASE_TIMEOUT = 2.0

# ------------------------------------------------------------------
# 全局状态
# ------------------------------------------------------------------
class DriveState:
    """车端全局状态缓存，所有客户端共享"""

    def __init__(self):
        # 控制量（客户端 -> 车端）
        self.angle: float = 0.0
        self.throttle: float = 0.0
        self.drive_mode: str = "user"
        self.recording: bool = False
        self.buttons: Dict[str, bool] = {}

        # 车端状态（车端 -> 客户端）
        self.num_records: int = 0
        self.last_frame_timestamp: float = 0.0
        self.last_frame: Optional[bytes] = None  # JPEG 二进制帧缓存
        self.frame_timestamps = deque(maxlen=120)

        # 心跳
        self.car_last_seen: Optional[datetime] = None

        # 车端上报的模拟器连接状态（遥测 sim_connected 字段）。
        # 恢复 worker 据此判断是否真的需要重连，避免把健康连接杀掉。
        self.car_sim_connected: Optional[bool] = None
        self.car_sim_seen_at: float = 0.0

        # 车端槽位易主记录：新车端连接顶掉旧连接时打点，
        # 短窗口内多次易主 = 多个 drive 进程互踢的连接风暴指纹
        self.car_takeover_times = deque(maxlen=64)

        # WebRTC 信令状态
        self.webrtc_session: Optional[dict] = None
        self.webrtc_stats = {
            "source_fps": 0.0,
            "arrival_gap_p50_ms": None,
            "arrival_gap_p95_ms": None,
            "frame_width": None,
            "frame_height": None,
            "declared_fps": None,
            "encoder": {},
            "sent_fps": 0.0,
            "browser_fps": 0.0,
            "browser_p95_frame_interval_ms": 0.0,
            "inbound_fps": 0.0,
            "frames_dropped": 0,
            "jitter_ms": 0.0,
            "jitter_buffer_delay_ms": 0.0,
            "disconnect_count": 0,
            "stale_frames": 0,
            "pts_bumps": 0,
            "peer_connection_state": None,
            "ice_connection_state": None,
            "ice_gathering_state": None,
            "local_description_error": None,
            "answer_error": None,
            "local_description_elapsed_ms": None,
            "answer_sent_elapsed_ms": None,
            "local_candidates_sent": 0,
            "offer_to_answer_elapsed_ms": None,
            "last_offer_at": None,
            "last_answer_at": None,
            "last_client_ice_at": None,
            "last_car_ice_at": None,
            "clock_offset_ms": None,
            "clock_rtt_ms": None,
            "e2e_latency_p50_ms": 0.0,
            "e2e_latency_p95_ms": 0.0,
            "e2e_latency_max_ms": 0.0,
            "e2e_samples": 0,
            "e2e_present_p50_ms": 0.0,
            "e2e_present_p95_ms": 0.0,
            "e2e_display_p50_ms": 0.0,
            "e2e_display_p95_ms": 0.0,
            "callback_late_p95_ms": 0.0,
            "vsync_quantum_p95_ms": 0.0,
            "degraded": False,
        }

        # 连接管理
        self.car_ws: Optional[WebSocket] = None
        self.client_ws: Dict[str, WebSocket] = {}

        # 多客户端驾驶仲裁：同一时刻唯一「驾驶客户端」（driver）。
        # 挂机的后台页签会持续 60Hz 发 0，若无仲裁会把正在驾驶页签的
        # 键盘/摇杆输入几乎全部覆盖——车端表现为「输入有显示但车不动」。
        # driver 断开或停发超时（DRIVER_RELEASE_TIMEOUT）后释放身份。
        self.driver_client_id: Optional[str] = None
        self.driver_last_seen: float = 0.0

        # 最近一次向客户端广播的 car_state 三元组快照：
        # 客户端 60Hz 控制循环会持续命中控制分支，回声广播仅在值变化时发出，
        # 避免值未变的 car_state 以 60Hz 洪泛所有客户端。
        self.last_car_state_echo: Optional[tuple] = None

        # 遥测进程内挂钩（第三视角漂移引擎等订阅方，广播前同步调用）
        self.telemetry_hooks: List[Callable[[dict], None]] = []

        # issue #003 热加载：request_id -> asyncio.Future（等待车端 model_loaded ACK）
        self.pending_model_loads: Dict[str, asyncio.Future] = {}
        self.current_model: Optional[str] = None

        # 模拟器自动恢复任务
        self.sim_recovery_task: Optional[asyncio.Task] = None
        self.sim_recovery_interval: float = float(
            os.environ.get("SIM_RECOVERY_INTERVAL", "5.0")
        )

    def note_telemetry_sim_state(self, msg: dict) -> None:
        """从车端遥测消息提取模拟器连接状态。"""
        if msg.get("sim_connected") is not None:
            self.car_sim_connected = bool(msg["sim_connected"])
            self.car_sim_seen_at = time.time()

    def should_skip_sim_recovery(self) -> bool:
        """恢复 worker 是否应跳过本轮重连：模拟器确认在线且状态新鲜。

        遥测丢失超过 3 个恢复周期视为状态过期，回到「未知」档照常发
        重连命令——此时车端可能已换进程，旧状态不可信。
        """
        fresh = (
            self.car_sim_connected is not None
            and time.time() - self.car_sim_seen_at < self.sim_recovery_interval * 3
        )
        return bool(fresh and self.car_sim_connected)

    async def broadcast_to_clients(self, data: dict):
        """向所有已连接的客户端广播消息，失败时关闭并清理失效连接。"""
        payload = json.dumps(data)
        dead: List[str] = []
        for client_id, ws in list(self.client_ws.items()):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(client_id)
                try:
                    await ws.close()
                except Exception:
                    pass
        for client_id in dead:
            self.client_ws.pop(client_id, None)

    async def send_to_client(self, client_id: str, data: dict):
        """向指定浏览器客户端发送信令。"""
        ws = self.client_ws.get(client_id)
        if ws is None:
            return False
        try:
            await ws.send_text(json.dumps(data))
            return True
        except Exception:
            self.client_ws.pop(client_id, None)
            return False

    async def send_to_car(self, data: dict):
        """向车端发送控制指令"""
        if self.car_ws is None:
            return False
        try:
            await self.car_ws.send_text(json.dumps(data))
            return True
        except Exception:
            self.car_ws = None
            return False

    async def _sim_recovery_worker(self):
        """周期性向车端发送重连模拟器请求。

        仅在车端遥测确认模拟器离线（或状态未知且已过期）时才发送：
        重连命令会让车端重建模拟器连接，健康连接被反复杀掉曾导致
        车端永久掉线（dgym update 线程卡死在 observe() 自旋后不再自愈）。
        """
        while True:
            try:
                await asyncio.sleep(self.sim_recovery_interval)
            except asyncio.CancelledError:
                break

            if self.car_ws is None:
                logger.debug("恢复任务：车端不在线，跳过本次重连")
                continue

            # 遥测确认模拟器已连接（且信息新鲜）时跳过本次重连
            if self.should_skip_sim_recovery():
                logger.debug("恢复任务：模拟器已连接，跳过本次重连")
                continue

            try:
                await self.car_ws.send_text(
                    json.dumps({"type": "reconnect_simulator"})
                )
                logger.debug("恢复任务：已发送 reconnect_simulator 到车端")
            except Exception as e:
                logger.warning(f"恢复任务：发送重连命令失败: {e}")
                self.car_ws = None

    def start_sim_recovery(self):
        """启动模拟器自动恢复任务。"""
        if self.sim_recovery_task is None or self.sim_recovery_task.done():
            self.sim_recovery_task = asyncio.create_task(self._sim_recovery_worker())
            logger.info("模拟器自动恢复任务已启动")

    def stop_sim_recovery(self):
        """停止模拟器自动恢复任务。"""
        if self.sim_recovery_task and not self.sim_recovery_task.done():
            self.sim_recovery_task.cancel()
            self.sim_recovery_task = None
            logger.info("模拟器自动恢复任务已停止")

    def car_online(self) -> bool:
        """车端是否在线（心跳超时 5 秒视为离线）"""
        if self.car_last_seen is None:
            return False
        return datetime.now() - self.car_last_seen < timedelta(seconds=5)

    def car_takeovers_in(self, window_sec: float = 10.0) -> int:
        """最近 window_sec 秒内车端槽位易主次数。"""
        now = time.time()
        return sum(1 for ts in self.car_takeover_times if now - ts <= window_sec)

    def video_fps(self) -> int:
        """根据最近帧时间戳估算视频 FPS。"""
        if len(self.frame_timestamps) < 2:
            return 0
        elapsed = self.frame_timestamps[-1] - self.frame_timestamps[0]
        if elapsed <= 0:
            return 0
        return round((len(self.frame_timestamps) - 1) / elapsed)

    def apply_car_webrtc_stats(self, data: dict):
        """应用车端上报的 WebRTC 视频统计。"""
        session = self.webrtc_session
        if not session or data.get("session_id") != session.get("session_id"):
            return
        for key in (
            "source_fps",
            "arrival_gap_p50_ms",
            "arrival_gap_p95_ms",
            "frame_width",
            "frame_height",
            "declared_fps",
            "encoder",
            "push_total",
            "push_dedup_skipped",
            "push_appended",
            "past_dedup1",
            "past_resize",
            "recent_gaps_ms",
            "ts_tail_age_ms",
            "deque_len",
            "deque_span_ms",
            "deque_tail3",
            "send_loop",
            "sent_fps",
            "stale_frames",
            "pts_bumps",
            "peer_connection_state",
            "ice_connection_state",
            "ice_gathering_state",
            "local_description_error",
            "answer_error",
            "local_description_elapsed_ms",
            "answer_sent_elapsed_ms",
            "local_candidates_sent",
            "clock_offset_ms",
            "clock_rtt_ms",
        ):
            if key in data:
                self.webrtc_stats[key] = data[key]


drive_state = DriveState()


# ------------------------------------------------------------------
# Pydantic 模型
# ------------------------------------------------------------------
class DriveParams(BaseModel):
    pid: Dict[str, float]
    recenterRate: float
    steerRate: float
    accelRate: float
    brakeRate: float


class SaveParamsRequest(BaseModel):
    params: DriveParams


class WebRtcSessionRequest(BaseModel):
    client_id: str


class WebRtcSessionDescription(BaseModel):
    session_id: str
    sdp: str
    type: Literal["offer", "answer"]


class WebRtcIceRequest(BaseModel):
    session_id: str
    source: Literal["client", "car"]
    candidate: Dict[str, Any]


class WebRtcBrowserStatsRequest(BaseModel):
    session_id: str
    browser_fps: float
    browser_p95_frame_interval_ms: float
    inbound_fps: Optional[float] = None
    frames_dropped: Optional[int] = None
    jitter_ms: Optional[float] = None
    jitter_buffer_delay_ms: Optional[float] = None
    # 真实端到端时延（rVFC captureTime → expectedDisplayTime，浏览器本地钟差自洽）
    e2e_latency_p50_ms: Optional[float] = None
    e2e_latency_p95_ms: Optional[float] = None
    e2e_samples: Optional[int] = None
    # 诊断口径：同一印章样本在三个时间锚点上的时延拆解，定位尾部来源
    # （now=回调执行时刻；present=合成提交时刻；display=预期可见时刻）
    e2e_latency_max_ms: Optional[float] = None
    e2e_present_p50_ms: Optional[float] = None
    e2e_present_p95_ms: Optional[float] = None
    e2e_display_p50_ms: Optional[float] = None
    e2e_display_p95_ms: Optional[float] = None
    # 回调迟滞（rVFC 回调执行 − 合成提交）与合成→可见 vsync 量子的 p95
    callback_late_p95_ms: Optional[float] = None
    vsync_quantum_p95_ms: Optional[float] = None


# ------------------------------------------------------------------
# 参数持久化
# ------------------------------------------------------------------
def _get_config_dir() -> Path:
    # 优先使用环境变量 DONKEY_CAR_DIR，其次 ~/mycar（向后兼容），最后回退到 backend/data/
    car_dir = os.environ.get("DONKEY_CAR_DIR", "").strip()
    if car_dir:
        config_dir = Path(os.path.expanduser(car_dir))
    else:
        legacy_dir = Path(os.path.expanduser("~/mycar/"))
        if legacy_dir.exists():
            config_dir = legacy_dir
        else:
            config_dir = Path(__file__).resolve().parent.parent / "data"
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir


def _get_params_path() -> Path:
    return _get_config_dir() / "drive_params.json"


def _get_selected_model_path() -> Path:
    return _get_config_dir() / "selected_model.json"


DEFAULT_PARAMS = {
    "pid": {"kp": 0.8, "ki": 0.0, "kd": 0.05},
    "recenterRate": 0.35,
    "steerRate": 1.2,
    "accelRate": 1.0,
    "brakeRate": 1.2,
}


# ------------------------------------------------------------------
# 参数 HTTP 接口
# ------------------------------------------------------------------
@router.get("/params")
async def get_params():
    """加载驾驶参数，文件不存在则返回默认值"""
    path = _get_params_path()
    if not path.exists():
        return {"success": True, "params": DEFAULT_PARAMS, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {"success": True, "params": data.get("params", DEFAULT_PARAMS), "timestamp": data.get("timestamp")}
    except Exception as e:
        logger.warning(f"加载参数失败，回退默认值: {e}")
        return {"success": True, "params": DEFAULT_PARAMS, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}


@router.post("/params")
async def save_params(request: SaveParamsRequest):
    """保存驾驶参数到磁盘"""
    path = _get_params_path()
    try:
        data = {
            "version": "2.0",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "params": request.params.dict(),
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return {"success": True, "message": "Parameters saved", "timestamp": data["timestamp"]}
    except Exception as e:
        logger.error(f"保存参数失败: {e}")
        raise HTTPException(status_code=500, detail=f"Save failed: {e}")


class LoadModelRequest(BaseModel):
    model_path: str
    working_dir: Optional[str] = None


# 车端热加载 ACK 等待上限（秒）：TFLite/TF 载入通常 <1s，留足余量。
HOT_LOAD_TIMEOUT_S = float(os.environ.get("DRIVE_MODEL_HOT_LOAD_TIMEOUT", "30"))


def _model_type_for_path(model_path: str) -> Optional[str]:
    """按扩展名推导车端热加载用的 model_type；None 时交给车端 myconfig 默认。"""
    suffix = Path(model_path).suffix.lower()
    if suffix == ".tflite":
        return "tflite_linear"
    if suffix == ".trt":
        return "tensorrt_linear"
    if suffix == ".aidem":
        # AIMO 转出的 QNN context binary（NPU），行为克隆 linear 结构
        return "aidlite_linear"
    if suffix == ".ckpt":
        # PyTorch 训练产物（CPU 推理，无 TF 依赖）
        return "torch_linear"
    return None


def _validate_model_path(model_path: str) -> str:
    """模型路径安全校验：必须是位于 models 目录内的相对路径，禁止目录穿越。"""
    if not model_path or not isinstance(model_path, str):
        raise HTTPException(status_code=400, detail="model_path 无效")
    if os.path.isabs(model_path):
        raise HTTPException(status_code=400, detail="model_path 必须是相对路径")
    parts = [p for p in Path(model_path).parts if p not in ("", ".")]
    if not parts or ".." in parts:
        raise HTTPException(status_code=400, detail="model_path 非法")
    if parts[0] != "models":
        raise HTTPException(status_code=400, detail="model_path 必须位于 models 目录内")
    return model_path


@router.post("/load_model")
async def load_model(request: LoadModelRequest):
    """选择模型：持久化选择，并请车端运行期热加载（无需重启）。

    车端常驻 PilotHolder（complete.py）可在运行期原子替换推理模型；本端点
    经 WebSocket 下发 load_model 并等待车端的 model_loaded ACK。车端离线或
    版本过旧（迟迟无 ACK）时回退为「已记录，需重启车端后生效」提示。
    """
    model_path = _validate_model_path(request.model_path)

    try:
        _get_selected_model_path().write_text(
            json.dumps(
                {
                    "model_path": model_path,
                    "working_dir": request.working_dir,
                    "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception as e:
        logger.error(f"持久化所选模型失败: {e}")
        raise HTTPException(status_code=500, detail=f"持久化所选模型失败: {e}")

    if not drive_state.car_online():
        return {
            "success": True,
            "loading": False,
            "restart_required": True,
            "message": "车端未连接：模型已记录，车端下次启动生效",
        }

    request_id = uuid.uuid4().hex
    future: asyncio.Future = asyncio.get_running_loop().create_future()
    drive_state.pending_model_loads[request_id] = future
    sent = await drive_state.send_to_car({
        "type": "load_model",
        "request_id": request_id,
        "model_path": model_path,
        "model_type": _model_type_for_path(model_path),
    })
    if not sent:
        drive_state.pending_model_loads.pop(request_id, None)
        return {
            "success": True,
            "loading": False,
            "restart_required": True,
            "message": "指令下发失败：模型已记录，请重启车端后生效",
        }

    try:
        result = await asyncio.wait_for(future, timeout=HOT_LOAD_TIMEOUT_S)
    except asyncio.TimeoutError:
        logger.warning(f"车端热加载模型超时（request_id={request_id}）")
        return {
            "success": True,
            "loading": False,
            "restart_required": True,
            "message": "车端热加载超时（可能为旧版车端）：模型已记录，请重启车端后生效",
        }
    finally:
        drive_state.pending_model_loads.pop(request_id, None)

    if result.get("success"):
        drive_state.current_model = model_path
        return {
            "success": True,
            "loading": False,
            "restart_required": False,
            "model": model_path,
            "message": "模型已热加载，切换到全自动即可推理",
        }
    return {
        "success": False,
        "loading": False,
        "restart_required": False,
        "message": result.get("error") or "车端热加载失败",
    }


@router.post("/reset_car")
async def reset_car():
    """就近复位模拟器小车：转发 reset_car 命令给车端（dgym 发 reset_to_nearest）。

    复位是人工兜底指令，fire-and-forget 下发（与自动恢复的重连命令同级，
    无需 ACK）。车端离线返回 503，前端据此置灰按钮并提示。
    """
    if not drive_state.car_online():
        raise HTTPException(status_code=503, detail="车端未连接")

    sent = await drive_state.send_to_car({"type": "reset_car"})
    if not sent:
        raise HTTPException(status_code=502, detail="指令下发失败")
    return {"success": True}


# ------------------------------------------------------------------
# WebRTC 信令接口
# ------------------------------------------------------------------
def _require_webrtc_session(session_id: str) -> dict:
    session = drive_state.webrtc_session
    if not session or session.get("session_id") != session_id:
        raise HTTPException(status_code=404, detail="WebRTC 会话不存在或已过期")
    return session


@router.post("/webrtc/session")
async def create_webrtc_session(request: WebRtcSessionRequest):
    """创建单客户端 WebRTC 视频会话。"""
    if not drive_state.car_online():
        raise HTTPException(status_code=400, detail="车端未连接，无法创建 WebRTC 会话")

    session_id = str(uuid.uuid4())
    drive_state.webrtc_session = {
        "session_id": session_id,
        "client_id": request.client_id,
        "created_at": time.time(),
    }
    drive_state.webrtc_stats.update({
        "source_fps": 0.0,
        "sent_fps": 0.0,
        "browser_fps": 0.0,
        "browser_p95_frame_interval_ms": 0.0,
        "disconnect_count": 0,
        "stale_frames": 0,
        "pts_bumps": 0,
        "peer_connection_state": None,
        "ice_connection_state": None,
        "ice_gathering_state": None,
        "local_description_error": None,
        "answer_error": None,
        "local_description_elapsed_ms": None,
        "answer_sent_elapsed_ms": None,
        "local_candidates_sent": 0,
        "offer_to_answer_elapsed_ms": None,
        "last_offer_at": None,
        "last_answer_at": None,
        "last_client_ice_at": None,
        "last_car_ice_at": None,
        "clock_offset_ms": None,
        "clock_rtt_ms": None,
        "e2e_latency_p50_ms": 0.0,
        "e2e_latency_p95_ms": 0.0,
        "e2e_latency_max_ms": 0.0,
        "e2e_samples": 0,
        "e2e_present_p50_ms": 0.0,
        "e2e_present_p95_ms": 0.0,
        "e2e_display_p50_ms": 0.0,
        "e2e_display_p95_ms": 0.0,
        "callback_late_p95_ms": 0.0,
        "vsync_quantum_p95_ms": 0.0,
        "degraded": False,
    })
    return {"success": True, "session_id": session_id, "single_client": True}


@router.post("/webrtc/offer")
async def send_webrtc_offer(request: WebRtcSessionDescription):
    """浏览器 offer 转发给车端。"""
    _require_webrtc_session(request.session_id)
    drive_state.webrtc_stats["last_offer_at"] = time.time()
    ok = await drive_state.send_to_car({
        "type": "webrtc_signal",
        "signal_type": "offer",
        "session_id": request.session_id,
        "sdp": request.sdp,
        "description_type": request.type,
    })
    if not ok:
        raise HTTPException(status_code=500, detail="发送 WebRTC offer 到车端失败")
    return {"success": True}


@router.post("/webrtc/answer")
async def send_webrtc_answer(request: WebRtcSessionDescription):
    """车端 answer 转发给浏览器。"""
    session = _require_webrtc_session(request.session_id)
    drive_state.webrtc_stats["last_answer_at"] = time.time()
    last_offer_at = drive_state.webrtc_stats.get("last_offer_at")
    if last_offer_at is not None:
        drive_state.webrtc_stats["offer_to_answer_elapsed_ms"] = (
            drive_state.webrtc_stats["last_answer_at"] - last_offer_at
        ) * 1000.0
    await drive_state.send_to_client(session["client_id"], {
        "type": "webrtc_signal",
        "signal_type": "answer",
        "session_id": request.session_id,
        "sdp": request.sdp,
        "description_type": request.type,
    })
    return {"success": True}


@router.post("/webrtc/ice")
async def send_webrtc_ice(request: WebRtcIceRequest):
    """按来源转发 ICE candidate。"""
    session = _require_webrtc_session(request.session_id)
    payload = {
        "type": "webrtc_signal",
        "signal_type": "ice",
        "session_id": request.session_id,
        "candidate": request.candidate,
    }
    if request.source == "client":
        drive_state.webrtc_stats["last_client_ice_at"] = time.time()
        ok = await drive_state.send_to_car(payload)
        if not ok:
            raise HTTPException(status_code=500, detail="发送 ICE candidate 到车端失败")
    else:
        drive_state.webrtc_stats["last_car_ice_at"] = time.time()
        await drive_state.send_to_client(session["client_id"], payload)
    return {"success": True}


@router.post("/webrtc/browser-stats")
async def update_webrtc_browser_stats(request: WebRtcBrowserStatsRequest):
    """接收浏览器端真实渲染 FPS 与 P95 帧间隔。"""
    _require_webrtc_session(request.session_id)
    drive_state.webrtc_stats["browser_fps"] = request.browser_fps
    drive_state.webrtc_stats["browser_p95_frame_interval_ms"] = request.browser_p95_frame_interval_ms
    for key in ("inbound_fps", "frames_dropped", "jitter_ms", "jitter_buffer_delay_ms",
                "e2e_latency_p50_ms", "e2e_latency_p95_ms", "e2e_samples",
                "e2e_latency_max_ms", "e2e_present_p50_ms", "e2e_present_p95_ms",
                "e2e_display_p50_ms", "e2e_display_p95_ms",
                "callback_late_p95_ms", "vsync_quantum_p95_ms"):
        value = getattr(request, key)
        if value is not None:
            drive_state.webrtc_stats[key] = value
    return {"success": True}


@router.get("/time")
async def server_time():
    """时钟同步基准：车端/探针 NTP 式采样本端点估算时钟偏移。"""
    return {"server_time": time.time()}


@router.get("/webrtc/stats")
async def webrtc_stats():
    """返回 WebRTC 视频链路统计。"""
    session = drive_state.webrtc_session
    return {
        "active": session is not None,
        "session_id": session.get("session_id") if session else None,
        "webrtc_available": True,
        "source_fps": drive_state.webrtc_stats["source_fps"],
        "arrival_gap_p50_ms": drive_state.webrtc_stats.get("arrival_gap_p50_ms"),
        "arrival_gap_p95_ms": drive_state.webrtc_stats.get("arrival_gap_p95_ms"),
        "frame_width": drive_state.webrtc_stats.get("frame_width"),
        "frame_height": drive_state.webrtc_stats.get("frame_height"),
        "declared_fps": drive_state.webrtc_stats.get("declared_fps"),
        "encoder": drive_state.webrtc_stats.get("encoder") or {},
        "send_loop": drive_state.webrtc_stats.get("send_loop"),
        "push_total": drive_state.webrtc_stats.get("push_total"),
        "push_dedup_skipped": drive_state.webrtc_stats.get("push_dedup_skipped"),
        "push_appended": drive_state.webrtc_stats.get("push_appended"),
        "past_dedup1": drive_state.webrtc_stats.get("past_dedup1"),
        "past_resize": drive_state.webrtc_stats.get("past_resize"),
        "recent_gaps_ms": drive_state.webrtc_stats.get("recent_gaps_ms"),
        "ts_tail_age_ms": drive_state.webrtc_stats.get("ts_tail_age_ms"),
        "deque_len": drive_state.webrtc_stats.get("deque_len"),
        "deque_span_ms": drive_state.webrtc_stats.get("deque_span_ms"),
        "deque_tail3": drive_state.webrtc_stats.get("deque_tail3"),
        "sent_fps": drive_state.webrtc_stats["sent_fps"],
        "browser_fps": drive_state.webrtc_stats["browser_fps"],
        "browser_p95_frame_interval_ms": drive_state.webrtc_stats["browser_p95_frame_interval_ms"],
        "inbound_fps": drive_state.webrtc_stats["inbound_fps"],
        "render_fps_gap": (drive_state.webrtc_stats["inbound_fps"] or 0) - (drive_state.webrtc_stats["browser_fps"] or 0),
        "frames_dropped": drive_state.webrtc_stats["frames_dropped"],
        "jitter_ms": drive_state.webrtc_stats["jitter_ms"],
        "jitter_buffer_delay_ms": drive_state.webrtc_stats["jitter_buffer_delay_ms"],
        "disconnect_count": drive_state.webrtc_stats["disconnect_count"],
        "stale_frames": drive_state.webrtc_stats["stale_frames"],
        "peer_connection_state": drive_state.webrtc_stats["peer_connection_state"],
        "ice_connection_state": drive_state.webrtc_stats["ice_connection_state"],
        "ice_gathering_state": drive_state.webrtc_stats["ice_gathering_state"],
        "local_description_error": drive_state.webrtc_stats["local_description_error"],
        "answer_error": drive_state.webrtc_stats["answer_error"],
        "local_description_elapsed_ms": drive_state.webrtc_stats["local_description_elapsed_ms"],
        "answer_sent_elapsed_ms": drive_state.webrtc_stats["answer_sent_elapsed_ms"],
        "local_candidates_sent": drive_state.webrtc_stats["local_candidates_sent"],
        "offer_to_answer_elapsed_ms": drive_state.webrtc_stats["offer_to_answer_elapsed_ms"],
        "last_offer_at": drive_state.webrtc_stats["last_offer_at"],
        "last_answer_at": drive_state.webrtc_stats["last_answer_at"],
        "last_client_ice_at": drive_state.webrtc_stats["last_client_ice_at"],
        "last_car_ice_at": drive_state.webrtc_stats["last_car_ice_at"],
        "clock_offset_ms": drive_state.webrtc_stats["clock_offset_ms"],
        "clock_rtt_ms": drive_state.webrtc_stats["clock_rtt_ms"],
        "pts_bumps": drive_state.webrtc_stats["pts_bumps"],
        "e2e_latency_p50_ms": drive_state.webrtc_stats["e2e_latency_p50_ms"],
        "e2e_latency_p95_ms": drive_state.webrtc_stats["e2e_latency_p95_ms"],
        "e2e_latency_max_ms": drive_state.webrtc_stats["e2e_latency_max_ms"],
        "e2e_samples": drive_state.webrtc_stats["e2e_samples"],
        "e2e_present_p50_ms": drive_state.webrtc_stats["e2e_present_p50_ms"],
        "e2e_present_p95_ms": drive_state.webrtc_stats["e2e_present_p95_ms"],
        "e2e_display_p50_ms": drive_state.webrtc_stats["e2e_display_p50_ms"],
        "e2e_display_p95_ms": drive_state.webrtc_stats["e2e_display_p95_ms"],
        "callback_late_p95_ms": drive_state.webrtc_stats["callback_late_p95_ms"],
        "vsync_quantum_p95_ms": drive_state.webrtc_stats["vsync_quantum_p95_ms"],
        "transport": "webrtc",
        "degraded": drive_state.webrtc_stats["degraded"],
    }


# ------------------------------------------------------------------
# WebSocket 主通道
# ------------------------------------------------------------------
@router.websocket("/ws")
async def drive_ws(
    websocket: WebSocket,
    role: str = Query("client", description="连接角色: car 或 client"),
    client_id: Optional[str] = Query(None, description="浏览器客户端标识"),
):
    # P0 鉴权门（Starlette HTTP 中间件不覆盖 WS 握手）：非回环客户端须
    # 携带令牌（?token= / Cookie / Bearer / X-Donkey-Token），判定与
    # auth.py 一致；拒绝时 close 先于 accept，握手被 ASGI 服务器判 403。
    # 只对真实网络连接设门：ASGI scope["client"] 由服务器传输层填写
    # （(host, port) 元组，unix socket 为 None），外部不可伪造；其余形态
    # 是进程内直调的测试替身，无网络对端，直接放行。
    client = websocket.client
    if isinstance(client, (tuple, list)) or client is None:
        query = dict(websocket.query_params)
        if not web_auth.is_authorized(websocket.headers, query, client):
            await websocket.close(code=1008)
            return

    await websocket.accept()

    if role == "car":
        # 车端连接
        if drive_state.car_ws is not None:
            drive_state.car_takeover_times.append(time.time())
            try:
                await drive_state.car_ws.close()
            except Exception:
                pass
        drive_state.car_ws = websocket
        drive_state.car_last_seen = datetime.now()
        logger.info("车端连接建立")

        # 立即推送给所有客户端车端上线状态
        await drive_state.broadcast_to_clients({
            "type": "car_connection",
            "online": True,
        })

        try:
            while True:
                raw = await websocket.receive_text()
                drive_state.car_last_seen = datetime.now()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                # 合法 JSON 但非对象（数组/字符串/null）同样忽略，
                # 否则 msg.get 抛 AttributeError 越过清理逻辑，残留死 socket
                if not isinstance(msg, dict):
                    continue

                # 处理车端心跳
                if msg.get("type") == "heartbeat":
                    continue

                # 处理车端 WebRTC 视频统计
                if msg.get("type") == "webrtc_stats":
                    drive_state.apply_car_webrtc_stats(msg)
                    continue

                # 车端热加载模型结果（issue #003）：唤醒等待中的 /load_model 请求
                if msg.get("type") == "model_loaded":
                    future = drive_state.pending_model_loads.get(msg.get("request_id"))
                    if future is not None and not future.done():
                        future.set_result(msg)
                    await drive_state.broadcast_to_clients({
                        "type": "model_loaded",
                        "success": bool(msg.get("success")),
                        "model": msg.get("model"),
                        "error": msg.get("error"),
                    })
                    continue

                # 车端遥测曲线数据，原样广播给所有客户端（车端已按 100Hz 节流）
                if msg.get("type") == "telemetry":
                    drive_state.note_telemetry_sim_state(msg)
                    for hook in list(drive_state.telemetry_hooks):
                        try:
                            hook(msg)
                        except Exception as exc:
                            logger.warning(f"遥测挂钩 {hook} 执行失败: {exc}")
                    await drive_state.broadcast_to_clients(msg)
                    continue

                # 车端状态更新（录制条数、模式等）可能随任意消息携带，优先提取
                state_changed = False
                if msg.get("num_records") is not None:
                    new_num_records = int(msg["num_records"])
                    if new_num_records != drive_state.num_records:
                        drive_state.num_records = new_num_records
                        state_changed = True
                if msg.get("drive_mode") is not None:
                    new_drive_mode = msg["drive_mode"]
                    if new_drive_mode != drive_state.drive_mode:
                        drive_state.drive_mode = new_drive_mode
                        state_changed = True
                if msg.get("recording") is not None:
                    new_recording = bool(msg["recording"])
                    if new_recording != drive_state.recording:
                        drive_state.recording = new_recording
                        state_changed = True

                # 处理车端发来的图像帧 (base64)
                if msg.get("type") == "frame" and msg.get("data"):
                    import base64
                    try:
                        frame_bytes = base64.b64decode(msg["data"])
                        drive_state.last_frame = frame_bytes
                        drive_state.last_frame_timestamp = time.time()
                        drive_state.frame_timestamps.append(drive_state.last_frame_timestamp)
                    except Exception as e:
                        logger.warning(f"解码帧失败: {e}")

                # 车端状态变更广播给所有客户端
                if state_changed:
                    drive_state.last_car_state_echo = (
                        drive_state.drive_mode, drive_state.recording, drive_state.num_records,
                    )
                    await drive_state.broadcast_to_clients({
                        "type": "car_state",
                        "drive_mode": drive_state.drive_mode,
                        "recording": drive_state.recording,
                        "num_records": drive_state.num_records,
                    })
        except (WebSocketDisconnect, RuntimeError):
            logger.info("车端连接断开")
            # 仅当断开的仍是当前注册的车端连接时才清除并广播离线：
            # 新连接接管注册后，旧连接残留的断开回调若无条件清空 car_ws，
            # 会导致 send_to_car 全部失败、WebRTC offer 无法转发到车端，
            # 页面表现为「车端在线却始终无画面」（线上复现过）。
            if drive_state.car_ws is websocket:
                drive_state.car_ws = None
                # 模拟器状态随车端失效，恢复 worker 回到「状态未知」档
                drive_state.car_sim_connected = None
                drive_state.car_sim_seen_at = 0.0
                await drive_state.broadcast_to_clients({
                    "type": "car_connection",
                    "online": False,
                })
                # 车端断开即复位录制态：否则缓存的 recording=true 跨断连残留，
                # 客户端每次重连都被当作初始 car_state 推回，页面表现为
                # 「没点录制却自动开始录制、计时一直 0:00 的闪烁」——车端
                # 重连后 1s 内上报真实 false 又把状态翻回去，如此往复。
                if drive_state.recording:
                    drive_state.recording = False
                    drive_state.last_car_state_echo = (
                        drive_state.drive_mode, False, drive_state.num_records,
                    )
                    await drive_state.broadcast_to_clients({
                        "type": "car_state",
                        "drive_mode": drive_state.drive_mode,
                        "recording": False,
                        "num_records": drive_state.num_records,
                    })

    else:
        # 客户端连接（浏览器）
        client_id = client_id or str(uuid.uuid4())
        old_ws = drive_state.client_ws.get(client_id)
        if old_ws is not None and old_ws is not websocket:
            try:
                await old_ws.close()
            except Exception:
                pass
        drive_state.client_ws[client_id] = websocket
        logger.info(f"新客户端连接，当前在线: {len(drive_state.client_ws)}")

        # 推送初始状态；如果发送失败说明连接已不可用，直接清理返回
        try:
            await websocket.send_text(json.dumps({
                "type": "car_connection",
                "online": drive_state.car_online(),
            }))
            await websocket.send_text(json.dumps({
                "type": "car_state",
                "drive_mode": drive_state.drive_mode,
                "recording": drive_state.recording,
                "num_records": drive_state.num_records,
            }))
            if drive_state.car_online():
                try:
                    await drive_state.send_to_car({"type": "request_car_state"})
                except Exception:
                    logger.debug("请求车端状态失败")
        except Exception:
            drive_state.client_ws.pop(client_id, None)
            logger.info(f"客户端初始状态推送失败，已清理，当前在线: {len(drive_state.client_ws)}")
            return

        try:
            last_reject_sent = float("-inf")
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                # 合法 JSON 但非对象（数组/字符串/null）同样忽略，
                # 否则 msg.get 抛 AttributeError 越过清理逻辑，残留死 socket
                if not isinstance(msg, dict):
                    continue

                # 模拟器自动恢复控制
                if msg.get("type") == "activate_sim_recovery":
                    drive_state.start_sim_recovery()
                    continue
                if msg.get("type") == "deactivate_sim_recovery":
                    drive_state.stop_sim_recovery()
                    continue

                # 心跳回执
                if msg.get("type") == "heartbeat":
                    continue

                # 客户端发来的控制指令，转发给车端
                control_fields = ["angle", "throttle", "brake", "estop", "drive_mode", "recording", "buttons", "car_mode"]
                if any(k in msg for k in control_fields):
                    # 漂移 AUTO（观察/接管）期间服务端仲裁：浏览器控制一律丢弃，
                    # 避免与 drift_engine 经 send_sink 下发的控制打架
                    # （RFC 第 11 节风险表；引擎自身下发不经此通道，不受影响）。
                    if drift_engine.auto_active():
                        logger.warning(
                            f"漂移 AUTO 期间丢弃客户端 {client_id} 的控制字段: "
                            f"{sorted(k for k in msg if k in control_fields)}")
                        await websocket.send_text(json.dumps({
                            "type": "control_rejected",
                            "reason": "drift_auto_active",
                        }))
                        continue

                    # 多客户端驾驶仲裁：同一时刻只允许一个「驾驶客户端」
                    # （driver）的控制下发车端（见 DriveState.driver_client_id 注释）。
                    now = time.monotonic()
                    if (drive_state.driver_client_id is not None
                            and (drive_state.driver_client_id not in drive_state.client_ws
                                 or now - drive_state.driver_last_seen > DRIVER_RELEASE_TIMEOUT)):
                        # driver 已断开或停发超时：释放驾驶权
                        drive_state.driver_client_id = None
                    if drive_state.driver_client_id not in (None, client_id):
                        # 挑战者须携带主动驾驶意图（非零角/油门/刹车或状态变化）；
                        # 后台页签的空闲 0 流永远抢不走驾驶权。
                        try:
                            angle_v = float(msg.get("angle") or 0.0)
                        except (TypeError, ValueError):
                            angle_v = 0.0
                        try:
                            throttle_v = float(msg.get("throttle") or 0.0)
                        except (TypeError, ValueError):
                            throttle_v = 0.0
                        try:
                            brake_v = float(msg.get("brake") or 0.0)
                        except (TypeError, ValueError):
                            brake_v = 0.0
                        challenge = (
                            abs(angle_v) > 1e-6
                            or abs(throttle_v) > 1e-6
                            or abs(brake_v) > 1e-6
                            # 急停是安全动作：estop=true 即视为主动驾驶意图，
                            # 后台页签也能靠急停抢占驾驶权把车刹住
                            or bool(msg.get("estop"))
                            or ("drive_mode" in msg and msg["drive_mode"] != drive_state.drive_mode)
                            or ("recording" in msg and bool(msg["recording"]) != drive_state.recording)
                            or "buttons" in msg
                            or "car_mode" in msg
                        )
                        if not challenge:
                            # 限频回执（2s 一次），避免 60Hz 空闲流被打回执洪泛
                            if now - last_reject_sent >= 2.0:
                                last_reject_sent = now
                                await websocket.send_text(json.dumps({
                                    "type": "control_rejected",
                                    "reason": "not_driver",
                                }))
                            continue
                        logger.info(f"客户端 {client_id} 抢占驾驶权（原驾驶端 {drive_state.driver_client_id}）")
                    # 到这里：现任 driver 保持身份，或挑战者抢占成功
                    drive_state.driver_client_id = client_id
                    drive_state.driver_last_seen = now

                    # 数值字段转换带防护：畸形值只忽略该字段，不能让异常
                    # 穿透处理循环导致连接清理被跳过（#489）
                    try:
                        if "angle" in msg:
                            drive_state.angle = float(msg["angle"])
                        if "throttle" in msg:
                            drive_state.throttle = float(msg["throttle"])
                    except (TypeError, ValueError):
                        logger.warning(
                            f"客户端 {client_id} 发来畸形数值字段，忽略: "
                            f"angle={msg.get('angle')!r} throttle={msg.get('throttle')!r}")
                        continue
                    if "drive_mode" in msg:
                        drive_state.drive_mode = msg["drive_mode"]
                    if "recording" in msg and drive_state.car_ws is not None:
                        # 车端不在线时忽略录制指令：此时转发必然失败，若仍写缓存，
                        # 脏值会残留到客户端重连时作为初始状态推回前端
                        # （见车端断开分支的注释）。
                        drive_state.recording = bool(msg["recording"])
                    if "buttons" in msg:
                        drive_state.buttons.update(msg["buttons"])

                    # 转发给车端
                    await drive_state.send_to_car(msg)

                    # 同步给其他所有客户端（多端状态一致）。
                    # 60Hz 控制循环会持续命中本分支，仅在三元组变化时广播，
                    # 避免值未变的 car_state 以 60Hz 洪泛所有客户端。
                    echo_state = (
                        drive_state.drive_mode, drive_state.recording, drive_state.num_records,
                    )
                    if echo_state != drive_state.last_car_state_echo:
                        drive_state.last_car_state_echo = echo_state
                        await drive_state.broadcast_to_clients({
                        "type": "car_state",
                        "drive_mode": drive_state.drive_mode,
                        "recording": drive_state.recording,
                        "num_records": drive_state.num_records,
                    })
        except (WebSocketDisconnect, RuntimeError):
            if drive_state.client_ws.get(client_id) is websocket:
                drive_state.client_ws.pop(client_id, None)
            # 驾驶客户端断开即释放驾驶权，其余页面可立即接管
            if drive_state.driver_client_id == client_id:
                drive_state.driver_client_id = None
            logger.info(f"客户端断开，当前在线: {len(drive_state.client_ws)}")
            # 没有前端在线时停止恢复任务
            if not drive_state.client_ws:
                drive_state.stop_sim_recovery()


# ------------------------------------------------------------------
# MJPEG 视频流
# ------------------------------------------------------------------
PLACEHOLDER_FRAME_INTERVAL = 0.5  # 占位帧发送间隔（秒），2fps 足够


def _make_placeholder_frame() -> Optional[bytes]:
    """生成「等待车端画面」占位 JPEG。

    车端在线但尚未推首帧时，/drive/video 必须尽快给出首帧，否则浏览器
    <img> 既不触发 onLoad 也不触发 onError，前端会一直卡在「正在连接摄像头」。
    该占位帧让 <img> 立即进入已加载状态，真实画面到达后无缝替换。
    """
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    try:
        width, height = 640, 360
        image = Image.new("RGB", (width, height), (17, 24, 39))
        draw = ImageDraw.Draw(image)
        cx, cy = width // 2, height // 2
        color = (100, 116, 139)
        draw.ellipse([cx - 36, cy - 36, cx + 36, cy + 36], outline=color, width=3)
        draw.line([cx - 52, cy, cx + 52, cy], fill=color, width=3)
        draw.line([cx, cy - 52, cx, cy + 52], fill=color, width=3)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=85)
        return buffer.getvalue()
    except Exception:
        return None


_PLACEHOLDER_FRAME: Optional[bytes] = _make_placeholder_frame()


def _multipart_part(boundary: bytes, frame: bytes) -> bytes:
    """构造单个 multipart 视频帧分片。"""
    return (
        boundary + b"\r\n"
        b"Content-Type: image/jpeg\r\n"
        b"Content-Length: " + str(len(frame)).encode() + b"\r\n\r\n"
        + frame + b"\r\n"
    )


async def _frame_generator():
    """帧生成器，逐帧输出 multipart 分片。

    只要没有真实帧可推（车端离线，或在线但尚未推首帧），就推占位帧，
    让浏览器 <img> 立即 onLoad——既避免前端一直卡在「正在连接摄像头」，
    也避免长时间收不到任何字节被浏览器判为加载失败（onError →「摄像头未连接」）。
    车端是否在线由 /drive/stats 与前端状态徽章另行呈现。
    """
    boundary = b"--donkeyframe"
    last_sent_ts = 0.0
    min_interval = 1.0 / 25.0  # 最高 25fps 发送

    while True:
        frame = drive_state.last_frame
        online = drive_state.car_online()

        # 有真实帧且车端在线：正常推流
        if frame is not None and online:
            now = time.time()
            if now - last_sent_ts < min_interval:
                await asyncio.sleep(min_interval / 2)
                continue
            last_sent_ts = now
            yield _multipart_part(boundary, frame)
            continue

        # 占位帧生成失败时（如 Pillow 不可用）才静默，避免发送空分片。
        if _PLACEHOLDER_FRAME is None:
            await asyncio.sleep(0.1)
            continue

        # 车端离线或在线但还没有首帧：发送占位帧，让 <img> 立即 onLoad。
        now = time.time()
        if now - last_sent_ts < PLACEHOLDER_FRAME_INTERVAL:
            await asyncio.sleep(PLACEHOLDER_FRAME_INTERVAL / 2)
            continue
        last_sent_ts = now
        yield _multipart_part(boundary, _PLACEHOLDER_FRAME)


@router.get("/stats")
async def drive_stats():
    """返回驾驶视频流统计信息。"""
    last_seen_age = None
    if drive_state.car_last_seen is not None:
        last_seen_age = (datetime.now() - drive_state.car_last_seen).total_seconds()
    takeovers_10s = drive_state.car_takeovers_in(10.0)
    return {
        "online": drive_state.car_online(),
        "fps": drive_state.video_fps(),
        "car_ws_connected": drive_state.car_ws is not None,
        "last_seen_age_sec": last_seen_age,
        # 车端槽位 10 秒内易主次数；>=3 视为多个 drive 进程互踢的
        # 连接风暴（单次重连只易主 1 次），前端据此展示告警
        "car_takeovers_10s": takeovers_10s,
        "multi_car_warning": takeovers_10s >= 3,
    }


@router.get("/video")
async def video_stream():
    """MJPEG 流媒体接口，浏览器 <img src> 直接渲染"""
    return StreamingResponse(
        _frame_generator(),
        media_type="multipart/x-mixed-replace; boundary=--donkeyframe",
    )
