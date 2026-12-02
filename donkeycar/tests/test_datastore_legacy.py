import os
import shutil
import tempfile

import numpy as np

from donkeycar.parts.datastore import Tub, TubImageStacker, TubReader


def _fresh_tub_dir():
    # v1 Tub 会把已存在的目录当作既有 tub（meta 为空），必须用不存在的新路径
    return os.path.join(tempfile.mkdtemp(), 'tub')


def test_tub_reader_reads_records_sequentially():
    base = tempfile.mkdtemp()
    try:
        path = os.path.join(base, 'tub')
        tub = Tub(path, inputs=['in'], types=['int'])
        for i in range(3):
            tub.put_record({'in': i})

        reader = TubReader(path, inputs=['in'], types=['int'])
        assert reader.run('in') == [0]
        assert reader.run('in') == [1]
        assert reader.run('in') == [2]
    finally:
        shutil.rmtree(base)


def test_tub_reader_accepts_path():
    # 修复前 __init__ 丢弃 path，super().__init__ 缺必填参数直接 TypeError
    base = tempfile.mkdtemp()
    try:
        reader = TubReader(os.path.join(base, 'tub'), inputs=['in'], types=['int'])
        assert reader.path.endswith('tub')
    finally:
        shutil.rmtree(base)


def test_stack3images_non_square_output_shape():
    stacker = TubImageStacker.__new__(TubImageStacker)
    img = np.zeros((4, 6, 3), dtype=np.uint8)
    out = stacker.stack3Images(img, img, img)
    assert out.shape == (4, 6, 3)
