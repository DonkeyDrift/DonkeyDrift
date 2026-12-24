import io
import os
import sys
import zipfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _build_client():
    from routers import trainer as trainer_router

    app = FastAPI()
    app.include_router(trainer_router.router, prefix="/api/trainer")
    return TestClient(app)


def test_list_models_newest_modified_first(tmp_path):
    """Issue #744：按修改时间倒序，新训练的模型不被文件名字母序沉到底部。

    覆盖文件、SavedModel 目录与子目录 .aidem 三类条目一起排序。
    """
    models_dir = tmp_path / "models"
    sub = models_dir / "aimo_out"
    sub.mkdir(parents=True)
    (models_dir / "DKG-1.tflite").write_bytes(b"a")
    (models_dir / "pilot_new.savedmodel").mkdir()
    (sub / "pilot_qcs6490.ctx.bin.aidem").write_bytes(b"c")
    # 字母序 D < aimo_out/ < p；时间序故意反过来：pilot_new 最新、aidem 次之、DKG 最旧
    os.utime(models_dir / "DKG-1.tflite", (1_700_000_000, 1_700_000_000))
    os.utime(sub / "pilot_qcs6490.ctx.bin.aidem", (1_700_000_100, 1_700_000_100))
    os.utime(models_dir / "pilot_new.savedmodel", (1_700_000_200, 1_700_000_200))

    with _build_client() as client:
        resp = client.get("/api/trainer/models", params={"working_dir": str(tmp_path)})

    assert resp.status_code == 200
    names = [i["name"] for i in resp.json()["models"]]
    assert names == [
        "pilot_new.savedmodel",
        "aimo_out/pilot_qcs6490.ctx.bin.aidem",
        "DKG-1.tflite",
    ]


def test_import_model_writes_tflite_into_models_dir(tmp_path):
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("my-model.tflite", b"\x00\x01\x02\x03", "application/octet-stream")},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] is True
    assert body["name"] == "my-model.tflite"
    assert body["size"] == 4
    dest = tmp_path / "models" / "my-model.tflite"
    assert dest.is_file()
    assert dest.read_bytes() == b"\x00\x01\x02\x03"


def test_import_model_rejects_unsupported_extension(tmp_path):
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("notes.txt", b"data", "application/octet-stream")},
        )

    assert resp.status_code == 400
    assert not (tmp_path / "models" / "notes.txt").exists()


def test_import_model_accepts_h5_and_lists_it(tmp_path):
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("pilot.h5", b"h5data", "application/octet-stream")},
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == "pilot.h5"

        listed = client.get("/api/trainer/models", params={"working_dir": str(tmp_path)})

    assert listed.status_code == 200
    names = {item["name"] for item in listed.json()["models"]}
    assert "pilot.h5" in names


def _make_savedmodel_zip(entries: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_import_model_accepts_savedmodel_zip_and_lists_it(tmp_path):
    payload = _make_savedmodel_zip({
        "mymodel.savedmodel/saved_model.pb": b"pb",
        "mymodel.savedmodel/variables/variables.data-00000-of-00001": b"weights",
        "mymodel.savedmodel/variables/variables.index": b"index",
    })
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("mymodel.zip", payload, "application/zip")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["name"] == "mymodel.savedmodel"

        dest = tmp_path / "models" / "mymodel.savedmodel"
        assert (dest / "saved_model.pb").is_file()
        assert (dest / "variables" / "variables.index").is_file()

        listed = client.get("/api/trainer/models", params={"working_dir": str(tmp_path)})

    assert listed.status_code == 200
    models = {item["name"]: item for item in listed.json()["models"]}
    assert "mymodel.savedmodel" in models
    assert models["mymodel.savedmodel"]["type"] == "dir"
    assert models["mymodel.savedmodel"]["size"] > 0


def test_import_model_rejects_zip_without_savedmodel(tmp_path):
    payload = _make_savedmodel_zip({"readme.txt": b"nope"})
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("fake.zip", payload, "application/zip")},
        )

    assert resp.status_code == 400
    assert not (tmp_path / "models" / "fake.savedmodel").exists()


def test_import_model_rejects_zip_path_traversal(tmp_path):
    payload = _make_savedmodel_zip({
        "saved_model.pb": b"pb",
        "../evil.pb": b"x",
    })
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("evil.zip", payload, "application/zip")},
        )

    assert resp.status_code == 400
    assert not (tmp_path / "models" / "evil.savedmodel").exists()
    assert not (tmp_path / "evil.pb").exists()


def test_import_model_rejects_duplicate_savedmodel_name(tmp_path):
    payload = _make_savedmodel_zip({"saved_model.pb": b"pb"})
    with _build_client() as client:
        first = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("dup.zip", payload, "application/zip")},
        )
        second = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("dup.zip", payload, "application/zip")},
        )

    assert first.status_code == 200
    assert second.status_code == 409


def test_import_model_rejects_duplicate_name(tmp_path):
    with _build_client() as client:
        first = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("dup.tflite", b"original", "application/octet-stream")},
        )
        second = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("dup.tflite", b"changed", "application/octet-stream")},
        )

    assert first.status_code == 200
    assert second.status_code == 409
    # 原文件内容保持不变，未被覆盖
    assert (tmp_path / "models" / "dup.tflite").read_bytes() == b"original"


def test_import_model_sanitizes_path_traversal(tmp_path):
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("../../evil.tflite", b"x", "application/octet-stream")},
        )

    assert resp.status_code == 200
    assert resp.json()["name"] == "evil.tflite"
    assert (tmp_path / "models" / "evil.tflite").is_file()
    assert not (tmp_path / "evil.tflite").exists()

def _png_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (0, 128, 0)).save(buf, format="PNG")
    return buf.getvalue()


def _jpg_bytes() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (255, 0, 0)).save(buf, format="JPEG")
    return buf.getvalue()


def test_import_model_with_loss_image_and_meta(tmp_path):
    meta = b'{"final_loss": 0.042, "best_loss": 0.031, "epochs": 12}'
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={
                "file": ("m1.tflite", b"\x00\x01", "application/octet-stream"),
                "loss_image": ("chart.png", _png_bytes(), "image/png"),
                "meta_json": ("meta.json", meta, "application/json"),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["finalLoss"] == 0.042
        assert body["bestLoss"] == 0.031
        assert body["previewPath"] == str(tmp_path / "models" / "m1.png")

        listed = client.get("/api/trainer/models", params={"working_dir": str(tmp_path)})
        preview = client.get(
            "/api/trainer/models/preview",
            params={"path": str(tmp_path / "models" / "m1.png")},
        )

    assert listed.status_code == 200
    models = {item["name"]: item for item in listed.json()["models"]}
    assert models["m1.tflite"]["previewPath"] == str(tmp_path / "models" / "m1.png")
    assert models["m1.tflite"]["finalLoss"] == 0.042
    assert models["m1.tflite"]["bestLoss"] == 0.031
    assert (tmp_path / "models" / "m1_meta.json").is_file()
    assert preview.status_code == 200
    assert preview.content == _png_bytes()


def test_import_model_loss_image_jpg_converted_to_png(tmp_path):
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={
                "file": ("m2.h5", b"h5data", "application/octet-stream"),
                "loss_image": ("chart.jpg", _jpg_bytes(), "image/jpeg"),
            },
        )
        assert resp.status_code == 200

    png = tmp_path / "models" / "m2.png"
    assert png.is_file()
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_upload_model_loss_for_imported_model(tmp_path):
    with _build_client() as client:
        imported = client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("m3.tflite", b"x", "application/octet-stream")},
        )
        assert imported.status_code == 200

        resp = client.post(
            "/api/trainer/models/m3.tflite/loss",
            data={"working_dir": str(tmp_path)},
            files={
                "loss_image": ("chart.png", _png_bytes(), "image/png"),
                "meta_json": ("meta.json", b'{"final_loss": 0.9, "best_loss": 0.8}', "application/json"),
            },
        )
        assert resp.status_code == 200
        assert resp.json()["finalLoss"] == 0.9
        assert resp.json()["bestLoss"] == 0.8

        listed = client.get("/api/trainer/models", params={"working_dir": str(tmp_path)})

    models = {item["name"]: item for item in listed.json()["models"]}
    assert models["m3.tflite"]["previewPath"] == str(tmp_path / "models" / "m3.png")
    assert models["m3.tflite"]["finalLoss"] == 0.9
    assert models["m3.tflite"]["bestLoss"] == 0.8


def test_upload_model_loss_unknown_model_404(tmp_path):
    with _build_client() as client:
        resp = client.post(
            "/api/trainer/models/nope.tflite/loss",
            data={"working_dir": str(tmp_path)},
            files={"loss_image": ("chart.png", _png_bytes(), "image/png")},
        )
    assert resp.status_code == 404


def test_upload_model_loss_no_files_400(tmp_path):
    with _build_client() as client:
        client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("m5.tflite", b"x", "application/octet-stream")},
        )
        resp = client.post(
            "/api/trainer/models/m5.tflite/loss",
            data={"working_dir": str(tmp_path)},
        )
    assert resp.status_code == 400


def test_upload_model_loss_invalid_meta_400(tmp_path):
    with _build_client() as client:
        client.post(
            "/api/trainer/models/import",
            data={"working_dir": str(tmp_path)},
            files={"file": ("m6.tflite", b"x", "application/octet-stream")},
        )
        resp = client.post(
            "/api/trainer/models/m6.tflite/loss",
            data={"working_dir": str(tmp_path)},
            files={"meta_json": ("meta.json", b"not json", "application/json")},
        )
    assert resp.status_code == 400



def test_list_models_surfaces_ctx_bin_aidem_in_subdir(tmp_path):
    """AIMO zip 解压产物目录：列表透出车端 .ctx.bin.aidem（跳过 x86 变体）。

    name 带 <目录>/ 前缀——前端 loadToCar 拼 ./models/<name> 即子目录相对路径，
    /drive/load_model 的校验（parts[0]=='models'、禁 ..）允许一级子目录。
    """
    models_dir = tmp_path / "models"
    sub = models_dir / "pilot_save_path"
    sub.mkdir(parents=True)
    (sub / "pilot_qcs6490_w8a8.qnn240.ctx.bin.aidem").write_bytes(b"ctx")
    (sub / "libpilot_qcs6490_w8a8.qnn240.x86.so.aidem").write_bytes(b"x86")
    (sub / "qnn_model_info.json").write_text("{}")

    with _build_client() as client:
        resp = client.get("/api/trainer/models", params={"working_dir": str(tmp_path)})

    assert resp.status_code == 200
    items = resp.json()["models"]
    names = {i["name"] for i in items}
    assert "pilot_save_path/pilot_qcs6490_w8a8.qnn240.ctx.bin.aidem" in names
    # x86 模拟器变体与信息文件不上列表
    assert not any("x86" in n for n in names)
    assert not any(n.endswith("qnn_model_info.json") for n in names)
    entry = next(i for i in items if i["name"].startswith("pilot_save_path/"))
    assert entry["type"] == "file"
    assert entry["path"] == str(sub / "pilot_qcs6490_w8a8.qnn240.ctx.bin.aidem")
    assert entry["previewPath"] is None


def test_list_models_does_not_scan_savedmodel_dir_for_aidem(tmp_path):
    models_dir = tmp_path / "models"
    sub = models_dir / "m.savedmodel"
    sub.mkdir(parents=True)
    (sub / "x.aidem").write_bytes(b"x")

    with _build_client() as client:
        resp = client.get("/api/trainer/models", params={"working_dir": str(tmp_path)})

    names = {i["name"] for i in resp.json()["models"]}
    assert names == {"m.savedmodel"}
