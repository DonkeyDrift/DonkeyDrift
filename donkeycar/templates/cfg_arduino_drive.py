"""
CAR CONFIG

This file is read by your car application's manage.py script to change the car
performance.

EXMAPLE
-----------
import dk
cfg = dk.load_config(config_path='~/mycar/config.py')
print(cfg.CAMERA_RESOLUTION)

"""


import os

#PATHS
CAR_PATH = PACKAGE_PATH = os.path.dirname(os.path.realpath(__file__))
DATA_PATH = os.path.join(CAR_PATH, 'data')
MODELS_PATH = os.path.join(CAR_PATH, 'models')

#VEHICLE
DRIVE_LOOP_HZ = 20
MAX_LOOPS = None

#ARDUINO / ESP32 SERIAL CONTROLLER (ARDUINO_CONTROLLER)
DRIVE_TRAIN_TYPE = "ARDUINO_CONTROLLER"
ARDUINO_SERIAL_PORT = "/dev/ttyS4"      # 串口端口（对接 ESP32 Serial1）
ARDUINO_BAUDRATE = 115200               # 串口通信波特率
ARDUINO_TIMEOUT = 1                     # 串口读取超时时间（秒）

#STEERING（串口协议刻度 -100..100，通道 0=转向）
STEERING_PWM_CHANNEL = 0
STEERING_LEFT_PWM = -100
STEERING_RIGHT_PWM = 100

#THROTTLE（串口协议刻度 -100..100，通道 1=油门）
THROTTLE_PWM_CHANNEL = 1
THROTTLE_FORWARD_PWM = 100
THROTTLE_STOPPED_PWM = 0
THROTTLE_REVERSE_PWM = -100

#JOYSTICK
USE_JOYSTICK_AS_DEFAULT = False     #when starting the manage.py, when True, will not require a --js option to use the joystick
JOYSTICK_MAX_THROTTLE = 0.8         #this scalar is multiplied with the -1 to 1 throttle value to limit the maximum throttle. This can help if you drop the controller or just don't need the full speed available.
JOYSTICK_STEERING_SCALE = 1.0       #some people want a steering that is less sensitve. This scalar is multiplied with the steering -1 to 1. It can be negative to reverse dir.
AUTO_RECORD_ON_THROTTLE = True      #if true, we will record whenever throttle is not zero. if false, you must manually toggle recording with some other trigger. Usually circle button on joystick.
CONTROLLER_TYPE='F710'               #(ps3|ps3sixad|ps4|xbox|nimbus|wiiu|F710|rc3|pygame)
JOYSTICK_DEVICE_FILE = "/dev/input/js0" # this is the unix file use to access the joystick.
USE_NETWORKED_JS = False            #should we listen for remote joystick control over the network?
NETWORK_JS_SERVER_IP = "192.168.0.1"#when listening for network joystick control, which ip is serving this information
JOYSTICK_DEADZONE = 0.0             # when non zero, this is the smallest throttle before recording triggered.
JOYSTICK_THROTTLE_DIR = -1.0        # use -1.0 to flip forward/backward, use 1.0 to use joystick's natural forward/backward
