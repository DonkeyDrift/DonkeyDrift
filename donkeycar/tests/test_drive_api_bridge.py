import asyncio
import base64
import json
import time
from dataclasses import replace

import numpy as np
import cv2

from donkeycar.parts.drive_api_bridge import (
    DriveApiBridge,
    DriveVideoFrameBuffer,
    DriveWebRtcVideoTrack,
    DriveAiortcVideoTrack,
    parse_webrtc_ice_servers,
)
from donkeydrifter.parts.drive_api_bridge import DriveApiBridge as DrifterDriveApiBridge


class FakeEncodedFrame:
    def tobytes(self):
        return b"jpeg-bytes"


def test_parse_webrtc_ice_servers_accepts_empty_and_list():
    servers = [{"urls": ["turn:192.168.3.96:3478?transport=udp"], "username": "donkey", "credential": "secret"}]

    assert parse_webrtc_ice_servers(None) == []
    assert parse_webrtc_ice_servers("") == []
    assert parse_webrtc_ice_servers(servers) == servers


def test_parse_webrtc_ice_servers_accepts_json_string():
    raw = '[{"urls":["turn:192.168.3.96:3478?transport=udp"],"username":"donkey","credential":"secret"}]'

    assert parse_webrtc_ice_servers(raw) == [
        {"urls": ["turn:192.168.3.96:3478?transport=udp"], "username": "donkey", "credential": "secret"}
    ]


def test_parse_webrtc_ice_servers_rejects_invalid_json_and_non_array():
    assert parse_webrtc_ice_servers("not-json") == []
    assert parse_webrtc_ice_servers('{"urls":"turn:host"}') == []


def test_drive_api_bridge_is_available_from_donkeydrifter_alias():
    assert DrifterDriveApiBridge is DriveApiBridge


def test_drive_api_bridge_appends_car_role_to_url(monkeypatch, tmp_path):
    # 隔离真实 ~/.donkeycar/drive_api.token：无令牌时 URL 只带 role，
    # 令牌注入语义由 test_drive_api_bridge_token.py 单独覆盖
    monkeypatch.delenv(DriveApiBridge.API_TOKEN_ENV, raising=False)
    monkeypatch.setattr(DriveApiBridge, "API_TOKEN_FILE",
                        tmp_path / "no_such.token")
    bridge = DriveApiBridge("ws://host:8000/api/drive/ws", auto_start=False)
    bridge_with_query = DriveApiBridge("ws://host/ws?token=x", auto_start=False)

    assert bridge.server_url == "ws://host:8000/api/drive/ws?role=car"
    assert bridge_with_query.server_url == "ws://host/ws?token=x&role=car"


def test_drive_api_bridge_has_threaded_part_update_method():
    bridge = DriveApiBridge(auto_start=False)

    assert hasattr(bridge, "update")
    assert bridge.update() is None


def test_drive_api_bridge_accepts_webrtc_ice_servers_config():
    servers = [{"urls": ["turn:192.168.3.96:3478?transport=udp"], "username": "donkey", "credential": "secret"}]

    bridge = DriveApiBridge(auto_start=False, webrtc_ice_servers=servers)

    assert bridge.webrtc_ice_servers == servers


def test_drive_api_bridge_env_ice_servers_override_constructor(monkeypatch):
    monkeypatch.setenv("DRIVE_WEBRTC_ICE_SERVERS", '[{"urls":["turn:env:3478"],"username":"env","credential":"secret"}]')

    bridge = DriveApiBridge(auto_start=False, webrtc_ice_servers=[{"urls": ["turn:cfg:3478"]}])

    assert bridge.webrtc_ice_servers == [{"urls": ["turn:env:3478"], "username": "env", "credential": "secret"}]


def test_drive_api_bridge_handles_control_message():
    bridge = DriveApiBridge(auto_start=False)

    bridge._handle_message({
        "angle": 0.2,
        "throttle": 0.3,
        "drive_mode": "local_angle",
        "recording": True,
        "buttons": {"x": True},
    })

    assert bridge.angle == 0.2
    assert bridge.throttle == 0.3
    assert bridge.mode_latch == "local_angle"
    assert bridge.recording_latch is True
    assert bridge.buttons == {"x": True}


def test_drive_api_bridge_sends_base64_frame(monkeypatch):
    sent_payloads = []
    encoded_images = []
    encoded_params = []
    bridge = DriveApiBridge(auto_start=False, video_transport="mjpeg")
    bridge.connected = True
    # Suppress the periodic car_state send so this test only verifies the frame payload.
    bridge.last_car_state = time.time()

    monkeypatch.setattr(
        "donkeycar.parts.drive_api_bridge.cv2.cvtColor",
        lambda image, code: f"converted-{image}-{code}",
    )

    def fake_imencode(extension, image, params=None):
        encoded_images.append(image)
        encoded_params.append(params)
        return True, FakeEncodedFrame()

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.cv2.imencode", fake_imencode)
    monkeypatch.setattr(bridge, "_send_json", sent_payloads.append)

    outputs = bridge.run_threaded(img_arr="rgb-image", num_records=7, mode="user", recording=False)

    assert outputs == (0.0, 0.0, "user", False, {}, False, None, False, 0.0, False)
    assert encoded_images == ["converted-rgb-image-4"]
    assert encoded_params == [[cv2.IMWRITE_JPEG_QUALITY, 95]]
    assert [p for p in sent_payloads if p.get("type") == "frame"] == [{
        "type": "frame",
        "data": base64.b64encode(b"jpeg-bytes").decode("ascii"),
        "num_records": 7,
        "drive_mode": "user",
        "recording": False,
    }]


def test_drive_api_bridge_sends_frame_with_configured_jpeg_quality(monkeypatch):
    """DRIVE_VIDEO_JPEG_QUALITY 应透传到 cv2.imencode 的 JPEG 质量参数。"""
    sent_payloads = []
    encoded_params = []
    bridge = DriveApiBridge(auto_start=False, video_transport="mjpeg", jpeg_quality=42)
    bridge.connected = True
    bridge.last_car_state = time.time()

    monkeypatch.setattr(
        "donkeycar.parts.drive_api_bridge.cv2.cvtColor",
        lambda image, code: image,
    )

    def fake_imencode(extension, image, params=None):
        encoded_params.append((extension, params))
        return True, FakeEncodedFrame()

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.cv2.imencode", fake_imencode)
    monkeypatch.setattr(bridge, "_send_json", sent_payloads.append)

    bridge.run_threaded(img_arr="rgb-image", num_records=0, mode="user", recording=False)

    assert encoded_params == [(".jpg", [cv2.IMWRITE_JPEG_QUALITY, 42])]


def test_frame_buffer_updates_frame_id_and_keeps_latest_frame():
    buffer = DriveVideoFrameBuffer(width=320, height=240, clock=lambda: 1.0)
    first = np.zeros((240, 320, 3), dtype=np.uint8)
    second = np.full((240, 320, 3), 255, dtype=np.uint8)

    buffer.update(first)
    buffer.update(second)

    latest = buffer.get_latest()
    assert latest is not None
    assert latest.frame_id == 2
    assert latest.timestamp == 1.0
    assert np.array_equal(latest.frame, second)


def test_frame_buffer_resizes_to_target_resolution(monkeypatch):
    buffer = DriveVideoFrameBuffer(width=320, height=240)
    source = np.zeros((120, 160, 3), dtype=np.uint8)
    resized = np.ones((240, 320, 3), dtype=np.uint8)
    calls = []

    def fake_resize(image, size):
        calls.append((image.shape, size))
        return resized

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.cv2.resize", fake_resize)

    buffer.update(source)

    latest = buffer.get_latest()
    assert calls == [((120, 160, 3), (320, 240))]
    assert latest is not None
    assert latest.frame.shape == (240, 320, 3)


def test_frame_buffer_preserves_native_resolution_when_upscale_only(monkeypatch):
    """upscale_only 时，源分辨率 ≥ 目标分辨率应保留原生帧，避免有损降采样。"""
    buffer = DriveVideoFrameBuffer(width=320, height=240, upscale_only=True)
    source = np.zeros((480, 640, 3), dtype=np.uint8)
    calls = []

    def fake_resize(image, size):
        calls.append(size)
        return image

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.cv2.resize", fake_resize)

    buffer.update(source)

    latest = buffer.get_latest()
    assert calls == []
    assert latest is not None
    assert latest.frame.shape == (480, 640, 3)


def test_frame_buffer_still_upscales_smaller_source_when_upscale_only(monkeypatch):
    """upscale_only 时，源分辨率 < 目标分辨率仍应上采样到目标尺寸。"""
    buffer = DriveVideoFrameBuffer(width=320, height=240, upscale_only=True)
    source = np.zeros((120, 160, 3), dtype=np.uint8)
    resized = np.ones((240, 320, 3), dtype=np.uint8)
    calls = []

    def fake_resize(image, size):
        calls.append((image.shape, size))
        return resized

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.cv2.resize", fake_resize)

    buffer.update(source)

    latest = buffer.get_latest()
    assert calls == [((120, 160, 3), (320, 240))]
    assert latest is not None
    assert latest.frame.shape == (240, 320, 3)


def test_frame_buffer_ignores_none_frame():
    buffer = DriveVideoFrameBuffer(width=320, height=240)

    buffer.update(None)

    assert buffer.get_latest() is None
    assert buffer.stats()["source_fps"] == 0.0


def test_frame_buffer_reports_real_source_fps():
    timestamps = iter([0.0, 1.0 / 30.0, 2.0 / 30.0, 3.0 / 30.0])
    buffer = DriveVideoFrameBuffer(width=320, height=240, clock=lambda: next(timestamps))
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    for _ in range(4):
        buffer.update(frame)

    assert round(buffer.stats()["source_fps"]) == 30


def test_frame_buffer_waits_for_new_frame():
    async def scenario():
        buffer = DriveVideoFrameBuffer(width=320, height=240)
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        waiter = asyncio.create_task(buffer.wait_for_new_frame(last_frame_id=0, timeout=0.1))
        await asyncio.sleep(0)

        buffer.update(frame)
        latest = await waiter

        assert latest is not None
        assert latest.frame_id == 1
        assert latest.frame is frame

    asyncio.run(scenario())


def test_frame_buffer_wait_for_new_frame_returns_existing_frame_immediately():
    async def scenario():
        buffer = DriveVideoFrameBuffer(width=320, height=240)
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        buffer.update(frame)

        latest = await buffer.wait_for_new_frame(last_frame_id=0, timeout=0.1)

        assert latest is not None
        assert latest.frame_id == 1

    asyncio.run(scenario())


def test_frame_buffer_wait_for_new_frame_returns_none_on_timeout():
    async def scenario():
        buffer = DriveVideoFrameBuffer(width=320, height=240)

        latest = await buffer.wait_for_new_frame(last_frame_id=0, timeout=0.001)

        assert latest is None

    asyncio.run(scenario())


def test_drive_api_bridge_webrtc_mode_updates_frame_buffer_without_mjpeg_throttle(monkeypatch):
    bridge = DriveApiBridge(auto_start=False, video_transport="webrtc")
    sent_payloads = []
    monkeypatch.setattr(bridge, "_send_frame", lambda *args, **kwargs: sent_payloads.append(args))

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    bridge.run_threaded(img_arr=frame, num_records=1, mode="user", recording=False)
    bridge.run_threaded(img_arr=frame, num_records=2, mode="user", recording=False)

    latest = bridge.frame_buffer.get_latest()
    assert latest is not None
    assert latest.frame_id == 2
    assert sent_payloads == []


def test_webrtc_video_track_only_emits_new_frames():
    timestamps = iter([0.0, 1.0 / 60.0])
    buffer = DriveVideoFrameBuffer(width=320, height=240)
    track = DriveWebRtcVideoTrack(buffer, fps=60, clock=lambda: next(timestamps))
    first = np.zeros((240, 320, 3), dtype=np.uint8)
    second = np.ones((240, 320, 3), dtype=np.uint8)

    buffer.update(first)
    first_output = asyncio.run(track.recv())
    repeat_output = asyncio.run(track.recv())
    buffer.update(second)
    second_output = asyncio.run(track.recv())

    assert first_output is not None
    assert repeat_output is None
    assert second_output is not None
    assert round(track.stats()["sent_fps"]) == 60
    assert track.stats()["sent_frames"] == 2
    assert track.stats()["stale_frames"] == 1


def test_drive_api_bridge_derives_http_api_base_from_ws_url():
    bridge = DriveApiBridge("wss://example.test:8443/api/drive/ws", auto_start=False)

    assert bridge.http_api_base == "https://example.test:8443/api/drive"


def test_drive_api_bridge_handles_webrtc_offer_signal(monkeypatch):
    bridge = DriveApiBridge(auto_start=False)
    handled = []
    monkeypatch.setattr(bridge, "_handle_webrtc_signal", handled.append)

    bridge._handle_message({
        "type": "webrtc_signal",
        "signal_type": "offer",
        "session_id": "session-1",
        "sdp": "offer-sdp",
        "description_type": "offer",
    })

    assert handled == [{
        "type": "webrtc_signal",
        "signal_type": "offer",
        "session_id": "session-1",
        "sdp": "offer-sdp",
        "description_type": "offer",
    }]


def test_drive_api_bridge_posts_answer_and_ice(monkeypatch):
    posted = []
    bridge = DriveApiBridge("ws://host:8000/api/drive/ws", auto_start=False)
    monkeypatch.setattr(bridge, "_post_json", lambda path, payload: posted.append((path, payload)))

    bridge._post_webrtc_answer("session-1", "answer-sdp")
    bridge._post_webrtc_ice("session-1", {"candidate": "candidate:1"})

    assert posted == [
        ("/webrtc/answer", {"session_id": "session-1", "sdp": "answer-sdp", "type": "answer"}),
        ("/webrtc/ice", {"session_id": "session-1", "source": "car", "candidate": {"candidate": "candidate:1"}}),
    ]


class FakeVideoFrame:
    def __init__(self, image, format):
        self.image = image
        self.format = format
        self.pts = None
        self.time_base = None


class FakeAvModule:
    class VideoFrame:
        @staticmethod
        def from_ndarray(image, format):
            return FakeVideoFrame(image, format)


def test_aiortc_video_track_converts_latest_frame(monkeypatch):
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.av", FakeAvModule)
    # 转换语义测试走「印章关闭」直通路径（默认即关；印章开启走副本，由
    # test_aiortc_video_track_stamp_default_off_env_can_enable 覆盖）
    monkeypatch.setenv("DRIVE_WEBRTC_FRAME_STAMP", "0")
    buffer = DriveVideoFrameBuffer(width=320, height=240)
    track = DriveAiortcVideoTrack(buffer, fps=60)
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    buffer.update(frame)
    output = asyncio.run(track.recv())

    assert isinstance(output, FakeVideoFrame)
    assert output.image is frame
    assert output.format == "rgb24"
    # 首帧语义（546c21b5，tests/test_drive_webrtc_track.py 锁定）：锚点帧 pts=0
    assert output.pts == 0
    assert output.time_base is not None


def test_aiortc_video_track_waits_for_next_frame(monkeypatch):
    async def scenario():
        monkeypatch.setattr("donkeycar.parts.drive_api_bridge.av", FakeAvModule)
        monkeypatch.setenv("DRIVE_WEBRTC_FRAME_STAMP", "0")
        buffer = DriveVideoFrameBuffer(width=320, height=240)
        # pacing=False：本测锁定「等真实新帧」语义。节拍补帧（默认开）下
        # 第二次 recv 可能在节拍槽返回重复帧，等待语义由
        # tests/test_drive_webrtc_track.py 的 pacing 用例覆盖。
        track = DriveAiortcVideoTrack(buffer, fps=60, pacing=False)
        first = np.zeros((240, 320, 3), dtype=np.uint8)
        second = np.ones((240, 320, 3), dtype=np.uint8)

        buffer.update(first)
        first_output = await track.recv()
        second_task = asyncio.create_task(track.recv())
        await asyncio.sleep(0)
        assert not second_task.done()

        buffer.update(second)
        second_output = await asyncio.wait_for(second_task, timeout=0.1)

        assert first_output.image is first
        assert second_output.image is second
        assert track.stats()["sent_frames"] == 2

    asyncio.run(scenario())


def test_aiortc_video_track_supports_120fps_pacing(monkeypatch):
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.av", FakeAvModule)
    monkeypatch.setenv("DRIVE_WEBRTC_FRAME_STAMP", "0")
    buffer = DriveVideoFrameBuffer(width=320, height=240)
    track = DriveAiortcVideoTrack(buffer, fps=120)
    assert track.interval == 1.0 / 120
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    buffer.update(frame)
    output = asyncio.run(track.recv())

    assert isinstance(output, FakeVideoFrame)
    assert output.image is frame


class FakePeerConnection:
    def __init__(self):
        self.tracks = []
        self.remote = None
        self.candidates = []
        self.localDescription = type("Description", (), {"sdp": "answer-sdp"})()

    def addTrack(self, track):
        self.tracks.append(track)

    async def setRemoteDescription(self, description):
        self.remote = description

    async def createAnswer(self):
        return type("Answer", (), {"sdp": "answer-sdp"})()

    async def setLocalDescription(self, answer):
        self.answer = answer
        self.localDescription = type("Description", (), {"sdp": "local-answer-sdp"})()

    async def addIceCandidate(self, candidate):
        self.candidates.append(candidate)


class FakeSessionDescription:
    def __init__(self, sdp, type):
        self.sdp = sdp
        self.type = type


class FakeIceCandidate:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeIceServer:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class FakeConfiguration:
    def __init__(self, iceServers):
        self.iceServers = iceServers


def test_drive_api_bridge_creates_aiortc_peer_from_offer(monkeypatch):
    created = []
    answers = []

    class RecordingPeerConnection(FakePeerConnection):
        def __init__(self):
            super().__init__()
            created.append(self)

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCPeerConnection", RecordingPeerConnection)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCSessionDescription", FakeSessionDescription)

    bridge = DriveApiBridge(auto_start=False)

    async def mock_post_webrtc_answer_async(session_id, sdp):
        answers.append((session_id, sdp))
    monkeypatch.setattr(bridge, "_post_webrtc_answer_async", mock_post_webrtc_answer_async)

    bridge._handle_webrtc_signal({
        "type": "webrtc_signal",
        "signal_type": "offer",
        "session_id": "session-1",
        "sdp": "offer-sdp",
        "description_type": "offer",
    })

    assert bridge.active_webrtc_session_id == "session-1"
    assert len(created) == 1
    assert len(created[0].tracks) == 1
    assert created[0].remote.sdp == "offer-sdp"
    assert answers == [("session-1", "answer-sdp")]


def test_drive_api_bridge_passes_ice_servers_to_aiortc_peer(monkeypatch):
    created = []
    servers = [{"urls": ["turn:192.168.3.96:3478?transport=udp"], "username": "donkey", "credential": "secret", "unknown": "ignored"}]

    class RecordingPeerConnection(FakePeerConnection):
        def __init__(self, configuration=None):
            super().__init__()
            self.configuration = configuration
            created.append(self)

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCPeerConnection", RecordingPeerConnection)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCSessionDescription", FakeSessionDescription)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCConfiguration", FakeConfiguration)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCIceServer", FakeIceServer)

    bridge = DriveApiBridge(auto_start=False, webrtc_ice_servers=servers)

    async def mock_post_webrtc_answer_async(_session_id, _sdp):
        pass
    monkeypatch.setattr(bridge, "_post_webrtc_answer_async", mock_post_webrtc_answer_async)

    bridge._handle_webrtc_signal({
        "type": "webrtc_signal",
        "signal_type": "offer",
        "session_id": "session-1",
        "sdp": "offer-sdp",
        "description_type": "offer",
    })

    assert created[0].configuration.iceServers[0].kwargs == {
        "urls": ["turn:192.168.3.96:3478?transport=udp"],
        "username": "donkey",
        "credential": "secret",
    }


def test_drive_api_bridge_posts_answer_before_set_local_description(monkeypatch, caplog):
    """setLocalDescription 阻塞或失败时 answer 也必须先回传。"""
    created = []
    answers = []

    class HangingSetLocal(FakePeerConnection):
        def __init__(self):
            super().__init__()
            created.append(self)

        async def setLocalDescription(self, answer):
            assert answers == [("session-x", "answer-sdp")]
            raise RuntimeError("setLocalDescription 失败")

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCPeerConnection", HangingSetLocal)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCSessionDescription", FakeSessionDescription)

    bridge = DriveApiBridge(auto_start=False)

    async def mock_post_webrtc_answer_async(session_id, sdp):
        answers.append((session_id, sdp))
    monkeypatch.setattr(bridge, "_post_webrtc_answer_async", mock_post_webrtc_answer_async)

    bridge._handle_webrtc_signal({
        "type": "webrtc_signal",
        "signal_type": "offer",
        "session_id": "session-x",
        "sdp": "offer-sdp",
        "description_type": "offer",
    })

    assert answers == [("session-x", "answer-sdp")]
    assert "RuntimeError" in caplog.text
    assert "setLocalDescription 失败" in bridge.webrtc_local_description_error
    assert bridge.webrtc_answer_sent_elapsed_ms is not None


def test_drive_api_bridge_posts_local_ice_candidates_from_sdp_once():
    posted = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"

    async def mock_post_webrtc_ice_async(session_id, candidate):
        posted.append((session_id, candidate))
    bridge._post_webrtc_ice_async = mock_post_webrtc_ice_async

    sdp = "\r\n".join([
        "v=0",
        "m=video 9 UDP/TLS/RTP/SAVPF 96",
        "a=mid:0",
        "a=candidate:1 1 udp 2130706431 192.168.1.2 5000 typ host",
        "a=candidate:2 1 udp 1694498815 203.0.113.10 3478 typ relay raddr 0.0.0.0 rport 0",
    ])

    bridge._post_local_ice_candidates_from_sdp("session-1", sdp)
    bridge._post_local_ice_candidates_from_sdp("session-1", sdp)

    assert posted == [
        ("session-1", {
            "candidate": "candidate:1 1 udp 2130706431 192.168.1.2 5000 typ host",
            "sdpMid": "0",
            "sdpMLineIndex": 0,
        }),
        ("session-1", {
            "candidate": "candidate:2 1 udp 1694498815 203.0.113.10 3478 typ relay raddr 0.0.0.0 rport 0",
            "sdpMid": "0",
            "sdpMLineIndex": 0,
        }),
    ]
    assert bridge.local_candidates_sent == 2


def test_drive_api_bridge_ignores_sdp_ice_for_stale_session():
    posted = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"
    bridge._post_webrtc_ice = lambda session_id, candidate: posted.append((session_id, candidate))

    bridge._post_local_ice_candidates_from_sdp("stale-session", "a=mid:0\na=candidate:1 1 udp 1 host 1 typ host")

    assert posted == []


def test_drive_api_bridge_reports_local_description_diagnostics(monkeypatch):
    sent = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"
    bridge.webrtc_peer = type("Peer", (), {
        "connectionState": "new",
        "iceConnectionState": "new",
        "iceGatheringState": "gathering",
    })()
    bridge.webrtc_local_description_error = "TimeoutError: TimeoutError()"
    bridge.webrtc_local_description_elapsed_ms = 2001.0
    monkeypatch.setattr(bridge, "_send_json", sent.append)
    monkeypatch.setattr(bridge.frame_buffer, "stats", lambda: {"source_fps": 58.0})
    monkeypatch.setattr(bridge.webrtc_track, "stats", lambda: {"sent_fps": 0.0, "stale_frames": 3})

    bridge._send_webrtc_stats()

    assert sent[0]["local_description_error"] == "TimeoutError: TimeoutError()"
    assert sent[0]["local_description_elapsed_ms"] == 2001.0


def test_drive_api_bridge_reports_answer_and_candidate_diagnostics(monkeypatch):
    sent = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"
    bridge.webrtc_peer = type("Peer", (), {
        "connectionState": "connected",
        "iceConnectionState": "completed",
        "iceGatheringState": "complete",
    })()
    bridge.webrtc_answer_sent_elapsed_ms = 42.0
    bridge.local_candidates_sent = 2
    monkeypatch.setattr(bridge, "_send_json", sent.append)
    monkeypatch.setattr(bridge.frame_buffer, "stats", lambda: {"source_fps": 58.0})
    monkeypatch.setattr(bridge.webrtc_track, "stats", lambda: {"sent_fps": 58.0, "stale_frames": 3})

    bridge._send_webrtc_stats()

    assert sent[0]["answer_sent_elapsed_ms"] == 42.0
    assert sent[0]["local_candidates_sent"] == 2


def test_drive_api_bridge_adds_matching_ice_candidate(monkeypatch):
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCIceCandidate", FakeIceCandidate)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.candidate_from_sdp", None)
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"
    bridge.webrtc_peer = FakePeerConnection()

    bridge._handle_webrtc_signal({
        "type": "webrtc_signal",
        "signal_type": "ice",
        "session_id": "session-1",
        "candidate": {"candidate": "candidate:1", "sdpMid": "0", "sdpMLineIndex": 0},
    })

    assert len(bridge.webrtc_peer.candidates) == 1
    assert bridge.webrtc_peer.candidates[0].kwargs == {
        "candidate": "candidate:1",
        "sdpMid": "0",
        "sdpMLineIndex": 0,
    }


def test_drive_api_bridge_ignores_ice_for_stale_session(monkeypatch):
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCIceCandidate", FakeIceCandidate)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.candidate_from_sdp", None)
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"
    bridge.webrtc_peer = FakePeerConnection()

    bridge._handle_webrtc_signal({
        "type": "webrtc_signal",
        "signal_type": "ice",
        "session_id": "stale-session",
        "candidate": {"candidate": "candidate:1"},
    })

    assert bridge.webrtc_peer.candidates == []


def test_drive_api_bridge_sends_webrtc_stats_when_session_active(monkeypatch):
    sent = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"
    bridge.webrtc_peer = type("Peer", (), {
        "connectionState": "connected",
        "iceConnectionState": "completed",
        "iceGatheringState": "complete",
    })()
    monkeypatch.setattr(bridge, "_send_json", sent.append)
    monkeypatch.setattr(bridge.frame_buffer, "stats", lambda: {"source_fps": 60.0})
    monkeypatch.setattr(bridge.webrtc_track, "stats", lambda: {"sent_fps": 59.0, "stale_frames": 2})

    bridge._send_webrtc_stats()

    assert sent == [{
        "type": "webrtc_stats",
        "session_id": "session-1",
        "source_fps": 60.0,
        "frame_width": None,
        "frame_height": None,
        "declared_fps": 60,
        "encoder": {},
        "arrival_gap_p50_ms": None,
        "arrival_gap_p95_ms": None,
        "recent_gaps_ms": None,
        "ts_tail_age_ms": None,
        "deque_len": None,
        "deque_span_ms": None,
        "deque_tail3": None,
        "send_loop": {"frames": 0, "encode_avg_ms": 0.0, "encode_work_ms": 0.0, "send_avg_ms": 0.0, "loop_avg_ms": 0.0},
        "push_total": 0,
        "push_dedup_skipped": 0,
        "push_appended": 0,
        "past_dedup1": 0,
        "past_resize": 0,
        "sent_fps": 59.0,
        "stale_frames": 2,
        "pts_bumps": 0,
        "peer_connection_state": "connected",
        "ice_connection_state": "completed",
        "ice_gathering_state": "complete",
        "local_description_error": None,
        "answer_error": None,
        "local_description_elapsed_ms": None,
        "answer_sent_elapsed_ms": None,
        "local_candidates_sent": 0,
        "clock_offset_ms": None,
        "clock_rtt_ms": None,
    }]


def test_drive_api_bridge_does_not_send_webrtc_stats_without_session(monkeypatch):
    sent = []
    bridge = DriveApiBridge(auto_start=False)
    monkeypatch.setattr(bridge, "_send_json", sent.append)

    bridge._send_webrtc_stats()

    assert sent == []


class FakeLocalCandidate:
    sdpMid = "0"
    sdpMLineIndex = 0

    def to_sdp(self):
        return "candidate:local"


def test_drive_api_bridge_posts_local_ice_candidate():
    posted = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"

    async def mock_post_webrtc_ice_async(session_id, candidate):
        posted.append((session_id, candidate))
    bridge._post_webrtc_ice_async = mock_post_webrtc_ice_async

    bridge._handle_local_ice_candidate(FakeLocalCandidate())

    assert posted == [("session-1", {
        "candidate": "candidate:local",
        "sdpMid": "0",
        "sdpMLineIndex": 0,
    })]


def test_drive_api_bridge_ignores_local_ice_without_session():
    posted = []
    bridge = DriveApiBridge(auto_start=False)

    async def mock_post_webrtc_ice_async(session_id, candidate):
        posted.append((session_id, candidate))
    bridge._post_webrtc_ice_async = mock_post_webrtc_ice_async

    bridge._handle_local_ice_candidate(FakeLocalCandidate())

    assert posted == []


def test_drive_api_bridge_parses_remote_ice_candidate(monkeypatch):
    parsed = []

    def fake_candidate_from_sdp(value):
        parsed.append(value)
        return {"parsed": value}

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.candidate_from_sdp", fake_candidate_from_sdp)
    bridge = DriveApiBridge(auto_start=False)

    candidate = bridge._build_remote_ice_candidate({
        "candidate": "candidate:remote",
        "sdpMid": "0",
        "sdpMLineIndex": 0,
    })

    assert parsed == ["candidate:remote"]
    assert candidate == {"parsed": "candidate:remote", "sdpMid": "0", "sdpMLineIndex": 0}


def test_drive_api_bridge_sends_heartbeat_without_active_session(monkeypatch):
    sent = []
    bridge = DriveApiBridge(auto_start=False)
    monkeypatch.setattr(bridge, "_send_json", sent.append)

    bridge._send_heartbeat()

    assert sent == [{"type": "heartbeat"}]


def test_drive_api_bridge_webrtc_mode_sends_periodic_heartbeat_without_session(monkeypatch):
    sent = []
    timestamps = iter([10.0, 10.0, 13.1, 13.1])
    bridge = DriveApiBridge(auto_start=False, video_transport="webrtc")
    bridge.connected = True
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.time.time", lambda: next(timestamps))
    monkeypatch.setattr(bridge, "_send_json", sent.append)

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    bridge.run_threaded(img_arr=frame)
    bridge.run_threaded(img_arr=frame)

    assert {"type": "heartbeat"} in sent


def test_drive_api_bridge_falls_back_to_mjpeg_when_webrtc_dependency_missing(monkeypatch):
    sent_frames = []
    bridge = DriveApiBridge(auto_start=False, video_transport="webrtc")
    bridge.connected = True
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCPeerConnection", None)
    monkeypatch.setattr(bridge, "_send_frame", lambda *args, **kwargs: sent_frames.append(args))
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.time.time", lambda: 10.0)

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    bridge.run_threaded(img_arr=frame, num_records=3, mode="user", recording=False)

    assert sent_frames == [(frame, 3, "user", False)]


def test_aiortc_video_track_reports_sent_stats(monkeypatch):
    timestamps = iter([0.0, 1.0 / 60.0])
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.av", FakeAvModule)
    buffer = DriveVideoFrameBuffer(width=320, height=240)
    track = DriveAiortcVideoTrack(buffer, fps=60, clock=lambda: next(timestamps))
    frame = np.zeros((240, 320, 3), dtype=np.uint8)

    buffer.update(frame)
    asyncio.run(track.recv())
    buffer.update(frame)
    asyncio.run(track.recv())

    stats = track.stats()
    assert round(stats["sent_fps"]) == 60
    assert stats["sent_frames"] == 2


def test_drive_api_bridge_falls_back_to_mjpeg_until_aiortc_track_sends(monkeypatch):
    sent_frames = []
    bridge = DriveApiBridge(auto_start=False, video_transport="webrtc")
    bridge.connected = True
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCPeerConnection", object)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.av", FakeAvModule)
    monkeypatch.setattr(bridge, "_send_frame", lambda *args, **kwargs: sent_frames.append(args))
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.time.time", lambda: 10.0)

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    bridge.run_threaded(img_arr=frame, num_records=3, mode="user", recording=False)

    assert sent_frames == [(frame, 3, "user", False)]


def test_drive_api_bridge_stops_mjpeg_fallback_after_aiortc_track_sends(monkeypatch):
    sent_frames = []
    bridge = DriveApiBridge(auto_start=False, video_transport="webrtc")
    bridge.connected = True
    bridge.aiortc_track = type("Track", (), {"sent_frames": 1})()
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCPeerConnection", object)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.av", FakeAvModule)
    monkeypatch.setattr(bridge, "_send_frame", lambda *args, **kwargs: sent_frames.append(args))
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.time.time", lambda: 10.0)

    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    bridge.run_threaded(img_arr=frame, num_records=3, mode="user", recording=False)

    assert sent_frames == []


def test_drive_api_bridge_handles_reconnect_simulator():
    bridge = DriveApiBridge(server_url="ws://localhost:8000/api/drive/ws", auto_start=False)
    bridge._handle_message({"type": "reconnect_simulator"})
    bridge._handle_message({"type": "reset_car"})

    assert bridge.reconnect_simulator is True
    assert bridge.reset_car is True

    outputs = bridge.run_threaded(img_arr=None, num_records=0, mode="user", recording=False)
    # outputs order: angle, throttle, mode, recording, buttons, reconnect_simulator, car_mode_cmd, reset_car, brake, estop
    assert len(outputs) == 10, f"expected 10 outputs, got {len(outputs)}: {outputs}"
    assert outputs[5] is True
    assert outputs[6] is None
    assert outputs[7] is True
    assert outputs[8] == 0.0
    assert outputs[9] is False
    assert bridge.reconnect_simulator is False
    assert bridge.reset_car is False


def test_drive_api_bridge_parses_brake_pedal():
    """brake 踏板 0..1：正常解析 + 钳制；缺失/畸形归 0，不残留旧值。"""
    bridge = DriveApiBridge(server_url="ws://localhost:8000/api/drive/ws", auto_start=False)

    bridge._handle_message({"angle": 0.1, "throttle": 0.5, "brake": 0.8})
    outputs = bridge.run_threaded(img_arr=None, num_records=0, mode="user", recording=False)
    assert outputs[8] == 0.8

    # 超界钳制到 0..1
    bridge._handle_message({"angle": 0.1, "throttle": 0.5, "brake": 1.7})
    assert bridge.brake == 1.0
    bridge._handle_message({"angle": 0.1, "throttle": 0.5, "brake": -0.4})
    assert bridge.brake == 0.0

    # 缺失字段即释放踏板（漂移 AUTO/按钮帧不带 brake）
    bridge._handle_message({"angle": 0.1, "throttle": 0.5})
    outputs = bridge.run_threaded(img_arr=None, num_records=0, mode="user", recording=False)
    assert outputs[8] == 0.0

    # 畸形值按 0 处理，不抛异常
    bridge._handle_message({"angle": 0.1, "throttle": 0.5, "brake": "not-a-number"})
    assert bridge.brake == 0.0


def test_drive_api_bridge_estop_latch_is_sticky():
    """B4 急停锁存：显式 estop 字段才更新；不带字段的帧不解除（与 brake 相反）。

    漂移 AUTO 引擎与按钮/录制帧不带 estop，绝不能因此解除急停保持；
    任意真值视为按下（fail-safe），显式 false 才解除。
    """
    bridge = DriveApiBridge(server_url="ws://localhost:8000/api/drive/ws", auto_start=False)

    bridge._handle_message({"angle": 0.0, "throttle": 0.0, "estop": True})
    outputs = bridge.run_threaded(img_arr=None, num_records=0, mode="user", recording=False)
    assert outputs[9] is True

    # 按钮/录制帧不带 estop → 保持锁存
    bridge._handle_message({"recording": True})
    outputs = bridge.run_threaded(img_arr=None, num_records=0, mode="user", recording=False)
    assert outputs[9] is True

    # 显式 false 解除
    bridge._handle_message({"angle": 0.0, "throttle": 0.0, "estop": False})
    outputs = bridge.run_threaded(img_arr=None, num_records=0, mode="user", recording=False)
    assert outputs[9] is False

    # 畸形真值视为按下（fail-safe：朝刹停方向失效）
    bridge._handle_message({"estop": "garbage"})
    assert bridge.estop is True


def test_drive_api_bridge_caches_last_num_records():
    bridge = DriveApiBridge(auto_start=False)

    bridge.run_threaded(img_arr=None, num_records=42, mode="user", recording=False)

    assert bridge.last_num_records == 42


def test_drive_api_bridge_handles_request_car_state(monkeypatch):
    sent = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.last_num_records = 123
    monkeypatch.setattr(bridge, "_send_json", sent.append)

    bridge._handle_message({"type": "request_car_state"})

    assert sent == [{
        "num_records": 123,
        "drive_mode": bridge.mode,
        "recording": bridge.recording,
    }]


def test_connect_loop_backs_off_after_clean_server_close(monkeypatch):
    """被服务端正常关闭（新车端接管）后必须退避重连，防连接风暴。"""
    import donkeycar.parts.drive_api_bridge as bridge_mod

    connects = []
    bridge_holder = {}

    class FakeWs:
        async def __aenter__(self):
            connects.append(time.monotonic())
            # 第 3 次连接即置停，保证新旧实现下测试都能确定性终止
            if len(connects) >= 3:
                bridge_holder["bridge"].running = False
            return self

        async def __aexit__(self, *args):
            return False

        def __aiter__(self):
            return self

        async def __anext__(self):
            # 服务端立即正常关闭（async for 正常结束，不抛异常）
            raise StopAsyncIteration

    class FakeWebsockets:
        connect_kwargs = []

        @staticmethod
        def connect(url, **kwargs):
            # 真实 websockets.connect 是异步上下文管理器工厂（非协程）。
            # 车端连接必须显式绕过代理 env（websockets>=14 为 proxy=None；
            # 代理会把 ws://127.0.0.1:<port> 转发到代理机自身的回环）
            FakeWebsockets.connect_kwargs.append(kwargs)
            return FakeWs()

    monkeypatch.setattr(bridge_mod, "websockets", FakeWebsockets())

    bridge = DriveApiBridge(auto_start=False, reconnect_interval=0.05)
    bridge_holder["bridge"] = bridge
    bridge.running = True

    asyncio.run(bridge._connect_loop())

    assert len(connects) == 3
    gap2 = connects[1] - connects[0]
    gap3 = connects[2] - connects[1]
    # 被正常关闭后的重连间隔应不小于退避值（留少量调度余量）；
    # 无退避的热重连两次间隔都趋近 0
    assert gap2 >= 0.04, f"第 2 次重连间隔 {gap2:.4f}s，缺少退避"
    assert gap3 >= 0.04, f"第 3 次重连间隔 {gap3:.4f}s，缺少退避"


    # 每次连接都显式绕过代理（老版本 websockets 无 proxy 参数时 kwargs 为空）
    assert all(kwargs.get("proxy", None) is None
               for kwargs in FakeWebsockets.connect_kwargs)


def test_connect_kwargs_bypass_proxy_when_supported():
    """websockets>=14 必须给出 proxy=None；老版本无需（不读代理 env）。"""
    from donkeycar.parts import drive_api_bridge as bridge_mod
    kwargs = bridge_mod.WS_NO_PROXY_KWARGS
    if "proxy" in kwargs:
        assert kwargs["proxy"] is None
    import inspect
    has_proxy_param = "proxy" in inspect.signature(
        bridge_mod.websockets.connect).parameters if bridge_mod.websockets else False
    assert ("proxy" in kwargs) == has_proxy_param


def test_post_json_bypasses_env_proxies(monkeypatch, tmp_path):
    from donkeycar.parts import drive_api_bridge as bridge_mod
    # 直连 session：trust_env=False 才能挡住 all_proxy env
    # （proxies={"http": None} 会被 requests merge_setting 删键，真机实测 502）
    assert bridge_mod._direct_session.trust_env is False
    # 隔离真实令牌文件：无令牌时 headers 应为空
    monkeypatch.delenv(DriveApiBridge.API_TOKEN_ENV, raising=False)
    monkeypatch.setattr(DriveApiBridge, "API_TOKEN_FILE",
                        tmp_path / "no_such.token")
    captured = {}

    class FakeResp:
        def raise_for_status(self):
            return None

    def fake_post(url, json=None, timeout=None, headers=None):
        captured.update(url=url, timeout=timeout, headers=headers)
        return FakeResp()

    monkeypatch.setattr(bridge_mod._direct_session, "post", fake_post)
    bridge = DriveApiBridge(auto_start=False,
                            server_url="ws://127.0.0.1:8000/api/drive/ws")
    bridge._post_json("/webrtc/answer", {"session_id": "s", "sdp": "x", "type": "answer"})
    assert "webrtc/answer" in captured["url"]
    assert captured["headers"] == {}


# ---------------- 端到端时延探针（video_timestamp + 时钟同步） ----------------

def test_drive_api_bridge_probe_flag_from_ctor_and_env(monkeypatch):
    assert DriveApiBridge(auto_start=False).latency_probe is False
    assert DriveApiBridge(auto_start=False, latency_probe=True).latency_probe is True
    monkeypatch.setenv("DRIVE_WEBRTC_LATENCY_PROBE", "1")
    assert DriveApiBridge(auto_start=False).latency_probe is True


def test_aiortc_video_track_stamp_default_off_env_can_enable(monkeypatch):
    from donkeycar.parts.video_timestamp import read_timestamp

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.av", FakeAvModule)
    ts = time.time()

    # 默认（无探针标志、无 env）：印章关闭——日常驾驶画面纯净，
    # 徽标降级回帧间隔口径；原帧直通，无副本。
    buffer_default = DriveVideoFrameBuffer(width=320, height=240)
    track_default = DriveAiortcVideoTrack(buffer_default, fps=60)
    assert track_default.frame_stamp is False
    frame_default = np.zeros((240, 320, 3), dtype=np.uint8)
    buffer_default.update(frame_default)
    output_default = asyncio.run(track_default.recv())
    assert output_default.image is frame_default
    assert read_timestamp(output_default.image) is None

    # env 显式开启（DRIVE_WEBRTC_FRAME_STAMP=1）：烧入印章——浏览器
    # 「真实 E2E」徽标与回环探针的像素通路依赖它；帧内容改写在副本上，
    # 不污染缓冲。
    monkeypatch.setenv("DRIVE_WEBRTC_FRAME_STAMP", "1")
    buffer_on = DriveVideoFrameBuffer(width=320, height=240)
    track_on = DriveAiortcVideoTrack(buffer_on, fps=60)
    assert track_on.frame_stamp is True
    frame_on = np.zeros((240, 320, 3), dtype=np.uint8)
    buffer_on.update(frame_on)
    buffer_on.latest = replace(buffer_on.latest, timestamp=ts)
    output_on = asyncio.run(track_on.recv())
    assert output_on.image is not frame_on  # 副本，不污染缓冲
    assert read_timestamp(output_on.image) is not None
    assert abs(read_timestamp(output_on.image) - ts) * 1e6 < 128

    # 探针标志恒开（默认 env 下也烧入）：显式探针要求必须可测
    buffer_probe = DriveVideoFrameBuffer(width=320, height=240)
    track_probe = DriveAiortcVideoTrack(buffer_probe, fps=60, latency_probe=True)
    assert track_probe.frame_stamp is True
    frame_probe = np.zeros((240, 320, 3), dtype=np.uint8)
    buffer_probe.update(frame_probe)
    output_probe = asyncio.run(track_probe.recv())
    assert read_timestamp(output_probe.image) is not None


def test_drive_api_bridge_syncs_clock_with_min_rtt_sample(monkeypatch):
    """假时钟驱动 _sync_clock：测量窗内时钟只按模拟 RTT 推进。

    真实 time.time 下 bridge 与 fake_get 各自取样，中间隔着事件循环调度
    开销——CI runner 一忙（macos 实测出现过 42ms 抖动）就会击穿 1.5ms
    容差。假时钟只在 fake_get 内推进，两侧读到完全相同的采样点，断言
    变成确定性的。
    """
    class _FakeClock:
        def __init__(self):
            self.now = 1000.0

        def time(self):
            return self.now

    clock = _FakeClock()

    async def scenario():
        responses = [
            {"server_time": 1000.0500},
            {"server_time": 1000.0400},  # RTT 最小：0.01
            {"server_time": 1000.0300},
        ]
        rtts = [0.03, 0.01, 0.05]
        local_stamps = []

        async def fake_get(path, timeout=3.0):
            assert path == "/time"
            t0 = clock.now
            clock.now += rtts.pop(0)
            local_stamps.append((t0, clock.now))
            return responses.pop(0)

        bridge = DriveApiBridge(auto_start=False)
        monkeypatch.setattr(bridge, "_get_json_async", fake_get)
        monkeypatch.setattr("donkeycar.parts.drive_api_bridge.time.time",
                            clock.time)
        await bridge._sync_clock(samples=3)

        # 选中 min-RTT 样本（第 2 个）：offset ≈ server - (本机 t0 + rtt/2)
        t0, t1 = local_stamps[1]
        rtt = t1 - t0
        # 假时钟下两侧样本严格同源，容差只是防御性余量
        assert abs(bridge.clock_rtt_ms - rtt * 1000.0) < 1.5
        expected_offset_ms = (1000.0400 - (t0 + rtt / 2.0)) * 1000.0
        assert abs(bridge.clock_offset_ms - expected_offset_ms) < 3.0
        assert bridge._last_clock_sync > 0

    asyncio.run(scenario())


def test_drive_api_bridge_clock_sync_failure_is_non_fatal(monkeypatch):
    async def scenario():
        async def boom(path, timeout=3.0):
            raise ConnectionError("backend down")

        bridge = DriveApiBridge(auto_start=False)
        monkeypatch.setattr(bridge, "_get_json_async", boom)
        # 不抛异常：失败保留上次结果（此处为初始 None）
        await bridge._sync_clock()

        assert bridge.clock_offset_ms is None
        assert bridge.clock_rtt_ms is None
        assert bridge._last_clock_sync == 0.0

    asyncio.run(scenario())


def test_drive_api_bridge_webrtc_stats_carry_clock_fields(monkeypatch):
    sent = []
    bridge = DriveApiBridge(auto_start=False)
    bridge.active_webrtc_session_id = "session-1"
    bridge.clock_offset_ms = 3.2
    bridge.clock_rtt_ms = 1.4
    monkeypatch.setattr(bridge, "_send_json", sent.append)
    monkeypatch.setattr(bridge.frame_buffer, "stats", lambda: {"source_fps": 60.0})
    monkeypatch.setattr(bridge.webrtc_track, "stats", lambda: {"sent_fps": 60.0, "stale_frames": 0})

    bridge._send_webrtc_stats()

    assert sent[0]["clock_offset_ms"] == 3.2
    assert sent[0]["clock_rtt_ms"] == 1.4


def test_drive_api_bridge_offer_failure_recorded_and_reported(monkeypatch, caplog):
    """offer→answer 任一环节抛异常：必须记录 answer_error 并随 stats 上报。

    该协程经 run_coroutine_threadsafe 调度、future 无人 await，异常若不
    显式捕获会被静默吞掉——真机曾表现为浏览器永久 MJPEG 降级且无日志。
    """
    import logging

    class BrokenRemotePeer(FakePeerConnection):
        async def setRemoteDescription(self, description):
            raise RuntimeError("setRemoteDescription 失败")

    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCPeerConnection",
                        BrokenRemotePeer)
    monkeypatch.setattr("donkeycar.parts.drive_api_bridge.RTCSessionDescription",
                        FakeSessionDescription)

    bridge = DriveApiBridge(auto_start=False)
    posted = []

    async def mock_post_webrtc_answer_async(session_id, sdp):
        posted.append((session_id, sdp))

    monkeypatch.setattr(bridge, "_post_webrtc_answer_async", mock_post_webrtc_answer_async)

    with caplog.at_level(logging.WARNING, logger="donkeycar.parts.drive_api_bridge"):
        bridge._handle_webrtc_signal({
            "type": "webrtc_signal",
            "signal_type": "offer",
            "session_id": "session-x",
            "sdp": "offer-sdp",
            "description_type": "offer",
        })

    # answer 未发出；异常被记录到 webrtc_answer_error 并产生 WARNING 日志
    assert posted == []
    assert bridge.webrtc_answer_error is not None
    assert "setRemoteDescription" in bridge.webrtc_answer_error
    assert any("WebRTC offer 处理失败" in r.message for r in caplog.records)

    # stats 携带 answer_error 字段
    bridge.active_webrtc_session_id = "session-x"
    sent = []
    monkeypatch.setattr(bridge, "_send_json", lambda payload: sent.append(payload))
    bridge._send_webrtc_stats()
    stats_payload = next(p for p in sent if p.get("type") == "webrtc_stats")
    assert stats_payload["answer_error"] == bridge.webrtc_answer_error


# ---------------- 预览编码分辨率上限（模拟器 1080p 时延修复） ----------------

def test_frame_buffer_caps_oversized_preview_frames():
    """1080p 原生帧超过上限 → 等比缩到上限内（640×360，宽高比保持、尺寸取偶）。"""
    buf = DriveVideoFrameBuffer(width=320, height=240, upscale_only=True,
                                max_width=640, max_height=480)
    frame1080 = np.zeros((1080, 1920, 3), dtype=np.uint8)
    latest = buf.update(frame1080)
    assert latest.frame.shape == (360, 640, 3)


def test_frame_buffer_cap_passthrough_small_and_native():
    """小于上限的帧不缩放；未设上限（None）保持原生直通。"""
    buf = DriveVideoFrameBuffer(width=320, height=240, upscale_only=True,
                                max_width=640, max_height=480)
    frame480 = np.zeros((480, 640, 3), dtype=np.uint8)
    assert buf.update(frame480).frame.shape == (480, 640, 3)

    native = DriveVideoFrameBuffer(width=320, height=240, upscale_only=True)
    frame1080 = np.zeros((1080, 1920, 3), dtype=np.uint8)
    assert native.update(frame1080).frame.shape == (1080, 1920, 3)


def test_frame_buffer_cap_applies_without_upscale_only():
    """上限对非 upscale_only 路径同样生效（超限帧优先缩到上限而非拉伸到目标尺寸）。"""
    buf = DriveVideoFrameBuffer(width=320, height=240,
                                max_width=640, max_height=480)
    frame1080 = np.zeros((1080, 1920, 3), dtype=np.uint8)
    assert buf.update(frame1080).frame.shape == (360, 640, 3)


def test_bridge_preview_max_resolution_precedence(monkeypatch):
    for name in ("DRIVE_WEBRTC_PREVIEW_MAX_WIDTH", "DRIVE_WEBRTC_PREVIEW_MAX_HEIGHT"):
        monkeypatch.delenv(name, raising=False)
    bridge = DriveApiBridge(auto_start=False)
    assert bridge.frame_buffer.max_width == 1920
    assert bridge.frame_buffer.max_height == 1440

    # 显式参数优先；0 关闭（None 传给 buffer）
    bridge = DriveApiBridge(auto_start=False,
                            webrtc_preview_max_width=800, webrtc_preview_max_height=600)
    assert (bridge.frame_buffer.max_width, bridge.frame_buffer.max_height) == (800, 600)
    bridge = DriveApiBridge(auto_start=False,
                            webrtc_preview_max_width=0, webrtc_preview_max_height=0)
    assert bridge.frame_buffer.max_width is None
    assert bridge.frame_buffer.max_height is None

    # env 覆盖默认
    monkeypatch.setenv("DRIVE_WEBRTC_PREVIEW_MAX_WIDTH", "1280")
    monkeypatch.setenv("DRIVE_WEBRTC_PREVIEW_MAX_HEIGHT", "720")
    bridge = DriveApiBridge(auto_start=False)
    assert (bridge.frame_buffer.max_width, bridge.frame_buffer.max_height) == (1280, 720)

    # env 非法值回落默认
    monkeypatch.setenv("DRIVE_WEBRTC_PREVIEW_MAX_WIDTH", "abc")
    bridge = DriveApiBridge(auto_start=False)
    assert bridge.frame_buffer.max_width == 1920


def test_webrtc_stats_includes_frame_size_and_declared_fps():
    bridge = DriveApiBridge(auto_start=False, preserve_source_resolution=True)
    sent = {}
    bridge._send_json = lambda payload: sent.update(payload)
    bridge.active_webrtc_session_id = "test-session"
    frame = np.zeros((960, 1280, 3), dtype=np.uint8)
    bridge.frame_buffer.update(frame)
    bridge._send_webrtc_stats()
    assert sent["frame_width"] == 1280
    assert sent["frame_height"] == 960
    assert sent["declared_fps"] == 60
    assert isinstance(sent.get("encoder"), dict)


def test_drive_api_bridge_rejects_malformed_numeric_fields_and_zeroes_control():
    """非法控制值必须整条拒绝并归零，不能保留旧油门或半更新。"""
    for invalid in (
        "not-a-number",
        {"nested": True},
        None,
        float("nan"),
        float("inf"),
        -float("inf"),
        10,
        -10,
    ):
        bridge = DriveApiBridge(auto_start=False)
        bridge.angle = 0.25
        bridge.throttle = -0.1

        bridge._handle_message({"angle": invalid})

        assert bridge.angle == 0.0
        assert bridge.throttle == 0.0

    bridge = DriveApiBridge(auto_start=False)
    bridge.angle = 0.25
    bridge.throttle = -0.1
    bridge._handle_message({"angle": 0.4, "throttle": "bad"})
    assert bridge.angle == 0.0
    assert bridge.throttle == 0.0

    bridge._handle_message({"angle": -1.0, "throttle": 1.0})
    assert bridge.angle == -1.0
    assert bridge.throttle == 1.0
