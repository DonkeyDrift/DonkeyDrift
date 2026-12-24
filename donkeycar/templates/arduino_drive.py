#!/usr/bin/env python3
"""
Scripts to drive a donkey car with the Arduino/ESP32 serial controller
(ARDUINO_CONTROLLER link). Uses a physical joystick as user input demo.

Usage:
    manage.py (drive)

Options:
    -h --help          Show this screen.
"""
from docopt import docopt

import donkeydrifter as dk
from donkeydrifter.parts.controller import get_js_controller
from donkeydrifter.parts.actuator import Arduino, ArdPWMSteering, ArdPWMThrottle
from donkeydrifter.parts.transform import Lambda


def scale_arduino_pwm(angle, throttle):
    return angle * 100.0, throttle * 100.0


def drive(cfg):
    '''
    Construct a working robotic vehicle from many parts.
    Each part runs as a job in the Vehicle loop, calling either
    its run or run_threaded method depending on the constructor flag `threaded`.
    '''
    V = dk.vehicle.Vehicle()
    ctr = get_js_controller(cfg)
    V.add(ctr,
          inputs=['cam/image_array', 'user/mode', 'recording'],
          outputs=['user/steering', 'user/throttle', 'user/mode', 'recording'],
          threaded=True)

    arduino_controller = Arduino(cfg)
    steering = ArdPWMSteering(
        controller=arduino_controller,
        left_val=getattr(cfg, 'STEERING_LEFT_PWM', -100),
        right_val=getattr(cfg, 'STEERING_RIGHT_PWM', 100),
        channel=getattr(cfg, 'STEERING_PWM_CHANNEL', 0))

    throttle = ArdPWMThrottle(
        controller=arduino_controller,
        max_pulse=getattr(cfg, 'THROTTLE_FORWARD_PWM', 100),
        zero_pulse=getattr(cfg, 'THROTTLE_STOPPED_PWM', 0),
        min_pulse=getattr(cfg, 'THROTTLE_REVERSE_PWM', -100),
        channel=getattr(cfg, 'THROTTLE_PWM_CHANNEL', 1))

    # donkeycar 标准值域 -1..1 缩放到 ArdPWM 期望的 -100..100
    scaler = Lambda(scale_arduino_pwm)
    V.add(scaler,
          inputs=['user/steering', 'user/throttle'],
          outputs=['arduino/angle', 'arduino/throttle'])

    V.add(steering,
          inputs=['user/mode', 'arduino/angle'],
          outputs=['user/mode', 'user/angle'],
          threaded=True)
    V.add(throttle,
          inputs=['user/mode', 'arduino/throttle', 'user/throttle'],
          outputs=['user/throttle'])

    #run the vehicle
    V.start(rate_hz=cfg.DRIVE_LOOP_HZ,
            max_loop_count=cfg.MAX_LOOPS)


if __name__ == '__main__':
    args = docopt(__doc__)
    cfg = dk.load_config()

    if args['drive']:
        drive(cfg)
