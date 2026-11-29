import time
from collections import deque
import logging

logger = logging.getLogger(__name__)


class FrequencyLogger(object):
    """
    Log current, min and max of frequency value
    """

    def __init__(self, debug_interval=10):
        self.last_timestamp = None
        self.counter = 0
        self.fps = 0
        # 每秒一个样本，保留最近 1 小时
        self.fps_list = deque(maxlen=3600)

        self.last_debug_timestamp = None
        self.debug_interval = debug_interval

    def run(self):
        # 当前调用本身就是一帧：先计数再滚动窗口，避免每窗口丢一次计数；
        # fps_list 用有界 deque，长期运行不再无界增长
        self.counter += 1

        if self.last_timestamp is None:
            self.last_timestamp = time.time()

        if time.time() - self.last_timestamp > 1:
            self.fps = self.counter
            self.fps_list.append(self.counter)
            self.counter = 0
            self.last_timestamp = time.time()

        # Printing frequency info into shell
        if self.last_debug_timestamp is None:
            self.last_debug_timestamp = time.time()

        if time.time() - self.last_debug_timestamp > self.debug_interval:
            logger.info(f"current fps = {self.fps}")
            self.last_debug_timestamp = time.time()

        return self.fps, self.fps_list

    def shutdown(self):
        if self.fps_list:
            logger.info(f"fps (min/max) = {min(self.fps_list):2d} / {max(self.fps_list):2d}")
            logger.info(f"fps list = {self.fps_list}".format())
