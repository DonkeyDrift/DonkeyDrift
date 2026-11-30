'''
utils.py

Functions that don't fit anywhere else.

'''
from io import BytesIO
import os
import glob
import socket
import zipfile
import sys
import itertools
import subprocess
import threading
import math
import random
import time
import signal
import logging
from typing import List, Any, Tuple, Union

from PIL import Image
import numpy as np

logger = logging.getLogger(__name__)


ONE_BYTE_SCALE = 1.0 / 255.0


class EqMemorizedString:
    """ String that remembers what it was compared against """
    def __init__(self, string):
        self.string = string
        self.mem = set()

    def __eq__(self, other):
        self.mem.add(other)
        return self.string == other

    def mem_as_str(self):
        return ', '.join(self.mem)


'''
IMAGES
'''


def scale(im, size=128):
    """
    accepts: PIL image, size of square sides
    returns: PIL image scaled so sides length == size
    """
    size = (size,size)
    im.thumbnail(size, Image.Resampling.LANCZOS)
    return im


def img_to_binary(img, format='jpeg'):
    '''
    accepts: PIL image
    returns: binary stream (used to save to database)
    '''
    f = BytesIO()
    try:
        img.save(f, format=format)
    except Exception as e:
        raise e
    return f.getvalue()


def arr_to_binary(arr):
    '''
    accepts: numpy array with shape (Hight, Width, Channels)
    returns: binary stream (used to save to database)
    '''
    img = arr_to_img(arr)
    return img_to_binary(img)


def arr_to_img(arr):
    '''
    accepts: numpy array with shape (Height, Width, Channels)
    returns: binary stream (used to save to database)
    '''
    arr = np.uint8(arr)
    img = Image.fromarray(arr)
    return img


def img_to_arr(img):
    '''
    accepts: PIL image
    returns: a numpy uint8 image
    '''
    return np.array(img)


def binary_to_img(binary):
    '''
    accepts: binary file object from BytesIO
    returns: PIL image
    '''
    if binary is None or len(binary) == 0:
        return None

    img = BytesIO(binary)
    try:
        img = Image.open(img)
        return img
    except:
        return None


def norm_img(img):
    return (img - img.mean()) / np.std(img) * ONE_BYTE_SCALE


def rgb2gray(rgb):
    """
    Convert normalized numpy image array with shape (w, h, 3) into greyscale
    image of shape (w, h)
    :param rgb:     normalized [0,1] float32 numpy image array or [0,255] uint8
                    numpy image array with shape(w,h,3)
    :return:        normalized [0,1] float32 numpy image array shape(w,h) or
                    [0,255] uint8 numpy array in grey scale
    """
    # this will translate a uint8 array into a float64 one
    grey = np.dot(rgb[..., :3], [0.299, 0.587, 0.114])
    # transform back if the input is a uint8 array
    if rgb.dtype.type is np.uint8:
        grey = np.round(grey).astype(np.uint8)
    return grey


def img_crop(img_arr, top, bottom):
    if bottom == 0:
        end = img_arr.shape[0]
    else:
        end = -bottom
    return img_arr[top:end, ...]


def normalize_image(img_arr_uint):
    """
    Convert uint8 numpy image array into [0,1] float image array
    :param img_arr_uint:    [0,255]uint8 numpy image array
    :return:                [0,1] float32 numpy image array
    """
    return img_arr_uint.astype(np.float64) * ONE_BYTE_SCALE


def denormalize_image(img_arr_float):
    """
    :param img_arr_float:   [0,1] float numpy image array
    :return:                [0,255]uint8 numpy image array
    """
    return (img_arr_float * 255.0).astype(np.uint8)


def fit_pil_image(img, image_width, image_height, pad_color=(255, 255, 255)):
    """Resize a PIL image to (image_width, image_height) without stretching.

    - If already (image_width, image_height), return as-is.
    - Scale uniformly to fit inside (image_width, image_height).
    - If aspect ratio differs, paste centered onto a white canvas (letterbox/pillarbox).
    """
    src_w, src_h = img.size
    target_w, target_h = int(image_width), int(image_height)
    if (src_w, src_h) == (target_w, target_h):
        return img
    scale = min(float(target_w) / max(1, src_w), float(target_h) / max(1, src_h))
    new_w = min(target_w, max(1, int(round(src_w * scale))))
    new_h = min(target_h, max(1, int(round(src_h * scale))))
    resample = getattr(getattr(Image, "Resampling", Image), "BILINEAR")
    resized = img.resize((new_w, new_h), resample)
    if (new_w, new_h) == (target_w, target_h):
        return resized
    fill = 255 if resized.mode == 'L' else pad_color
    canvas = Image.new(resized.mode, (target_w, target_h), fill)
    canvas.paste(resized, ((target_w - new_w) // 2, (target_h - new_h) // 2))
    return canvas


def fit_image_array(img_arr, image_width, image_height, pad_color=(255, 255, 255)):
    """Resize a numpy image array (H, W[, C]) to (image_height, image_width[, C])
    using proportional scaling + white border padding (never stretching)."""
    if img_arr is None:
        return None
    a = np.asarray(img_arr)
    target_w, target_h = int(image_width), int(image_height)
    if a.ndim < 2 or (a.shape[0] == target_h and a.shape[1] == target_w):
        return img_arr
    squeezed = a.ndim == 3 and a.shape[2] == 1
    pil_in = a[:, :, 0] if squeezed else a
    im = Image.fromarray(pil_in.astype(np.uint8))
    fitted = fit_pil_image(im, target_w, target_h, pad_color=pad_color)
    out = np.asarray(fitted, dtype=a.dtype)
    if squeezed and out.ndim == 2:
        out = out.reshape(target_h, target_w, 1)
    return out


DEFAULT_TRAINING_IMAGE_SIZE = "160x120"


def get_training_image_size(cfg) -> Tuple[int, int]:
    """训练输入尺寸 (H, W)，取自配置键 TRAINING_IMAGE_SIZE（形如 "160x120"）。

    默认 "160x120"，可选 "320x240"。该尺寸只作用于训练（模型 input_shape
    与训练管道末端缩放），与相机的 IMAGE_W/IMAGE_H（采集/推理分辨率）解耦：
    推理端按加载到的模型输入自动适配（见 parts/pilot_holder.py）。值非法时
    回退到默认 160x120。
    """
    w, h = 160, 120
    spec = getattr(cfg, 'TRAINING_IMAGE_SIZE', DEFAULT_TRAINING_IMAGE_SIZE)
    try:
        w_str, h_str = str(spec).lower().replace('*', 'x').split('x')
        w, h = int(w_str.strip()), int(h_str.strip())
        if w <= 0 or h <= 0:
            raise ValueError(spec)
    except (ValueError, AttributeError):
        logger.warning("TRAINING_IMAGE_SIZE=%r 非法，回退默认 %s",
                       spec, DEFAULT_TRAINING_IMAGE_SIZE)
        w, h = 160, 120
    return h, w


def load_pil_image(filename, cfg):
    """Loads an image from a file path as a PIL image. Also handles resizing.

    Args:
        filename (string): path to the image file
        cfg (object): donkey configuration file

    Returns: a PIL image.
    """
    try:
        img = Image.open(filename)
        if cfg.IMAGE_DEPTH == 1:
            img = img.convert('L')
        else:
            img = img.convert('RGB')
        if img.height != cfg.IMAGE_H or img.width != cfg.IMAGE_W:
            img = fit_pil_image(img, cfg.IMAGE_W, cfg.IMAGE_H)
        
        return img

    except Exception as e:
        logger.error(f'failed to load image from {filename}: {e}')
        return None


def load_image(filename, cfg):
    """
    :param string filename:     path to image file
    :param cfg:                 donkey config
    :return np.ndarray:         numpy uint8 image array
    """
    img_arr = load_image_sized(filename, cfg.IMAGE_W, cfg.IMAGE_H, cfg.IMAGE_DEPTH)

    return img_arr


def load_image_sized(filename, image_width, image_height, image_depth):
    """Loads an image from a file path as a PIL image. Also handles resizing.

    Args:
        filename (string): path to the image file
        image_width: width in pixels of the output image
        image_height: height in pixels of the output image
        image_depth: depth of the output image (1 for greyscale)

    Returns:
        (np.ndarray):         numpy uint8 image array.
    """
    try:
        img = Image.open(filename)
        if image_depth == 1:
            img = img.convert('L')
        else:
            img = img.convert('RGB')
        if img.height != image_height or img.width != image_width:
            img = fit_pil_image(img, image_width, image_height)

        img_arr = np.asarray(img)

        # If the PIL image is greyscale, the np array will have shape (H, W)
        # Need to add a depth channel by expanding to (H, W, 1)
        if img.mode == 'L':
            h, w = img_arr.shape[:2]
            img_arr = img_arr.reshape(h, w, 1)

        return img_arr

    except Exception as e:
        logger.error(f'failed to load image from {filename}: {e}')
        return None


'''
FILES
'''


def most_recent_file(dir_path, ext=''):
    '''
    return the most recent file given a directory path and extension
    '''
    query = dir_path + '/*' + ext
    newest = max(glob.iglob(query), key=os.path.getctime)
    return newest


def make_dir(path):
    real_path = os.path.expanduser(path)
    if not os.path.exists(real_path):
        os.makedirs(real_path)
    return real_path


def zip_dir(dir_path, zip_path):
    """
    Create and save a zipfile of a one level directory
    """
    file_paths = glob.glob(dir_path + "/*") #create path to search for files.

    zf = zipfile.ZipFile(zip_path, 'w')
    dir_name = os.path.basename(dir_path)
    for p in file_paths:
        file_name = os.path.basename(p)
        zf.write(p, arcname=os.path.join(dir_name, file_name))
    zf.close()
    return zip_path



'''
BINNING
functions to help converte between floating point numbers and categories.
'''


def clamp(n, min, max):
    if min > max:
        return clamp(n, max, min)

    if n < min:
        return min
    if n > max:
        return max
    return n


def linear_bin(a, N=15, offset=1, R=2.0):
    '''
    create a bin of length N
    map val A to range R
    offset one hot bin by offset, commonly R/2
    '''
    a = a + offset
    b = round(a / (R / (N - offset)))
    arr = np.zeros(N)
    b = clamp(b, 0, N - 1)
    arr[int(b)] = 1
    return arr


def linear_unbin(arr, N=15, offset=-1, R=2.0):
    '''
    preform inverse linear_bin, taking
    one hot encoded arr, and get max value
    rescale given R range and offset
    '''
    b = np.argmax(arr)
    a = b * (R / (N + offset)) + offset
    return a


def linear_unbin_softmax(arr, N=15, offset=-1, R=2.0):
    '''
    inverse linear_bin for a softmax probability distribution.

    Unlike linear_unbin (which takes the argmax and collapses the distribution
    to a single bin, producing step-like outputs), this computes the expected
    bin index as the probability-weighted average and rescales it to the
    original continuous range. This preserves the confidence information in the
    softmax output and yields a continuous steering/throttle value.

    For a one-hot input (sum == 1 with a single 1) this returns the same value
    as linear_unbin.
    '''
    arr = np.asarray(arr, dtype=np.float64)
    b = float(np.dot(arr, np.arange(N)))
    a = b * (R / (N + offset)) + offset
    return a


def map_range(x, X_min, X_max, Y_min, Y_max):
    '''
    Linear mapping between two ranges of values
    '''
    X_range = X_max - X_min
    Y_range = Y_max - Y_min
    XY_ratio = X_range/Y_range

    y = ((x-X_min) / XY_ratio + Y_min) // 1

    return int(y)


def map_range_float(x, X_min, X_max, Y_min, Y_max):
    '''
    Same as map_range but supports floats return, rounded to 2 decimal places
    '''
    X_range = X_max - X_min
    Y_range = Y_max - Y_min
    XY_ratio = X_range/Y_range

    y = ((x-X_min) / XY_ratio + Y_min)

    # print("y= {}".format(y))

    return round(y,2)

'''
ANGLES
'''


def norm_deg(theta):
    while theta > 360:
        theta -= 360
    while theta < 0:
        theta += 360
    return theta


DEG_TO_RAD = math.pi / 180.0


def deg2rad(theta):
    return theta * DEG_TO_RAD

'''
VECTORS
'''


def dist(x1, y1, x2, y2):
    return math.sqrt(math.pow(x2 - x1, 2) + math.pow(y2 - y1, 2))


'''
NETWORKING
'''


def my_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('192.0.0.8', 1027))
        return s.getsockname()[0]
    finally:
        s.close()

'''
THROTTLE
'''

STEERING_MIN = -1.
STEERING_MAX = 1.
# Scale throttle ~ 0.5 - 1.0 depending on the steering angle
EXP_SCALING_FACTOR = 0.5
DAMPENING = 0.05


def _steering(input_value):
    input_value = clamp(input_value, STEERING_MIN, STEERING_MAX)
    return ((input_value - STEERING_MIN) / (STEERING_MAX - STEERING_MIN))


def throttle(input_value):
    magnitude = _steering(input_value)
    decay = math.exp(magnitude * EXP_SCALING_FACTOR)
    dampening = DAMPENING * magnitude
    return ((1 / decay) - dampening)

'''
OTHER
'''

def is_number_type(i):
    return type(i) == int or type(i) == float;


def sign(x):
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0


def compare_to(
    value:float,      # IN : value to compare
    toValue:float,    # IN : value to compare with tolerance
    tolerance:float): # IN : non-negative tolerance
                      # RET: 1 if value > toValue + tolerance
                      #      -1 if value < toValue - tolerance
                      #      otherwise zero
    if (toValue - value) > tolerance:
        return -1
    if (value - toValue) > tolerance:
        return 1
    return 0


def map_frange(x, X_min, X_max, Y_min, Y_max):
    '''
    Linear mapping between two ranges of values
    map from x range to y range
    '''
    X_range = X_max - X_min
    Y_range = Y_max - Y_min
    XY_ratio = X_range/Y_range

    y = ((x-X_min) / XY_ratio + Y_min)

    return y


def merge_two_dicts(x, y):
    """Given two dicts, merge them into a new dict as a shallow copy."""
    z = x.copy()
    z.update(y)
    return z


def param_gen(params):
    '''
    Accepts a dictionary of parameter options and returns
    a list of dictionary with the permutations of the parameters.
    '''
    for p in itertools.product(*params.values()):
        yield dict(zip(params.keys(), p ))


def run_shell_command(cmd, cwd=None, timeout=15):
    """运行命令并收集 stdout/stderr，返回 (lines, lines, pid)。

    必须在 wait() 前持续排空两路管道——先 wait 后 readlines 会因子进程
    写满 64KB 管道而永久卡死（超时也只能杀掉进程，不会把已经缓冲的数据
    读出来）。stderr 与 stdout 统一 decode 为 str。
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
    out, err = [], []

    def _drain(pipe, lines):
        try:
            for raw in iter(pipe.readline, b""):
                lines.append(raw.decode(errors="replace"))
        finally:
            pipe.close()

    out_thread = threading.Thread(target=_drain, args=(proc.stdout, out))
    err_thread = threading.Thread(target=_drain, args=(proc.stderr, err))
    out_thread.start()
    err_thread.start()

    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill(proc.pid)
        proc.wait()

    out_thread.join(timeout=2)
    err_thread.join(timeout=2)
    return out, err, proc.pid


def kill(proc_id):
    """中断子进程：先 SIGINT 争取优雅退出，3 秒未退升级 SIGKILL。

    宿主进程可能带着 SIGINT=SIG_IGN（如被 nohup 或非交互 shell 后台任务
    启动），此时子进程跨 fork 继承忽略位，仅发 SIGINT 会永远杀不死它，
    调用方随后的管道读取将无限阻塞——必须有 SIGKILL 兜底。
    """
    os.kill(proc_id, signal.SIGINT)
    for _ in range(30):
        try:
            os.kill(proc_id, 0)
        except OSError:
            return
        time.sleep(0.1)
    os.kill(proc_id, signal.SIGKILL)


def eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)


_TF_AVAILABLE = None


def _tf_available() -> bool:
    """当前 python 是否装了 TensorFlow（结果缓存；ImportError 之外的异常也按无 TF 处理）。"""
    global _TF_AVAILABLE
    if _TF_AVAILABLE is None:
        try:
            import tensorflow  # noqa: F401
            _TF_AVAILABLE = True
        except Exception:
            _TF_AVAILABLE = False
    return _TF_AVAILABLE


def disable_metal_gpu_on_macos() -> bool:
    """macOS (Apple Silicon) 上隐藏 Metal GPU，让 TF 训练回退 CPU float32。

    tensorflow-metal 在 Apple Silicon 上即使 float32 也有已知数值问题
    （train loss 尖峰、val loss 钉在"预测均值"退化水平、模型塌缩成恒定
    输出——上游 keras-team/tf-keras#140）。所有本地 TF 训练入口统一走这里
    （pipeline/training.py 模块级调用；createcar 模板 train.py 亦调用本函数）。

    必须在 TF 运行时初始化之前调用（import tensorflow 本身不会初始化设备
    运行时，但创建模型/执行算子之后再来就晚了，此时 set_visible_devices
    抛 RuntimeError，这里按失败返回 False 并告警）。非 macOS 或无 GPU 时
    为空操作。返回 True 表示 Metal GPU 已被隐藏。
    """
    if sys.platform != 'darwin':
        return False
    try:
        import tensorflow as tf
    except Exception:
        return False
    try:
        if not tf.config.list_physical_devices('GPU'):
            return False
        tf.config.set_visible_devices([], 'GPU')
    except RuntimeError as e:
        logger.warning('无法禁用 Metal GPU（TF 运行时可能已初始化）: %s', e)
        return False
    logger.info('Disabled Metal GPU on macOS (tensorflow-metal numerical '
                'instability, keras-team/tf-keras#140); training on CPU '
                '(float32)')
    return True


def get_model_by_type(model_type: str, cfg: 'Config') -> Union['KerasPilot', 'FastAiPilot']:
    '''
    given the string model_type and the configuration settings in cfg
    create a Keras model and return it.
    '''
    if model_type is None:
        model_type = cfg.DEFAULT_MODEL_TYPE
    logger.info(f'get_model_by_type: model type is: {model_type}')

    # 模型的图像输入尺寸由 TRAINING_IMAGE_SIZE 决定（默认 160x120，可选
    # 320x240），与相机采集分辨率 IMAGE_W/IMAGE_H 解耦。训练管道会把图像
    # 缩放到该尺寸（pipeline/training.py），推理端按加载到的模型输入自动适配。
    # 旧配置（main 时代创建的 mycar myconfig/config.py）没有该键，此时模型
    # 就是按相机分辨率训练的，回退 IMAGE_H/W 才是正确约定；无 TF 的 tflite
    # 分支在 load() 时还会以模型文件声明的形状覆盖（见 parts/npu_pilot.py）。
    if getattr(cfg, 'TRAINING_IMAGE_SIZE', None):
        train_h, train_w = get_training_image_size(cfg)
    else:
        train_h, train_w = cfg.IMAGE_H, cfg.IMAGE_W

    if 'aidlite_' in model_type:
        # NPU(AidLite/QNN) 路径不依赖 TensorFlow，必须在 import keras 之前返回，
        # 让车端能跑在只装 aidlite 的 python 上（见 parts/npu_pilot.py）
        from donkeycar.parts.npu_pilot import NpuLinearPilot
        used_model_type = model_type.replace('aidlite_', '', 1)
        if used_model_type != 'linear':
            raise Exception(f'aidlite_ interpreter only supports linear, got: {model_type}')
        return NpuLinearPilot(cfg)

    if 'torch_' in model_type:
        # PyTorch 训练产物(.ckpt)的 CPU 推理路径，同样不依赖 TensorFlow
        from donkeycar.parts.torch_linear import TorchLinearPilot
        used_model_type = model_type.replace('torch_', '', 1)
        if used_model_type != 'linear':
            raise Exception(f'torch_ interpreter only supports linear, got: {model_type}')
        return TorchLinearPilot(cfg)

    if 'tflite_' in model_type and not _tf_available():
        # 无 TensorFlow 的运行时（py3.12 + aidlite 的车端环境）：.tflite 模型走
        # aidlite 内建 TFLite/CPU 后端，避免 import keras 即崩。仅支持 linear。
        from donkeycar.parts.npu_pilot import AidLiteTflite, NpuLinearPilot
        used_model_type = model_type.replace('tflite_', '', 1)
        if used_model_type != 'linear':
            raise Exception(f'tflite fallback (no TF) only supports linear, got: {model_type}')
        interpreter = AidLiteTflite(
            in_shapes=[[1, train_h, train_w, cfg.IMAGE_DEPTH]],
            out_shapes=[[1, 1], [1, 1]])
        return NpuLinearPilot(cfg, interpreter=interpreter)

    from donkeycar.parts.keras import KerasCategorical, KerasLinear, \
        KerasInferred, KerasIMU, KerasMemory, KerasBehavioral, KerasLocalizer, \
        KerasLSTM, Keras3D_CNN
    from donkeycar.parts.interpreter import KerasInterpreter, TfLite, TensorRT, \
        FastAIInterpreter

    input_shape = (train_h, train_w, cfg.IMAGE_DEPTH)
    if 'tflite_' in model_type:
        interpreter = TfLite()
        used_model_type = model_type.replace('tflite_', '')
    elif 'tensorrt_' in model_type:
        interpreter = TensorRT()
        used_model_type = model_type.replace('tensorrt_', '')
    elif 'fastai_' in model_type:
        interpreter = FastAIInterpreter()
        used_model_type = model_type.replace('fastai_', '')
        if used_model_type == "linear":
            from donkeycar.parts.fastai import FastAILinear
            return FastAILinear(interpreter=interpreter, input_shape=input_shape)
    else:
        interpreter = KerasInterpreter()
        used_model_type = model_type

    used_model_type = EqMemorizedString(used_model_type)
    if used_model_type == "linear":
        kl = KerasLinear(interpreter=interpreter, input_shape=input_shape)
    elif used_model_type == "categorical":
        kl = KerasCategorical(
            interpreter=interpreter,
            input_shape=input_shape,
            throttle_range=cfg.MODEL_CATEGORICAL_MAX_THROTTLE_RANGE)
    elif used_model_type == 'inferred':
        kl = KerasInferred(interpreter=interpreter, input_shape=input_shape)
    elif used_model_type == "imu":
        kl = KerasIMU(interpreter=interpreter, input_shape=input_shape)
    elif used_model_type == "memory":
        mem_length = getattr(cfg, 'SEQUENCE_LENGTH', 3)
        mem_depth = getattr(cfg, 'MEM_DEPTH', 0)
        kl = KerasMemory(interpreter=interpreter, input_shape=input_shape,
                         mem_length=mem_length, mem_depth=mem_depth)
    elif used_model_type == "behavior":
        kl = KerasBehavioral(
            interpreter=interpreter,
            input_shape=input_shape,
            throttle_range=cfg.MODEL_CATEGORICAL_MAX_THROTTLE_RANGE,
            num_behavior_inputs=len(cfg.BEHAVIOR_LIST))
    elif used_model_type == 'localizer':
        kl = KerasLocalizer(interpreter=interpreter, input_shape=input_shape,
                            num_locations=cfg.NUM_LOCATIONS)
    elif used_model_type == 'rnn':
        kl = KerasLSTM(interpreter=interpreter, input_shape=input_shape,
                       seq_length=cfg.SEQUENCE_LENGTH)
    elif used_model_type == '3d':
        kl = Keras3D_CNN(interpreter=interpreter, input_shape=input_shape,
                         seq_length=cfg.SEQUENCE_LENGTH)
    else:
        known = [k + u for k in ('', 'tflite_', 'tensorrt_')
                 for u in used_model_type.mem]
        raise ValueError(f"Unknown model type {model_type}, supported types are"
                         f" { ', '.join(known)}")
    return kl


def get_test_img(keras_pilot):
    """
    query the input to see what it likes make an image capable of using with
    that test model
    :param keras_pilot:             input keras pilot
    :return np.ndarry(np.uint8):    numpy random img array
    """
    try:
        count, h, w, ch = keras_pilot.get_input_shape('img_in')
        seq_len = 0
    except Exception as e:
        count, seq_len, h, w, ch = keras_pilot.get_input_shape('img_in')

    # generate random array in the right shape
    img = np.random.randint(0, 255, size=(h, w, ch))
    return img.astype(np.uint8)


def train_test_split(data_list: List[Any],
                     shuffle: bool = True,
                     test_size: float = 0.2) -> Tuple[List[Any], List[Any]]:
    '''
    take a list, split it into two sets while selecting a
    random element in order to shuffle the results.
    use the test_size to choose the split percent.
    shuffle is always True, left there to be backwards compatible
    '''
    # 复制后再 pop/别名：旧实现直接 pop 调用方列表，
    # dataset.get_records() 的缓存会被清空只剩验证集
    data_list = list(data_list)
    target_train_size = int(len(data_list) * (1. - test_size))

    if shuffle:
        train_data = []
        i_sample = 0
        while i_sample < target_train_size and len(data_list) > 1:
            i_choice = random.randint(0, len(data_list) - 1)
            train_data.append(data_list.pop(i_choice))
            i_sample += 1

        # remainder of the original list is the validation set
        val_data = data_list

    else:
        train_data = data_list[:target_train_size]
        val_data = data_list[target_train_size:]

    return train_data, val_data


"""
Timers
"""


class FPSTimer(object):
    def __init__(self):
        self.t = time.time()
        self.iter = 0

    def reset(self):
        self.t = time.time()
        self.iter = 0

    def on_frame(self):
        self.iter += 1
        if self.iter == 100:
            e = time.time()
            print('fps', 100.0 / (e - self.t))
            self.t = time.time()
            self.iter = 0
