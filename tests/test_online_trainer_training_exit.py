from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from donkeycar.management.train_online import OnlineTrainer


class _Channel:
    def __init__(self, exit_code):
        self.recv_exit_status = Mock(return_value=exit_code)
        self.recv_ready = Mock(return_value=False)
        self.exit_status_ready = Mock(return_value=True)


class _SSH:
    def __init__(self, training_exit_code):
        self.channels = []
        self.responses = iter([
            (None, SimpleNamespace(channel=_Channel(0)), SimpleNamespace()),
            (
                None,
                SimpleNamespace(channel=_Channel(training_exit_code)),
                SimpleNamespace(channel=_Channel(0)),
            ),
        ])

    def exec_command(self, *args, **kwargs):
        response = next(self.responses)
        self.channels.append(response[1].channel)
        return response


def _trainer(training_exit_code):
    trainer = object.__new__(OnlineTrainer)
    trainer.remote_work_dir = "/remote/workspace"
    trainer.ssh_client = _SSH(training_exit_code)
    trainer._remote_windows = False
    trainer.get_config_value = lambda key: {
        "model_name": "pilot",
        "python_path": "python3",
    }[key]
    trainer._resolve_remote_path = lambda path: path
    trainer._check_remote_resources = lambda remote_dir: None
    trainer._log = Mock()
    return trainer


def test_remote_training_nonzero_exit_raises_before_download():
    trainer = _trainer(training_exit_code=1)

    with pytest.raises(RuntimeError, match="exit code 1"):
        trainer.run_remote_training("/remote/workspace/data.tar.gz", "pilot")

    trainer.ssh_client.channels[1].recv_exit_status.assert_called_once_with()
    assert any(call.kwargs.get("success") is False for call in trainer._log.call_args_list)


def test_remote_training_zero_exit_preserves_existing_text_behavior():
    trainer = _trainer(training_exit_code=0)

    trainer.run_remote_training("/remote/workspace/data.tar.gz", "pilot")

    trainer.ssh_client.channels[1].recv_exit_status.assert_called_once_with()


def test_run_wraps_original_exception_and_cleans_up():
    from donkeycar.management.train_online import OnlineTrainer

    trainer = object.__new__(OnlineTrainer)
    trainer._get_interactive_model_name = Mock(return_value="pilot")
    original_error = ValueError("boom-original-upload-failed")
    trainer.package_data = Mock(side_effect=original_error)
    trainer.cleanup = Mock()
    trainer._log = Mock()

    with pytest.raises(RuntimeError, match="boom-original-upload-failed") as exc_info:
        trainer.run(no_interactive=True)

    assert exc_info.value.__cause__ is original_error
    trainer.cleanup.assert_called_once_with(None)
    assert any(call.kwargs.get("success") is False for call in trainer._log.call_args_list)
