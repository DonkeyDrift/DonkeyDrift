"""templates/ 与 management/ 审计修复契约测试（Issue #581）。"""

import pathlib
import re


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_arduino_template_scales_standard_control_units():
    source = (PROJECT_ROOT / "donkeycar/templates/arduino_drive.py").read_text(encoding="utf-8")
    assert "return angle * 100.0, throttle * 100.0" in source
    assert "ArduinoFirmata" not in source
    assert "get_js_controller" in source
    assert "Arduino(cfg)" in source
    assert "inputs=['user/mode', 'arduino/angle']" in source
    assert "inputs=['user/mode', 'arduino/throttle', 'user/throttle']" in source
    assert "outputs=['arduino/angle', 'arduino/throttle']" in source


def test_template_no_removed_symbols_contract():
    complete_src = (PROJECT_ROOT / "donkeycar/templates/complete.py").read_text(encoding="utf-8")
    assert "Mini_HBridge_DC_Motor_PWM" not in complete_src
    assert "from donkeydrifter.parts.controller import MockController" in complete_src

    pf_src = (PROJECT_ROOT / "donkeycar/templates/path_follow.py").read_text(encoding="utf-8")
    assert "from donkeydrifter.parts.sombrero import Sombrero" in pf_src
    assert "from donkeydrifter.utils import Sombrero" not in pf_src

    cfg_src = (PROJECT_ROOT / "donkeycar/templates/cfg_complete.py").read_text(encoding="utf-8")
    assert "MOCK_JOYSTICK_STEERING" in cfg_src
    assert "MOCK_JOYSTICK_THROTTLE" in cfg_src

    ard_cfg_src = (PROJECT_ROOT / "donkeycar/templates/cfg_arduino_drive.py").read_text(encoding="utf-8")
    for key in ("ARDUINO_SERIAL_PORT", "ARDUINO_BAUDRATE", "ARDUINO_TIMEOUT",
                "STEERING_PWM_CHANNEL", "THROTTLE_PWM_CHANNEL"):
        assert key in ard_cfg_src

    preview_src = (PROJECT_ROOT / "scripts/preview_augumentations.py").read_text(encoding="utf-8")
    assert "Augmentations" not in preview_src.replace("ImageAugmentation", "").replace(
        "ImageAugmentations", "")
    assert "ImageAugmentation" in preview_src


def test_square_template_uses_local_angle_mode():
    source = (PROJECT_ROOT / "donkeycar/templates/square.py").read_text(encoding="utf-8")
    assert "mode == 'local_angle'" in source
    assert "mode == 'pilot_angle'" not in source


def test_remote_training_template_uses_tubs_option():
    source = (PROJECT_ROOT / "donkeycar/management/train_online.py").read_text(encoding="utf-8")
    assert "train.py --tubs ./data" in source
    assert "train.py --tub ./data" not in source


def test_calibrate_rejects_missing_channel():
    source = (PROJECT_ROOT / "donkeycar/management/base.py").read_text(encoding="utf-8")
    assert "--channel is required with --arduino" in source
    assert "--channel is required for PCA9685" in source


def test_make_movie_salient_missing_model_exits_cleanly():
    source = (PROJECT_ROOT / "donkeycar/management/makemovie.py").read_text(encoding="utf-8")
    block = re.search(r"if args\.salient:(?P<body>.*?)if args\.type", source, re.DOTALL)
    assert block
    assert "return" in block.group("body")


def test_load_config_rejects_missing_or_bad_config():
    source = (PROJECT_ROOT / "donkeycar/management/base.py").read_text(encoding="utf-8")
    assert "No config file at location" in source
    assert "return None" in source


def test_missing_tub_guards_present_in_management_commands():
    source = (PROJECT_ROOT / "donkeycar/management/base.py").read_text(encoding="utf-8")
    assert source.count("ERR>> --tub is required") >= 4
