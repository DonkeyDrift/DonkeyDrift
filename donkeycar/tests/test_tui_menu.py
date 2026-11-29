import pytest

from donkeycar.management import tui


def test_main_menu_exit_confirmation_defaults_to_yes(monkeypatch):
    defaults = []

    monkeypatch.setattr(tui.console, "clear", lambda: None)
    monkeypatch.setattr(tui.console, "print", lambda *args, **kwargs: None)
    monkeypatch.setattr(tui.Prompt, "ask", lambda *args, **kwargs: "0")

    def confirm_exit(*args, **kwargs):
        defaults.append(kwargs.get("default"))
        return True

    monkeypatch.setattr(tui.Confirm, "ask", confirm_exit)

    with pytest.raises(SystemExit):
        tui.MenuSystem().show_main_menu()

    assert defaults == [True]


def test_main_menu_sixth_item_is_drive_page():
    command = tui.MenuSystem().flat_commands[5]

    assert command.name == "Drive"
    assert "Web Console" in command.description


def test_train_model_allocation_counts_artifacts_and_directories(tmp_path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    (models / "pilot_1.keras").write_text("m")
    (models / "pilot_4.onnx").write_text("m")
    (models / "pilot_7.ckpt").write_text("m")
    (models / "pilot_9").mkdir()
    monkeypatch.chdir(tmp_path)

    command = tui.TrainLocalCommand()
    assert command._get_next_model_name() == "./models/pilot_10"
