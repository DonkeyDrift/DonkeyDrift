import json
import math
import os
from time import time
from typing import List, Dict, Union, Tuple
import logging

# Cap glibc malloc arenas BEFORE tensorflow spawns its thread pools: with the
# default per-core arenas, the float64 batch churn of the tf.data pipeline
# leaves ~0.6-1GB of freed-but-resident heap behind (measured on AidLux A1,
# 2026-10-09: 20k-frame tub, BATCH_SIZE=64, peak 2830MB -> ~1.9-2.2GB). The
# env var alone is read by glibc only at the first malloc (i.e. before this
# module runs), so also apply it live via mallopt(M_ARENA_MAX). setdefault
# keeps an explicit value from the environment in charge.
import ctypes
os.environ.setdefault('MALLOC_ARENA_MAX', '2')
try:
    ctypes.CDLL(None).mallopt(-8, 2)  # M_ARENA_MAX
except Exception:  # pragma: no cover - non-glibc platforms
    pass

from tensorflow.python.keras.models import load_model

from donkeycar.config import Config
from donkeycar.parts.keras import KerasPilot
from donkeycar.parts.interpreter import keras_model_to_tflite, \
    saved_model_to_tensor_rt
from donkeycar.pipeline.database import PilotDatabase
from donkeycar.pipeline.image_cache import DEFAULT_CACHE_MAX_BYTES, \
    get_global_image_cache
from donkeycar.pipeline.sequence import TubRecord, TubSequence, TfmIterator
from donkeycar.pipeline.types import TubDataset
from donkeycar.pipeline.augmentations import ImageAugmentation
from donkeycar.parts.image_transformations import ImageTransformations
from donkeycar.utils import disable_metal_gpu_on_macos, fit_image_array, \
    get_model_by_type, get_training_image_size, normalize_image, \
    train_test_split
import tensorflow as tf
import numpy as np

# 本地 TF 训练统一入口（management train / TUI / 模板 train.py 最终都走到
# 本模块）：tensorflow-metal 在 Apple Silicon 上数值不稳定，会让模型塌缩成
# 恒定输出（keras-team/tf-keras#140），macOS 上一律隐藏 Metal GPU 回退 CPU。
# 模块级执行是为了抢在任何模型创建/算子执行（即 TF 运行时初始化）之前。
disable_metal_gpu_on_macos()

logger = logging.getLogger(__name__)


def _to_native(val):
    """Convert numpy scalars to native Python types for JSON serialization."""
    if hasattr(val, 'item'):
        return val.item()
    return val


class BatchSequence(object):
    """
    The idea is to have a shallow sequence with types that can hydrate
    themselves to np.ndarray initially and later into the types required by
    tf.data (i.e. dictionaries or np.ndarrays).
    """
    def __init__(self,
                 model: KerasPilot,
                 config: Config,
                 records: List[TubRecord],
                 is_train: bool) -> None:
        self.model = model
        self.config = config
        self.sequence = TubSequence(records)
        self.batch_size = self.config.BATCH_SIZE
        self.is_train = is_train
        # 训练输入尺寸 (H, W)，来自 TRAINING_IMAGE_SIZE（默认 160x120）；
        # image_processor 末端把图像缩放到该尺寸以匹配模型 input_shape。
        self.train_hw = get_training_image_size(config)
        self.augmentation = ImageAugmentation(config, 'AUGMENTATIONS')
        self.transformation = ImageTransformations(config, 'TRANSFORMATIONS')
        self.post_transformation = ImageTransformations(config,
                                                        'POST_TRANSFORMATIONS')
        self.pipeline = self._create_pipeline()

    def __len__(self) -> int:
        return math.ceil(len(self.pipeline) / self.batch_size)

    def image_processor(self, img_arr):
        """ Transforms the image and augments it if in training. We are not
        calling the normalisation here, because then the normalised images
        would get cached in the TubRecord, and they are 8 times larger (as
        they are 64bit floats and not uint8) """
        assert img_arr.dtype == np.uint8, \
            f"image_processor requires uint8 array but not {img_arr.dtype}"
        img_arr = self.transformation.run(img_arr)
        if self.is_train:
            img_arr = self.augmentation.run(img_arr)
        img_arr = self.post_transformation.run(img_arr)
        # 最后把图像适配到模型训练输入尺寸（等比缩放 + 白框，与推理端
        # PilotHolder 的适配口径一致），保证与模型 input_shape 严格匹配。
        target_h, target_w = self.train_hw
        if img_arr.shape[0] != target_h or img_arr.shape[1] != target_w:
            img_arr = fit_image_array(img_arr, target_w, target_h)

        return img_arr

    def _create_pipeline(self) -> TfmIterator:
        """ This can be overridden if more complicated pipelines are
            required """
        # 1. Initialise TubRecord -> x, y transformations
        def get_x(record: TubRecord) -> Dict[str, Union[float, np.ndarray]]:
            """ Extracting x from record for training"""
            out_dict = self.model.x_transform(record, self.image_processor)
            # apply the normalisation here on the fly to go from uint8 -> float
            out_dict['img_in'] = normalize_image(out_dict['img_in'])
            return out_dict

        def get_y(record: TubRecord) -> Dict[str, Union[float, np.ndarray]]:
            """ Extracting y from record for training """
            y = self.model.y_transform(record)
            return y

        # 2. Build pipeline using the transformations
        pipeline = self.sequence.build_pipeline(x_transform=get_x,
                                                y_transform=get_y)
        return pipeline

    def create_tf_data(self) -> tf.data.Dataset:
        """ Assembles the tf data pipeline """
        dataset = tf.data.Dataset.from_generator(
            generator=lambda: self.pipeline,
            output_types=self.model.output_types(),
            output_shapes=self.model.output_shapes())
        return dataset.repeat().batch(self.batch_size)


def get_model_train_details(database: PilotDatabase, model: str = None) \
        -> Tuple[str, int]:
    if not model:
        model_name, model_num = database.generate_model_name()
    else:
        model_name, model_num = os.path.abspath(model), 0
    return model_name, model_num


def _ensure_keras_suffix(model_path: str) -> str:
    """Keras 3 的 ModelCheckpoint 要求 filepath 以 .keras 结尾（Keras 2 同样
    支持 .keras 格式，双兼容）；无后缀的历史调用方式统一补上。"""
    if model_path.endswith(".keras"):
        return model_path
    return f"{model_path}.keras"


def train(cfg: Config, tub_paths: str, model: str = None,
          model_type: str = None, transfer: str = None, comment: str = None) \
        -> tf.keras.callbacks.History:
    """
    Train the model
    """
    database = PilotDatabase(cfg)
    if model_type is None:
        model_type = cfg.DEFAULT_MODEL_TYPE
    model_path, model_num = \
        get_model_train_details(database, model)
    model_path = _ensure_keras_suffix(model_path)

    # Keras 3 的 ModelCheckpoint 只接受 .keras/.h5 后缀；--model 传入
    # 无后缀（或 .savedmodel 自动命名）路径时统一规范为 .keras，
    # 保证保存、_meta.json/.tflite 转换与后续加载使用同一路径
    base_path, ext = tuple(os.path.splitext(model_path))
    if ext not in ('.keras', '.h5'):
        ext = '.keras'
        model_path = base_path + ext

    # GPU 状态通报：缺 CUDA 运行库/驱动时 TF 静默回退 CPU，只在内部告警里
    # 提一句；这里把最终训练设备明明白白写进日志（Web UI 训练页 SSE 可见），
    # 避免「为什么训练这么慢」要翻 TF 噪声告警才能定位。
    gpus = tf.config.list_physical_devices('GPU')
    if gpus:
        names = []
        for gpu in gpus:
            try:
                name = tf.config.experimental.get_device_details(gpu).get(
                    'device_name') or gpu.name
            except Exception:
                name = gpu.name
            names.append(name)
        logger.info('Training on GPU: ' + ', '.join(names))
    else:
        logger.warning('No GPU visible to TensorFlow - training on CPU. '
                       'On Linux: pip install "tensorflow[and-cuda]"; '
                       'on macOS CPU is intentional (Metal disabled).')

    # 显存按需增长：TF 默认初始化即预占整卡显存，Web UI 再并发第二个
    # 训练/推理进程时会因显存被占光而初始化失败。需在任何算子执行
    # （GPU 设备实例化）之前设置，已在运行则静默跳过。
    for gpu in gpus:
        try:
            tf.config.experimental.set_memory_growth(gpu, True)
        except Exception:
            pass

    kl = get_model_by_type(model_type, cfg)
    if transfer:
        kl.load(transfer)
    if cfg.PRINT_MODEL_SUMMARY:
        kl.interpreter.summary()

    tubs = tub_paths.split(',')
    all_tub_paths = [os.path.expanduser(tub) for tub in tubs]
    dataset = TubDataset(config=cfg, tub_paths=all_tub_paths,
                         seq_size=kl.seq_size())
    training_records, validation_records \
        = train_test_split(dataset.get_records(), shuffle=True,
                           test_size=(1. - cfg.TRAIN_TEST_SPLIT))
    logger.info(f'Records # Training {len(training_records)}')
    logger.info(f'Records # Validation {len(validation_records)}')
    dataset.close()

    # We need augmentation in validation when using crop / trapeze

    if 'fastai_' in model_type:
        from donkeycar.parts.pytorch.torch_data \
            import TorchTubDataset, get_default_transform
        transform = get_default_transform(resize=False)
        dataset_train = TorchTubDataset(cfg, training_records, transform=transform)
        dataset_validate = TorchTubDataset(cfg, validation_records, transform=transform)
        train_size = len(training_records)
        val_size = len(validation_records)
    else:
        training_pipe = BatchSequence(kl, cfg, training_records, is_train=True)
        validation_pipe = BatchSequence(kl, cfg, validation_records, is_train=False)
        tune = tf.data.experimental.AUTOTUNE
        dataset_train = training_pipe.create_tf_data().prefetch(tune)
        dataset_validate = validation_pipe.create_tf_data().prefetch(tune)

        train_size = len(training_pipe)
        val_size = len(validation_pipe)

    assert val_size > 0, "Not enough validation data, decrease the batch " \
                         "size or add more data."
    cache_policy = getattr(cfg, 'CACHE_POLICY', 'ARRAY')
    cache_budget = getattr(cfg, 'CACHE_MAX_BYTES', DEFAULT_CACHE_MAX_BYTES)
    logger.info(f'Train with image caching: policy={cache_policy}, '
                f'global_budget={cache_budget / (1024 * 1024):.0f}MiB '
                f'(CACHE_MAX_BYTES, LRU-evicted)')
    history = kl.train(model_path=model_path,
                       train_data=dataset_train,
                       train_steps=train_size,
                       batch_size=cfg.BATCH_SIZE,
                       validation_data=dataset_validate,
                       validation_steps=val_size,
                       epochs=cfg.MAX_EPOCHS,
                       verbose=cfg.VERBOSE_TRAIN,
                       min_delta=cfg.MIN_DELTA,
                       patience=cfg.EARLY_STOP_PATIENCE,
                       show_plot=cfg.SHOW_PLOT)
    logger.info(f'Image cache after training: '
                f'{get_global_image_cache().stats()}')

    # Save loss metadata for web UI
    try:
        meta_path = f'{base_path}_meta.json'
        loss_hist = [_to_native(v) for v in history.get('loss', [])]
        val_loss_hist = [_to_native(v) for v in history.get('val_loss', [])]
        with open(meta_path, 'w') as f:
            json.dump({
                'final_loss': loss_hist[-1] if loss_hist else None,
                'best_loss': min(loss_hist) if loss_hist else None,
                'final_val_loss': val_loss_hist[-1] if val_loss_hist else None,
                'best_val_loss': min(val_loss_hist) if val_loss_hist else None,
                'loss_history': loss_hist,
                'val_loss_history': val_loss_hist,
                'epochs': len(loss_hist),
            }, f, indent=2)
        logger.info(f'Saved loss metadata to {meta_path}')
    except Exception as e:
        logger.error(f'Failed to save loss metadata: {e}')

    # We are doing the tflite/trt conversion here on a previously saved model
    # and not on the kl.interpreter.model object directly. The reason is that
    # we want to convert the best model which is not the model in its current
    # state, but in the state it was saved the last time during training.
    if getattr(cfg, 'CREATE_TF_LITE', True):
        tf_lite_model_path = f'{base_path}.tflite'
        keras_model_to_tflite(model_path, tf_lite_model_path)

    if getattr(cfg, 'CREATE_TENSOR_RT', False):
        # convert .h5/.keras model to .savedmodel first (both formats need a
        # directory for the TensorRT converter)
        if ext in ('.h5', '.keras'):
            logger.info(f"Converting from {ext} to .savedmodel first")
            model_tmp = load_model(model_path, compile=False)
            # save in tensorflow savedmodel format (i.e. directory)
            model_tmp.save(f'{base_path}.savedmodel')
        # pass savedmodel to the rt converter
        saved_model_to_tensor_rt(f'{base_path}.savedmodel', f'{base_path}.trt')

    database_entry = {
        'Number': model_num,
        'Name': os.path.basename(base_path),
        'Pilot': str(kl),
        'Type': model_type,
        'Tubs': tub_paths,
        'Time': time(),
        'History': history,
        'Transfer': os.path.basename(transfer) if transfer else None,
        'Comment': comment,
        'Config': cfg.__dict__
    }
    database.add_entry(database_entry)
    database.write()

    return history
