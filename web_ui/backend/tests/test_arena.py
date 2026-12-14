import importlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import collect_route_paths

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))



class FakePilot:
    last_image = None
    run_count = 0
    shutdown_count = 0

    def __init__(self):
        self.loaded_path = None

    def load(self, path):
        self.loaded_path = path

    def run(self, image):
        FakePilot.last_image = image
        FakePilot.run_count += 1
        return 0.25, 0.5

    def shutdown(self):
        FakePilot.shutdown_count += 1


def make_client(monkeypatch):
    arena = importlib.import_module("routers.arena")
    arena = importlib.reload(arena)
    FakePilot.last_image = None
    FakePilot.run_count = 0
    FakePilot.shutdown_count = 0

    monkeypatch.setattr(arena, "get_model_by_type", lambda model_type, cfg: FakePilot())
    monkeypatch.setattr(arena, "load_car_config", lambda config_path=None: SimpleNamespace())
    monkeypatch.setattr(arena, "load_record_image", lambda record: np.zeros((120, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(arena.tub_router, "current_records", [
        {
            "_index": 0,
            "cam/image_array": "0_cam_image_array_.jpg",
            "user/angle": 0.1,
            "user/throttle": 0.2,
        }
    ])
    monkeypatch.setattr(arena.tub_router, "current_tub_path", "/tmp/tub")

    app = FastAPI()
    app.include_router(arena.router, prefix="/api/arena")
    return TestClient(app), arena


def test_main_registers_arena_router():
    main = importlib.import_module("main")
    routes = collect_route_paths(main.app.routes)
    assert "/api/arena/model-types" in routes


def test_processing_config_provides_noop_crop_defaults():
    from routers import arena

    request = arena.PredictRequest(record_index=0, pre_transformations=["CROP"])
    cfg = arena._build_processing_config(None, request)

    assert cfg.ROI_CROP_LEFT == 0
    assert cfg.ROI_CROP_TOP == 0
    assert cfg.ROI_CROP_RIGHT == 0
    assert cfg.ROI_CROP_BOTTOM == 0


def test_list_models_includes_all_arena_model_formats(tmp_path):
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    for name in ["pilot.h5", "pilot.tflite", "pilot.savedmodel", "pilot.trt",
                 "pilot.aidem", "loss.png"]:
        (models_dir / name).write_text("model")

    from routers import arena

    client = TestClient(FastAPI())
    client.app.include_router(arena.router, prefix="/api/arena")

    response = client.get("/api/arena/models", params={"working_dir": str(tmp_path)})

    assert response.status_code == 200
    names = {item["name"] for item in response.json()["models"]}
    assert names == {"pilot.h5", "pilot.tflite", "pilot.savedmodel", "pilot.trt",
                     "pilot.aidem"}


def test_model_types_include_aidlite_linear():
    from routers import arena

    client = TestClient(FastAPI())
    client.app.include_router(arena.router, prefix="/api/arena")

    response = client.get("/api/arena/model-types")

    assert response.status_code == 200
    assert "aidlite_linear" in response.json()["model_types"]


def test_list_models_with_aidlite_type_returns_only_aidem(tmp_path):
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    for name in ["pilot.aidem", "pilot.tflite", "pilot.h5"]:
        (models_dir / name).write_text("model")

    from routers import arena

    client = TestClient(FastAPI())
    client.app.include_router(arena.router, prefix="/api/arena")

    response = client.get(
        "/api/arena/models",
        params={"working_dir": str(tmp_path), "model_type": "aidlite_linear"},
    )

    assert response.status_code == 200
    models = response.json()["models"]
    assert [item["name"] for item in models] == ["pilot.aidem"]
    assert models[0]["format"] == "aidem"


def test_list_models_includes_savedmodel_directory(tmp_path):
    models_dir = tmp_path / "models"
    savedmodel_dir = models_dir / "pilot.savedmodel"
    savedmodel_dir.mkdir(parents=True)
    (savedmodel_dir / "saved_model.pb").write_text("pb")

    from routers import arena

    client = TestClient(FastAPI())
    client.app.include_router(arena.router, prefix="/api/arena")

    response = client.get("/api/arena/models", params={"working_dir": str(tmp_path)})

    assert response.status_code == 200
    models = {item["name"]: item for item in response.json()["models"]}
    assert "pilot.savedmodel" in models
    assert models["pilot.savedmodel"]["format"] == "savedmodel"


def test_load_pilot_accepts_savedmodel_directory(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    savedmodel_dir = tmp_path / "pilot.savedmodel"
    savedmodel_dir.mkdir()
    (savedmodel_dir / "saved_model.pb").write_text("pb")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(savedmodel_dir),
            "model_type": "linear",
            "config_path": str(tmp_path),
        },
    )

    assert load_response.status_code == 200
    assert load_response.json()["pilot"]["name"] == "pilot.savedmodel"


def test_load_car_config_merges_base_config_and_myconfig(tmp_path):
    (tmp_path / "config.py").write_text("IMAGE_H = 120\nIMAGE_W = 160\nIMAGE_DEPTH = 3\n")
    (tmp_path / "myconfig.py").write_text("IMAGE_H = 240\n")

    from routers import arena

    cfg = arena.load_car_config(str(tmp_path))

    assert cfg.IMAGE_H == 240
    assert cfg.IMAGE_W == 160
    assert cfg.IMAGE_DEPTH == 3


def test_load_car_config_reuses_config_until_files_change(monkeypatch, tmp_path):
    (tmp_path / "config.py").write_text("IMAGE_H = 120\nIMAGE_W = 160\nIMAGE_DEPTH = 3\n")
    (tmp_path / "myconfig.py").write_text("IMAGE_H = 240\n")
    os.utime(tmp_path / "config.py", (1_600_000_000, 1_600_000_000))
    os.utime(tmp_path / "myconfig.py", (1_600_000_001, 1_600_000_001))

    from routers import arena

    calls = {"count": 0}
    real_load_config = arena.load_config

    def counting_load_config(config_file):
        calls["count"] += 1
        return real_load_config(config_file)

    monkeypatch.setattr(arena, "load_config", counting_load_config)

    cfg1 = arena.load_car_config(str(tmp_path))
    cfg2 = arena.load_car_config(str(tmp_path))

    assert cfg1 is cfg2  # 文件未变化时复用同一 Config 对象，不重复解析
    assert cfg1.IMAGE_H == 240
    assert calls["count"] == 1

    # myconfig.py 变化 → 下次调用重新加载
    (tmp_path / "myconfig.py").write_text("IMAGE_H = 300\n")
    os.utime(tmp_path / "myconfig.py", (1_700_000_000, 1_700_000_000))

    cfg3 = arena.load_car_config(str(tmp_path))

    assert calls["count"] == 2
    assert cfg3.IMAGE_H == 300


def test_load_and_unload_pilot(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )

    assert load_response.status_code == 200
    pilot = load_response.json()["pilot"]
    assert pilot["name"] == "pilot.tflite"
    assert pilot["model_type"] == "tflite_linear"

    list_response = client.get("/api/arena/pilots")
    assert [item["id"] for item in list_response.json()["pilots"]] == [pilot["id"]]

    delete_response = client.delete(f"/api/arena/pilots/{pilot['id']}")
    assert delete_response.status_code == 200
    assert client.get("/api/arena/pilots").json()["pilots"] == []
    # 卸载必须释放解释器（NPU 模型持有硬件上下文）
    assert FakePilot.shutdown_count == 1


def test_load_pilot_aidlite_linear(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.aidem"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "aidlite_linear",
            "config_path": str(tmp_path),
        },
    )

    assert load_response.status_code == 200
    pilot = load_response.json()["pilot"]
    assert pilot["name"] == "pilot.aidem"
    assert pilot["model_type"] == "aidlite_linear"


def test_predict_returns_user_and_pilot_values(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]

    response = client.post(
        f"/api/arena/pilots/{pilot_id}/predict",
        json={"record_index": 0, "config_path": str(tmp_path)},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["record_index"] == 0
    assert payload["user"] == {"angle": 0.1, "throttle": 0.2}
    assert payload["pilot"] == {"angle": 0.25, "throttle": 0.5}


def test_predict_applies_image_processing(monkeypatch, tmp_path):
    client, arena = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")
    processed = np.ones((120, 160, 3), dtype=np.uint8)

    def apply_processing(image, cfg, request):
        assert request.pre_transformations == ["CROP"]
        assert request.post_transformations == ["RGB2GRAY"]
        assert request.brightness == 0.2
        return processed

    monkeypatch.setattr(arena, "apply_image_processing", apply_processing)

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]

    response = client.post(
        f"/api/arena/pilots/{pilot_id}/predict",
        json={
            "record_index": 0,
            "config_path": str(tmp_path),
            "pre_transformations": ["CROP"],
            "post_transformations": ["RGB2GRAY"],
            "brightness": 0.2,
        },
    )

    assert response.status_code == 200
    assert FakePilot.last_image is processed


def test_preview_returns_image_response(monkeypatch, tmp_path):
    client, arena = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    def draw_line(angle, throttle, image, rgb):
        image[0, 0] = rgb

    monkeypatch.setattr(arena, "draw_control_line", draw_line)

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]

    response = client.get(f"/api/arena/pilots/{pilot_id}/preview", params={"record_index": 0})

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")
    assert FakePilot.run_count == 1


def test_predictions_returns_limited_points(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]

    response = client.post(
        f"/api/arena/pilots/{pilot_id}/predictions",
        json={"start": 0, "limit": 1, "config_path": str(tmp_path)},
    )

    assert response.status_code == 200
    assert response.json()["points"] == [
        {
            "index": 0,
            "user_angle": 0.1,
            "user_throttle": 0.2,
            "pilot_angle": 0.25,
            "pilot_throttle": 0.5,
        }
    ]


def test_predictions_apply_image_processing_options(monkeypatch, tmp_path):
    client, arena = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")
    processed = np.ones((120, 160, 3), dtype=np.uint8)

    def apply_processing(image, cfg, request):
        assert request.pre_transformations == ["CROP"]
        assert request.augmentations == ["BLUR"]
        assert request.post_transformations == ["RGB2GRAY"]
        assert request.brightness == 0.2
        assert request.blur == 1.5
        return processed

    monkeypatch.setattr(arena, "apply_image_processing", apply_processing)

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]

    response = client.post(
        f"/api/arena/pilots/{pilot_id}/predictions",
        json={
            "start": 0,
            "limit": 1,
            "config_path": str(tmp_path),
            "pre_transformations": ["CROP"],
            "augmentations": ["BLUR"],
            "post_transformations": ["RGB2GRAY"],
            "brightness": 0.2,
            "blur": 1.5,
        },
    )

    assert response.status_code == 200
    assert FakePilot.last_image is processed


def test_predict_uses_cache_for_same_processing_options(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]
    payload = {"record_index": 0, "config_path": str(tmp_path), "pre_transformations": ["CROP"]}

    first_response = client.post(f"/api/arena/pilots/{pilot_id}/predict", json=payload)
    second_response = client.post(f"/api/arena/pilots/{pilot_id}/predict", json=payload)

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert FakePilot.run_count == 1


def test_predict_cache_separates_processing_options(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]

    first_response = client.post(
        f"/api/arena/pilots/{pilot_id}/predict",
        json={"record_index": 0, "config_path": str(tmp_path), "pre_transformations": ["CROP"]},
    )
    second_response = client.post(
        f"/api/arena/pilots/{pilot_id}/predict",
        json={"record_index": 0, "config_path": str(tmp_path), "pre_transformations": ["RGB2GRAY"]},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert FakePilot.run_count == 2


def test_unload_pilot_clears_prediction_cache(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]
    payload = {"record_index": 0, "config_path": str(tmp_path)}

    assert client.post(f"/api/arena/pilots/{pilot_id}/predict", json=payload).status_code == 200
    assert client.delete(f"/api/arena/pilots/{pilot_id}").status_code == 200

    second_load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    second_pilot_id = second_load_response.json()["pilot"]["id"]

    assert client.post(f"/api/arena/pilots/{second_pilot_id}/predict", json=payload).status_code == 200
    assert FakePilot.run_count == 2


def test_compute_prediction_metrics_reports_user_pilot_deviation():
    from routers import arena

    points = [
        {"index": 0, "user_angle": 0.0, "user_throttle": 0.2, "pilot_angle": 0.1, "pilot_throttle": 0.5},
        {"index": 1, "user_angle": 0.5, "user_throttle": -0.2, "pilot_angle": 0.6, "pilot_throttle": -0.3},
        {"index": 2, "user_angle": -0.5, "user_throttle": 0.0, "pilot_angle": -0.4, "pilot_throttle": 0.1},
    ]

    summary = arena.compute_prediction_metrics(points)

    angle = summary["angle"]
    assert angle["count"] == 3
    assert angle["bias"] == pytest.approx(0.1)       # mean(pilot - user) = (0.1+0.1+0.1)/3
    assert angle["mae"] == pytest.approx(0.1)
    assert angle["rmse"] == pytest.approx(0.1)
    assert angle["max_abs_error"] == pytest.approx(0.1)

    throttle = summary["throttle"]                   # errors: +0.3, -0.1, +0.1
    assert throttle["count"] == 3
    assert throttle["bias"] == pytest.approx(0.1)
    assert throttle["mae"] == pytest.approx(0.5 / 3)
    assert throttle["rmse"] == pytest.approx(((0.09 + 0.01 + 0.01) / 3) ** 0.5)
    assert throttle["max_abs_error"] == pytest.approx(0.3)


def test_compute_prediction_metrics_excludes_non_finite_values():
    from routers import arena

    points = [
        # throttle 对含 NaN/Inf 的帧不参与统计
        {"index": 0, "user_angle": 0.0, "user_throttle": float("nan"), "pilot_angle": 0.1, "pilot_throttle": 0.2},
        {"index": 1, "user_angle": 0.5, "user_throttle": 0.1, "pilot_angle": 0.6, "pilot_throttle": float("inf")},
        {"index": 2, "user_angle": -0.5, "user_throttle": 0.3, "pilot_angle": -0.4, "pilot_throttle": 0.4},
    ]

    summary = arena.compute_prediction_metrics(points)

    assert summary["angle"]["count"] == 3
    assert summary["throttle"]["count"] == 1       # 仅 index 2 两值均有限
    assert summary["throttle"]["bias"] == pytest.approx(0.1)

    empty = arena.compute_prediction_metrics([])
    assert empty["angle"] is None
    assert empty["throttle"] is None


def test_predictions_response_includes_summary_metrics(monkeypatch, tmp_path):
    client, _ = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    pilot_id = load_response.json()["pilot"]["id"]

    response = client.post(
        f"/api/arena/pilots/{pilot_id}/predictions",
        json={"start": 0, "limit": 1, "config_path": str(tmp_path)},
    )

    assert response.status_code == 200
    summary = response.json()["summary"]
    # FakePilot 恒返回 (0.25, 0.5)；record user = (0.1, 0.2) → 误差 (0.15, 0.30)
    assert summary["angle"]["mae"] == pytest.approx(0.15)
    assert summary["angle"]["bias"] == pytest.approx(0.15)
    assert summary["throttle"]["mae"] == pytest.approx(0.3)
    assert summary["throttle"]["count"] == 1


def test_predict_does_not_reload_config_per_frame(monkeypatch, tmp_path):
    """config 按 mtime 缓存：predict 热路径不得逐帧重编译 car config（回归护栏）。

    注意：predict 每帧调用 load_car_config 是设计使然（命中 mtime 缓存、开销可忽略）；
    本测试锁的是其内部昂贵的 load_config 编译只发生一次。
    """
    (tmp_path / "config.py").write_text("IMAGE_H = 120\nIMAGE_W = 160\nIMAGE_DEPTH = 3\n")
    (tmp_path / "myconfig.py").write_text("")

    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    # make_client 会 reload 模块并 monkeypatch load_car_config；先捕获 reload 前的真函数
    arena_mod = importlib.import_module("routers.arena")
    real_load_car_config = arena_mod.load_car_config
    real_load_config = arena_mod.load_config

    client, arena = make_client(monkeypatch)
    monkeypatch.setattr(arena, "load_car_config", real_load_car_config)
    monkeypatch.setattr(arena.tub_router, "current_records", [
        {"_index": i, "cam/image_array": f"{i}_cam_image_array_.jpg", "user/angle": 0.1, "user/throttle": 0.2}
        for i in range(3)
    ])

    calls = {"count": 0}

    def counting_load_config(config_file):
        calls["count"] += 1
        return real_load_config(config_file)

    monkeypatch.setattr(arena, "load_config", counting_load_config)

    load_response = client.post(
        "/api/arena/pilots/load",
        json={
            "model_path": str(model_path),
            "model_type": "tflite_linear",
            "config_path": str(tmp_path),
        },
    )
    assert load_response.status_code == 200, load_response.text
    pilot_id = load_response.json()["pilot"]["id"]

    for record_index in range(3):
        response = client.post(
            f"/api/arena/pilots/{pilot_id}/predict",
            json={"record_index": record_index, "config_path": str(tmp_path)},
        )
        assert response.status_code == 200, response.text

    # load 时编译 1 次；三次 predict 全部命中 mtime 缓存，不得重复编译
    assert calls["count"] == 1, f"config 被重复编译 {calls['count']} 次"


def test_list_models_surfaces_aidem_in_conversion_subdir(tmp_path):
    """AIMO 云转自包含子目录：列表以 <目录>/<文件> 透出 .aidem（跳过 x86 变体）。"""
    models_dir = tmp_path / "models"
    sub = models_dir / "pilot_save_path"
    sub.mkdir(parents=True)
    (sub / "pilot_qcs6490_w8a8.qnn240.ctx.bin.aidem").write_text("ctx")
    (sub / "libpilot_qcs6490_w8a8.qnn240.x86.so.aidem").write_text("x86")
    (sub / "qnn_model_info.json").write_text("{}")
    # 无关子目录（savedmodel 已单独处理）不应重复收录
    (models_dir / "pilot.savedmodel").mkdir()

    from routers import arena

    client = TestClient(FastAPI())
    client.app.include_router(arena.router, prefix="/api/arena")

    response = client.get(
        "/api/arena/models",
        params={"working_dir": str(tmp_path), "model_type": "aidlite_linear"},
    )

    assert response.status_code == 200
    models = response.json()["models"]
    assert [item["name"] for item in models] == [
        "pilot_save_path/pilot_qcs6490_w8a8.qnn240.ctx.bin.aidem",
    ]
    assert models[0]["format"] == "aidem"
    assert models[0]["path"] == str(
        sub / "pilot_qcs6490_w8a8.qnn240.ctx.bin.aidem"
    )


def test_list_models_subdir_respects_extension_filter(tmp_path):
    models_dir = tmp_path / "models"
    sub = models_dir / "conv"
    sub.mkdir(parents=True)
    (sub / "pilot.ctx.bin.aidem").write_text("ctx")
    (sub / "pilot.tflite").write_text("tflite")

    from routers import arena

    client = TestClient(FastAPI())
    client.app.include_router(arena.router, prefix="/api/arena")

    response = client.get(
        "/api/arena/models",
        params={"working_dir": str(tmp_path), "model_type": "tflite_linear"},
    )

    names = {item["name"] for item in response.json()["models"]}
    assert names == {"conv/pilot.tflite"}


def test_predict_cache_misses_after_tub_switch(monkeypatch, tmp_path):
    """#494：缓存键含 tub 身份与物理 _index——换 tub / 删记录后同一下标不得命中旧缓存。"""
    client, arena = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    pilot_id = client.post(
        "/api/arena/pilots/load",
        json={"model_path": str(model_path), "model_type": "tflite_linear",
              "config_path": str(tmp_path)},
    ).json()["pilot"]["id"]
    payload = {"record_index": 0, "config_path": str(tmp_path)}

    # tub A 上预测一次（进缓存）
    assert client.post(f"/api/arena/pilots/{pilot_id}/predict", json=payload).status_code == 200
    assert FakePilot.run_count == 1

    # 换 tub B：同 record_index=0 但 tub 路径与物理 _index 都不同 → 必须重新推理
    monkeypatch.setattr(arena.tub_router, "current_tub_path", "/tmp/tub_b")
    monkeypatch.setattr(arena.tub_router, "current_records", [
        {
            "_index": 7,
            "cam/image_array": "7_cam_image_array_.jpg",
            "user/angle": -0.3,
            "user/throttle": 0.4,
        }
    ])
    resp = client.post(f"/api/arena/pilots/{pilot_id}/predict", json=payload)
    assert resp.status_code == 200
    assert FakePilot.run_count == 2, "换 tub 后同一下标不得命中旧缓存"


def test_predict_cache_misses_after_record_deletion_reload(monkeypatch, tmp_path):
    """#494：同 tub 删除记录后重载，record_index 前移指向不同物理 _index → 不命中旧缓存。"""
    client, arena = make_client(monkeypatch)
    model_path = tmp_path / "pilot.tflite"
    model_path.write_text("model")

    pilot_id = client.post(
        "/api/arena/pilots/load",
        json={"model_path": str(model_path), "model_type": "tflite_linear",
              "config_path": str(tmp_path)},
    ).json()["pilot"]["id"]
    payload = {"record_index": 0, "config_path": str(tmp_path)}

    assert client.post(f"/api/arena/pilots/{pilot_id}/predict", json=payload).status_code == 200
    assert FakePilot.run_count == 1

    # 同一 tub，删除首条后重载：position 0 现在指向 _index=1
    monkeypatch.setattr(arena.tub_router, "current_records", [
        {
            "_index": 1,
            "cam/image_array": "1_cam_image_array_.jpg",
            "user/angle": 0.0,
            "user/throttle": 0.1,
        }
    ])
    resp = client.post(f"/api/arena/pilots/{pilot_id}/predict", json=payload)
    assert resp.status_code == 200
    assert FakePilot.run_count == 2, "删除重载后同一下标指向不同物理记录，不得命中旧缓存"


def test_list_models_newest_modified_first(tmp_path):
    """Issue #744：按修改时间倒序（与 trainer /models 同口径），新训练的在前。"""
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    (models_dir / "aaa_old.tflite").write_bytes(b"a")
    (models_dir / "zzz_new.tflite").write_bytes(b"b")
    os.utime(models_dir / "aaa_old.tflite", (1_700_000_000, 1_700_000_000))
    os.utime(models_dir / "zzz_new.tflite", (1_700_000_200, 1_700_000_200))

    from routers import arena

    client = TestClient(FastAPI())
    client.app.include_router(arena.router, prefix="/api/arena")

    response = client.get("/api/arena/models", params={"working_dir": str(tmp_path)})

    assert response.status_code == 200
    assert [i["name"] for i in response.json()["models"]] == ["zzz_new.tflite", "aaa_old.tflite"]
