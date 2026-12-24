"""批次 5 修复回归测试：tubhist --config、basic RC、TubHandler 目录守卫、square 循环参数（Issue #761）。"""

import datetime
import pathlib
from unittest.mock import Mock

import pytest

from donkeycar.config import Config
from donkeycar.management.base import ShowHistogram
from donkeycar.parts.datastore import TubHandler
from donkeycar.templates import basic, square

PROJECT_ROOT = pathlib.Path(basic.__file__).resolve().parents[2]


def _load_cfg(relative_path):
    cfg = Config()
    cfg.from_pyfile(str(PROJECT_ROOT / relative_path))
    return cfg


# ---------------- ShowHistogram / tubhist ----------------

def test_tubhist_parse_args_supports_config_default_and_override():
    h = ShowHistogram()
    args = h.parse_args(['--tub', 'data/tub1'])
    assert args.config == './config.py'

    args2 = h.parse_args(['--tub', 'a', '--record', 'user/angle', '--config', '/tmp/custom_cfg.py'])
    assert args2.config == '/tmp/custom_cfg.py'


def test_tubhist_run_reaches_show_histogram_with_valid_config(monkeypatch, tmp_path):
    cfg_file = tmp_path / 'config.py'
    cfg_file.write_text("IMAGE_W = 320\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    h = ShowHistogram()
    h.show_histogram = Mock()
    h.run(['--tub', 'data/tub1', '--config', str(cfg_file)])

    h.show_histogram.assert_called_once()
    call_args = h.show_histogram.call_args.args
    assert call_args[0] == 'data/tub1'


def test_tubhist_run_missing_config_exits_cleanly(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    h = ShowHistogram()
    h.show_histogram = Mock()

    h.run(['--tub', 'data/tub1', '--config', str(tmp_path / 'does_not_exist.py')])

    assert "ERR>> unable to load config" in capsys.readouterr().out
    h.show_histogram.assert_not_called()


# ---------------- TubHandler.get_tub_list ----------------

def test_tub_handler_missing_directory_returns_empty_not_stopiteration(tmp_path):
    missing_dir = tmp_path / 'brand_new_data_dir'
    assert not missing_dir.exists()

    th = TubHandler(str(missing_dir))
    assert th.get_tub_list(str(missing_dir)) == []
    assert th.next_tub_number(str(missing_dir)) == 1

    tub_path = th.create_tub_path()
    today = datetime.datetime.now().strftime('%y-%m-%d')
    assert tub_path == str(missing_dir / f'tub_1_{today}')

    tw = th.new_tub_writer(inputs=['user/angle'], types=['float'])
    assert tw.path == tub_path
    assert (pathlib.Path(tw.path) / 'meta.json').is_file()


# ---------------- basic.py RC ----------------

class _FakeRCReceiver:
    instances = []

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.run_calls = []
        self.__class__.instances.append(self)

    def run(self, mode=None, recording=None):
        self.run_calls.append((mode, recording))
        return 0.25, 0.4, mode or 'user', False

    def shutdown(self):
        pass


class _DummyWebBridge:
    def __init__(self, *args, **kwargs):
        pass

    def run_threaded(self, *args):
        return (0.0, 0.0, 'user', False)

    def update(self):
        pass

    def shutdown(self):
        pass


def test_basic_drive_use_rc_constructs_rcreceiver_with_cfg(monkeypatch, tmp_path):
    _FakeRCReceiver.instances = []
    monkeypatch.setattr(basic, 'RCReceiver', _FakeRCReceiver)
    monkeypatch.setattr(basic, 'make_web_controller', lambda cfg: _DummyWebBridge())

    vehicles = []

    def fake_start(self, rate_hz=10, max_loop_count=None, verbose=False):
        vehicles.append((self, rate_hz, max_loop_count))
        for _ in range(max_loop_count or 3):
            self.update_parts()

    monkeypatch.setattr("donkeycar.vehicle.Vehicle.start", fake_start)

    cfg = _load_cfg("donkeycar/templates/cfg_basic.py")
    cfg.CAMERA_TYPE = 'MOCK'
    cfg.DRIVE_TRAIN_TYPE = 'MOCK'
    cfg.USE_RC = True
    cfg.USE_JOYSTICK_AS_DEFAULT = False
    cfg.DONKEY_GYM = False
    cfg.MAX_LOOPS = 3
    cfg.DATA_PATH = str(tmp_path / 'data')
    (tmp_path / 'data').mkdir()

    basic.drive(cfg, model_path=None)

    assert len(_FakeRCReceiver.instances) == 1
    rc = _FakeRCReceiver.instances[0]
    assert len(rc.args) == 1 and rc.args[0] is cfg
    assert rc.kwargs == {}

    assert len(vehicles) == 1
    V, rate_hz, max_loops = vehicles[0]
    assert max_loops == 3
    assert V.mem.get(['user/angle', 'user/throttle']) == [0.25, 0.4]
    assert V.mem.get(['angle', 'throttle']) == [0.25, 0.4]
    assert V.mem.get(['user/mode']) == ['user']
    V.stop()


def test_basic_calibrate_uses_single_rcreceiver_and_plotter4(monkeypatch, capsys):
    _FakeRCReceiver.instances = []
    monkeypatch.setattr(basic, 'RCReceiver', _FakeRCReceiver)
    vehicles = []

    def fake_start(self, rate_hz=10, max_loop_count=None, verbose=False):
        vehicles.append(self)
        self.update_parts()

    monkeypatch.setattr("donkeycar.vehicle.Vehicle.start", fake_start)

    cfg = _load_cfg("donkeycar/templates/cfg_basic.py")
    basic.calibrate(cfg)

    assert len(_FakeRCReceiver.instances) == 1
    rc = _FakeRCReceiver.instances[0]
    assert rc.args == (cfg,)
    assert rc.kwargs == {}

    out = capsys.readouterr().out
    assert "angle=+0.2500" in out
    assert "throttle=+0.4000" in out
    vehicles[0].stop()


# ---------------- square.py loop config ----------------

class _DummySquareBridge:
    def __init__(self, **kwargs):
        pass

    def run_threaded(self, img_arr=None):
        return 0.0, 0.0, 'user', False, {}

    def update(self):
        pass

    def shutdown(self):
        pass


class _DummySquarePilot:
    def __init__(self, *args, **kwargs):
        pass

    def load(self, *args, **kwargs):
        pass

    def run(self, *args):
        return 0.0, 0.0

    def shutdown(self):
        pass


def test_square_drive_uses_cfg_loop_rate_and_max_loops(monkeypatch, tmp_path):
    monkeypatch.setattr(square, 'DriveApiBridge', _DummySquareBridge)
    monkeypatch.setattr(square, 'KerasCategorical', _DummySquarePilot)

    captured = []

    def fake_start(self, rate_hz=10, max_loop_count=None, verbose=False):
        captured.append((self, rate_hz, max_loop_count))
        self.update_parts()

    monkeypatch.setattr("donkeycar.vehicle.Vehicle.start", fake_start)

    cfg = _load_cfg("donkeycar/templates/cfg_square.py")
    cfg.DATA_PATH = str(tmp_path / 'not_created_yet')
    cfg.DRIVE_LOOP_HZ = 17
    cfg.MAX_LOOPS = 7

    square.drive(cfg)

    assert len(captured) == 1
    V, rate_hz, max_loops = captured[0]
    assert rate_hz == 17
    assert max_loops == 7
    V.stop()


def test_square_drive_none_max_loops_not_forced_to_10000(monkeypatch, tmp_path):
    monkeypatch.setattr(square, 'DriveApiBridge', _DummySquareBridge)
    monkeypatch.setattr(square, 'KerasCategorical', _DummySquarePilot)
    captured = []

    def fake_start(self, rate_hz=10, max_loop_count=None, verbose=False):
        captured.append((rate_hz, max_loop_count))

    monkeypatch.setattr("donkeycar.vehicle.Vehicle.start", fake_start)

    cfg = _load_cfg("donkeycar/templates/cfg_square.py")
    cfg.DATA_PATH = str(tmp_path / 'data')
    cfg.DRIVE_LOOP_HZ = 30
    cfg.MAX_LOOPS = None

    square.drive(cfg)
    assert captured == [(30, None)]
