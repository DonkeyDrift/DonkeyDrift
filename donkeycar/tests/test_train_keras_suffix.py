"""Keras 3 ModelCheckpoint .keras 后缀修复测试（Issue #723）。"""
from donkeycar.pipeline.training import _ensure_keras_suffix


def test_no_suffix_gets_keras_appended():
    assert _ensure_keras_suffix("./models/pilot_123") == "./models/pilot_123.keras"


def test_keras_suffix_kept():
    assert _ensure_keras_suffix("./models/pilot_123.keras") == "./models/pilot_123.keras"


def test_h5_suffix_replaced_by_keras():
    # 旧调用可能带 .h5：统一到 .keras（Keras 3 只认 .keras）
    assert _ensure_keras_suffix("./models/pilot_123.h5") == "./models/pilot_123.h5.keras"
