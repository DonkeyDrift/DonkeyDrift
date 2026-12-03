# -*- coding: utf-8 -*-
"""核心部件审计修复回归（Issue #586）。

覆盖 Tub gray16 写盘、StereoPair/ImgStack 几何与饱和、TubReader 读取游标、
Adafruit_DCMotor_Hat 关机释放、RS_T265 线程签名、robohat CircuitPython
字节数组构造与 dc_discovery socket 导入。
"""
import ast
import inspect
import pathlib
import sys
import types
from unittest.mock import MagicMock

import numpy as np
import pytest
from PIL import Image

from donkeycar.parts import image

DONKEYCAR_ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_tub_v2_writes_gray16_png(tmp_path):
    from donkeycar.parts.tub_v2 import Tub

    tub = Tub(str(tmp_path), inputs=["gray"], types=["gray16_array"])
    source = np.array([[0, 65535], [128, 256]], dtype=np.uint16)
    tub.write_record({"gray": source})

    records = list(tub)
    assert len(records) == 1
    name = records[0]["gray"]
    assert name.endswith(".png")
    image_path = tmp_path / "images" / name
    assert image_path.is_file()
    loaded = np.array(Image.open(str(image_path)))
    assert loaded.dtype == np.uint16
    assert loaded.shape == source.shape
    assert np.array_equal(loaded, source)
    tub.close()


def test_stereo_pair_handles_non_square_images_and_saturates_diff():
    pair = image.StereoPair()
    a = np.zeros((2, 3, 3), dtype=np.uint8)
    a[..., 0] = 200
    b = np.zeros((2, 3, 3), dtype=np.uint8)
    b[..., 1] = 255

    out = pair.run(a, b)
    assert out.shape == (2, 3, 3)
    assert out.dtype == np.uint8
    # red channel = grayscale of a (200 * 0.299 ≈ 59.8)
    assert np.allclose(out[..., 0], 59.8, atol=1.0)
    # blue channel：59 - 149 < 0 必须饱和到 0，不得下溢回绕成 255
    assert np.all(out[..., 2] == 0)


def test_stereo_pair_missing_input_returns_empty_image_array():
    out = image.StereoPair().run(None, None)
    assert out.shape == (0, 0, 3)
    assert out.dtype == np.uint8


def test_img_stack_handles_non_square_frames():
    stack = image.ImgStack(num_channels=2)
    frame = np.zeros((2, 3, 3), dtype=np.uint8)
    frame[..., 1] = 255
    out = stack.run(frame)
    assert out.shape == (2, 3, 2)
    assert out.dtype == np.uint8
    # 最新帧灰度落入最后通道（255 * 0.587 ≈ 149.7）
    assert np.allclose(out[..., 1], 149.7, atol=1.0)


def test_tub_reader_keeps_path_and_reads_sequentially(tmp_path):
    from donkeycar.parts.datastore import TubReader, TubWriter

    tub_path = tmp_path / "tub"
    writer = TubWriter(str(tub_path), inputs=["x"], types=["float"])
    writer.run(1.0)
    writer.run(2.0)
    writer.shutdown()

    reader = TubReader(str(tub_path))
    assert reader.run("x") == [1.0]
    assert reader.run("x") == [2.0]
    reader.shutdown()


def test_motor_hat_shutdown_releases_motor(monkeypatch):
    fake_module = types.ModuleType("Adafruit_MotorHAT")
    motor = MagicMock()
    hat_class = MagicMock()
    hat_class.FORWARD = 1
    hat_class.BACKWARD = 2
    hat_class.RELEASE = 0
    hat_class.return_value = hat_class  # Adafruit_MotorHAT(addr=0x60) 返回同一实例
    hat_class.getMotor.return_value = motor
    fake_module.Adafruit_MotorHAT = hat_class
    fake_module.Adafruit_DCMotor = MagicMock()
    monkeypatch.setitem(sys.modules, "Adafruit_MotorHAT", fake_module)

    from donkeycar.parts.actuator import Adafruit_DCMotor_Hat

    hat = Adafruit_DCMotor_Hat(motor_num=1)
    hat.shutdown()
    # __init__ 取电机 + shutdown 释放各一次
    assert hat_class.getMotor.call_count == 2
    hat_class.getMotor.assert_called_with(1)
    motor.run.assert_called_once_with(0)  # RELEASE


def test_rs_t265_run_passes_velocity_to_run_threaded():
    source = (DONKEYCAR_ROOT / "donkeycar" / "parts" / "realsense2.py").read_text(encoding="utf-8")
    # realsense2.py 模块级导入 pyrealsense2（硬件库），按源码钉住修复
    assert "return self.run_threaded(self.enc_vel_ms)" in source


def test_robohat_circuitpython_sources_construct_bytearray():
    for name in ("code.py", "code-robocarstore.py"):
        path = DONKEYCAR_ROOT / "donkeycar" / "contrib" / "robohat" / name
        source = path.read_text(encoding="utf-8")
        ast.parse(source)  # 语法必须有效
        assert "bytearray()" in source
        assert "bytearray(''" not in source


def test_dc_discovery_imports_socket_for_udp_probe():
    from donkeycar.launcher import dc_discovery

    assert hasattr(dc_discovery, "socket")
    source = inspect.getsource(dc_discovery)
    assert "socket.socket(socket.AF_INET, socket.SOCK_DGRAM)" in source
