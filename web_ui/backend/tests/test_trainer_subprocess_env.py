"""trainer_engine._training_subprocess_env 测试（Issue #696）。

训练子进程必须显式把后端代码树的 repo 根前置到 PYTHONPATH，否则
editable install 会劫持 import 到另一处 checkout 的旧代码（TONY007
实车：子进程加载旧 interpreter.py，Keras 3 下构造模型即崩）。
"""
import os
import sys
from pathlib import Path

import trainer_engine
from trainer_engine import _training_subprocess_env


def test_env_prepends_repo_root_to_pythonpath(monkeypatch):
    monkeypatch.delenv("PYTHONPATH", raising=False)
    env = _training_subprocess_env()

    repo_root = str(Path(trainer_engine.__file__).resolve().parents[2])
    assert env["PYTHONPATH"].split(os.pathsep)[0] == repo_root


def test_env_keeps_existing_pythonpath_entries(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/existing/one")
    env = _training_subprocess_env()

    parts = env["PYTHONPATH"].split(os.pathsep)
    assert parts[0] == str(Path(trainer_engine.__file__).resolve().parents[2])
    assert parts[1:] == ["/existing/one"]


def test_env_does_not_mutate_process_environment(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/existing/one")
    before = os.environ.get("PYTHONPATH")

    _training_subprocess_env()

    assert os.environ.get("PYTHONPATH") == before
