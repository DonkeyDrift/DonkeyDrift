"""interpreter.py 的 Keras 2/3 兼容测试（Issue #696）。

TONY007 实车 venv 是 Keras 3：Functional 模型没有 ``input_names``，
构造 KerasLinear 时 set_model 直接崩溃（训练 Exit code: 1）。
这些用例用 fake 模型模拟 Keras 3（无 input_names，只有 inputs）与
Keras 2（有 input_names）两种形态，验证 _model_input_names /
_model_output_names 与 set_model 在两边都工作。
"""
import pytest
import tensorflow as tf

from donkeycar.parts.interpreter import (
    KerasInterpreter,
    _model_input_names,
    _model_output_names,
)


class _FakeTensor:
    def __init__(self, name):
        self.name = name


class _FakeKeras3Model:
    """Keras 3 形态：无 input_names；inputs/outputs 是 KerasTensor 列表。"""

    inputs = [_FakeTensor("img_in")]
    outputs = [_FakeTensor("n_outputs0"), _FakeTensor("n_outputs1")]
    input_shape = tf.TensorShape([120, 160, 3])
    output_shape = [tf.TensorShape([1]), tf.TensorShape([1])]
    output_names = ["n_outputs0", "n_outputs1"]


class _FakeKeras2Model:
    """Keras 2 形态：有 input_names / output_names。"""

    input_names = ["img_in"]
    output_names = ["n_outputs0", "n_outputs1"]
    inputs = [_FakeTensor("img_in")]
    outputs = [_FakeTensor("n_outputs0"), _FakeTensor("n_outputs1")]
    input_shape = tf.TensorShape([120, 160, 3])
    output_shape = [tf.TensorShape([1]), tf.TensorShape([1])]


class _FakeKeras3ModelNoNames:
    """Keras 3 形态且 tensor 无名字：序号兜底。"""

    inputs = [_FakeTensor(None)]
    outputs = [_FakeTensor(None)]
    input_shape = tf.TensorShape([120, 160, 3])
    output_shape = [tf.TensorShape([1])]


class _FakePilot:
    def __init__(self, model):
        self._model = model

    def create_model(self):
        return self._model


def test_model_input_names_keras2():
    assert _model_input_names(_FakeKeras2Model()) == ["img_in"]


def test_model_input_names_keras3_from_inputs():
    assert _model_input_names(_FakeKeras3Model()) == ["img_in"]


def test_model_input_names_keras3_unnamed_fallback():
    assert _model_input_names(_FakeKeras3ModelNoNames()) == ["input_0"]


def test_model_output_names_keras3():
    assert _model_output_names(_FakeKeras3Model()) == [
        "n_outputs0", "n_outputs1"
    ]


def test_model_output_names_unnamed_fallback():
    assert _model_output_names(_FakeKeras3ModelNoNames()) == ["output_0"]


def test_set_model_works_with_keras3_model():
    interpreter = KerasInterpreter()
    interpreter.set_model(_FakePilot(_FakeKeras3Model()))

    assert interpreter.input_keys == ["img_in"]
    assert interpreter.output_keys == ["n_outputs0", "n_outputs1"]
    assert interpreter.get_input_shape("img_in").as_list() == [120, 160, 3]
