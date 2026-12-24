# -*- coding: utf-8 -*-
"""训练进度解析与终态归位（Issue #740）。

覆盖：
(a) run_local 成功收尾 global_percent 置 100、步数/epoch 归位，终态 status
    消息附带最终 progress；失败/停止保留最后进度；
(b) _parse_line：只有训练进度条行才推进百分比——验证行（带 val_loss）、
    汇总行不得用残留 step 重算或回退；独立 loss 键才更新 loss；
(c) torch 回退的小写 "epoch 1/100 - loss: x - val_loss: y" 整行同时解析
    epoch 与 loss，百分比按已完成 epoch 数估算；
(d) _pump_thread_queue 成功收尾同样归位 100，且 loss 缺省沿用上次值。
"""
import asyncio
import queue
import sys
import threading
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from trainer_engine import TrainingJob, job_manager  # noqa: E402


class _FakeStream:
    def __init__(self, lines):
        self._lines = list(lines)

    async def readline(self):
        if not self._lines:
            return b''
        return self._lines.pop(0)


class _FakeProc:
    def __init__(self, lines=(), returncode=0):
        self.stdout = _FakeStream(lines)
        self.stderr = _FakeStream([])
        self.returncode = None
        self._returncode = returncode

    async def wait(self):
        self.returncode = self._returncode

    def terminate(self):
        pass


def _run_local(monkeypatch, tmp_path, lines, returncode=0, job_id='job-prog'):
    async def fake_exec(*cmd, **kw):
        return _FakeProc(lines, returncode)

    monkeypatch.setattr(asyncio, 'create_subprocess_exec', fake_exec)
    job = TrainingJob(id=job_id, mode='local')
    sub = job.subscribe()
    asyncio.run(job_manager.run_local(
        job, tub='./data', model='./models/m', model_type='linear',
        working_dir=str(tmp_path)))
    return job, _drain(sub)


def _drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


# ------------------------------------------------------------------
# (a) run_local 成功 / 失败收尾
# ------------------------------------------------------------------
def test_run_local_success_finishes_at_100_percent(monkeypatch, tmp_path):
    lines = [
        b"Epoch 1/100\n",
        b" 10/437 \xe2\x94\x81\xe2\x94\x81 2s 4ms/step - loss: 0.1234\n",
        b"////////// Finished training in: 0:00:01 //////////\n",
    ]
    job, events = _run_local(monkeypatch, tmp_path, lines)
    assert job.status == 'completed'
    assert job.progress.global_percent == 100.0
    assert job.progress.total_steps == 437
    assert job.progress.current_step == 437
    # 早停/提前完成保留真实已训 epoch（不伪造为 total_epochs）
    assert job.progress.current_epoch == 1
    assert job.progress.total_epochs == 100

    # 最后一条 progress 事件仍是 ~0.2%；终态 status 消息携带归位后的 100%
    progress_events = [e for e in events if e.get('type') == 'progress']
    assert 0 < progress_events[-1]['data']['globalPercent'] < 1
    status = [e for e in events if e.get('type') == 'status'][-1]
    assert status['status'] == 'completed'
    assert status['progress']['globalPercent'] == 100.0
    assert status['progress']['currentStep'] == status['progress']['totalSteps']


def test_run_local_failed_keeps_last_progress(monkeypatch, tmp_path):
    lines = [
        b"Epoch 1/100\n",
        b" 10/437 \xe2\x94\x81\xe2\x94\x81 2s 4ms/step - loss: 0.1234\n",
        b"Traceback (most recent call last):\n",
    ]
    job, events = _run_local(monkeypatch, tmp_path, lines, returncode=1)
    assert job.status == 'failed'
    assert 0 < job.progress.global_percent < 100
    status = [e for e in events if e.get('type') == 'status'][-1]
    assert status['status'] == 'failed'
    assert 0 < status['progress']['globalPercent'] < 100


# ------------------------------------------------------------------
# (b) 只有训练进度条行推进百分比
# ------------------------------------------------------------------
def test_parse_line_loss_only_line_keeps_percent_and_step():
    job = TrainingJob(id='j', mode='local')
    job_manager._parse_line(job, "Epoch 1/4")
    job_manager._parse_line(job, "1/10 [====>......] loss: 0.5")
    before = job.progress.global_percent
    step_before = job.progress.current_step
    assert before > 0

    job_manager._parse_line(job, "val_loss: 0.42")
    assert job.progress.global_percent == before
    assert job.progress.current_step == step_before
    # val_loss 不得被当作训练 loss
    assert job.progress.loss == 0.5


def test_parse_line_keras3_bar_updates_percent():
    job = TrainingJob(id='j', mode='local')
    job_manager._parse_line(job, "Epoch 1/100")
    job_manager._parse_line(job, " 37/437 \u2501\u2501\u2501 2s 4ms/step - loss: 0.1234")
    expected = (0 + 37 / 437 / 100) * 100
    assert abs(job.progress.global_percent - expected) < 1e-9
    assert job.progress.current_step == 37
    assert job.progress.total_steps == 437
    assert job.progress.loss == 0.1234


def test_parse_line_keras2_bar_updates_percent():
    job = TrainingJob(id='j', mode='local')
    job_manager._parse_line(job, "Epoch 2/4")
    job_manager._parse_line(job, "37/437 [=====>........] - ETA: 2s - loss: 0.1234")
    expected = ((2 - 1) / 4 + 37 / 437 / 4) * 100
    assert abs(job.progress.global_percent - expected) < 1e-9


def test_parse_line_validation_bar_does_not_regress_percent():
    """Keras 在每个 epoch 末尾打印验证进度条（带 val_loss）：它的步数是
    验证集比例，比训练末步小，用它重算会让进度条回退——必须只刷 loss。"""
    job = TrainingJob(id='j', mode='local')
    job_manager._parse_line(job, "Epoch 1/2")
    job_manager._parse_line(job, " 437/437 \u2501 1s - loss: 0.10")
    pct_train_end = job.progress.global_percent
    step_end = job.progress.current_step
    assert abs(pct_train_end - 50.0) < 1e-9

    job_manager._parse_line(job, "  1/50 \u2501 - loss: 0.10 - val_loss: 0.42")
    assert job.progress.global_percent == pct_train_end
    assert job.progress.current_step == step_end
    # loss 仍是训练 loss（val_loss 不算）
    assert job.progress.loss == 0.10


def test_parse_line_summary_line_without_step_does_not_touch_percent():
    job = TrainingJob(id='j', mode='local')
    job_manager._parse_line(job, "Epoch 1/2")
    job_manager._parse_line(job, " 5/10 \u2501 loss: 0.5")
    before = job.progress.global_percent
    job_manager._parse_line(job, "Model saved to ./models/x.h5")
    assert job.progress.global_percent == before


# ------------------------------------------------------------------
# (c) torch 小写 epoch 整行
# ------------------------------------------------------------------
def test_parse_line_torch_lowercase_epoch_line():
    job = TrainingJob(id='j', mode='local')
    job_manager._parse_line(job, "epoch 1/100 - loss: 0.04567 - val_loss: 0.05000")
    assert job.progress.current_epoch == 1
    assert job.progress.total_epochs == 100
    assert job.progress.loss == 0.04567
    # 第 1 个 epoch 尚未完成：0%
    assert job.progress.global_percent == 0.0


def test_parse_line_torch_lowercase_epoch_advances_by_completed_epochs():
    job = TrainingJob(id='j', mode='local')
    job_manager._parse_line(job, "epoch 1/100 - loss: 0.045 - val_loss: 0.050")
    job_manager._parse_line(job, "epoch 2/100 - loss: 0.040 - val_loss: 0.045")
    assert job.progress.global_percent == 1.0  # (2-1)/100*100
    job_manager._parse_line(job, "epoch 5/100 - loss: 0.035 - val_loss: 0.040")
    assert job.progress.global_percent == 4.0


def test_parse_line_epoch_regex_is_case_insensitive_but_word_anchored():
    job = TrainingJob(id='j', mode='local')
    # "epoch" 作为其它单词的一部分不得命中
    job_manager._parse_line(job, "Someepoch 3/9 - loss: 0.1")
    assert job.progress.total_epochs == 0


# ------------------------------------------------------------------
# (d) _pump_thread_queue 成功收尾
# ------------------------------------------------------------------
def _pump(job, q):
    t = threading.Thread(target=lambda: None)
    t.start()
    t.join()
    job.trainer_thread = t
    sub = job.subscribe()
    asyncio.run(job_manager._pump_thread_queue(job, q))
    return _drain(sub)


def test_pump_thread_queue_success_finishes_at_100():
    job = TrainingJob(id='j', mode='mypc')
    job.status = 'running'
    job.stop_event = threading.Event()
    q = queue.Queue()
    q.put({"type": "progress", "data": {
        "currentEpoch": 1, "totalEpochs": 2,
        "currentStep": 50, "totalSteps": 100,
        "loss": 0.3, "globalPercent": 50.0,
    }})
    events = _pump(job, q)
    status = [e for e in events if e.get('type') == 'status'][-1]
    assert job.status == 'completed'
    assert status['progress']['globalPercent'] == 100.0
    assert job.progress.global_percent == 100.0
    # 归位事件不带 loss，沿用最后的真实值
    assert job.progress.loss == 0.3


def test_pump_thread_queue_progress_with_null_loss_keeps_previous():
    job = TrainingJob(id='j', mode='mypc')
    job.status = 'running'
    job.stop_event = threading.Event()
    job.progress.loss = 0.25
    q = queue.Queue()
    q.put({"type": "progress", "data": {
        "currentEpoch": 1, "totalEpochs": 2,
        "currentStep": 40, "totalSteps": 100,
        "loss": None, "globalPercent": 40.0,
    }})
    _pump(job, q)
    assert job.progress.loss == 0.25
