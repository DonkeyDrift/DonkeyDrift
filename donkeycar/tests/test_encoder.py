import os
import pathlib
import subprocess
import sys

from donkeycar.parts.encoder import AStarSpeed
from donkeycar.parts.teensy import TeensyRCin


class _FakeTeensy:
    instances = []

    def __init__(self, channel=0):
        self.channel = channel
        self.__class__.instances.append(self)


def test_teensy_rcin_constructs_without_args(monkeypatch):
    _FakeTeensy.instances = []
    monkeypatch.setattr("donkeycar.parts.actuator.Teensy", _FakeTeensy)
    monkeypatch.setattr("donkeydrifter.parts.actuator.Teensy", _FakeTeensy)

    rcin = TeensyRCin()
    assert isinstance(rcin.sensor, _FakeTeensy)
    assert rcin.sensor.channel == 0


def test_astar_speed_constructs_with_patched_teensy(monkeypatch):
    _FakeTeensy.instances = []
    monkeypatch.setattr("donkeycar.parts.actuator.Teensy", _FakeTeensy)

    speed = AStarSpeed()
    assert isinstance(speed.sensor, TeensyRCin)
    assert isinstance(speed.sensor.sensor, _FakeTeensy)
    assert speed.speed == 0


def test_teensy_rcin_imports_actuator_itself_in_fresh_process(tmp_path):
    project_root = pathlib.Path(__file__).resolve().parents[2]
    code = (
        "import serial\n"
        "class _S:\n"
        "    def __init__(self, *a, **kw): pass\n"
        "serial.Serial = _S\n"
        "import donkeycar.parts as parts_pkg\n"
        "assert not hasattr(parts_pkg, 'actuator'), 'precondition: actuator pre-imported'\n"
        "from donkeycar.parts.teensy import TeensyRCin\n"
        "t = TeensyRCin()\n"
        "assert hasattr(parts_pkg, 'actuator')\n"
        "assert t.sensor.__class__.__name__ == 'Teensy'\n"
        "assert t.sensor.channel == 0\n"
        "print('TEENSY_OK')\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(project_root) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "TEENSY_OK" in proc.stdout
