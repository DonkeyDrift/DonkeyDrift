"""Batch 6 regression tests: PyGameJoystick D-pad mapping and convert_to_tflite docopt key (Issue #766)."""

import pathlib
import runpy
import sys
import types
from types import SimpleNamespace

import pytest

from donkeycar.parts.controller import PyGamePS4Joystick

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "convert_to_tflite.py"


class _FakePygameJoystickDevice:
    def __init__(self, numbuttons=16, numhats=1):
        self._numbuttons = numbuttons
        self._numhats = numhats
        self.hat = (0, 0)

    def init(self):
        pass

    def get_name(self):
        return "Fake PS4 Controller"

    def get_numaxes(self):
        return 0

    def get_numbuttons(self):
        return self._numbuttons

    def get_numhats(self):
        return self._numhats

    def get_axis(self, i):
        return 0.0

    def get_button(self, i):
        return 0

    def get_hat(self, i):
        return self.hat if i == 0 else (0, 0)


def _make_fake_pygame(device):
    fake_pygame = types.ModuleType("pygame")
    fake_pygame.init = lambda: None
    fake_pygame.event = SimpleNamespace(get=lambda: None)
    fake_pygame.joystick = SimpleNamespace(
        init=lambda: None,
        Joystick=lambda which_js: device,
    )
    return fake_pygame


@pytest.mark.parametrize("numbuttons", [14, 16, 18])
@pytest.mark.parametrize("hat,direction_name", [
    ((0, 1), "dpad_up"),
    ((0, -1), "dpad_down"),
    ((-1, 0), "dpad_left"),
    ((1, 0), "dpad_right"),
])
def test_pygame_ps4_dpad_directions_correct_for_any_button_count(monkeypatch, numbuttons, hat, direction_name):
    device = _FakePygameJoystickDevice(numbuttons=numbuttons, numhats=1)
    monkeypatch.setitem(sys.modules, "pygame", _make_fake_pygame(device))

    js = PyGamePS4Joystick()
    assert len(js.button_states) == numbuttons + 4

    # Press D-pad direction
    device.hat = hat
    first = js.poll()
    assert first[0] == direction_name
    assert first[1] == 1
    # Holding produces no repeated event
    assert js.poll()[0] is None

    # Release then press another direction without cross-talk
    device.hat = (0, 0)
    rel = js.poll()
    assert rel[0] == direction_name
    assert rel[1] == 0
    assert js.poll()[0] is None

    # Verify release state tracked: release again does nothing
    device.hat = hat
    assert js.poll()[0] == direction_name


def test_pygame_ps4_dpad_does_not_collide_with_physical_button_slots(monkeypatch):
    numbuttons = 18
    device = _FakePygameJoystickDevice(numbuttons=numbuttons, numhats=1)
    monkeypatch.setitem(sys.modules, "pygame", _make_fake_pygame(device))

    js = PyGamePS4Joystick()
    # Physical buttons 14..17 should not be labelled as dpad in button_names
    for idx in (14, 15, 16, 17):
        assert js.button_names.get(idx) not in ("dpad_left", "dpad_right", "dpad_down", "dpad_up")
    for offset, name in enumerate(("dpad_left", "dpad_right", "dpad_down", "dpad_up")):
        assert js.button_names[numbuttons + offset] == name


# ---------------- convert_to_tflite.py ----------------

def _run_tflite_script(monkeypatch, tmp_path, argv_extra, convert_mock):
    import donkeycar.parts.interpreter as interp
    monkeypatch.setattr(interp, "keras_model_to_tflite", convert_mock)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["convert_to_tflite.py"] + argv_extra)
    runpy.run_path(str(SCRIPT_PATH), run_name="__main__")


def test_convert_to_tflite_script_runs_with_default_flags(monkeypatch, tmp_path):
    model = tmp_path / "model.h5"
    model.write_bytes(b"fake")
    calls = []
    mock = lambda src, dst: calls.append((src, dst))
    _run_tflite_script(monkeypatch, tmp_path, ["model.h5"], mock)
    assert len(calls) == 1
    assert calls[0][0] == "model.h5"
    assert calls[0][1].endswith("model.tflite")


@pytest.mark.parametrize("flag", ["-o", "--overwrite"])
def test_convert_to_tflite_script_overwrites_with_short_and_long_flag(monkeypatch, tmp_path, flag):
    (tmp_path / "model.h5").write_bytes(b"fake")
    (tmp_path / "model.tflite").write_bytes(b"existing")
    calls = []
    _run_tflite_script(monkeypatch, tmp_path, [flag, "model.h5"], lambda s, d: calls.append((s, d)))
    assert len(calls) == 1


def test_convert_to_tflite_script_skips_existing_tflite_without_overwrite(monkeypatch, tmp_path):
    (tmp_path / "model.h5").write_bytes(b"fake")
    (tmp_path / "model.tflite").write_bytes(b"existing")
    calls = []
    _run_tflite_script(monkeypatch, tmp_path, ["model.h5"], lambda s, d: calls.append((s, d)))
    assert calls == []
