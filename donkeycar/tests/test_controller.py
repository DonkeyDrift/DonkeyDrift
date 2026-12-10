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
