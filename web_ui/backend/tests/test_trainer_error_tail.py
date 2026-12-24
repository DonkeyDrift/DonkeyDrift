"""trainer_engine 失败原因并入日志尾部测试（Issue #723/#724）。"""
import asyncio
import queue
import sys
import threading
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from trainer_engine import TrainingJob, TrainingJobManager


class _DoneThread:
    def is_alive(self):
        return False


def _run_pump(job, messages):
    job.trainer_thread = _DoneThread()
    job.stop_event = threading.Event()
    tq = queue.Queue()
    for m in messages:
        tq.put(m)
    manager = TrainingJobManager()
    asyncio.run(manager._pump_thread_queue(job, tq))
    return job


def test_error_message_includes_recent_log_tail():
    job = TrainingJob(id="t1", mode="mypc")
    job.status = "running"
    job.logs = ["line-a", "line-b", "Traceback: No module named donkeycar"]
    job = _run_pump(job, [{"type": "error", "message": "flow exited abnormally"}])

    assert job.status == "failed"
    assert "flow exited abnormally" in job.error_message
    assert "No module named donkeycar" in job.error_message


def test_error_without_logs_keeps_message_alone():
    job = TrainingJob(id="t2", mode="mypc")
    job.status = "running"
    job = _run_pump(job, [{"type": "error", "message": "boom"}])

    assert job.error_message == "boom"
    assert job.status == "failed"


def test_no_error_marks_completed():
    job = TrainingJob(id="t3", mode="mypc")
    job.status = "running"
    job = _run_pump(job, [{"type": "log", "line": "some log"}])

    assert job.status == "completed"
    assert job.error_message is None
