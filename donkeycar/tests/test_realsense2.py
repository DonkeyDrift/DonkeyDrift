import sys
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def realsense2_module(monkeypatch):
    if 'pyrealsense2' not in sys.modules:
        monkeypatch.setitem(sys.modules, 'pyrealsense2', MagicMock())
    import importlib
    return importlib.import_module('donkeycar.parts.realsense2')


def test_rs_t265_run_passes_enc_vel_ms(realsense2_module):
    cam = realsense2_module.RS_T265.__new__(realsense2_module.RS_T265)
    cam.enc_vel_ms = 0.0
    cam.running = True
    cam.poll = MagicMock()
    cam.run_threaded = MagicMock(return_value=('pos', 'vel', 'acc', 'img'))
    out = cam.run(1.5)
    cam.run_threaded.assert_called_once_with(1.5)
    assert out == ('pos', 'vel', 'acc', 'img')
