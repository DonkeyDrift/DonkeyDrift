"""模板、执行器校准与预览脚本修复的运行级回归测试（Issues #753 / #755）。"""

import importlib.util
import pathlib
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from donkeycar.config import Config
from donkeycar.parts import actuator, pins
from donkeycar.parts.actuator import Arduino, L298N_HBridge_2pin, PWMSteering
from donkeycar.management.base import CalibrateCar
from donkeycar.templates import arduino_drive, complete

PROJECT_ROOT = pathlib.Path(complete.__file__).resolve().parents[2]


def _load_cfg(relative_template_path):
    cfg = Config()
    cfg.from_pyfile(str(PROJECT_ROOT / relative_template_path))
    return cfg


class _FakePwmPin:
    def __init__(self, pin_id):
        self.pin_id = pin_id
        self.duties = []
        self.started = False
        self.stopped = False

    def start(self, duty=0):
        self.started = True
        self.duties.append(duty)

    def duty_cycle(self, duty):
        self.duties.append(duty)

    def stop(self):
        self.stopped = True


class _FakeServoBlaster:
    instances = []

    def __init__(self, pin):
        self.pin = pin
        self.pulses = []
        self.__class__.instances.append(self)

    def set_pulse(self, pulse):
        self.pulses.append(pulse)

    def run(self, pulse):
        self.set_pulse(pulse)

    def shutdown(self):
        pass


def test_servo_hbridge_pwm_branch_builds_and_drives_motor(monkeypatch):
    _FakeServoBlaster.instances = []
    pwm_pins = {}
    monkeypatch.setattr(actuator, "ServoBlaster", _FakeServoBlaster)

    def fake_pwm_pin_by_id(pin_id):
        p = _FakePwmPin(pin_id)
        pwm_pins.setdefault(pin_id, []).append(p)
        return p

    monkeypatch.setattr(pins, "pwm_pin_by_id", fake_pwm_pin_by_id)
    monkeypatch.setattr(pins, "output_pin_by_id", lambda pin_id: _FakePwmPin(pin_id))

    cfg = _load_cfg("donkeycar/templates/cfg_complete.py")
    cfg.DRIVE_TRAIN_TYPE = "SERVO_HBRIDGE_PWM"
    cfg.DONKEY_GYM = False

    import donkeycar as dk
    V = dk.vehicle.Vehicle()
    complete.add_drivetrain(V, cfg)

    motors = [e['part'] for e in V.parts if isinstance(e['part'], L298N_HBridge_2pin)]
    steerings = [e['part'] for e in V.parts if isinstance(e['part'], PWMSteering)]
    assert len(motors) == 1
    assert len(steerings) == 1
    assert _FakeServoBlaster.instances[0].pin == 12
    assert set(pwm_pins.keys()) == {"RPI_GPIO.BOARD.18", "RPI_GPIO.BOARD.16"}

    motor = motors[0]
    motor.run(0.5)
    assert motor.pin_forward.duties[-1] > 0
    assert motor.pin_backward.duties[-1] == 0
    motor.run(-0.5)
    assert motor.pin_forward.duties[-1] == 0
    assert motor.pin_backward.duties[-1] > 0

    steering = steerings[0]
    steering.run(-1.0)
    assert _FakeServoBlaster.instances[0].pulses[-1] == cfg.SERVO_HBRIDGE_PWM['STEERING_LEFT_PWM']
    V.stop()


def test_servo_hbridge_pwm_legacy_flat_fallback(monkeypatch):
    _FakeServoBlaster.instances = []
    pin_ids = []
    monkeypatch.setattr(actuator, "ServoBlaster", _FakeServoBlaster)
    monkeypatch.setattr(pins, "pwm_pin_by_id",
                       lambda pin_id: pin_ids.append(pin_id) or _FakePwmPin(pin_id))

    cfg = SimpleNamespace(
        DONKEY_GYM=False,
        DRIVE_TRAIN_TYPE="SERVO_HBRIDGE_PWM",
        STEERING_CHANNEL=23,
        STEERING_LEFT_PWM=190,
        STEERING_RIGHT_PWM=105,
        HBRIDGE_PIN_FWD="PCA9685.1:40.2",
        HBRIDGE_PIN_BWD=17,
    )
    import donkeycar as dk
    V = dk.vehicle.Vehicle()
    complete.add_drivetrain(V, cfg)

    assert _FakeServoBlaster.instances[0].pin == 23
    assert pin_ids == ["PCA9685.1:40.2", "RPI_GPIO.BOARD.17"]
    V.stop()


class _StubSerial:
    def __init__(self):
        self.written = []
        self.in_waiting = 0
        self.closed = False

    def write(self, data):
        self.written.append(bytes(data))
        return len(data)

    def read(self, n):
        return b""

    def reset_input_buffer(self):
        pass

    def close(self):
        self.closed = True


@pytest.mark.parametrize("mode,expect_serial", [
    ("local", True),
    ("user", False),
])
def test_arduino_drive_template_runs_serial_pipeline(monkeypatch, mode, expect_serial):
    class _FakeJoystick:
        def __init__(self):
            self.mode = mode

        def run_threaded(self, img_arr=None, mode=None, recording=None):
            return 0.4, 0.3, self.mode, True

        def update(self):
            pass

        def shutdown(self):
            pass

    fake_serial = _StubSerial()
    monkeypatch.setattr(Arduino, "ard_device", fake_serial)
    monkeypatch.setattr(arduino_drive, "get_js_controller", lambda cfg: _FakeJoystick())

    captured = []

    def fake_start(self, rate_hz=10, max_loop_count=None, verbose=False):
        captured.append((self, rate_hz, max_loop_count))
        self.update_parts()
        self.update_parts()

    monkeypatch.setattr("donkeycar.vehicle.Vehicle.start", fake_start)

    cfg = _load_cfg("donkeycar/templates/cfg_arduino_drive.py")
    arduino_drive.drive(cfg)

    assert len(captured) == 1
    _, rate_hz, max_loops = captured[0]
    assert rate_hz == cfg.DRIVE_LOOP_HZ
    assert max_loops == cfg.MAX_LOOPS

    V = captured[0][0]
    angle, user_throttle = V.mem.get(['user/angle', 'user/throttle'])
    assert angle == pytest.approx(0.4)
    assert user_throttle == pytest.approx(0.3)

    if expect_serial:
        assert fake_serial.written, "非 user 模式应写串口下行帧"
        assert b"30:40\n" in fake_serial.written
    else:
        assert fake_serial.written == [], "user 模式不应从 Linux 侧覆盖串口输出"

    V.stop()


def test_calibrate_arduino_missing_or_bad_channel_never_touches_serial(monkeypatch, capsys):
    load_spy = Mock(side_effect=AssertionError("must not load config"))
    monkeypatch.setattr("donkeycar.management.base.dk.load_config", load_spy)
    serial_open = Mock(side_effect=AssertionError("must not open serial"))
    monkeypatch.setattr("serial.Serial", serial_open)

    CalibrateCar().run(['--arduino'])
    assert "--channel is required with --arduino" in capsys.readouterr().out

    CalibrateCar().run(['--arduino', '--channel', 'abc'])
    assert "--channel must be an integer" in capsys.readouterr().out

    load_spy.assert_not_called()
    serial_open.assert_not_called()


def test_calibrate_arduino_rejects_unknown_channel_without_opening_serial(monkeypatch, capsys):
    cfg = SimpleNamespace(STEERING_PWM_CHANNEL=0, THROTTLE_PWM_CHANNEL=1,
                          ARDUINO_SERIAL_PORT="/dev/fake")
    monkeypatch.setattr("donkeycar.management.base.dk.load_config", lambda *a, **k: cfg)
    fake_serial = _StubSerial()
    monkeypatch.setattr(Arduino, "ard_device", fake_serial)
    serial_open = Mock(side_effect=AssertionError("must not open serial"))
    monkeypatch.setattr("serial.Serial", serial_open)

    CalibrateCar().run(['--arduino', '--channel', '5'])
    assert "must be steering" in capsys.readouterr().out
    assert fake_serial.written == []
    serial_open.assert_not_called()


@pytest.mark.parametrize("channel,expected_writes", [
    (0, [b"0:40\n", b"0:0\n"]),
    (1, [b"30:0\n", b"-20:0\n", b"0:0\n"]),
])
def test_calibrate_arduino_sends_frames_and_neutral_on_quit(
        monkeypatch, channel, expected_writes):
    cfg = SimpleNamespace(STEERING_PWM_CHANNEL=0, THROTTLE_PWM_CHANNEL=1,
                          ARDUINO_SERIAL_PORT="/dev/fake")
    monkeypatch.setattr("donkeycar.management.base.dk.load_config", lambda *a, **k: cfg)
    fake_serial = _StubSerial()
    monkeypatch.setattr(Arduino, "ard_device", fake_serial)

    seq = ['40'] if channel == 0 else ['30', '-20']
    it = iter(seq + ['q'])
    monkeypatch.setattr('builtins.input', lambda prompt='': next(it))

    CalibrateCar().run(['--arduino', '--channel', str(channel)])

    assert fake_serial.written == expected_writes
    assert fake_serial.closed is True
    assert Arduino.ard_device is None


def test_calibrate_arduino_closes_serial_on_keyboard_interrupt(monkeypatch):
    cfg = SimpleNamespace(STEERING_PWM_CHANNEL=0, THROTTLE_PWM_CHANNEL=1,
                          ARDUINO_SERIAL_PORT="/dev/fake")
    monkeypatch.setattr("donkeycar.management.base.dk.load_config", lambda *a, **k: cfg)
    fake_serial = _StubSerial()
    monkeypatch.setattr(Arduino, "ard_device", fake_serial)

    calls = {"n": 0}

    def fake_input(prompt=''):
        calls["n"] += 1
        if calls["n"] == 1:
            return "25"
        raise KeyboardInterrupt

    monkeypatch.setattr('builtins.input', fake_input)
    CalibrateCar().run(['--arduino', '--channel', '0'])

    assert fake_serial.written == [b"0:25\n", b"0:0\n"]
    assert fake_serial.closed is True
    assert Arduino.ard_device is None


def _load_preview_module(monkeypatch):
    def _no_camera(*args, **kwargs):
        raise AssertionError("import/preview module load must not open camera")

    monkeypatch.setattr("cv2.VideoCapture", _no_camera)
    path = PROJECT_ROOT / "scripts" / "preview_augumentations.py"
    spec = importlib.util.spec_from_file_location("preview_augumentations_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_preview_augmentations_module_imports_cleanly_and_augments(monkeypatch):
    mod = _load_preview_module(monkeypatch)
    cfg = mod.load_cfg(None)
    aug = mod.build_augmentation(cfg)
    img = np.full((32, 32, 3), 120, dtype=np.uint8)
    out = aug.run(img)
    assert out.shape == (32, 32, 3)
    assert out.dtype == np.uint8

    cfg2 = mod.load_cfg(None)
    cfg2.AUGMENTATIONS = ['BRIGHTNESS']
    cfg2.AUG_BRIGHTNESS_RANGE = 0.1
    aug2 = mod.build_augmentation(cfg2)
    out2 = aug2.run(img)
    assert out2.shape == img.shape
