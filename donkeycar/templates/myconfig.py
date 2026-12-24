# """
# myconfig.py（我的配置）
# 本文件读取manage.py脚本，并在此基础上修改
# 所有配置都可以在此修改，且程序更新不会修改本文件
# """
import os
import re
import subprocess
import sys

#--------------------------For DonkeyCar 驴车实车相关配置
# 转向(控制舵机)
STEERING_PWM_CHANNEL = 0    # 转向PWM通道（默认：0）
STEERING_LEFT_PWM = -100    # 转向左PWM值（默认：-100）
STEERING_RIGHT_PWM = 100    # 转向右PWM值（默认：100）

# 油门(控制电调>>电机)
THROTTLE_PWM_CHANNEL = 1    # 油门PWM通道（默认：1）
THROTTLE_FORWARD_PWM = 100  # 最大前进油门配置（默认：100）
THROTTLE_STOPPED_PWM = 0    # 停止油门配置（默认：0）
THROTTLE_REVERSE_PWM = -100 # 最大倒车油门配置（默认：-100）

# 底盘控制接口Serial1串口配置
DRIVE_TRAIN_TYPE = "ARDUINO_CONTROLLER" # 底盘驱动器类型
ARDUINO_SERIAL_PORT = "/dev/ttyS4"      # 串口端口（默认：/dev/ttyS4）
ARDUINO_BAUDRATE = 115200               # 串口通信波特率（默认：115200）
ARDUINO_TIMEOUT = 1                     # 串口读取超时时间（秒），默认：1.0
ARDUINO_WRITE_TIMEOUT = 1               # 串口写入超时时间（秒），默认：1.0

# 底盘功能接口Serial2串口配置
SERIAL2_PORT = "/dev/ttyS6"             # 串口端口（默认：/dev/ttyS6）
SERIAL2_BAUDRATE = 115200               # 串口通信波特率（默认：115200）

# 线程安全配置
ARDUINO_LOCK_TIMEOUT = 1.0     # 最大等待锁的时间（秒），默认：1.0
ARDUINO_MAX_RETRIES = 3        # 最大重试次数（默认：3）

# 摄像头配置
CAMERA_TYPE = "WEBCAM"   # 摄像头类型，需简要说明（如："WEBCAM"、"PICAM"等）
CAMERA_INDEX = 0         # 摄像头索引（默认：0）

# 智驾相关配置
DRIVE_LOOP_HZ = 60      # 系统运行的循环频率（Hz）
AI_THROTTLE_MULT = 1.1  # 自动驾驶时，油门的缩放因子（默认：1.1）
DRIVE_VIDEO_TRANSPORT = "webrtc"  # 视频传输模式 ("webrtc" / "mjpeg")
DRIVE_VIDEO_WIDTH = 320          # 视频流宽度
DRIVE_VIDEO_HEIGHT = 240         # 视频流高度
DRIVE_VIDEO_FPS = 60             # 视频流目标帧率
DRIVE_WEBRTC_ENABLED = True      # 是否启用 WebRTC
DRIVE_WEBRTC_SINGLE_CLIENT = True  # 是否只允许单个客户端
DRIVE_WEBRTC_RECONNECT_TIMEOUT_SEC = 3.0  # WebRTC 连接超时恢复时间（秒）
DRIVE_WEBRTC_ICE_SERVERS = []  # 示例: [{"urls": ["turn:192.168.1.10:3478?transport=udp"], "username": "donkey", "credential": "donkey-turn-secret"}]

#--------------------------For DonkeySim 驴车模拟器相关配置
# DonkeySim 驴车模拟器相关配置
DONKEY_GYM = False           # 是否使用DonkeySim模拟器（默认：False）
DONKEY_SIM_PATH = "remote"  # DonkeySim模拟器的安装路基（默认："remote"，需要先运行DonkeySim模拟器）
GYM_CONF = {
    "body_style" : "car01",        # 车子模型（"donkey" | "bare" | "car01" | "f1" | "cybertruck")
    "body_rgb" : (128, 12, 12),   # 车子颜色(红, 绿, 蓝)，数值范围（0-255）
    "car_name" : "DKC",             # 小车名称
    "font_size" : 50                # 车名字体大小
    }

#--------------------------M3 网页驾驶 BC 采样（2026-11-03）
# 非空 = drive 管线内嵌 BC 录制器（simulator.py 接线）：网页驾驶时自动记录
# (image, state_vec, 动作) 三元组到该目录（相对 CWD，请在仓库根目录启动 drive）；
# 停驾（Ctrl-C / web 停车）自动落 data_card.json + 蒙太奇并打印门判定。
# 需与 DONKEY_GYM = True 搭配（sim 驾驶）。不想录时改回 None。
BC_RECORD_OUT = "outputs/bc_data_web1"
BC_RECORD_EP_FRAMES = 400   # 自动切段帧数（~20s@20Hz，整局分层 val 用）
# 模拟器预览画质/帧率（显示专用，与 NN 输入 IMAGE_W×IMAGE_H 解耦）：
# SIM_FPS 同时驱动 DRIVE_VIDEO_FPS/DRIVE_LOOP_HZ/GYM_CONF["fps"]；
# 模拟器只能出 60 帧时把它改回 60，避免轨道补大量重复帧。
SIM_FPS = 120
DRIVE_VIDEO_FPS = SIM_FPS   # 覆盖上方默认 60：模拟器模式下与出帧节拍一致
DRIVE_LOOP_HZ = SIM_FPS     # 模拟器模式下车辆循环与出帧节拍一致
SIM_PREVIEW_W = 1280        # 模拟器渲染分辨率（4:3 与 NN 输入同比例；跨机 Wi-Fi 降到 640）
SIM_PREVIEW_H = 960
GYM_CONF["fps"] = SIM_FPS
GYM_CONF["render_img_w"] = SIM_PREVIEW_W
GYM_CONF["render_img_h"] = SIM_PREVIEW_H
DRIVE_WEBRTC_PREVIEW_MAX_WIDTH = 1920   # 预览编码上限；0 = 不限
DRIVE_WEBRTC_PREVIEW_MAX_HEIGHT = 1440
DRIVE_WEBRTC_VIDEO_BITRATE = 16000000   # 预览码率（bps），浏览器 REMB 可下调
DRIVE_WEBRTC_VP8_CPU_USED = "8"         # VP8 速度/质量档（0-16，越小越清晰越慢）


def get_wsl_host_ip():
    # 尝试 1: 使用 ipconfig.exe 优先获取 Windows 真实局域网 IP (192.168.x.x)
    try:
        result = subprocess.run(['ipconfig.exe'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode == 0:
            output = result.stdout
            try:
                text = output.decode('gbk')
            except:
                text = output.decode('utf-8', errors='ignore')

            ips = []
            for line in text.splitlines():
                if "IPv4" in line or "IP Address" in line:
                    match = re.search(r'(\d+\.\d+\.\d+\.\d+)', line)
                    if match:
                        ips.append(match.group(1))

            # 优先返回 192.168.x.x 局域网地址
            for ip in ips:
                if ip.startswith("192.168."):
                    return ip

            # 其次返回其他非回环、非 WSL 虚拟网段地址
            for ip in ips:
                if not ip.startswith("127.") and not ip.startswith("172.") and not ip.startswith("10.255."):
                    return ip
    except Exception:
        pass

    # 尝试 2: 使用 ip route 获取默认网关 (WSL2 中 Windows 主机虚拟网卡 IP)
    try:
        result = subprocess.run(['ip', 'route', 'show'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode == 0:
            match = re.search(r'default via (\d+\.\d+\.\d+\.\d+)', result.stdout)
            if match:
                return match.group(1)
    except Exception:
        pass

    return "127.0.0.1"

SIM_HOST = get_wsl_host_ip()
#SIM_HOST = "127.0.0.1"  # 模拟器主机IP地址（默认：127.0.0.1-代表本机，若不在同一系统，则需指定模拟器主机IP地址）
#DRIVE_API_SERVER_URL = None  # 新 Web UI 驾驶后端回连地址；donkey drive 自动注入，留空连本机 ws://127.0.0.1:8000/api/drive/ws
USE_JOYSTICK_AS_DEFAULT = False  # 是否将摇杆作为默认输入设备（默认：否）


def _should_limit_gpu_memory():
    args = sys.argv if hasattr(sys, "argv") else []
    if not args:
        return False
    argv0 = os.path.basename(args[0])
    if argv0 == "donkey" and "train" in args:
        return True
    if argv0 in {"train.py", "manage.py"} and "train" in args:
        return True
    return False

if _should_limit_gpu_memory():
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
    try:
        import tensorflow as tf
        gpus = tf.config.list_physical_devices("GPU")
        if gpus:
            for gpu in gpus:
                tf.config.set_logical_device_configuration(
                    gpu,
                    [tf.config.LogicalDeviceConfiguration(memory_limit=7168)],
                )
    except Exception:
        pass

MAX_EPOCHS = 60   # 最大训练轮数（默认：60）

#--------------------------End 结尾

