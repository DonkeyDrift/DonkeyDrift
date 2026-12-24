import pytest
from .setup import on_pi
from donkeycar.parts.controller import PS3Joystick, PS3JoystickController


def test_ps3_joystick():
    js = PS3Joystick()
    assert js is not None
    js.init()

def test_ps3_joystick_controller():
    js = PS3JoystickController()
    assert js is not None
    js.init_js()
    js.run_threaded(None)
    js.print_controls()
    def test_fn():
        pass
    js.set_button_down_trigger("x", test_fn)
    js.erase_last_N_records()
    js.on_throttle_changes()
    js.emergency_stop()
    #js.update()
    js.set_steering(0.0)
    js.set_throttle(0.0)
    js.toggle_manual_recording()
    js.increase_max_throttle()
    js.decrease_max_throttle()
    js.toggle_constant_throttle()
    js.toggle_mode()
    js.chaos_monkey_on_left()
    js.chaos_monkey_on_right()
    js.chaos_monkey_off()

def test_ps4_joystick_button_map_no_duplicates():
    # 回归：#636 —— PS4Joystick.button_names 曾把 0x13a/0x13b 同时给
    # L3/R3 与 share/options，后写覆盖前写导致 L3/R3 永远取不到。
    from donkeycar.parts.controller import PS4Joystick
    js = PS4Joystick()
    codes = list(js.button_names.keys())
    assert len(codes) == len(set(codes)), f"button_names 存在重复按键码: {js.button_names}"
    by_name = {v: k for k, v in js.button_names.items()}
    assert by_name['L3'] == 0x13d
    assert by_name['R3'] == 0x13e
    assert by_name['share'] == 0x13a
    assert by_name['options'] == 0x13b


def test_mock_controller_interface_and_outputs():
    from donkeycar.parts.controller import JoystickController, MockController

    ctr = MockController()
    assert not isinstance(ctr, JoystickController)
    assert ctr.run_threaded() == (0.0, 0.0, 'user', False)
    assert ctr.run(None, None, None) == (0.0, 0.0, 'user', False)

    ctr = MockController(steering=0.3, throttle=-0.4)
    assert ctr.run_threaded(None, 'local', True) == (0.3, -0.4, 'local', True)
    assert ctr.run(img_arr=None, mode='local_angle', recording=False) == (
        0.3, -0.4, 'local_angle', False)
    assert ctr.run_threaded(img_arr=None, mode=None, recording=None) == (
        0.3, -0.4, 'user', False)
    ctr.update()
    ctr.shutdown()


def test_add_user_controller_mock_builds_and_runs(monkeypatch):
    import donkeycar as dk
    from donkeycar.config import Config
    from donkeycar.parts.controller import MockController
    from donkeycar.templates import complete

    class _DummyBridge:
        def __init__(self, **kwargs):
            pass

        def run_threaded(self, *args):
            return None

        def update(self):
            pass

        def shutdown(self):
            pass

    monkeypatch.setattr(complete, 'DriveApiBridge', _DummyBridge)
    cfg_path = str(complete.__file__).replace('complete.py', 'cfg_complete.py')

    # 完整默认 cfg：使用配置的固定 mock 值
    cfg = Config()
    cfg.from_pyfile(cfg_path)
    cfg.CONTROLLER_TYPE = 'mock'
    cfg.USE_JOYSTICK_AS_DEFAULT = False
    cfg.MOCK_JOYSTICK_STEERING = 0.25
    cfg.MOCK_JOYSTICK_THROTTLE = 0.5

    V = dk.vehicle.Vehicle()
    ret = complete.add_user_controller(V, cfg, use_joystick=False, input_image='cam/image_array')
    assert isinstance(ret, MockController)
    V.update_parts()
    assert V.mem.get(['user/steering', 'user/throttle']) == [0.25, 0.5]
    assert V.mem.get(['user/mode', 'recording']) == ['user', False]
    V.stop()

    # 老 myconfig 缺 MOCK_JOYSTICK_* 键：getattr 兜底为 0.0，不崩
    delattr(cfg, 'MOCK_JOYSTICK_STEERING')
    delattr(cfg, 'MOCK_JOYSTICK_THROTTLE')
    V2 = dk.vehicle.Vehicle()
    ret2 = complete.add_user_controller(V2, cfg, use_joystick=False, input_image='cam/image_array')
    assert isinstance(ret2, MockController)
    V2.mem.put(['user/mode', 'recording'], ['local', True])
    V2.update_parts()
    assert V2.mem.get(['user/steering', 'user/throttle']) == [0.0, 0.0]
    assert V2.mem.get(['user/mode', 'recording']) == ['local', True]
    V2.stop()
