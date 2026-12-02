import numpy as np

from donkeycar.parts.image import ImgStack, StereoPair


def test_stereo_pair_non_square_output_shape():
    a = np.zeros((4, 6, 3), dtype=np.uint8)
    b = np.zeros((4, 6, 3), dtype=np.uint8)
    out = StereoPair().run(a, b)
    assert out.shape == (4, 6, 3)


def test_stereo_pair_diff_does_not_wraparound():
    a = np.zeros((4, 6, 3), dtype=np.uint8)
    a[..., 0] = 200  # 红色高亮：灰度约 0.299 * 200 = 59
    b = np.zeros((4, 6, 3), dtype=np.uint8)
    out = StereoPair().run(a, b)
    # 蓝通道为 |灰差|：修复前无符号回绕会把负差变成 255
    assert out[..., 2].max() > 0
    assert out[..., 2].max() < 200
    assert (out[..., 2] == out[..., 0]).all()


def test_stereo_pair_missing_input_returns_none():
    b = np.zeros((4, 6, 3), dtype=np.uint8)
    assert StereoPair().run(None, b) is None
    assert StereoPair().run(None, None) is None


def test_img_stack_non_square_output_shape():
    stacker = ImgStack(num_channels=3)
    img = np.zeros((4, 6, 3), dtype=np.uint8)
    out = stacker.run(img)
    assert out.shape == (4, 6, 3)


def test_img_stack_shifts_channels():
    stacker = ImgStack(num_channels=3)
    img = np.full((4, 6, 3), 255, dtype=np.uint8)
    stacker.run(img)
    out = stacker.run(np.zeros((4, 6, 3), dtype=np.uint8))
    # 最近一帧在最后一个通道；旧帧向低通道滚动
    assert out[..., 2].max() == 0
    assert out[..., 1].max() >= 250
    assert out[..., 0].max() == 0
