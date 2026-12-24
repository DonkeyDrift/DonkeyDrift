#!/usr/bin/env python3
"""
Scripts to drive a donkey 4 car

Usage:
    manage.py (drive) [--model=<model>] [--js] [--type=(linear|categorical)] [--camera=(single|stereo)] [--meta=<key:value> ...] [--myconfig=<filename>]
    manage.py (train) [--tubs=tubs] (--model=<model>) [--type=(linear|inferred|tensorrt_linear|tflite_linear)]

Options:
    -h --help               Show this screen.
    --js                    Use physical joystick.
    -f --file=<file>        A text file containing paths to tub files, one per line. Option may be used more than once.
    --meta=<key:value>      Key/Value strings describing describing a piece of meta data about this drive. Option may be used more than once.
    --myconfig=filename     Specify myconfig file to use. 
                            [default: myconfig.py]
"""
import os
import time

from docopt import docopt
import numpy as np

import donkeydrifter as dk

from donkeydrifter.parts.transform import TriggeredCallback, DelayedTrigger
from donkeydrifter.parts.tub_v2 import TubWriter
from donkeydrifter.parts.datastore import TubHandler
from donkeydrifter.parts.controller import JoystickController
from donkeydrifter.parts.drive_api_bridge import DriveApiBridge
from donkeydrifter.parts.throttle_filter import ThrottleFilter
from donkeydrifter.parts.steering_smoother import SteeringSmoother
from donkeydrifter.parts.behavior import BehaviorPart
from donkeydrifter.parts.file_watcher import FileWatcher
from donkeydrifter.parts.launch import AiLaunch
from donkeydrifter.utils import *


def drive(cfg, model_path=None, use_joystick=False, model_type=None, camera_type='single', meta=[]):
    '''
    Construct a working robotic vehicle from many parts.
    Each part runs as a job in the Vehicle loop, calling either
    it's run or run_threaded method depending on the constructor flag `threaded`.
    All parts are updated one after another at the framerate given in
    cfg.DRIVE_LOOP_HZ assuming each part finishes processing in a timely manner.
    Parts may have named outputs and inputs. The framework handles passing named outputs
    to parts requesting the same named input.
    '''

    if cfg.DONKEY_GYM:
        #the simulator will use cuda and then we usually run out of resources
        #if we also try to use cuda. so disable for donkey_gym.
        os.environ["CUDA_VISIBLE_DEVICES"]="-1"

    if model_type is None:
        if cfg.TRAIN_LOCALIZER:
            model_type = "localizer"
        elif cfg.TRAIN_BEHAVIORS:
            model_type = "behavior"
        else:
            model_type = cfg.DEFAULT_MODEL_TYPE

    #Initialize car
    V = dk.vehicle.Vehicle()

    from donkeydrifter.parts.dgym import DonkeyGymEnv

    inputs = []

    # 模拟器出图必须等于 IMAGE_W×IMAGE_H（GYM_CONF 缺 img 键时 dgym 回退 160x120，
    # 与模型/录制分辨率错位）；渲染分辨率仍由 render_img_w/h 独立控制
    sim_conf = dict(cfg.GYM_CONF)
    sim_conf["img_w"] = cfg.IMAGE_W
    sim_conf["img_h"] = cfg.IMAGE_H

    cam = DonkeyGymEnv(cfg.DONKEY_SIM_PATH, host=cfg.SIM_HOST, env_name=cfg.DONKEY_GYM_ENV_NAME, conf=sim_conf, delay=cfg.SIM_ARTIFICIAL_LATENCY, output_preview=True,
                       vflip=getattr(cfg, 'CAMERA_VFLIP', False), hflip=getattr(cfg, 'CAMERA_HFLIP', False))
    threaded = True
    inputs = ['angle', 'throttle', 'brake', 'reconnect_simulator', 'reset_car']

    # cam/image_array 保持 NN 输入分辨率（IMAGE_W×IMAGE_H）；preview/image_array 为
    # 模拟器渲染分辨率原始帧，供 Drive 页面展示最高画质，与 NN 输入解耦。
    V.add(cam, inputs=inputs, outputs=['cam/image_array', 'preview/image_array'], threaded=threaded)

    class SimConnectionState:
        """把 DonkeyGymEnv 的 TCP 连接状态发布为 sim/connected，供遥测透传到前端。"""

        def __init__(self, cam):
            self._cam = cam

        def run(self):
            return bool(getattr(self._cam, "connected", False))

    V.add(SimConnectionState(cam), outputs=['sim/connected'])

    server_url = os.environ.get("DRIVE_API_SERVER_URL") or getattr(cfg, "DRIVE_API_SERVER_URL", None) or "ws://127.0.0.1:8000/api/drive/ws"
    if use_joystick or cfg.USE_JOYSTICK_AS_DEFAULT:
        #modify max_throttle closer to 1.0 to have more power
        #modify steering_scale lower than 1.0 to have less responsive steering
        if cfg.CONTROLLER_TYPE == "MM1":
            from donkeydrifter.parts.robohat import RoboHATController
            ctr = RoboHATController(cfg)
        elif "custom" == cfg.CONTROLLER_TYPE:
            #
            # custom controller created with `donkey createjs` command
            #
            from my_joystick import MyJoystickController
            ctr = MyJoystickController(
                throttle_dir=cfg.JOYSTICK_THROTTLE_DIR,
                throttle_scale=cfg.JOYSTICK_MAX_THROTTLE,
                steering_scale=cfg.JOYSTICK_STEERING_SCALE,
                auto_record_on_throttle=cfg.AUTO_RECORD_ON_THROTTLE)
            ctr.set_deadzone(cfg.JOYSTICK_DEADZONE)
        else:
            from donkeydrifter.parts.controller import get_js_controller

            ctr = get_js_controller(cfg)

            if cfg.USE_NETWORKED_JS:
                from donkeydrifter.parts.controller import JoyStickSub
                netwkJs = JoyStickSub(cfg.NETWORK_JS_SERVER_IP)
                V.add(netwkJs, threaded=True)
                ctr.js = netwkJs

        V.add(ctr,
          inputs=['cam/image_array', 'tub/num_records', 'user/mode', 'recording'],
          outputs=['user/angle', 'user/throttle', 'user/mode', 'recording'],
          threaded=True)

    else:
        # 默认使用 Web Console Drive 桥接（需配合 donkey web / donkey drive 运行 Web UI 后端）
        # 120fps 高分辨率下 GIL 切换量子越小、事件循环唤醒越及时（编码 await 实测
        # 19ms vs 本体 1.6ms 的差距全在这里）；DriveApiBridge 构造期读取该 env，
        # 在此注入即生效，已由用户显式设置时不覆盖。
        os.environ.setdefault("DRIVE_GIL_SWITCH_MS", "1")
        ctr = DriveApiBridge(
            server_url=server_url,
            video_transport=getattr(cfg, "DRIVE_VIDEO_TRANSPORT", "webrtc"),
            video_width=getattr(cfg, "DRIVE_VIDEO_WIDTH", 320),
            video_height=getattr(cfg, "DRIVE_VIDEO_HEIGHT", 240),
            video_fps=getattr(cfg, "DRIVE_VIDEO_FPS", 60),
            webrtc_enabled=getattr(cfg, "DRIVE_WEBRTC_ENABLED", True),
            webrtc_ice_servers=getattr(cfg, "DRIVE_WEBRTC_ICE_SERVERS", None),
            webrtc_video_bitrate=getattr(cfg, "DRIVE_WEBRTC_VIDEO_BITRATE", None),
            webrtc_encoder_tune=getattr(cfg, "DRIVE_WEBRTC_ENCODER_TUNE", None),
            webrtc_vp8_cpu_used=getattr(cfg, "DRIVE_WEBRTC_VP8_CPU_USED", None),
            webrtc_max_bitrate=getattr(cfg, "DRIVE_WEBRTC_MAX_BITRATE", None),
            webrtc_bitrate_floor=getattr(cfg, "DRIVE_WEBRTC_BITRATE_FLOOR", None),
            jpeg_quality=getattr(cfg, "DRIVE_VIDEO_JPEG_QUALITY", 95),
            preserve_source_resolution=True,
            webrtc_preview_max_width=getattr(cfg, "DRIVE_WEBRTC_PREVIEW_MAX_WIDTH", None),
            webrtc_preview_max_height=getattr(cfg, "DRIVE_WEBRTC_PREVIEW_MAX_HEIGHT", None),
        )
        # outputs 顺序必须与 DriveApiBridge.run_threaded 的 9 元组返回值严格一致
        # (Vehicle/Memory 按位置配对)：少写或错序会导致重连/复位标志被静默丢弃。
        # inputs 顺序必须与 run_threaded 签名严格一致（Vehicle 按位置解包），
        # 尾部 sim/connected 由上面的 SimConnectionState 提供；中间键在模拟器
        # 模式下不存在时 Memory.get 返回 None，遥测自动省略对应字段。
        # 首元素用 preview/image_array（渲染原始帧）作视频源，cam/image_array
        # 保持 NN 输入分辨率——预览画质与 NN 处理分辨率解耦（f2f8a7d6）。
        # 注意：donkeycar/tests/test_template_simulator_preview.py 以 AST 字面量
        # 解析本 V.add 的 inputs，必须保持内联列表字面量、不可抽成变量。
        V.add(ctr,
              inputs=['preview/image_array', 'tub/num_records', 'user/mode', 'recording',
                      'imu/gyr_z', 'imu/gyr_x', 'imu/gyr_y',
                      'imu/acl_x', 'imu/acl_y', 'imu/acl_z',
                      'steering', 'throttle', 'pilot/angle', 'pilot/throttle',
                      'rc/steering', 'rc/throttle', 'rc/mode', 'rc/park',
                      'drift/yaw_error', 'drift/steering_correction', 'drift/throttle_mode',
                      'sim/connected'],
              outputs=['user/angle', 'user/throttle', 'user/mode', 'recording', 'web/buttons', 'reconnect_simulator', 'car/mode_cmd', 'reset_car', 'user/brake', 'user/estop'],
              threaded=True)
        # 预览帧事件驱动直推 WebRTC 帧缓冲:车辆循环轮询喂帧会被循环负载欠采样
        # (实测 58Hz 源经轮询只剩 ~50Hz 进编码器),直推后编码器吃满源帧率,
        # 「出帧→被拾取」的轮询等待同时归零。run_threaded 里的 update 保留作
        # 兜底(帧缓冲按到达时刻去重,双写不会重复进编码器)。
        cam.set_frame_sink(ctr.frame_buffer.update)

    #this throttle filter will allow one tap back for esc reverse
    th_filter = ThrottleFilter()
    V.add(th_filter, inputs=['user/throttle'], outputs=['user/throttle'])

    #See if we should even run the pilot module.
    #This is only needed because the part run_condition only accepts boolean
    class PilotCondition:
        def run(self, mode):
            if mode == 'user':
                return False
            else:
                return True

    V.add(PilotCondition(), inputs=['user/mode'], outputs=['run_pilot'])

    class LedConditionLogic:
        def __init__(self, cfg):
            self.cfg = cfg

        def run(self, mode, recording, recording_alert, behavior_state, model_file_changed, track_loc):
            #returns a blink rate. 0 for off. -1 for on. positive for rate.

            if track_loc is not None:
                led.set_rgb(*self.cfg.LOC_COLORS[track_loc])
                return -1

            if model_file_changed:
                led.set_rgb(self.cfg.MODEL_RELOADED_LED_R, self.cfg.MODEL_RELOADED_LED_G, self.cfg.MODEL_RELOADED_LED_B)
                return 0.1
            else:
                led.set_rgb(self.cfg.LED_R, self.cfg.LED_G, self.cfg.LED_B)

            if recording_alert:
                led.set_rgb(*recording_alert)
                return self.cfg.REC_COUNT_ALERT_BLINK_RATE
            else:
                led.set_rgb(self.cfg.LED_R, self.cfg.LED_G, self.cfg.LED_B)

            if behavior_state is not None and model_type == 'behavior':
                r, g, b = self.cfg.BEHAVIOR_LED_COLORS[behavior_state]
                led.set_rgb(r, g, b)
                return -1 #solid on

            if recording:
                return -1 #solid on
            elif mode == 'user':
                return 1
            elif mode == 'local_angle':
                return 0.5
            elif mode == 'local':
                return 0.1
            return 0

    if cfg.HAVE_RGB_LED and not cfg.DONKEY_GYM:
        from donkeydrifter.parts.led_status import RGB_LED
        led = RGB_LED(cfg.LED_PIN_R, cfg.LED_PIN_G, cfg.LED_PIN_B, cfg.LED_INVERT)
        led.set_rgb(cfg.LED_R, cfg.LED_G, cfg.LED_B)

        V.add(LedConditionLogic(cfg), inputs=['user/mode', 'recording', "records/alert", 'behavior/state', 'modelfile/modified', "pilot/loc"],
              outputs=['led/blink_rate'])

        V.add(led, inputs=['led/blink_rate'])

    def get_record_alert_color(num_records):
        col = (0, 0, 0)
        for count, color in cfg.RECORD_ALERT_COLOR_ARR:
            if num_records >= count:
                col = color
        return col

    class RecordTracker:
        def __init__(self):
            self.last_num_rec_print = 0
            self.dur_alert = 0
            self.force_alert = 0

        def run(self, num_records):
            if num_records is None:
                return 0

            if self.last_num_rec_print != num_records or self.force_alert:
                self.last_num_rec_print = num_records

                if num_records % 10 == 0:
                    print("recorded", num_records, "records")

                if num_records % cfg.REC_COUNT_ALERT == 0 or self.force_alert:
                    self.dur_alert = num_records // cfg.REC_COUNT_ALERT * cfg.REC_COUNT_ALERT_CYC
                    self.force_alert = 0

            if self.dur_alert > 0:
                self.dur_alert -= 1

            if self.dur_alert != 0:
                return get_record_alert_color(num_records)

            return 0

    rec_tracker_part = RecordTracker()
    V.add(rec_tracker_part, inputs=["tub/num_records"], outputs=['records/alert'])

    if cfg.AUTO_RECORD_ON_THROTTLE and isinstance(ctr, JoystickController):
        #then we are not using the circle button. hijack that to force a record count indication
        def show_record_acount_status():
            rec_tracker_part.last_num_rec_print = 0
            rec_tracker_part.force_alert = 1
        ctr.set_button_down_trigger('circle', show_record_acount_status)

    # Use the FPV preview, which will show the cropped image output, or the full frame.
    #Behavioral state
    if cfg.TRAIN_BEHAVIORS:
        bh = BehaviorPart(cfg.BEHAVIOR_LIST)
        V.add(bh, outputs=['behavior/state', 'behavior/label', "behavior/one_hot_state_array"])
        try:
            ctr.set_button_down_trigger('L1', bh.increment_state)
        except:
            pass

        inputs = ['cam/image_array', "behavior/one_hot_state_array"]
    else:
        inputs=['cam/image_array']

    def load_model(kl, model_path):
        start = time.time()
        print('loading model', model_path)
        kl.load(model_path)
        print('finished loading in %s sec.' % (str(time.time() - start)) )

    def load_weights(kl, weights_path):
        start = time.time()
        try:
            print('loading model weights', weights_path)
            kl.model.load_weights(weights_path)
            print('finished loading in %s sec.' % (str(time.time() - start)) )
        except Exception as e:
            print(e)
            print('ERR>> problems loading weights', weights_path)

    def load_model_json(kl, json_fnm):
        start = time.time()
        print('loading model json', json_fnm)
        from tensorflow.python import keras
        try:
            with open(json_fnm, 'r') as handle:
                contents = handle.read()
                kl.model = keras.models.model_from_json(contents)
            print('finished loading json in %s sec.' % (str(time.time() - start)) )
        except Exception as e:
            print(e)
            print("ERR>> problems loading model json", json_fnm)

    if model_path:
        #When we have a model, first create an appropriate Keras part
        kl = dk.utils.get_model_by_type(model_type, cfg)

        model_reload_cb = None

        if '.h5' in model_path or '.savedmodel' in model_path or '.uff' in \
                model_path or 'tflite' in model_path or '.pkl' in model_path:
            #when we have a .h5 extension
            #load everything from the model file
            load_model(kl, model_path)

            def reload_model(filename):
                load_model(kl, filename)

            model_reload_cb = reload_model

        elif '.json' in model_path:
            #when we have a .json extension
            #load the model from there and look for a matching
            #.wts file with just weights
            load_model_json(kl, model_path)
            weights_path = model_path.replace('.json', '.weights')
            load_weights(kl, weights_path)

            def reload_weights(filename):
                weights_path = filename.replace('.json', '.weights')
                load_weights(kl, weights_path)

            model_reload_cb = reload_weights

        else:
            print("ERR>> Unknown extension type on model file!!")
            return

        #this part will signal visual LED, if connected
        V.add(FileWatcher(model_path, verbose=True), outputs=['modelfile/modified'])

        #these parts will reload the model file, but only when ai is running so we don't interrupt user driving
        V.add(FileWatcher(model_path), outputs=['modelfile/dirty'], run_condition="ai_running")
        V.add(DelayedTrigger(100), inputs=['modelfile/dirty'], outputs=['modelfile/reload'], run_condition="ai_running")
        V.add(TriggeredCallback(model_path, model_reload_cb), inputs=["modelfile/reload"], run_condition="ai_running")

        outputs=['pilot/angle', 'pilot/throttle']

        if cfg.TRAIN_LOCALIZER:
            outputs.append("pilot/loc")

        V.add(kl, inputs=inputs,
              outputs=outputs,
              run_condition='run_pilot')
    
    if cfg.STOP_SIGN_DETECTOR:
        from donkeydrifter.parts.object_detector.stop_sign_detector import StopSignDetector
        V.add(StopSignDetector(cfg.STOP_SIGN_MIN_SCORE, cfg.STOP_SIGN_SHOW_BOUNDING_BOX), inputs=['cam/image_array', 'pilot/throttle'], outputs=['pilot/throttle', 'cam/image_array'])

    #Choose what inputs should change the car.
    class DriveMode:
        def run(self, mode,
                    user_angle, user_throttle, user_brake,
                    pilot_angle, pilot_throttle, pilot_brake):
            if mode == 'user':
                return user_angle, user_throttle, user_brake

            elif mode == 'local_angle':
                return pilot_angle if pilot_angle else 0.0, user_throttle, user_brake

            else:
                return pilot_angle if pilot_angle else 0.0, pilot_throttle * cfg.AI_THROTTLE_MULT if pilot_throttle else 0.0, pilot_brake if pilot_brake else 0.0

    V.add(DriveMode(),
          inputs=['user/mode', 'user/angle', 'user/throttle', 'user/brake',
                  'pilot/angle', 'pilot/throttle', 'pilot/brake'],
          outputs=['angle', 'throttle', 'brake'])

    # 转向平滑：滤掉上游瞬时跳变（虚拟摇杆微释放拍零、控制链路抖动），
    # 避免转向阶跃直达模拟器/执行器引发车身弹跳。
    # STEERING_SMOOTHER_ALPHA=1 且 STEERING_SMOOTHER_SLEW_PER_SEC=0 可完全禁用。
    V.add(SteeringSmoother(getattr(cfg, 'STEERING_SMOOTHER_ALPHA', 0.35),
                           getattr(cfg, 'STEERING_SMOOTHER_SLEW_PER_SEC', 8.0)),
          inputs=['angle'], outputs=['angle'])


    #to give the car a boost when starting ai mode in a race.
    aiLauncher = AiLaunch(cfg.AI_LAUNCH_DURATION, cfg.AI_LAUNCH_THROTTLE, cfg.AI_LAUNCH_KEEP_ENABLED)

    V.add(aiLauncher,
        inputs=['user/mode', 'throttle'],
        outputs=['throttle'])

    # 刹车踏板合成 + 急停覆盖（模拟器/真车统一）：brake 从 throttle 扣除后
    # 覆盖 'throttle'（RC 扳机语义，负油门=刹车/倒车），并把 'brake' 归零——
    # gym hand brake 只保留给急停用，否则踏板刹车会与负油门倒车力互相拉扯
    # （hand brake 把车按在原地，倒不了车）。estop（B4 锁存）覆盖在最前：
    # 油门归零 + brake=1（模拟器 hand brake 刹停保持）。
    class ThrottleBrakeMerge:
        def run(self, throttle, brake, estop=None):
            if estop:
                return 0.0, 1.0
            t = throttle if throttle else 0.0
            b = brake if brake else 0.0
            return max(-1.0, min(1.0, t - b)), 0.0

    V.add(ThrottleBrakeMerge(), inputs=['throttle', 'brake', 'user/estop'],
          outputs=['throttle', 'brake'])

    if isinstance(ctr, JoystickController):
        ctr.set_button_down_trigger(cfg.AI_LAUNCH_ENABLE_BUTTON, aiLauncher.enable_ai_launch)


    class AiRunCondition:
        '''
        A bool part to let us know when ai is running.
        '''
        def run(self, mode):
            if mode == "user":
                return False
            return True

    V.add(AiRunCondition(), inputs=['user/mode'], outputs=['ai_running'])

    #Ai Recording
    class AiRecordingCondition:
        '''
        return True when ai mode, otherwize respect user mode recording flag
        '''
        def run(self, mode, recording):
            if mode == 'user':
                return recording
            return True

    if cfg.RECORD_DURING_AI:
        V.add(AiRecordingCondition(), inputs=['user/mode', 'recording'], outputs=['recording'])

    #add tub to save data

    inputs=['cam/image_array',
            'user/angle', 'user/throttle',
            'user/mode']

    types=['image_array',
           'float', 'float',
           'str']

    if cfg.TRAIN_BEHAVIORS:
        inputs += ['behavior/state', 'behavior/label', "behavior/one_hot_state_array"]
        types += ['int', 'str', 'vector']

    if cfg.RECORD_DURING_AI:
        inputs += ['pilot/angle', 'pilot/throttle']
        types += ['float', 'float']

    # do we want to store new records into own dir or append to existing
    tub_path = TubHandler(path=cfg.DATA_PATH).create_tub_path() if \
        cfg.AUTO_CREATE_NEW_TUB else cfg.DATA_PATH
    tub_writer = TubWriter(tub_path, inputs=inputs, types=types, metadata=meta,
                           async_write=getattr(cfg, 'TUB_ASYNC_WRITE', True))
    V.add(tub_writer, inputs=inputs, outputs=["tub/num_records"], run_condition='recording')

    # M3 网页驾驶 BC 采样(2026-11-03):cfg.BC_RECORD_OUT 非空时内嵌录制器——
    # 直读 dgym part 的 info/frame(与 RL env 同源),按 (obs_k, u_k) 训练配对
    # 口径落 bc npz(image+state_vec+动作);停驾(Vehicle.stop→shutdown)自动
    # 写 data card + 蒙太奇。用户网页驾驶流零改动;输出目录相对 CWD(请在
    # 仓库根目录启动 drive)。格式与门判定见 donkeydrifter/rl/bc_data.py。
    bc_record_out = getattr(cfg, 'BC_RECORD_OUT', None)
    if cfg.DONKEY_GYM and bc_record_out:
        from donkeydrifter.rl.bc_drive_recorder import DriveBcRecorder
        bc_rec = DriveBcRecorder(cam, out_dir=bc_record_out,
                                 auto_episode_frames=int(getattr(cfg, 'BC_RECORD_EP_FRAMES', 400)))
        V.add(bc_rec, inputs=['user/angle', 'user/throttle'], outputs=[])
        print(f"[bc-recorder] 网页驾驶 BC 采样已开启 → {bc_record_out}")

    if cfg.PUB_CAMERA_IMAGES:
        from donkeydrifter.parts.network import TCPServeValue
        from donkeydrifter.parts.image import ImgArrToJpg
        pub = TCPServeValue("camera")
        V.add(ImgArrToJpg(), inputs=['cam/image_array'], outputs=['jpg/bin'])
        V.add(pub, inputs=['jpg/bin'])

    if isinstance(ctr, DriveApiBridge):
        print(f"Web Console Drive 已就绪，请打开浏览器访问 {ctr.web_console_url()}/#/drive")
    elif isinstance(ctr, JoystickController):
        print("You can now move your joystick to drive your car.")
        ctr.set_tub(tub_writer.tub)
        ctr.print_controls()

    #run the vehicle for 20 seconds
    V.start(rate_hz=cfg.DRIVE_LOOP_HZ, max_loop_count=cfg.MAX_LOOPS)


if __name__ == '__main__':
    args = docopt(__doc__)
    cfg = dk.load_config(myconfig=args['--myconfig'])

    if args['drive']:
        model_type = args['--type']
        camera_type = args['--camera']
        drive(cfg, model_path=args['--model'], use_joystick=args['--js'],
              model_type=model_type, camera_type=camera_type,
              meta=args['--meta'])
    elif args['train']:
        print('Use python train.py instead.\n')

