import asyncio
import importlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def make_client():
    drive = importlib.import_module("routers.drive")
    drive = importlib.reload(drive)
    app = FastAPI()
    app.include_router(drive.router, prefix="/api/drive")
    return TestClient(app), drive


def make_online_client():
    client, drive = make_client()
    drive.drive_state.car_last_seen = datetime.now()
    return client, drive


def test_drive_stats_reports_recent_fps():
    client, drive = make_client()
    drive.drive_state.car_last_seen = datetime.now()
    drive.drive_state.frame_timestamps.extend([1.0, 1.25, 1.5, 1.75, 2.0])

    response = client.get("/api/drive/stats")

    assert response.status_code == 200
    data = response.json()
    assert data["online"] is True
    assert data["fps"] == 4
    assert data["car_ws_connected"] is False
    assert data["last_seen_age_sec"] is not None


def test_drive_stats_reports_offline_diagnostics():
    client, _ = make_client()

    response = client.get("/api/drive/stats")

    assert response.status_code == 200
    data = response.json()
    assert data["online"] is False
    assert data["fps"] == 0
    assert data["car_ws_connected"] is False
    assert data["last_seen_age_sec"] is None


def test_webrtc_session_requires_online_car():
    client, _ = make_client()

    response = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"})

    assert response.status_code == 400
    assert "车端未连接" in response.json()["detail"]


def test_webrtc_session_replaces_existing_session():
    client, _ = make_online_client()

    first = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"})
    second = client.post("/api/drive/webrtc/session", json={"client_id": "browser-2"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["session_id"] != second.json()["session_id"]
    assert second.json()["single_client"] is True

    old_offer = client.post("/api/drive/webrtc/offer", json={
        "session_id": first.json()["session_id"],
        "sdp": "old-offer",
        "type": "offer",
    })
    assert old_offer.status_code == 404


def test_webrtc_offer_routes_signal_to_car(monkeypatch):
    client, drive = make_online_client()
    sent_to_car = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()

    response = client.post("/api/drive/webrtc/offer", json={
        "session_id": session["session_id"],
        "sdp": "offer-sdp",
        "type": "offer",
    })

    assert response.status_code == 200
    assert response.json() == {"success": True}
    assert sent_to_car == [{
        "type": "webrtc_signal",
        "signal_type": "offer",
        "session_id": session["session_id"],
        "sdp": "offer-sdp",
        "description_type": "offer",
    }]


def test_webrtc_answer_routes_signal_to_session_client(monkeypatch):
    client, drive = make_online_client()
    sent_to_client = []

    async def fake_send_to_client(client_id, payload):
        sent_to_client.append((client_id, payload))
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_client", fake_send_to_client)
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()

    response = client.post("/api/drive/webrtc/answer", json={
        "session_id": session["session_id"],
        "sdp": "answer-sdp",
        "type": "answer",
    })

    assert response.status_code == 200
    assert response.json() == {"success": True}
    assert sent_to_client == [("browser-1", {
        "type": "webrtc_signal",
        "signal_type": "answer",
        "session_id": session["session_id"],
        "sdp": "answer-sdp",
        "description_type": "answer",
    })]


def test_webrtc_ice_routes_by_source(monkeypatch):
    client, drive = make_online_client()
    sent_to_car = []
    sent_to_client = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        return True

    async def fake_send_to_client(client_id, payload):
        sent_to_client.append((client_id, payload))
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)
    monkeypatch.setattr(drive.drive_state, "send_to_client", fake_send_to_client)
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()
    candidate = {"candidate": "candidate:1", "sdpMid": "0", "sdpMLineIndex": 0}

    client_response = client.post("/api/drive/webrtc/ice", json={
        "session_id": session["session_id"],
        "source": "client",
        "candidate": candidate,
    })
    car_response = client.post("/api/drive/webrtc/ice", json={
        "session_id": session["session_id"],
        "source": "car",
        "candidate": candidate,
    })

    assert client_response.status_code == 200
    assert car_response.status_code == 200
    assert sent_to_car == [{
        "type": "webrtc_signal",
        "signal_type": "ice",
        "session_id": session["session_id"],
        "candidate": candidate,
    }]
    assert sent_to_client == [("browser-1", {
        "type": "webrtc_signal",
        "signal_type": "ice",
        "session_id": session["session_id"],
        "candidate": candidate,
    })]


def test_webrtc_stats_reports_session_and_video_metrics():
    client, drive = make_online_client()
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()
    drive.drive_state.webrtc_stats.update({
        "source_fps": 60.0,
        "sent_fps": 59.5,
        "browser_fps": 58.9,
        "browser_p95_frame_interval_ms": 24.5,
        "disconnect_count": 1,
        "degraded": False,
    })

    response = client.get("/api/drive/webrtc/stats")

    assert response.status_code == 200
    data = response.json()
    assert data["active"] is True
    assert data["session_id"] == session["session_id"]
    assert data["webrtc_available"] is True
    assert data["source_fps"] == 60.0
    assert data["sent_fps"] == 59.5
    assert data["browser_fps"] == 58.9
    assert data["browser_p95_frame_interval_ms"] == 24.5
    assert data["disconnect_count"] == 1
    assert data["transport"] == "webrtc"
    assert data["degraded"] is False


def test_car_webrtc_stats_message_updates_backend_stats():
    client, drive = make_online_client()
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()

    drive.drive_state.apply_car_webrtc_stats({
        "type": "webrtc_stats",
        "session_id": session["session_id"],
        "source_fps": 60.0,
        "sent_fps": 59.0,
        "stale_frames": 2,
        "peer_connection_state": "connected",
        "ice_connection_state": "completed",
        "ice_gathering_state": "complete",
        "local_description_error": None,
        "local_description_elapsed_ms": 18.5,
        "answer_sent_elapsed_ms": 35.0,
        "local_candidates_sent": 2,
    })

    response = client.get("/api/drive/webrtc/stats")
    data = response.json()
    assert data["source_fps"] == 60.0
    assert data["sent_fps"] == 59.0
    assert data["stale_frames"] == 2
    assert data["peer_connection_state"] == "connected"
    assert data["ice_connection_state"] == "completed"
    assert data["ice_gathering_state"] == "complete"
    assert data["local_description_error"] is None
    assert data["local_description_elapsed_ms"] == 18.5
    assert data["answer_sent_elapsed_ms"] == 35.0
    assert data["local_candidates_sent"] == 2


def test_browser_webrtc_stats_update_backend_stats():
    client, _ = make_online_client()
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()

    response = client.post("/api/drive/webrtc/browser-stats", json={
        "session_id": session["session_id"],
        "browser_fps": 58.4,
        "browser_p95_frame_interval_ms": 23.7,
        "inbound_fps": 58.0,
        "frames_dropped": 3,
        "jitter_ms": 4.2,
        "jitter_buffer_delay_ms": 12.5,
    })

    assert response.status_code == 200
    data = client.get("/api/drive/webrtc/stats").json()
    assert data["browser_fps"] == 58.4
    assert data["browser_p95_frame_interval_ms"] == 23.7
    assert data["inbound_fps"] == 58.0
    assert data["frames_dropped"] == 3
    assert data["jitter_ms"] == 4.2
    assert data["jitter_buffer_delay_ms"] == 12.5


def test_browser_webrtc_stats_reject_stale_session():
    client, _ = make_online_client()
    client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"})

    response = client.post("/api/drive/webrtc/browser-stats", json={
        "session_id": "stale-session",
        "browser_fps": 58.4,
        "browser_p95_frame_interval_ms": 23.7,
    })

    assert response.status_code == 404
    data = client.get("/api/drive/webrtc/stats").json()
    assert data["browser_fps"] == 0.0
    assert data["browser_p95_frame_interval_ms"] == 0.0
    assert data["inbound_fps"] == 0.0
    assert data["frames_dropped"] == 0


def test_webrtc_stats_exposes_signaling_timestamps():
    client, drive = make_online_client()
    async def ok_send_to_car(_payload):
        return True

    async def ok_broadcast(_payload):
        return None

    drive.drive_state.send_to_car = ok_send_to_car
    drive.drive_state.broadcast_to_clients = ok_broadcast
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()

    client.post("/api/drive/webrtc/offer", json={"session_id": session["session_id"], "sdp": "offer", "type": "offer"})
    client.post("/api/drive/webrtc/answer", json={"session_id": session["session_id"], "sdp": "answer", "type": "answer"})
    client.post("/api/drive/webrtc/ice", json={
        "session_id": session["session_id"],
        "source": "client",
        "candidate": {"candidate": "candidate:1"},
    })

    data = client.get("/api/drive/webrtc/stats").json()
    assert data["last_offer_at"] is not None
    assert data["last_answer_at"] is not None
    assert data["offer_to_answer_elapsed_ms"] is not None
    assert data["last_client_ice_at"] is not None


def test_car_webrtc_stats_ignores_stale_session():
    client, drive = make_online_client()
    client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"})

    drive.drive_state.apply_car_webrtc_stats({
        "type": "webrtc_stats",
        "session_id": "stale-session",
        "source_fps": 1.0,
        "sent_fps": 1.0,
    })

    response = client.get("/api/drive/webrtc/stats")
    data = response.json()
    assert data["source_fps"] == 0.0
    assert data["sent_fps"] == 0.0


def test_car_frame_message_updates_num_records_and_broadcasts_state(monkeypatch):
    client, drive = make_online_client()
    broadcasted = []

    async def fake_broadcast(payload):
        broadcasted.append(payload)

    monkeypatch.setattr(drive.drive_state, "broadcast_to_clients", fake_broadcast)

    with client.websocket_connect("/api/drive/ws?role=car") as car_ws:
        car_ws.send_json({
            "type": "frame",
            "data": "aGVsbG8=",  # base64 'hello'
            "num_records": 16460,
            "drive_mode": "local_angle",
            "recording": True,
        })

    assert drive.drive_state.num_records == 16460
    assert drive.drive_state.drive_mode == "local_angle"
    # 车端断开后录制态复位（stale 缓存修复），不再跨断连残留
    assert drive.drive_state.recording is False

    car_state_messages = [m for m in broadcasted if m.get("type") == "car_state"]
    # 帧携带状态变化一次 + 断开复位广播一次
    assert len(car_state_messages) == 2
    assert car_state_messages[0]["num_records"] == 16460
    assert car_state_messages[0]["drive_mode"] == "local_angle"
    assert car_state_messages[0]["recording"] is True
    assert car_state_messages[1]["recording"] is False


def test_car_frame_message_with_none_state_does_not_crash(monkeypatch):
    client, drive = make_online_client()
    broadcasted = []

    async def fake_broadcast(payload):
        broadcasted.append(payload)

    monkeypatch.setattr(drive.drive_state, "broadcast_to_clients", fake_broadcast)

    with client.websocket_connect("/api/drive/ws?role=car") as car_ws:
        car_ws.send_json({
            "type": "frame",
            "data": "aGVsbG8=",
            "num_records": None,
            "drive_mode": None,
            "recording": None,
        })

    assert drive.drive_state.num_records == 0
    assert drive.drive_state.drive_mode == "user"
    assert drive.drive_state.recording is False


def test_car_state_only_broadcasts_on_change(monkeypatch):
    client, drive = make_online_client()
    broadcasted = []

    async def fake_broadcast(payload):
        broadcasted.append(payload)

    monkeypatch.setattr(drive.drive_state, "broadcast_to_clients", fake_broadcast)

    with client.websocket_connect("/api/drive/ws?role=car") as car_ws:
        # first message establishes state
        car_ws.send_json({"num_records": 100})
        # same value should not broadcast again
        car_ws.send_json({"num_records": 100})
        # new value should broadcast
        car_ws.send_json({"num_records": 110})

    car_state_messages = [m for m in broadcasted if m.get("type") == "car_state"]
    assert len(car_state_messages) == 2
    assert car_state_messages[0]["num_records"] == 100
    assert car_state_messages[1]["num_records"] == 110


def test_webrtc_session_resets_diagnostics():
    client, drive = make_online_client()
    drive.drive_state.webrtc_stats.update({
        "source_fps": 60.0,
        "sent_fps": 59.0,
        "peer_connection_state": "connected",
        "ice_connection_state": "completed",
        "ice_gathering_state": "complete",
        "local_description_error": "TimeoutError: TimeoutError()",
        "local_description_elapsed_ms": 2001.0,
        "answer_sent_elapsed_ms": 42.0,
        "local_candidates_sent": 2,
        "offer_to_answer_elapsed_ms": 5000.0,
        "last_offer_at": 1.0,
        "last_answer_at": 2.0,
        "last_client_ice_at": 3.0,
        "last_car_ice_at": 4.0,
        "degraded": True,
    })

    client.post("/api/drive/webrtc/session", json={"client_id": "browser-2"})

    data = client.get("/api/drive/webrtc/stats").json()
    assert data["source_fps"] == 0.0
    assert data["sent_fps"] == 0.0
    assert data["peer_connection_state"] is None
    assert data["ice_connection_state"] is None
    assert data["ice_gathering_state"] is None
    assert data["local_description_error"] is None
    assert data["local_description_elapsed_ms"] is None
    assert data["answer_sent_elapsed_ms"] is None
    assert data["local_candidates_sent"] == 0
    assert data["offer_to_answer_elapsed_ms"] is None
    assert data["last_offer_at"] is None
    assert data["last_answer_at"] is None
    assert data["last_client_ice_at"] is None
    assert data["last_car_ice_at"] is None
    assert data["degraded"] is False


@pytest.mark.anyio
async def test_sim_recovery_starts_and_stops():
    client, drive = make_client()
    assert drive.drive_state.sim_recovery_task is None

    drive.drive_state.start_sim_recovery()
    assert drive.drive_state.sim_recovery_task is not None
    assert not drive.drive_state.sim_recovery_task.done()

    drive.drive_state.stop_sim_recovery()
    # Give the event loop a chance to process cancellation
    await asyncio.sleep(0.1)
    assert drive.drive_state.sim_recovery_task is None or drive.drive_state.sim_recovery_task.done()


@pytest.mark.anyio
async def test_activate_sim_recovery_starts_worker(monkeypatch):
    client, drive = make_client()
    started = []

    def fake_start():
        started.append(True)

    monkeypatch.setattr(drive.drive_state, "start_sim_recovery", fake_start)

    # Simulate a client websocket that sends activate then disconnects
    with client.websocket_connect("/api/drive/ws?role=client&client_id=browser-1") as ws:
        ws.send_json({"type": "activate_sim_recovery"})
        time.sleep(0.1)

    assert len(started) == 1


def test_stats_reports_multi_car_warning_on_takeover_storm():
    """车端槽位短窗多次易主（多 drive 互踢）时 /stats 给出告警字段。"""
    client, drive = make_online_client()

    # 单连接：无易主、无告警
    with client.websocket_connect("/api/drive/ws?role=car"):
        resp = client.get("/api/drive/stats").json()
        assert resp["car_takeovers_10s"] == 0
        assert resp["multi_car_warning"] is False

    # 连续开 4 个连接（均保持打开，后连者顶掉前者的注册）→ 3 次易主 → 风暴告警
    sockets = []
    for _ in range(4):
        ws = client.websocket_connect("/api/drive/ws?role=car").__enter__()
        ws.send_json({"type": "heartbeat"})
        sockets.append(ws)

    resp = client.get("/api/drive/stats").json()
    assert resp["car_takeovers_10s"] == 3
    assert resp["multi_car_warning"] is True

    for ws in sockets:
        ws.__exit__(None, None, None)


def test_stale_car_disconnect_keeps_new_registration():
    """旧车端连接的断开回调不得清空新连接的 car_ws 注册（竞态回归）。

    新连接接管注册后，旧连接（可能已被服务端 close、延迟感知断开）的
    except 分支若无条件置 car_ws=None，会让 send_to_car 持续失败，
    WebRTC offer 无法转发到车端，页面表现为车端在线却始终无画面。
    """
    client, drive = make_online_client()

    with client.websocket_connect("/api/drive/ws?role=car") as old_ws:
        assert drive.drive_state.car_ws is not None
        with client.websocket_connect("/api/drive/ws?role=car") as new_ws:
            new_ws.send_json({"type": "heartbeat"})
            # 新连接已接管注册；此时断开旧连接，等其断开回调执行完毕
            old_ws.close()
            time.sleep(0.5)
            assert drive.drive_state.car_ws is not None, (
                "旧车端连接的断开回调清空了新连接的 car_ws 注册"
            )
            ok = asyncio.run(
                drive.drive_state.send_to_car({"type": "request_car_state"})
            )
            assert ok, "car_ws 注册丢失，send_to_car 失败"


def test_client_connect_requests_car_state_when_online(monkeypatch):
    client, drive = make_online_client()
    sent_to_car = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    with client.websocket_connect("/api/drive/ws?role=client&client_id=browser-1") as ws:
        pass

    assert {"type": "request_car_state"} in sent_to_car


def test_client_connect_does_not_request_car_state_when_offline(monkeypatch):
    client, drive = make_client()  # offline by default
    sent_to_car = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    with client.websocket_connect("/api/drive/ws?role=client&client_id=browser-1") as ws:
        pass

    assert {"type": "request_car_state"} not in sent_to_car


def test_client_car_mode_command_forwards_to_car(monkeypatch):
    client, drive = make_online_client()
    sent_to_car = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    with client.websocket_connect("/api/drive/ws?role=client&client_id=browser-1") as ws:
        ws.send_json({"car_mode": 2})
        time.sleep(0.1)

    assert {"car_mode": 2} in sent_to_car


async def _first_frame_part(drive):
    gen = drive._frame_generator()
    try:
        return await gen.__anext__()
    finally:
        await gen.aclose()


def test_video_stream_emits_placeholder_when_online_without_frame():
    client, drive = make_client()
    drive.drive_state.car_last_seen = datetime.now()
    drive.drive_state.last_frame = None

    part = asyncio.run(_first_frame_part(drive))

    assert b"Content-Type: image/jpeg" in part
    payload = part.split(b"\r\n\r\n", 1)[1]
    assert payload.startswith(b"\xff\xd8")


def test_video_stream_emits_real_frame_when_online():
    client, drive = make_client()
    drive.drive_state.car_last_seen = datetime.now()
    drive.drive_state.last_frame = b"\xff\xd8REALJPEG\xff\xd9"

    part = asyncio.run(_first_frame_part(drive))

    assert b"REALJPEG" in part


def test_video_stream_emits_placeholder_when_offline():
    # 车端离线时也要立即推占位帧，否则 <img> 收不到首帧，前端会一直
    # 卡在「正在连接摄像头」，甚至被浏览器判为 onError 显示「摄像头未连接」。
    client, drive = make_client()
    drive.drive_state.last_frame = None

    part = asyncio.run(_first_frame_part(drive))

    assert b"Content-Type: image/jpeg" in part
    payload = part.split(b"\r\n\r\n", 1)[1]
    assert payload.startswith(b"\xff\xd8")


# ------------------------------------------------------------------
# #362：选模型后要求带模型重启（不再运行时热切换）
# ------------------------------------------------------------------
def _make_model_client(monkeypatch, tmp_path, online=False):
    monkeypatch.setenv("DONKEY_CAR_DIR", str(tmp_path))
    if online:
        return make_online_client()
    return make_client()


def test_load_model_rejects_absolute_path(monkeypatch, tmp_path):
    client, _ = _make_model_client(monkeypatch, tmp_path)

    response = client.post("/api/drive/load_model", json={
        "model_path": "/abs/models/foo.h5",
        "working_dir": str(tmp_path),
    })

    assert response.status_code == 400
    assert "相对路径" in response.json()["detail"]


def test_load_model_rejects_path_traversal(monkeypatch, tmp_path):
    client, _ = _make_model_client(monkeypatch, tmp_path)

    response = client.post("/api/drive/load_model", json={
        "model_path": "../models/foo.h5",
        "working_dir": str(tmp_path),
    })

    assert response.status_code == 400
    assert "非法" in response.json()["detail"]


def test_load_model_rejects_non_models_prefix(monkeypatch, tmp_path):
    client, _ = _make_model_client(monkeypatch, tmp_path)

    response = client.post("/api/drive/load_model", json={
        "model_path": "./tubs/foo.h5",
        "working_dir": str(tmp_path),
    })

    assert response.status_code == 400
    assert "models" in response.json()["detail"]


def test_load_model_persists_selection_and_requires_restart_when_offline(monkeypatch, tmp_path):
    client, _ = _make_model_client(monkeypatch, tmp_path)

    response = client.post("/api/drive/load_model", json={
        "model_path": "./models/foo.h5",
        "working_dir": str(tmp_path),
    })

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["restart_required"] is True

    selected_path = tmp_path / "selected_model.json"
    assert selected_path.exists()
    saved = json.loads(selected_path.read_text(encoding="utf-8"))
    assert saved["model_path"] == "./models/foo.h5"
    assert saved["working_dir"] == str(tmp_path)


def test_load_model_hot_loads_when_car_acks(monkeypatch, tmp_path):
    client, drive = _make_model_client(monkeypatch, tmp_path, online=True)
    sent_to_car = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        future = drive.drive_state.pending_model_loads[payload["request_id"]]
        future.set_result({
            "type": "model_loaded", "success": True,
            "model": payload["model_path"],
        })
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    response = client.post("/api/drive/load_model", json={
        "model_path": "./models/bar.tflite",
        "working_dir": str(tmp_path),
    })

    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["restart_required"] is False
    assert sent_to_car[0]["type"] == "load_model"
    assert sent_to_car[0]["model_path"] == "./models/bar.tflite"
    assert sent_to_car[0]["model_type"] == "tflite_linear"


def test_load_model_falls_back_when_car_never_acks(monkeypatch, tmp_path):
    client, drive = _make_model_client(monkeypatch, tmp_path, online=True)
    monkeypatch.setattr(drive, "HOT_LOAD_TIMEOUT_S", 0.05)

    async def fake_send_to_car(payload):
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    response = client.post("/api/drive/load_model", json={
        "model_path": "./models/bar.h5",
        "working_dir": str(tmp_path),
    })

    assert response.status_code == 200
    assert response.json()["restart_required"] is True


# ------------------------------------------------------------------
# 录制态 stale 缓存修复：车端断开复位 + 离线忽略录制指令 + 回声广播去重
# （Mac 端 Drive 页“自动开始录制/闪烁/计时 0:00”问题）
# ------------------------------------------------------------------
def test_car_disconnect_resets_recording_and_broadcasts(monkeypatch):
    client, drive = make_client()
    broadcasted = []

    async def fake_broadcast(payload):
        broadcasted.append(payload)

    monkeypatch.setattr(drive.drive_state, "broadcast_to_clients", fake_broadcast)

    with client.websocket_connect("/api/drive/ws?role=car") as car_ws:
        car_ws.send_json({"recording": True})

    assert drive.drive_state.recording is False

    car_state_messages = [m for m in broadcasted if m.get("type") == "car_state"]
    # 车端上报 recording=true 一次 + 断开复位广播一次
    assert len(car_state_messages) == 2
    assert car_state_messages[0]["recording"] is True
    assert car_state_messages[1]["recording"] is False


def test_client_recording_ignored_when_car_offline(monkeypatch):
    client, drive = make_client()
    # 车端从未连接（car_ws 为 None），录制指令不得写入缓存
    with client.websocket_connect("/api/drive/ws?role=client&client_id=browser-1") as ws:
        ws.send_json({"recording": True})

    assert drive.drive_state.recording is False


def test_client_recording_updates_cache_when_car_online(monkeypatch):
    client, drive = make_client()

    with client.websocket_connect("/api/drive/ws?role=car"):
        with client.websocket_connect("/api/drive/ws?role=client&client_id=browser-1") as ws:
            ws.send_json({"recording": True})

        assert drive.drive_state.recording is True


def test_client_control_echo_only_broadcasts_on_change(monkeypatch):
    client, drive = make_client()
    broadcasted = []

    async def fake_broadcast(payload):
        broadcasted.append(payload)

    monkeypatch.setattr(drive.drive_state, "broadcast_to_clients", fake_broadcast)

    with client.websocket_connect("/api/drive/ws?role=client&client_id=browser-1") as ws:
        # 60Hz 控制循环：car_state 只含 drive_mode/recording/num_records，
        # angle/throttle 变化不触发广播；首条建立基线后值未变不再广播
        ws.send_json({"angle": 0.1, "throttle": 0.2})
        ws.send_json({"angle": 0.1, "throttle": 0.2})
        ws.send_json({"angle": 0.3, "throttle": 0.2})
        # 三元组变化（drive_mode）后再次广播
        ws.send_json({"angle": 0.3, "throttle": 0.2, "drive_mode": "local"})

    car_state_messages = [m for m in broadcasted if m.get("type") == "car_state"]
    assert len(car_state_messages) == 2
    assert car_state_messages[1]["drive_mode"] == "local"


# ---------------- 端到端时延测量基建（/time、e2e 字段、时钟偏移透传） ----------------

def test_server_time_endpoint_returns_epoch():
    client, _drive = make_client()

    response = client.get("/api/drive/time")

    assert response.status_code == 200
    server_time = response.json()["server_time"]
    assert abs(server_time - time.time()) < 5.0


def test_browser_stats_accept_and_expose_e2e_latency():
    client, drive = make_online_client()
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()

    response = client.post("/api/drive/webrtc/browser-stats", json={
        "session_id": session["session_id"],
        "browser_fps": 60.0,
        "browser_p95_frame_interval_ms": 16.7,
        "e2e_latency_p50_ms": 12.5,
        "e2e_latency_p95_ms": 24.8,
        "e2e_samples": 240,
    })

    assert response.status_code == 200
    stats = client.get("/api/drive/webrtc/stats").json()
    assert stats["e2e_latency_p50_ms"] == 12.5
    assert stats["e2e_latency_p95_ms"] == 24.8
    assert stats["e2e_samples"] == 240
    assert drive.drive_state.webrtc_stats["e2e_samples"] == 240


def test_car_clock_offset_passthrough_to_stats():
    client, drive = make_online_client()
    session = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()

    drive.drive_state.apply_car_webrtc_stats({
        "type": "webrtc_stats",
        "session_id": session["session_id"],
        "clock_offset_ms": 2.7,
        "clock_rtt_ms": 1.1,
    })

    stats = client.get("/api/drive/webrtc/stats").json()
    assert stats["clock_offset_ms"] == 2.7
    assert stats["clock_rtt_ms"] == 1.1


def test_session_reset_clears_e2e_and_clock_fields():
    client, drive = make_online_client()
    first = client.post("/api/drive/webrtc/session", json={"client_id": "browser-1"}).json()
    drive.drive_state.apply_car_webrtc_stats({
        "type": "webrtc_stats",
        "session_id": first["session_id"],
        "clock_offset_ms": 2.7,
    })
    client.post("/api/drive/webrtc/browser-stats", json={
        "session_id": first["session_id"],
        "browser_fps": 60.0,
        "browser_p95_frame_interval_ms": 16.7,
        "e2e_latency_p95_ms": 24.8,
        "e2e_samples": 240,
    })

    client.post("/api/drive/webrtc/session", json={"client_id": "browser-2"})

    stats = client.get("/api/drive/webrtc/stats").json()
    assert stats["clock_offset_ms"] is None
    assert stats["e2e_latency_p95_ms"] == 0.0
    assert stats["e2e_samples"] == 0


# ------------------------------------------------------------------
# 复位 / 比赛重启端点（fire-and-forget 人工指令）
# ------------------------------------------------------------------

def test_reset_car_forwards_to_car(monkeypatch):
    client, drive = make_online_client()
    sent_to_car = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    response = client.post("/api/drive/reset_car")

    assert response.status_code == 200
    assert response.json() == {"success": True}
    assert sent_to_car == [{"type": "reset_car"}]


def test_reset_car_returns_503_when_offline():
    client, _ = make_client()  # offline by default

    response = client.post("/api/drive/reset_car")

    assert response.status_code == 503
    assert "车端未连接" in response.json()["detail"]


def test_restart_race_forwards_to_car(monkeypatch):
    client, drive = make_online_client()
    sent_to_car = []

    async def fake_send_to_car(payload):
        sent_to_car.append(payload)
        return True

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    response = client.post("/api/drive/restart_race")

    assert response.status_code == 200
    assert response.json() == {"success": True}
    assert sent_to_car == [{"type": "restart_race"}]


def test_restart_race_returns_503_when_offline():
    client, _ = make_client()  # offline by default

    response = client.post("/api/drive/restart_race")

    assert response.status_code == 503
    assert "车端未连接" in response.json()["detail"]


def test_restart_race_returns_502_when_send_fails(monkeypatch):
    client, drive = make_online_client()

    async def fake_send_to_car(payload):
        return False

    monkeypatch.setattr(drive.drive_state, "send_to_car", fake_send_to_car)

    response = client.post("/api/drive/restart_race")

    assert response.status_code == 502
    assert "指令下发失败" in response.json()["detail"]
