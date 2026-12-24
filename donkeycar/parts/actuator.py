"""
actuators.py
Classes to control the motors and servos. These classes 
are wrapped in a mixer class before being used in the drive loop.
"""

import logging
import time
from abc import ABC, abstractmethod
from typing import Tuple

import donkeycar as dk
from donkeycar import utils
from donkeycar.utils import clamp

logger = logging.getLogger(__name__)

try:
    import RPi.GPIO as GPIO
except ImportError as e:
    logger.warning(f"RPi.GPIO was not imported. {e}")
    globals()["GPIO"] = None

from donkeycar.parts.pins import OutputPin, PinState, PwmPin
from donkeycar.utilities.deprecated import deprecated

logger = logging.getLogger(__name__)


#
# pwm/duty-cycle/pulse
# - Standard RC servo pulses range from 1 millisecond (full reverse)
#   to 2 milliseconds (full forward) with 1.5 milliseconds being neutral (stopped).
# - These pulses are typically send at 50 hertz (every 20 milliseconds).
# - This means that, using the standard 50hz frequency, a 1 ms pulse
#   represents a 5% duty cycle and a 2 ms pulse represents a 10% duty cycle.
# - The important part is the length of the pulse;
#   it must be in the range of 1 ms to 2ms.
# - So this means that if a different frequency is used, then the duty cycle
#   must be adjusted in order to get the 1ms to 2ms pulse.
# - For instance, if a 60hz frequency is used, then a 1 ms pulse requires
#   a duty cycle of 0.05 * 60 / 50 = 0.06 (6%) duty cycle
# - We default the frequency of our PCA9685 to 60 hz, so pulses in
#   config are generally based on 60hz frequency and 12 bit values.
#   We use 12 bit values because the PCA9685 has 12 bit resolution.
#   So a 1 ms pulse is 0.06 * 4096 ~= 246, a neutral pulse of 0.09 duty cycle
#   is 0.09 * 4096 ~= 367 and full forward pulse of 0.12 duty cycles
#   is 0.12 * 4096 ~= 492
# - These are generalizations that are useful for understanding the underlying
#   api call arguments.  The final choice of duty-cycle/pulse length depends
#   on your hardware and perhaps your strategy (you may not want to go too fast,
#   and so you may choose is low max throttle pwm)
#

def duty_cycle(pulse_ms:float, frequency_hz:float) -> float:
    """
    Calculate the duty cycle, 0 to 1, of a pulse given
    the frequency and the pulse length

    :param pulse_ms:float the desired pulse length in milliseconds
    :param frequency_hz:float the pwm frequency in hertz
    :return:float duty cycle in range 0 to 1
    """
    ms_per_cycle = 1000 / frequency_hz
    duty = pulse_ms / ms_per_cycle
    return duty


def pulse_ms(pulse_bits:int) -> float:
    """
    Calculate pulse width in milliseconds given a
    12bit pulse (as a PCA9685 would use).
    Donkeycar throttle and steering PWM values are
    based on PCA9685 12bit pulse values, where
    0 is zero duty cycle and 4095 is 100% duty cycle.

    :param pulse_bits:int 12bit integer in range 0 to 4095
    :return:float pulse length in milliseconds
    """
    if pulse_bits < 0 or pulse_bits > 4095:
        raise ValueError("pulse_bits must be in range 0 to 4095 (12bit integer)")
    return pulse_bits / 4095


class PulseController:
    """
    Controller that provides a servo PWM pulse using the given PwmPin
    See pins.py for pin provider implementations.
    """

    def __init__(self, pwm_pin:PwmPin, pwm_scale:float = 1.0, pwm_inverted:bool = False) -> None:
        """
        :param pwm_pin:PwnPin pin that will emit the pulse.
        :param pwm_scale:float scaling the 12 bit pulse value to compensate
                        for non-standard pwm frequencies.
        :param pwm_inverted:bool True to invert the duty cycle
        """
        self.pwm_pin = pwm_pin
        self.scale = pwm_scale
        self.inverted = pwm_inverted
        self.started = pwm_pin.state() != PinState.NOT_STARTED

    def set_pulse(self, pulse:int) -> None:
        """
        Set the length of the pulse using a 12 bit integer (0..4095)
        :param pulse:int 12bit integer (0..4095)
        """
        if pulse < 0 or pulse > 4095:
            logging.error("pulse must be in range 0 to 4095")
            pulse = clamp(pulse, 0, 4095)

        if not self.started:
            self.pwm_pin.start()
            self.started = True
        if self.inverted:
            pulse = 4095 - pulse
        self.pwm_pin.duty_cycle(int(pulse * self.scale) / 4095)

    def run(self, pulse:int) -> None:
        """
        Set the length of the pulse using a 12 bit integer (0..4095)
        :param pulse:int 12bit integer (0..4095)
        """
        self.set_pulse(pulse)


@deprecated("Deprecated in favor or PulseController.  This will be removed in a future release")
class PCA9685:
    ''' 
    PWM motor controler using PCA9685 boards. 
    This is used for most RC Cars
    '''
    def __init__(self, channel, address=0x40, frequency=60, busnum=None, init_delay=0.1):

        self.default_freq = 60
        self.pwm_scale = frequency / self.default_freq

        import Adafruit_PCA9685

        # Initialise the PCA9685 using the default address (0x40).
        if busnum is not None:
            from Adafruit_GPIO import I2C

            # replace the get_bus function with our own
            def get_bus():
                return busnum
            I2C.get_default_bus = get_bus
        self.pwm = Adafruit_PCA9685.PCA9685(address=address)
        self.pwm.set_pwm_freq(frequency)
        self.channel = channel
        time.sleep(init_delay) # "Tamiya TBLE-02" makes a little leap otherwise

    def set_high(self):
        self.pwm.set_pwm(self.channel, 4096, 0)

    def set_low(self):
        self.pwm.set_pwm(self.channel, 0, 4096)

    def set_duty_cycle(self, duty_cycle):
        if duty_cycle < 0 or duty_cycle > 1:
            logging.error("duty_cycle must be in range 0 to 1")
            duty_cycle = clamp(duty_cycle, 0, 1)
            
        if duty_cycle == 1:
            self.set_high()
        elif duty_cycle == 0:
            self.set_low()
        else:
            # duty cycle is fraction of the 12 bits
            pulse = int(4096 * duty_cycle)
            try:
                self.pwm.set_pwm(self.channel, 0, pulse)
            except:
                self.pwm.set_pwm(self.channel, 0, pulse)

    def set_pulse(self, pulse):
        try:
            self.pwm.set_pwm(self.channel, 0, int(pulse * self.pwm_scale))
        except:
            self.pwm.set_pwm(self.channel, 0, int(pulse * self.pwm_scale))

    def run(self, pulse):
        self.set_pulse(pulse)


class VESC:
    ''' 
    VESC Motor controler using pyvesc
    This is used for most electric scateboards.
    
    inputs: serial_port---- port used communicate with vesc. for linux should be something like /dev/ttyACM1
    has_sensor=False------- default value from pyvesc
    start_heartbeat=True----default value from pyvesc (I believe this sets up a heartbeat and kills speed if lost)
    baudrate=115200--------- baudrate used for communication with VESC
    timeout=0.05-------------time it will try before giving up on establishing connection
    
    percent=.2--------------max percentage of the dutycycle that the motor will be set to
    outputs: none
    
    uses the pyvesc library to open communication with the VESC and sets the servo to the angle (0-1) and the duty_cycle(speed of the car) to the throttle (mapped so that percentage will be max/min speed)
    
    Note that this depends on pyvesc, but using pip install pyvesc will create a pyvesc file that
    can only set the speed, but not set the servo angle. 
    
    Instead please use:
    pip install git+https://github.com/LiamBindle/PyVESC.git@master
    to install the pyvesc library
    '''
    def __init__(self, serial_port, percent=.2, has_sensor=False, start_heartbeat=True, baudrate=115200, timeout=0.05, steering_scale = 1.0, steering_offset = 0.0 ):
        
        try:
            import pyvesc
        except Exception as err:
            print("\n\n\n\n", err, "\n")
            print("please use the following command to import pyvesc so that you can also set")
            print("the servo position:")
            print("pip install git+https://github.com/LiamBindle/PyVESC.git@master")
            print("\n\n\n")
            time.sleep(1)
            raise
        
        assert percent <= 1 and percent >= -1,'\n\nOnly percentages are allowed for MAX_VESC_SPEED (we recommend a value of about .2) (negative values flip direction of motor)'
        self.steering_scale = steering_scale
        self.steering_offset = steering_offset
        self.percent = percent
        
        try:
            self.v = pyvesc.VESC(serial_port, has_sensor, start_heartbeat, baudrate, timeout)
        except Exception as err:
            print("\n\n\n\n", err)
            print("\n\nto fix permission denied errors, try running the following command:")
            print("sudo chmod a+rw {}".format(serial_port), "\n\n\n\n")
            time.sleep(1)
            raise
        
    def run(self, angle, throttle):
        self.v.set_servo((angle * self.steering_scale) + self.steering_offset)
        self.v.set_duty_cycle(throttle*self.percent)


@deprecated("Deprecated in favor or PulseController.  This will be removed in a future release")
class PiGPIO_PWM():
    '''
    # Use the pigpio python module and daemon to get hardware pwm controls from
    # a raspberrypi gpio pins and no additional hardware. Can serve as a replacement
    # for PCA9685.
    #
    # Install and setup:
    # sudo apt update && sudo apt install pigpio python3-pigpio
    # sudo systemctl start pigpiod
    #
    # Note: the range of pulses will differ from those required for PCA9685
    # and can range from 12K to 170K
    #
    # If you use a control circuit that inverts the steering signal, set inverted to True
    # Default multipler for pulses from config etc is 100
    #
    #
    '''

    def __init__(self, pin, pgio=None, freq=75, inverted=False):
        import pigpio
        self.pin = pin
        self.pgio = pgio or pigpio.pi()
        self.freq = freq
        self.inverted = inverted
        self.pgio.set_mode(self.pin, pigpio.OUTPUT)
        self.dead_zone = 37000

    def __del__(self):
        self.pgio.stop()

    def set_pulse(self, pulse):
#
        self.output = pulse * 200
        if self.output > 0:
            self.pgio.hardware_PWM(self.pin, self.freq, int(self.output if self.inverted == False else 1e6 - self.output))


    def run(self, pulse):
        self.set_pulse(pulse)


class PWMSteering:
    """
    Wrapper over a PWM pulse controller to convert angles to PWM pulses.
    """
    LEFT_ANGLE = -1
    RIGHT_ANGLE = 1

    def __init__(self, controller, left_pulse, right_pulse):

        if controller is None:
            raise ValueError("PWMSteering requires a set_pulse controller to be passed")
        set_pulse = getattr(controller, "set_pulse", None)
        if set_pulse is None or not callable(set_pulse):
            raise ValueError("controller must have a set_pulse method")
        if not utils.is_number_type(left_pulse):
            raise ValueError("left_pulse must be a number")
        if not utils.is_number_type(right_pulse):
            raise ValueError("right_pulse must be a number")

        self.controller = controller
        self.left_pulse = left_pulse
        self.right_pulse = right_pulse
        self.pulse = dk.utils.map_range(0, self.LEFT_ANGLE, self.RIGHT_ANGLE,
                                        self.left_pulse, self.right_pulse)
        self.running = True
        logger.info('PWM Steering created')

    def update(self):
        # 脉宽仅在 run_threaded 改变；此处高频线程无需满速空转重写总线，
        # 10ms 节拍足够覆盖 50Hz PWM 周期
        while self.running:
            self.controller.set_pulse(self.pulse)
            time.sleep(0.01)

    def run_threaded(self, angle):
        # map absolute angle to angle that vehicle can implement.
        angle = utils.clamp(angle, self.LEFT_ANGLE, self.RIGHT_ANGLE)
        self.pulse = dk.utils.map_range(angle,
                                        self.LEFT_ANGLE, self.RIGHT_ANGLE,
                                        self.left_pulse, self.right_pulse)

    def run(self, angle):
        self.run_threaded(angle)
        self.controller.set_pulse(self.pulse)

    def shutdown(self):
        # set steering straight：回中位脉宽；发 0 会让舵机失去信号，
        # 车轮可能停在偏转位
        self.pulse = dk.utils.map_range(0, self.LEFT_ANGLE, self.RIGHT_ANGLE,
                                        self.left_pulse, self.right_pulse)
        time.sleep(0.3)
        self.running = False


class PWMThrottle:
    """
    Wrapper over a PWM pulse controller to convert -1 to 1 throttle
    values to PWM pulses.
    """
    MIN_THROTTLE = -1
    MAX_THROTTLE = 1

    def __init__(self, controller, max_pulse, min_pulse, zero_pulse):

        if controller is None:
            raise ValueError("PWMThrottle requires a set_pulse controller to be passed")
        set_pulse = getattr(controller, "set_pulse", None)
        if set_pulse is None or not callable(set_pulse):
            raise ValueError("controller must have a set_pulse method")

        self.controller = controller
        self.max_pulse = max_pulse
        self.min_pulse = min_pulse
        self.zero_pulse = zero_pulse
        self.pulse = zero_pulse

        # send zero pulse to calibrate ESC
        logger.info("Init ESC")
        self.controller.set_pulse(self.max_pulse)
        time.sleep(0.01)
        self.controller.set_pulse(self.min_pulse)
        time.sleep(0.01)
        self.controller.set_pulse(self.zero_pulse)
        time.sleep(1)
        self.running = True
        logger.info('PWM Throttle created')

    def update(self):
        # 与 PWMSteering.update 同理：10ms 节拍，避免满速空转重写总线
        while self.running:
            self.controller.set_pulse(self.pulse)
            time.sleep(0.01)

    def run_threaded(self, throttle):
        throttle = utils.clamp(throttle, self.MIN_THROTTLE, self.MAX_THROTTLE)
        if throttle > 0:
            self.pulse = dk.utils.map_range(throttle, 0, self.MAX_THROTTLE,
                                            self.zero_pulse, self.max_pulse)
        else:
            self.pulse = dk.utils.map_range(throttle, self.MIN_THROTTLE, 0,
                                            self.min_pulse, self.zero_pulse)

    def run(self, throttle):
        self.run_threaded(throttle)
        self.controller.set_pulse(self.pulse)

    def shutdown(self):
        # stop vehicle
        self.run(0)
        self.running = False


#
# This seems redundant.  If it's really emulating and PCA9685, then
# why don't we just use that code?
# - this is not used in any templates
# - this is not documented in docs or elsewhere
# - this seems redundant; if it emultates a PCA9685 then we should be able to use that code.
# - there is an intention to implement a Firmata driver in pins.py.
#   Teensy can run Firmata, so that is a way to get Teensy support.
#   See https://www.pjrc.com/teensy/td_libs_Firmata.html
#
@deprecated("JHat is unsupported/undocumented in the framework.  It will be removed in a future release.")
class JHat:
    ''' 
    PWM motor controller using Teensy emulating PCA9685.
    '''
    def __init__(self, channel, address=0x40, frequency=60, busnum=None):
        logger.info("Firing up the Hat")
        import Adafruit_PCA9685
        LED0_OFF_L = 0x08
        # Initialise the PCA9685 using the default address (0x40).
        if busnum is not None:
            from Adafruit_GPIO import I2C

            # replace the get_bus function with our own
            def get_bus():
                return busnum
            I2C.get_default_bus = get_bus
        self.pwm = Adafruit_PCA9685.PCA9685(address=address)
        self.pwm.set_pwm_freq(frequency)
        self.channel = channel
        self.register = LED0_OFF_L+4*channel

        # we install our own write that is more efficient use of interrupts
        self.pwm.set_pwm = self.set_pwm
        
    def set_pulse(self, pulse):
        self.set_pwm(self.channel, 0, pulse) 

    def set_pwm(self, channel, on, off):
        # sets a single PWM channel
        self.pwm._device.writeList(self.register, [off & 0xFF, off >> 8])
        
    def run(self, pulse):
        self.set_pulse(pulse)


#
# JHatReader is on the chopping block for removal
# - it is not integrated into any templates
# - it is not documented in docs or elsewhere
# This appears to be a way to read RC receiving input.  As such
# it would more appropriately be integrated into controllers.py.
# If that can be addressed then we would keep this,
# otherwise this should be removed.
#
@deprecated("JHatReader is unsupported/undocumented in the framework.  It may be removed in a future release.")
class JHatReader:
    ''' 
    Read RC controls from teensy 
    '''
    def __init__(self, channel, address=0x40, frequency=60, busnum=None):
        import Adafruit_PCA9685
        self.pwm = Adafruit_PCA9685.PCA9685(address=address)
        self.pwm.set_pwm_freq(frequency)
        self.register = 0 #i2c read doesn't take an address
        self.steering = 0
        self.throttle = 0
        self.running = True
        #send a reset
        self.pwm._device.writeRaw8(0x06)

    def read_pwm(self):
        '''
        send read requests via i2c bus to Teensy to get
        pwm control values from last RC input  
        '''
        h1 = self.pwm._device.readU8(self.register)
        # first byte of header must be 100, otherwize we might be reading
        # in the wrong byte offset
        while h1 != 100:
            logger.debug("skipping to start of header")
            h1 = self.pwm._device.readU8(self.register)
        
        h2 = self.pwm._device.readU8(self.register)
        # h2 ignored now

        val_a = self.pwm._device.readU8(self.register)
        val_b = self.pwm._device.readU8(self.register)
        self.steering = (val_b << 8) + val_a
        
        val_c = self.pwm._device.readU8(self.register)
        val_d = self.pwm._device.readU8(self.register)
        self.throttle = (val_d << 8) + val_c

        # scale the values from -1 to 1
        self.steering = (self.steering - 1500.0) / 500.0  + 0.158
        self.throttle = (self.throttle - 1500.0) / 500.0  + 0.136

    def update(self):
        while(self.running):
            self.read_pwm()
        
    def run_threaded(self):
        return self.steering, self.throttle

    def shutdown(self):
        self.running = False
        time.sleep(0.1)


#
# Adafruit_DCMotor_Hat support is on the block for removal
# - it is not integrated into any templates
# - It is not documented in the docs or otherwise
# A path forward would be to add a drive train option
# DRIVE_TRAIN_TYPE = "DC_TWO_WHEEL_ADAFRUIT"
# and integrate this into complete.py
#
@deprecated("This appears to be unsupported/undocumented in the framework. This may be removed in a future release")
class Adafruit_DCMotor_Hat:
    ''' 
    Adafruit DC Motor Controller 
    Used for each motor on a differential drive car.
    '''
    def __init__(self, motor_num):
        import atexit

        from Adafruit_MotorHAT import Adafruit_DCMotor, Adafruit_MotorHAT

        self.FORWARD = Adafruit_MotorHAT.FORWARD
        self.BACKWARD = Adafruit_MotorHAT.BACKWARD
        self._Adafruit_MotorHAT = Adafruit_MotorHAT
        self.mh = Adafruit_MotorHAT(addr=0x60) 
        
        self.motor = self.mh.getMotor(motor_num)
        self.motor_num = motor_num
        
        atexit.register(self.shutdown)
        self.speed = 0
        self.throttle = 0
    
        
    def run(self, speed):
        '''
        Update the speed of the motor where 1 is full forward and
        -1 is full backwards.
        '''
        if speed > 1 or speed < -1:
            raise ValueError( "Speed must be between 1(forward) and -1(reverse)")
        
        self.speed = speed
        self.throttle = int(dk.utils.map_range(abs(speed), -1, 1, -255, 255))
        
        if speed > 0:            
            self.motor.run(self.FORWARD)
        else:
            self.motor.run(self.BACKWARD)
            
        self.motor.setSpeed(self.throttle)
        

    def shutdown(self):
        self.mh.getMotor(self.motor_num).run(self._Adafruit_MotorHAT.RELEASE)


#
# Maestro Servo Controller support is on the block for removal
# - it is not integrated into any templates
# - It is not documented in the docs or otherwise
# - It seems to require a separate AStar microcontroller for which there is no firmware included or referenced
# If that can be addressed, then we can add Maestro support to the pin provide api in pins.py
# so it can be used a source of TTL and PWM for the generalized motor drivers.
# Perhaps the AStar controller is not integral to using this as a source of servo pulses in which
# case it seems pretty straight forward to integrate this into pins.py and then delete this class.
#
@deprecated("This appears to be unsupported/undocumented in the framework. This may be removed in a future release")
class Maestro:
    '''
    Pololu Maestro Servo controller
    Use the MaestroControlCenter to set the speed & acceleration values to 0!
    See https://www.pololu.com/docs/0J40/all
    '''
    import threading

    maestro_device = None
    astar_device = None
    maestro_lock = threading.Lock()
    astar_lock = threading.Lock()

    def __init__(self, channel, frequency = 60):
        import serial

        if Maestro.maestro_device == None:
            Maestro.maestro_device = serial.Serial('/dev/ttyACM0', 115200)

        self.channel = channel
        self.frequency = frequency
        self.lturn = False
        self.rturn = False
        self.headlights = False
        self.brakelights = False

        if Maestro.astar_device == None:
            Maestro.astar_device = serial.Serial('/dev/ttyACM2', 115200, timeout= 0.01)

    def set_pulse(self, pulse):
        # Recalculate pulse width from the Adafruit values
        w = pulse * (1 / (self.frequency * 4096)) # in seconds
        w *= 1000 * 1000  # in microseconds
        w *= 4  # in quarter microsenconds the maestro wants
        w = int(w)

        with Maestro.maestro_lock:
            Maestro.maestro_device.write(bytearray([ 0x84,
                                                     self.channel,
                                                     (w & 0x7F),
                                                     ((w >> 7) & 0x7F)]))

    def set_turn_left(self, v):
        if self.lturn != v:
            self.lturn = v
            b = bytearray('L' if v else 'l', 'ascii')
            with Maestro.astar_lock:
                Maestro.astar_device.write(b)

    def set_turn_right(self, v):
        if self.rturn != v:
            self.rturn = v
            b = bytearray('R' if v else 'r', 'ascii')
            with Maestro.astar_lock:
                Maestro.astar_device.write(b)

    def set_headlight(self, v):
        if self.headlights != v:
            self.headlights = v
            b = bytearray('H' if v else 'h', 'ascii')
            with Maestro.astar_lock:
                Maestro.astar_device.write(b)

    def set_brake(self, v):
        if self.brakelights != v:
            self.brakelights = v
            b = bytearray('B' if v else 'b', 'ascii')
            with Maestro.astar_lock:
                Maestro.astar_device.write(b)

    def readline(self):
        ret = None
        with Maestro.astar_lock:
            # expecting lines like
            # E n nnn n
            if Maestro.astar_device.inWaiting() > 8:
                ret = Maestro.astar_device.readline()

        if ret is not None:
            ret = ret.rstrip()

        return ret


#
# Teensy support is on the chopping block.
# - It is not integrated into any template
# - It is not documented in the docs or otherwise
# - It presumably requires a firmware to be uploaded to the teensy, but no firmware is referenced.
# If that can be addressed, then we can add Teensy support to the pin provide api in pins.py
# so it can be used a source of TTL and PWM for the generalized motor drivers.
# Another route is to implement Firmata protocol (perhaps a version of the Arduino sketch,
# see ArduinoFirmata below)
#
@deprecated("This appears to be unsupported/undocumented in the framework. This may be removed in a future release")
class Teensy:
    '''
    Teensy Servo controller
    '''
    import threading

    teensy_device = None
    astar_device = None
    teensy_lock = threading.Lock()
    astar_lock = threading.Lock()

    def __init__(self, channel, frequency = 60):
        import serial

        if Teensy.teensy_device == None:
            Teensy.teensy_device = serial.Serial('/dev/teensy', 115200, timeout = 0.01)

        self.channel = channel
        self.frequency = frequency
        self.lturn = False
        self.rturn = False
        self.headlights = False
        self.brakelights = False

        if Teensy.astar_device == None:
            Teensy.astar_device = serial.Serial('/dev/astar', 115200, timeout = 0.01)

    def set_pulse(self, pulse):
        # Recalculate pulse width from the Adafruit values
        w = pulse * (1 / (self.frequency * 4096)) # in seconds
        w *= 1000 * 1000  # in microseconds

        with Teensy.teensy_lock:
            Teensy.teensy_device.write(("%c %.1f\n" % (self.channel, w)).encode('ascii'))

    def set_turn_left(self, v):
        if self.lturn != v:
            self.lturn = v
            b = bytearray('L' if v else 'l', 'ascii')
            with Teensy.astar_lock:
                Teensy.astar_device.write(b)

    def set_turn_right(self, v):
        if self.rturn != v:
            self.rturn = v
            b = bytearray('R' if v else 'r', 'ascii')
            with Teensy.astar_lock:
                Teensy.astar_device.write(b)

    def set_headlight(self, v):
        if self.headlights != v:
            self.headlights = v
            b = bytearray('H' if v else 'h', 'ascii')
            with Teensy.astar_lock:
                Teensy.astar_device.write(b)

    def set_brake(self, v):
        if self.brakelights != v:
            self.brakelights = v
            b = bytearray('B' if v else 'b', 'ascii')
            with Teensy.astar_lock:
                Teensy.astar_device.write(b)

    def teensy_readline(self):
        ret = None
        with Teensy.teensy_lock:
            # expecting lines like
            # E n nnn n
            if Teensy.teensy_device.inWaiting() > 8:
                ret = Teensy.teensy_device.readline()

        if ret != None:
            ret = ret.rstrip()

        return ret

    def astar_readline(self):
        ret = None
        with Teensy.astar_lock:
            # expecting lines like
            # E n nnn n
            if Teensy.astar_device.inWaiting() > 8:
                ret = Teensy.astar_device.readline()

        if ret != None:
            ret = ret.rstrip()

        return ret


class MockController(object):
    def __init__(self):
        pass

    def run(self, pulse):
        pass

    def shutdown(self):
        pass


class L298N_HBridge_3pin(object):
    """
    Motor controlled with an L298N hbridge,
    chosen with configuration DRIVETRAIN_TYPE=DC_TWO_WHEEL_L298N
    Uses two OutputPins to select direction and
    a PwmPin to control the power to the motor.
    See pins.py for pin provider implementations.

    See https://www.electronicshub.org/raspberry-pi-l298n-interface-tutorial-control-dc-motor-l298n-raspberry-pi/
    for a discussion of how the L298N hbridge module is wired in 3-pin mode.
    This also applies to the some other driver chips that emulate
    the L298N, such as the TB6612FNG motor driver.
    """

    def __init__(self, pin_forward:OutputPin, pin_backward:OutputPin, pwm_pin:PwmPin, zero_throttle:float=0, max_duty=0.9):
        """
        :param pin_forward:OutputPin when HIGH the motor will turn clockwise
                        using the output of the pwm_pin as a duty_cycle
        :param pin_backward:OutputPin when HIGH the motor will turn counter-clockwise
                            using the output of the pwm_pin as a duty_cycle
        :param pwm_pin:PwmPin takes a duty cycle in the range of 0 to 1,
                    where 0 is fully off and 1 is fully on.
        :param zero_throttle: values at or below zero_throttle are treated as zero.
        :param max_duty: the maximum duty cycle that will be send to the motors

        NOTE: if pin_forward and pin_backward are both LOW, then the motor is
            'detached' and will glide to a stop.
            if pin_forward and pin_backward are both HIGH, then the motor
            will be forcibly stopped (can be used for braking)
        """
        self.pin_forward = pin_forward
        self.pin_backward = pin_backward
        self.pwm_pin = pwm_pin
        self.zero_throttle = zero_throttle
        self.throttle = 0
        self.max_duty = max_duty
        self.pin_forward.start(PinState.LOW)
        self.pin_backward.start(PinState.LOW)
        self.pwm_pin.start(0)

    def run(self, throttle:float) -> None:
        """
        Update the speed of the motor
        :param throttle:float throttle value in range -1 to 1,
                        where 1 is full forward and -1 is full backwards.
        """
        if throttle is None:
            logger.warning("TwoWheelSteeringThrottle throttle is None")
            return
        if throttle > 1 or throttle < -1:
            logger.warning( f"TwoWheelSteeringThrottle throttle is {throttle}, but it must be between 1(forward) and -1(reverse)")
            throttle = clamp(throttle, -1, 1)
        
        self.speed = throttle
        self.throttle = dk.utils.map_range_float(throttle, -1, 1, -self.max_duty, self.max_duty)
        if self.throttle > self.zero_throttle:
            self.pwm_pin.duty_cycle(self.throttle)
            self.pin_backward.output(PinState.LOW)
            self.pin_forward.output(PinState.HIGH)
        elif self.throttle < -self.zero_throttle:
            self.pwm_pin.duty_cycle(-self.throttle)
            self.pin_forward.output(PinState.LOW)
            self.pin_backward.output(PinState.HIGH)
        else:
            self.pwm_pin.duty_cycle(0)
            self.pin_forward.output(PinState.LOW)
            self.pin_backward.output(PinState.LOW)

    def shutdown(self):
        self.pwm_pin.stop()
        self.pin_forward.stop()
        self.pin_backward.stop()


class TwoWheelSteeringThrottle(object):
    """
    Modify individual differential drive wheel throttles
    in order to implemeht steering.
    """

    def run(self, throttle:float, steering:float) -> Tuple[float, float]:
        """
        :param throttle:float throttle value in range -1 to 1,
                        where 1 is full forward and -1 is full backwards.
        :param steering:float steering value in range -1 to 1,
                        where -1 is full left and 1 is full right.
        :return: tuple of left motor and right motor throttle values in range -1 to 1
                 where 1 is full forward and -1 is full backwards.
        """
        if throttle is None:
            logger.warning("TwoWheelSteeringThrottle throttle is None")
            return
        if steering is None:
            logger.warning("TwoWheelSteeringThrottle steering is None")
            return
        if throttle > 1 or throttle < -1:
            logger.warning( f"TwoWheelSteeringThrottle throttle is {throttle}, but it must be between 1(forward) and -1(reverse)")
            throttle = clamp(throttle, -1, 1)
        if steering > 1 or steering < -1:
            logger.warning( f"TwoWheelSteeringThrottle steering is {steering}, but it must be between 1(right) and -1(left)")
            steering = clamp(steering, -1, 1)

        left_motor_speed = throttle
        right_motor_speed = throttle

        if steering < 0:
            left_motor_speed *= (1.0 - (-steering))
        elif steering > 0:
            right_motor_speed *= (1.0 - steering)

        return left_motor_speed, right_motor_speed

    def shutdown(self) -> None:
        pass


class L298N_HBridge_2pin(object):
    """
    Motor controlled with an 'mini' L298N hbridge using 2 PwmPins,
    one for forward pwm and for reverse pwm.
    Chosen with configuration DRIVETRAIN_TYPE=DC_TWO_WHEEL
    See pins.py for pin provider implementations.

    See https://www.instructables.com/Tutorial-for-Dual-Channel-DC-Motor-Driver-Board-PW/
    for how an L298N mini-hbridge modules is wired.
    This driver can also be used for an L9110S/HG7881 motor driver.  See
    https://electropeak.com/learn/interfacing-l9110s-dual-channel-h-bridge-motor-driver-module-with-arduino/
    for how an L9110S motor driver module is wired.
    """

    def __init__(self, pin_forward:PwmPin, pin_backward:PwmPin, zero_throttle:float=0, max_duty = 0.9):
        """
        pin_forward:PwmPin Takes a duty cycle in the range of 0 to 1,
                        where 0 is fully off and 1 is fully on.
                        When the duty_cycle > 0 the motor will turn clockwise
                        proportial to the duty_cycle
        pin_backward:PwmPin Takes a duty cycle in the range of 0 to 1,
                            where 0 is fully off and 1 is fully on.
                            When the duty_cycle > 0 the motor will turn counter-clockwise
                            proportial to the duty_cycle
        zero_throttle: values at or below zero_throttle are treated as zero.
        max_duty: the maximum duty cycle that will be send to the motors

        NOTE: if pin_forward and pin_backward are both at duty_cycle == 0,
            then the motor is 'detached' and will glide to a stop.
            if pin_forward and pin_backward are both at duty_cycle == 1,
            then the motor will be forcibly stopped (can be used for braking)
        max_duty is from 0 to 1 (fully off to fully on). I've read 0.9 is a good max.
        """
        self.pin_forward = pin_forward
        self.pin_backward = pin_backward
        self.zero_throttle = zero_throttle
        self.max_duty = max_duty

        self.throttle=0
        self.speed=0
        
        self.pin_forward.start(0)
        self.pin_backward.start(0)

    def run(self, throttle:float) -> None:
        """
        Update the speed of the motor
        :param throttle:float throttle value in range -1 to 1,
                        where 1 is full forward and -1 is full backwards.
        """
        if throttle is None:
            logger.warning("TwoWheelSteeringThrottle throttle is None")
            return
        if throttle > 1 or throttle < -1:
            logger.warning( f"TwoWheelSteeringThrottle throttle is {throttle}, but it must be between 1(forward) and -1(reverse)")
            throttle = clamp(throttle, -1, 1)

        self.speed = throttle
        self.throttle = dk.utils.map_range_float(throttle, -1, 1, -self.max_duty, self.max_duty)
        
        if self.throttle > self.zero_throttle:
            self.pin_backward.duty_cycle(0)
            self.pin_forward.duty_cycle(self.throttle)
        elif self.throttle < -self.zero_throttle:
            self.pin_forward.duty_cycle(0)
            self.pin_backward.duty_cycle(-self.throttle)
        else:
            self.pin_forward.duty_cycle(0)
            self.pin_backward.duty_cycle(0)

    def shutdown(self):
        self.pin_forward.stop()
        self.pin_backward.stop()

    
#
# This is being replaced by pins.py and PulseController.
# GPIO pins can be configured using RPi.GPIO or PIGPIO,
# so this is redundant
#
@deprecated("This will be removed in a future release in favor of PulseController")
class RPi_GPIO_Servo(object):
    '''
    Servo controlled from the gpio pins on Rpi
    '''
    def __init__(self, pin, pin_scheme=None, freq=50, min=5.0, max=7.8):
        self.pin = pin
        if pin_scheme is None:
            pin_scheme = GPIO.BCM
        GPIO.setmode(pin_scheme)
        GPIO.setup(self.pin, GPIO.OUT)

        self.throttle = 0
        self.pwm = GPIO.PWM(self.pin, freq)
        self.pwm.start(0)
        self.min = min
        self.max = max

    def run(self, pulse):
        '''
        Update the speed of the motor where 1 is full forward and
        -1 is full backwards.
        '''
        # I've read 90 is a good max
        self.throttle = dk.map_frange(pulse, -1.0, 1.0, self.min, self.max)
        # logger.debug(pulse, self.throttle)
        self.pwm.ChangeDutyCycle(self.throttle)

    def shutdown(self):
        self.pwm.stop()
        GPIO.cleanup()


#
# This is being replaced by pins.py.  GPIO pins can be
# configured using RPi.GPIO or PIGPIO, so ServoBlaster is redundant
#
@deprecated("This will be removed in a future release in favor of PulseController")
class ServoBlaster(object):
    '''
    Servo controlled from the gpio pins on Rpi
    This uses a user space service to generate more efficient PWM via DMA control blocks.
    Check readme and install here:
    https://github.com/richardghirst/PiBits/tree/master/ServoBlaster
    cd PiBits/ServoBlaster/user
    make
    sudo ./servod
    will start the daemon and create the needed device file:
    /dev/servoblaster

    to test this from the command line:
    echo P1-16=120 > /dev/servoblaster

    will send 1200us PWM pulse to physical pin 16 on the pi.

    If you want it to start on boot:
    sudo make install
    '''
    def __init__(self, pin, min=5.0, max=7.8):
        # 与 RPi_GPIO_Servo 相同的缺省脉宽量程（ms）
        self.pin = pin
        self.servoblaster = open('/dev/servoblaster', 'w')
        self.min = min
        self.max = max

    def set_pulse(self, pulse):
        s = 'P1-%d=%d\n' % (self.pin, pulse)
        self.servoblaster.write(s)
        self.servoblaster.flush()

    def run(self, pulse):
        self.set_pulse(pulse)

    def shutdown(self):
        self.run((self.max + self.min) / 2)
        self.servoblaster.close()

#
# TODO: integrate ArduinoFirmata support into pin providers, then we can remove all of this code and use PulseController
#
# Arduino/Microcontroller PWM support.
# Firmata is a specification for configuring general purpose microcontrollers remotey.
# The implementatino for Arduino is used here.
#
# See https://docs.donkeycar.com/parts/actuators/#arduino for how to set this up.
# Firmata Protocol https://github.com/firmata/protocol
# Arduino implementation https://github.com/firmata/arduino
#
# NOTE: to create a general purpose InputPin/OutputPin/PwmPin with support for servo pulses between 1ms and 2ms
#       with good resolution, it is likely we will need to create our own sketch based on the Arduino Firmata
#       examples.  By default, analog write is not adequate to support servos; it is good for motor duty cycles
#       but is poor for servos because of the low resolution and poor control of frequency.  So we need to
#       use the Servo.h library and dynamically add a Servo instance to a pin when it is configured for
#       analog output.  Further, we should use writeMicroseconds for output and so interpret values
#       to the pin as microseconds for the on part of the pulse.  See the various flavors of examples
#       in the Arduino Firmata repo linked above.
#
# @deprecated("This will be removed in a future release and Arduino support will be added to pins.py")
# class ArduinoFirmata:
#     '''
#     PWM controller using Arduino board.
#     This is particularly useful for boards like Latte Panda with built it Arduino.
#     Standard Firmata sketch needs to be loaded on Arduino side.
#     Refer to docs/parts/actuators.md for more details
#     '''

#     def __init__(self, servo_pin = 6, esc_pin = 5):
#         from pymata_aio.pymata3 import PyMata3
#         self.board = PyMata3()
#         self.board.sleep(0.015)
#         self.servo_pin = servo_pin
#         self.esc_pin = esc_pin
#         self.board.servo_config(servo_pin)
#         self.board.servo_config(esc_pin)

#     def set_pulse(self, pin, angle):
#         try:
#             self.board.analog_write(pin, int(angle))
#         except:
#             self.board.analog_write(pin, int(angle))

#     def set_servo_pulse(self, angle):
#         self.set_pulse(self.servo_pin, int(angle))

#     def set_esc_pulse(self, angle):
#         self.set_pulse(self.esc_pin, int(angle))


# @deprecated("This will be removed in a future release and Arduino PWM support will be add to pins.py")
# class ArdPWMSteering:
#     """
#     Wrapper over a Arduino Firmata controller to convert angles to PWM pulses.
#     """
#     LEFT_ANGLE = -1
#     RIGHT_ANGLE = 1

#     def __init__(self,
#                  controller=None,
#                  left_pulse=60,
#                  right_pulse=120):

#         self.controller = controller
#         self.left_pulse = left_pulse
#         self.right_pulse = right_pulse
#         self.pulse = dk.utils.map_range(0, self.LEFT_ANGLE, self.RIGHT_ANGLE,
#                                         self.left_pulse, self.right_pulse)
#         self.running = True
#         logger.info('Arduino PWM Steering created')

#     def run(self, angle):
#         # map absolute angle to angle that vehicle can implement.
#         self.pulse = dk.utils.map_range(angle,
#                                         self.LEFT_ANGLE, self.RIGHT_ANGLE,
#                                         self.left_pulse, self.right_pulse)
#         self.controller.set_servo_pulse(self.pulse)

#     def shutdown(self):
#         # set steering straight
#         self.pulse = dk.utils.map_range(0, self.LEFT_ANGLE, self.RIGHT_ANGLE,
#                                         self.left_pulse, self.right_pulse)
#         time.sleep(0.3)
#         self.running = False


# @deprecated("This will be removed in a future release and Arduino PWM support will be add to pins.py")
# class ArdPWMThrottle:

#     """
#     Wrapper over Arduino Firmata controller to convert -1 to 1 throttle
#     values to PWM pulses.
#     """
#     MIN_THROTTLE = -1
#     MAX_THROTTLE = 1

#     def __init__(self,
#                  controller=None,
#                  max_pulse=105,
#                  min_pulse=75,
#                  zero_pulse=90):

#         self.controller = controller
#         self.max_pulse = max_pulse
#         self.min_pulse = min_pulse
#         self.zero_pulse = zero_pulse
#         self.pulse = zero_pulse

#         # send zero pulse to calibrate ESC
#         logger.info("Init ESC")
#         self.controller.set_esc_pulse(self.max_pulse)
#         time.sleep(0.01)
#         self.controller.set_esc_pulse(self.min_pulse)
#         time.sleep(0.01)
#         self.controller.set_esc_pulse(self.zero_pulse)
#         time.sleep(1)
#         self.running = True
#         logger.info('Arduino PWM Throttle created')

#     def run(self, throttle):
#         if throttle > 0:
#             self.pulse = dk.utils.map_range(throttle, 0, self.MAX_THROTTLE,
#                                             self.zero_pulse, self.max_pulse)
#         else:
#             self.pulse = dk.utils.map_range(throttle, self.MIN_THROTTLE, 0,
#                                             self.min_pulse, self.zero_pulse)
#         self.controller.set_esc_pulse(self.pulse)

#     def shutdown(self):
#         # stop vehicle
#         self.run(0)
#         self.running = False

class Arduino:
    '''
    PWM controller using Arduino board.
    This is particularly useful for boards like Latte Panda with built it Arduino.
    Standard Firmata sketch needs to be loaded on Arduino side.
    Refer to docs/parts/actuators.md for more details
    '''
    import threading

    ard_device = None
    ard_lock = threading.Lock()

    PWM_steering = 0
    PWM_throttle = 0
    TEMP_steering = 0
    TEMP_throttle = 0
    Input_RC = {}
    mode = "user"

    def __init__(self,cfg):
        import serial
        
        if Arduino.ard_device == None:
            Arduino.ard_device = serial.Serial(cfg.ARDUINO_SERIAL_PORT,cfg.ARDUINO_BAUDRATE, timeout=cfg.ARDUINO_TIMEOUT)
            # Arduino.ard_device.setRTS(True)
            # 清空串口启动时可能残留的 RX 数据，避免首帧边界错位
            try:
                Arduino.ard_device.reset_input_buffer()
            except Exception:
                pass
            
        self.steering = 0
        self.throttle = 0
        self.steeringCmd = 0
        self.throttleCmd = 0
        self._rx_buf = bytearray()  # 接收字节缓冲区，用于拆行
        self.imu_data = {}  # 存储最新 IMU 数据：{'seq', 'ts_ms', 'accel_x/y/z', 'gyro_x/y/z'}
        self.mode_data = {}  # 存储最新 M 帧固件状态：{'mode', 'park'}

    def set_cmd(self, mode, channel, val):
        self.mode = mode
        if channel == 0:
            self.steeringCmd = val
        elif channel == 1:
            self.throttleCmd = val

    def set_pulse(self, channel, pulse):
        """设置单个串口控制通道（0=转向，1=油门）的校准输出值（-100..100）。

        下行帧格式与固件 parsePilotCommandLine 一致：``throttle:steering\\n``，
        两个分量均为 [-100, 100] 内的整数，超界值钳制后下发。
        """
        if channel not in (0, 1):
            raise ValueError(
                f"Arduino set_pulse 仅支持通道 0(转向)/1(油门)，收到: {channel!r}")
        try:
            value = int(round(float(pulse)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Arduino 校准值必须为数值，收到: {pulse!r}") from exc
        clamped = max(-100, min(100, value))
        if clamped != value:
            logger.warning("Arduino 校准值 %d 超出 [-100, 100]，已钳制为 %d", value, clamped)
        if channel == 0:
            self.steeringCmd = clamped
        else:
            self.throttleCmd = clamped
        throttle_cmd = int(getattr(self, 'throttleCmd', 0))
        steering_cmd = int(getattr(self, 'steeringCmd', 0))
        with Arduino.ard_lock:
            Arduino.ard_device.write(
                ("%d:%d\n" % (throttle_cmd, steering_cmd)).encode('ascii'))
            
        # print("Steering: %d, Throttle: %d" % (self.PWM_steering, self.PWM_throttle))
        # print("Mode: %s, Steering: %.2f, Throttle: %.2f" % (self.mode, self.steeringCmd, self.throttleCmd))
        # with Arduino.ard_lock:
        #     Arduino.ard_device.write(("%d:%d\n" % (self.PWM_steering, self.PWM_throttle)).encode('ascii'))
        # return

    def set_car_mode(self, mode: int):
        """下发车控模式命令到 ESP32（Serial1 下行 MODE <m> 帧，m ∈ {0,1,2}）。

        与 Firmware#111 的 RX 契约对齐：0=手动 / 1=半自动 / 2=全自动。
        仅接受合法值；写串口在 ard_lock 下进行，异常吞掉并告警，不影响主循环。
        """
        if mode not in (0, 1, 2):
            logger.warning("忽略非法车控模式命令: %r", mode)
            return
        try:
            with Arduino.ard_lock:
                Arduino.ard_device.write(f"MODE {mode}\n".encode('ascii'))
        except Exception as exc:
            logger.warning("下发车控模式命令失败: %s", exc)

    def _read_serial_bytes(self):
        """将串口可读字节全部读入 _rx_buf（持有 ard_lock）。"""
        with Arduino.ard_lock:
            try:
                waiting = Arduino.ard_device.in_waiting
            except Exception:
                return
            if waiting > 0:
                try:
                    chunk = Arduino.ard_device.read(waiting)
                    if chunk:
                        self._rx_buf.extend(chunk)
                except Exception:
                    pass

    def _pop_line_from_buf(self):
        """从 _rx_buf 中提取一个 \\n 终止的完整帧。

        采用保守策略：只接受以已知帧头（$IMU、T、M）开头的完整行。
        如果一行不以帧头开头（例如上一帧尾部与下一帧头部被错误地
        拼接成 "-0.0T3S0"），则丢弃整行，避免把 IMU 数据尾部误解析
        为控制命令。下一行正常以帧头开头时即可恢复同步。
        返回解码后的 str 或 None。
        """
        while True:
            if not self._rx_buf:
                return None

            nl_idx = self._rx_buf.find(b'\n')
            if nl_idx < 0:
                # 没有完整行，保留等待更多数据；防止无限增长
                if len(self._rx_buf) > 4096:
                    logger.warning("串口帧超长（%d 字节无换行），已清空", len(self._rx_buf))
                    self._rx_buf = bytearray()
                return None

            line_bytes = self._rx_buf[:nl_idx]
            self._rx_buf = self._rx_buf[nl_idx + 1:]
            if line_bytes.endswith(b'\r'):
                line_bytes = line_bytes[:-1]
            if not line_bytes:
                continue

            # 保守策略：只接受以已知帧头开头的行
            if not (line_bytes.startswith(b'$IMU') or
                    line_bytes.startswith(b'T') or
                    line_bytes.startswith(b'M')):
                logger.debug("丢弃不以帧头开头的错位行: %r", line_bytes)
                continue

            try:
                return line_bytes.decode('utf-8', errors='ignore').strip()
            except Exception:
                continue

    def Arduino_readline(self):
        """线程安全地从串口读取一行并解析。

        使用字节缓冲区自行拆行（而非 pyserial readline()），
        即使 ESP32 端 TX 缓冲区溢出导致帧拼接/字符丢失，
        也能尽可能恢复可解析的行，避免 readline() timeout
        返回残缺行后被误认为未识别数据。
        """
        self._read_serial_bytes()
        ret = self._pop_line_from_buf()
        if not ret:
            return None

        # 解析下位机数据格式：M{mode}:P{park} 或 T{throttle}S{steering}
        if ret.startswith('M') and 'P' in ret:
            try:
                # 解析模式(M)和手刹状态(P)
                import re
                match = re.match(r'M(\d+):P(\d+)', ret)
                if match:
                    mode = int(match.group(1))
                    park = int(match.group(2))
                    # 无条件缓存最新固件模式/手刹状态，供 ArdRc 发布到 Memory
                    self.mode_data = {'mode': mode, 'park': park}
                    return {
                        'mode': mode,
                        'park': park,
                        'throttle': 0,
                        'steering': 0
                    }
            except Exception as e:
                logger.error(f"解析串口数据失败: {ret}, 错误: {str(e)}")
        elif ret.startswith('T') and 'S' in ret:
            try:
                # 解析油门(T)和转向(S)
                import re
                match = re.match(r'T:?(-?\d+):?S:?(-?\d+)', ret)
                if match:
                    raw_throttle = int(match.group(1))
                    raw_steering = int(match.group(2))
                    clamped_throttle = clamp(raw_throttle, -100, 100)
                    clamped_steering = clamp(raw_steering, -100, 100)
                    self.throttle = utils.map_range_float(
                        clamped_throttle, -100, 100, -1.0, 1.0)
                    self.steering = utils.map_range_float(
                        clamped_steering, -100, 100, -1.0, 1.0)
                    logger.debug(f"解析结果: throttle={self.throttle}(原始:{raw_throttle}) steering={self.steering}(原始:{raw_steering})")
                    return {
                        'throttle': self.throttle,
                        'steering': self.steering,
                        'mode': 0,
                        'park': 0
                    }
            except Exception as e:
                logger.error(f"解析串口数据失败: {ret}, 错误: {str(e)}")
        elif ret.startswith('$IMU'):
            try:
                # 解析 IMU 数据：$IMU,seq,ts_ms,ax,ay,az,gx,gy,gz
                # 加速度单位 m/s²，陀螺仪单位 rad/s
                parts = ret.split(',')
                if len(parts) != 9:  # $IMU + seq + ts_ms + ax + ay + az + gx + gy + gz
                    return None

                # 帧污染检测：如果 IMU 字段里混入了控制帧字符（T/S）
                # 或多个数字被拼接（多余小数点），说明 ESP32 端串口输出
                # 发生了交错或字符丢失，直接丢弃该帧。
                import re
                if any('T' in p or 'S' in p for p in parts):
                    logger.debug("丢弃被 T/S 控制帧污染的 $IMU 帧: %s", ret)
                    return None
                if not all(re.fullmatch(r'-?\d+(\.\d+)?', p) for p in parts[1:]):
                    logger.debug("丢弃字段格式非法的 $IMU 帧: %s", ret)
                    return None

                imu_seq = int(parts[1])
                imu_ts_ms = int(parts[2])
                imu_ax = float(parts[3])
                imu_ay = float(parts[4])
                imu_az = float(parts[5])
                imu_gx = float(parts[6])
                imu_gy = float(parts[7])
                imu_gz = float(parts[8])
                self.imu_data = {
                    'seq': imu_seq,
                    'ts_ms': imu_ts_ms,
                    'accel_x': imu_ax,
                    'accel_y': imu_ay,
                    'accel_z': imu_az,
                    'gyro_x': imu_gx,
                    'gyro_y': imu_gy,
                    'gyro_z': imu_gz,
                }
                return None  # IMU 不干扰控制数据流
            except Exception as e:
                # 帧污染是 ESP32 端串口输出的已知问题，降级为 debug，
                # 避免 error 日志刷屏。
                logger.debug("解析 $IMU 帧失败，已丢弃: %s, 错误: %s", ret, e)
        else:
            logger.warning(f"收到未识别数据格式: {ret}")

        return None


class ArdPWMSteering:
    """
    Wrapper over a Arduino controller to convert angles to PWM pulses.

    在 ARDUINO_CONTROLLER 链路中，本 Part 负责：
    - user 模式：把上游控制器的 steering（donkeycar 标准 -1~1）透传给
      user/angle，供 TubWriter 记录；不再用串口 RC 的 T0S0 怠速值覆盖，
      避免录制数据间歇性跳到 0。
    - 非 user 模式：将缩放后的 steering_ard 转成 PWM 命令写入串口，
      同时把 steering_ard 还原为 -1~1 返回给 user/angle，保持记录语义一致。
    """
    LEFT_ANGLE = -100
    RIGHT_ANGLE = 100

    def __init__(self,
                 controller=None,
                 left_val=-100,
                 right_val=100,
                 channel=0,
                 mode='user'):
        self.controller = controller
        self.left_val = left_val
        self.right_val = right_val
        self.channel = channel
        self.angle_val = dk.utils.map_range(0, self.LEFT_ANGLE, self.RIGHT_ANGLE,
                                        self.left_val, self.right_val)
        self.mode = mode
        self.running = True
        self.Input_Temp = None
        self.Output_Steering = 0.0
        self.Output_Throttle = 0.0
        print('Arduino PWM Steering created')

    def update(self):
        while self.running:
            try:
                self.Input_Temp = self.controller.Arduino_readline()
                if self.mode != 'user':
                    self.controller.set_cmd(self.mode, self.channel, self.angle_val)
                else:
                    if self.Input_Temp:
                        self.controller.Input_RC = self.Input_Temp
                        self.Output_Steering = float(self.controller.Input_RC.get('steering', 0.0))
                        self.Output_Throttle = float(self.controller.Input_RC.get('throttle', 0.0))
            except Exception as e:
                logger.error(f"Error in ArdPWMSteering update: {str(e)}")
            time.sleep(0.001)

    def _scale_angle(self, angle):
        """将 donkeycar 标准 -100~100（steering_ard）映射为 Arduino PWM 值。"""
        return dk.utils.map_range(angle, self.LEFT_ANGLE, self.RIGHT_ANGLE,
                                  self.left_val, self.right_val)

    def run_threaded(self, mode, angle):
        self.mode = mode if mode is not None else 'user'
        # angle 来自 ScaleToArdPwm，值域为 -100~100；还原为 -1~1 作为 user/angle
        normalized_angle = angle / 100.0 if angle is not None else 0.0

        if self.mode != 'user':
            self.angle_val = self._scale_angle(angle)
            self.controller.set_cmd(self.mode, self.channel, self.angle_val)

        # user 模式透传上游 angle；非 user 模式也把实际下发的角度返回给 user/angle
        return self.mode, normalized_angle

    def run(self, mode, angle):
        return self.run_threaded(mode, angle)

    def shutdown(self):
        time.sleep(0.3)
        self.running = False


class ArdPWMThrottle:
    """
    Wrapper over Arduino controller to convert -1 to 1 throttle values to PWM pulses.

    在 ARDUINO_CONTROLLER 链路中，本 Part 负责：
    - user 模式：把上游控制器的 throttle（donkeycar 标准 -1~1）透传给
      user/throttle 供 TubWriter 记录，不再用串口 RC 的 T0S0 怠速值覆盖。
    - 非 user 模式：将缩放后的 throttle_ard 转成 PWM 并与 steeringCmd 一起
      写入串口，同时把 throttle_ard 还原为 -1~1 返回给 user/throttle。
    """
    MIN_THROTTLE = -100
    MAX_THROTTLE = 100
    TEMP_THROTTLE = 0

    def __init__(self,
                 controller=None,
                 max_pulse=100,
                 min_pulse=-100,
                 zero_pulse=0,
                 channel=1,
                 mode='user'):
        self.controller = controller
        self.max_pulse = max_pulse
        self.min_pulse = min_pulse
        self.zero_pulse = zero_pulse
        self.pulse = zero_pulse
        self.channel = channel
        self.mode = mode
        self.running = True
        self.Input_Temp = None
        self.Output_Thorttle = 0.0
        self.throttle_val = dk.utils.map_range(0, 0, self.MAX_THROTTLE, self.zero_pulse, self.max_pulse)
        print('Arduino PWM Throttle created')

    def update(self):
        while self.running:
            try:
                if self.mode != 'user':
                    self.controller.set_cmd(self.mode, self.channel, self.throttle_val)
            except Exception as e:
                logger.error(f"Error in ArdPWMThrottle update: {str(e)}")
            time.sleep(0.001)

    def _scale_throttle(self, throttle):
        """将 donkeycar 标准 -100~100（throttle_ard）映射为 Arduino PWM 值。"""
        if throttle > 0:
            return dk.utils.map_range(throttle, 0, self.MAX_THROTTLE,
                                      self.zero_pulse, self.max_pulse)
        return dk.utils.map_range(throttle, self.MIN_THROTTLE, 0,
                                  self.min_pulse, self.zero_pulse)

    def run_threaded(self, mode, throttle, throttleUser):
        self.mode = mode if mode is not None else 'user'
        # throttle 来自 ScaleToArdPwm，值域为 -100~100；还原为 -1~1 作为 user/throttle
        normalized_throttle = throttle / 100.0 if throttle is not None else 0.0

        if self.mode != 'user':
            try:
                self.throttle_val = self._scale_throttle(throttle)
                self.controller.throttleCmd = self.throttle_val
                with Arduino.ard_lock:
                    Arduino.ard_device.write(
                        ("%d:%d\n" % (self.controller.throttleCmd, self.controller.steeringCmd)).encode('ascii')
                    )
                if not hasattr(self, '_last_logged_cmd') or \
                        self._last_logged_cmd != (self.controller.throttleCmd, self.controller.steeringCmd):
                    self._last_logged_cmd = (self.controller.throttleCmd, self.controller.steeringCmd)
                    logger.debug("Thr:%d Str:%d", self.controller.throttleCmd, self.controller.steeringCmd)
            except (TypeError, ValueError) as e:
                logger.error(f"Invalid throttle type: {type(throttle)}, value: {throttle}")
                raise ValueError("Throttle must be a number") from e

        # user 模式透传上游 throttle；非 user 模式把实际下发的油门返回给 user/throttle
        if self.mode == 'user':
            return 0.0 if throttleUser is None else throttleUser
        return normalized_throttle

    def run(self, mode, throttle, throttleUser):
        return self.run_threaded(mode, throttle, throttleUser)

    def shutdown(self):
        self.mode = 'user'
        self.running = False
        self.throttle_val = self.zero_pulse
        if self.controller is None:
            return
        self.controller.throttleCmd = self.zero_pulse
        try:
            with Arduino.ard_lock:
                Arduino.ard_device.write(
                    ("%d:%d\n" % (self.controller.throttleCmd,
                                  self.controller.steeringCmd)).encode('ascii')
                )
        except Exception as e:
            logger.warning(f"ArdPWMThrottle 停车帧写入失败: {e}")


class ArdImu:
    """
    从 Arduino/ESP32 串口控制器读取 IMU 传感器数据。

    ESP32 固件以 ~100Hz 通过 Serial1 上行 $IMU 帧：
        $IMU,seq,ts_ms,ax,ay,az,gx,gy,gz

    加速度单位 m/s²，陀螺仪单位 rad/s。
    该 Part 从 Arduino 控制器实例中读取最新缓存的 IMU 数据，
    并以标准 Donkey IMU 格式输出，供 Vehicle 循环和 TubWriter 记录。

    使用方式（在 complete.py 模板中）：
        if cfg.HAVE_IMU and cfg.DRIVE_TRAIN_TYPE == "ARDUINO_CONTROLLER":
            from donkeydrifter.parts.actuator import ArdImu
            imu = ArdImu(controller=arduino_controller)
            V.add(imu, outputs=[
                'imu/accel_x', 'imu/accel_y', 'imu/accel_z',
                'imu/gyro_x', 'imu/gyro_y', 'imu/gyro_z',
                'imu/temp'
            ], threaded=True)
    """

    def __init__(self, controller=None):
        """
        :param controller: Arduino 控制器实例（共享同一个串口连接）
        """
        if controller is None:
            raise ValueError("ArdImu 需要一个 Arduino 控制器实例")
        self.controller = controller
        self.accel_x = 0.0
        self.accel_y = 0.0
        self.accel_z = 0.0
        self.gyro_x = 0.0
        self.gyro_y = 0.0
        self.gyro_z = 0.0
        self.temp = 0.0   # ESP32 固件暂未上传温度
        self.running = True
        logger.info('ArdImu 已创建，从串口控制器读取 IMU 数据')

    def poll(self):
        """从 Arduino 控制器读取最新缓存的 IMU 数据"""
        imu = self.controller.imu_data
        if imu and 'accel_x' in imu:
            self.accel_x = imu['accel_x']
            self.accel_y = imu['accel_y']
            self.accel_z = imu['accel_z']
            self.gyro_x = imu['gyro_x']
            self.gyro_y = imu['gyro_y']
            self.gyro_z = imu['gyro_z']
            # temp 当前固件未上传，保持 0

    def update(self):
        """线程化运行：持续轮询最新 IMU 数据"""
        while self.running:
            self.poll()
            time.sleep(0.01)  # ~100Hz 匹配固件发送频率

    def run_threaded(self):
        """返回最新缓存的 IMU 数据，供 Vehicle 主循环写入 Memory"""
        return (
            self.accel_x, self.accel_y, self.accel_z,
            self.gyro_x, self.gyro_y, self.gyro_z,
            self.temp,
        )

    def run(self):
        """非线程模式：立即轮询并返回"""
        self.poll()
        return self.run_threaded()

    def shutdown(self):
        self.running = False


class ArdRc:
    """
    从 Arduino/ESP32 串口控制器读取 RC 接收机（手柄）输入。

    ESP32 固件经 Serial1 上行 T<t>S<s> 帧，Arduino.Arduino_readline()
    解析时无条件更新 controller.steering / controller.throttle（值域 -1..1）；
    1Hz 的 M<m>:P<p> 帧解析时无条件更新 controller.mode_data。
    该 Part 把这些缓存值发布到 Memory（如 'rc/steering'、'rc/throttle'、
    'rc/mode'、'rc/park'），供遥测桥上行到 web UI 遥测曲线与状态显示。

    注意：输出不要接 'user/angle' / 'user/throttle'——历史上用串口 RC
    怠速值覆盖 user/angle 曾导致录制数据间歇跳 0（见 complete 模板注释）。

    使用方式：
        rc = ArdRc(controller=arduino_controller)
        V.add(rc, outputs=['rc/steering', 'rc/throttle', 'rc/mode', 'rc/park'])
    """

    def __init__(self, controller=None):
        """
        :param controller: Arduino 控制器实例（共享同一个串口连接）
        """
        if controller is None:
            raise ValueError("ArdRc 需要一个 Arduino 控制器实例")
        self.controller = controller
        self.running = True
        logger.info('ArdRc 已创建，从串口控制器读取 RC 输入')

    def update(self):
        """线程化注册时保持线程存活；缓存由串口读取线程刷新，无需轮询"""
        while self.running:
            time.sleep(0.1)

    def run_threaded(self):
        """返回最新缓存的 RC 输入与固件状态 (steering, throttle, mode, park)。

        steering/throttle 值域 -1..1；mode/park 来自固件 1Hz 的 M<m>:P<p> 帧，
        尚未收到 M 帧时为 None（遥测桥会跳过 None 字段，只注册两个
        rc/steering、rc/throttle 输出键的旧调用方也不受影响）。
        """
        return (self.controller.steering, self.controller.throttle,
                self.controller.mode_data.get('mode'),
                self.controller.mode_data.get('park'))

    def run(self):
        return self.run_threaded()

    def shutdown(self):
        self.running = False


class ArdModeCmd:
    """把 web UI 下发的车控模式命令写到 ESP32（Pi → ESP32 下行）。

    上游 DriveApiBridge 通过 'car/mode_cmd' Memory 输出最后一条车控模式命令
    （0=手动 / 1=半自动 / 2=全自动，尚无命令时为 None），本 Part 去重后调用
    Arduino.set_car_mode() 写 Serial1 下行 MODE <m> 帧。与 ArdRc/ArdImu 共享同一
    个 Arduino 控制器（同一串口连接）。

    使用方式（须在 Arduino 控制器创建之后注册）：
        mode_cmd = ArdModeCmd(controller=arduino_controller)
        V.add(mode_cmd, inputs=['car/mode_cmd'])
    """

    def __init__(self, controller=None):
        if controller is None:
            raise ValueError("ArdModeCmd 需要一个 Arduino 控制器实例")
        self.controller = controller
        self.last_mode = None

    def run(self, mode_cmd=None):
        """mode_cmd 为 None 或与上次相同则不写，避免重复刷帧。"""
        if mode_cmd is None or mode_cmd == self.last_mode:
            return
        self.last_mode = mode_cmd
        self.controller.set_car_mode(mode_cmd)

    def shutdown(self):
        self.last_mode = None


class RcRecordMerge:
    """
    RC 手动驾驶（固件 MANUAL 模式）时的录制通道合并器。

    固件 MANUAL 模式下车由 RC 接收机直驱，Web/手柄通道的 user/angle、
    user/throttle 全程为 0，而固件串口 T 帧上行的实际控制量已由 ArdRc
    发布到 rc/steering、rc/throttle。该 Part 在 TubWriter 之前把两者合并：
    仅 rc/mode==0（MANUAL）、非 park 锁定且 rc 值有效时，用 RC 实际值覆盖
    user/angle、user/throttle 供录制；SEMI/FULL AUTO、park、rc/mode 未知
    （仿真等）时原样透传，不改变既有录制行为——避免历史上"RC 怠速值
    覆盖 user/angle 导致录制数据间歇跳 0"的问题复发。

    使用方式（须在 ArdPWM*/ArdRc 之后、TubWriter 之前注册）：
        V.add(RcRecordMerge(),
              inputs=['user/angle', 'user/throttle',
                      'rc/steering', 'rc/throttle', 'rc/mode', 'rc/park'],
              outputs=['user/angle', 'user/throttle'])
    """

    RC_MODE_MANUAL = 0

    def run(self, user_angle, user_throttle, rc_steering, rc_throttle,
            rc_mode, rc_park):
        """返回合并后的 (user_angle, user_throttle)。

        仅 MANUAL 且非 park、且 rc 值均为有效数值时覆盖；否则原样透传。
        """
        if rc_mode == self.RC_MODE_MANUAL and not rc_park \
                and self._valid(rc_steering) and self._valid(rc_throttle):
            return rc_steering, rc_throttle
        return user_angle, user_throttle

    @staticmethod
    def _valid(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
