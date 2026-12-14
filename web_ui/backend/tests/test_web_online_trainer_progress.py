# -*- coding: utf-8 -*-
"""WebOnlineTrainer 进度事件（#490）：仅含 loss 的行不得把百分比打回 0。"""
import queue
import sys
from pathlib import Path
from unittest.mock import Mock

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _make_trainer(tmp_path, monkeypatch, log_queue):
    from web_online_trainer import WebOnlineTrainer

    monkeypatch.chdir(tmp_path)
    trainer = WebOnlineTrainer(config_file="train_test.conf", log_queue=log_queue)
    trainer.ssh_client = Mock()
    # 与 _stream_remote_training 相同的进度状态重置
    trainer.current_epoch = 0
    trainer.total_epochs = 0
    trainer._last_global_percent = 0.0
    return trainer


def _progress_events(log_queue):
    events = []
    while True:
        try:
            item = log_queue.get_nowait()
        except queue.Empty:
            return events
        if item.get("type") == "progress":
            events.append(item["data"])


def test_loss_only_line_keeps_last_percent(tmp_path, monkeypatch):
    log_queue = queue.Queue()
    trainer = _make_trainer(tmp_path, monkeypatch, log_queue)

    trainer._parse_training_output_web("Epoch 1/4")
    trainer._parse_training_output_web("1/10 [====>......] loss: 0.5")
    trainer._parse_training_output_web("loss: 0.48")

    events = _progress_events(log_queue)
    percents = [e["globalPercent"] for e in events]
    assert len(percents) == 2
    assert percents[0] > 0  # Epoch1/4 步 1/10 → 2.5%
    # 第二条（仅 loss）沿用最近百分比而不是 0
    assert percents[1] == percents[0]
    assert events[-1]["loss"] == 0.48


def test_percent_resets_between_runs(tmp_path, monkeypatch):
    """新一轮 _stream_remote_training 前的重置把百分比清零。"""
    log_queue = queue.Queue()
    trainer = _make_trainer(tmp_path, monkeypatch, log_queue)

    trainer._parse_training_output_web("Epoch 2/2")
    trainer._parse_training_output_web("5/5 [====] loss: 0.1")
    first = _progress_events(log_queue)
    assert first[-1]["globalPercent"] > 50

    # 模拟新一轮训练开始（_stream_remote_training 的重置逻辑）
    trainer.current_epoch = 0
    trainer.total_epochs = 0
    trainer._last_global_percent = 0.0
    trainer._last_step = None
    trainer._parse_training_output_web("Epoch 1/2")
    trainer._parse_training_output_web("loss: 0.9")
    second = _progress_events(log_queue)
    # 无步数信息且从未有过步数 → 0（而不是上一轮的残留值）
    assert second[-1]["globalPercent"] == 0


# ------------------------------------------------------------------
# Issue #740：百分比只由训练进度条推进
# ------------------------------------------------------------------
def test_validation_bar_does_not_regress_percent(tmp_path, monkeypatch):
    """epoch 末尾的验证进度条（带 val_loss）步数是验证集比例，比训练末步小，
    不得用它重算百分比；只刷新 loss，且 val_loss 不算训练 loss。"""
    log_queue = queue.Queue()
    trainer = _make_trainer(tmp_path, monkeypatch, log_queue)

    trainer._parse_training_output_web("Epoch 1/2")
    trainer._parse_training_output_web("437/437 \u2501\u2501\u2501 1s - loss: 0.10")
    trainer._parse_training_output_web("  1/50 \u2501 - loss: 0.10 - val_loss: 0.42")
    events = _progress_events(log_queue)
    last = events[-1]
    assert last["globalPercent"] == 50.0
    assert last["loss"] == 0.10
    # 步数沿用训练阶段的 437/437，而不是验证阶段的 1/50
    assert last["currentStep"] == 437
    assert last["totalSteps"] == 437


def test_loss_only_line_keeps_last_step_state(tmp_path, monkeypatch):
    """仅含 loss 的行沿用最近一次步数，不发 0 把前端打回「正在初始化」。"""
    log_queue = queue.Queue()
    trainer = _make_trainer(tmp_path, monkeypatch, log_queue)

    trainer._parse_training_output_web("Epoch 1/4")
    trainer._parse_training_output_web("3/10 [====>......] loss: 0.5")
    trainer._parse_training_output_web("loss: 0.48")
    events = _progress_events(log_queue)
    assert events[-1]["currentStep"] == 3
    assert events[-1]["totalSteps"] == 10


def test_val_loss_alone_is_not_training_loss(tmp_path, monkeypatch):
    log_queue = queue.Queue()
    trainer = _make_trainer(tmp_path, monkeypatch, log_queue)

    trainer._parse_training_output_web("Epoch 1/4")
    trainer._parse_training_output_web("3/10 [====>......] loss: 0.5")
    trainer._parse_training_output_web("val_loss: 0.42")
    events = _progress_events(log_queue)
    # val_loss 行没有独立 loss 键 → 不发 progress（不覆盖训练 loss）
    assert all(e["loss"] != 0.42 for e in events)
    assert events[-1]["loss"] == 0.5


def test_torch_lowercase_epoch_line_is_parsed(tmp_path, monkeypatch):
    """torch 回退打印小写 epoch 行且无步数：epoch/loss 正常解析，百分比按
    已完成 epoch 数估算。"""
    log_queue = queue.Queue()
    trainer = _make_trainer(tmp_path, monkeypatch, log_queue)

    trainer._parse_training_output_web("epoch 1/100 - loss: 0.04567 - val_loss: 0.05000")
    trainer._parse_training_output_web("epoch 2/100 - loss: 0.04000 - val_loss: 0.04500")
    events = _progress_events(log_queue)
    assert trainer.current_epoch == 2
    assert trainer.total_epochs == 100
    assert events[-1]["globalPercent"] == 1.0
    assert events[-1]["loss"] == 0.04000


def test_finished_training_marker_emits_100_percent(tmp_path, monkeypatch):
    """检测到 'Finished training' 成功标记时补发一次 100%。"""
    from web_online_trainer import WebOnlineTrainer

    log_queue = queue.Queue()
    trainer = _make_trainer(tmp_path, monkeypatch, log_queue)

    # 伪造一个 SSH channel：吐出两行后 exit_status_ready 变 True
    chunks = [
        b"Epoch 1/2\n",
        b" 5/10 \xe2\x94\x81 loss: 0.5\n",
        b"////////// Finished training in: 0:00:01 //////////\n",
    ]

    class _Chan:
        def __init__(self):
            self.i = 0
            self.closed = False

        def exit_status_ready(self):
            return self.i >= len(chunks)

        def recv_ready(self):
            return self.i < len(chunks)

        def recv(self, n):
            d = chunks[self.i]
            self.i += 1
            return d

    class _Stream:
        def __init__(self):
            self.channel = _Chan()

        def readline(self):
            return b''

    trainer.ssh_client.exec_command.return_value = (None, _Stream(), _Stream())
    trainer._abort_requested = False
    trainer.run_remote_training = lambda *a, **k: None  # 不重跑

    # 只跑流解析部分
    trainer._stream_remote_training("true")

    events = _progress_events(log_queue)
    assert events[-1]["globalPercent"] == 100.0
    assert events[-1]["loss"] is None  # 不带 loss，沿用
