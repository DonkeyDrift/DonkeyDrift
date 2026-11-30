import tarfile
import tempfile
from pathlib import Path

import pytest

from donkeycar.management import tui
from donkeycar.management.tui import _get_next_backup_path, _list_backup_archives, _archive_member_stats, _is_safe_member


def _write_file(path: Path, size: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def test_get_next_backup_path_increments_sequence():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        date_str = "240101"
        (cache_dir / f"data-{date_str}-001.tar.gz").write_text("a")
        (cache_dir / f"data-{date_str}-003.tar.gz").write_text("b")
        next_path = _get_next_backup_path(cache_dir, date_str)
        assert next_path.name == f"data-{date_str}-004.tar.gz"


def test_list_backup_archives_filters_and_sorts():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp)
        (cache_dir / "data-240101-001.tar.gz").write_text("a")
        (cache_dir / "data-240101-002.tar.gz").write_text("bb")
        (cache_dir / "data-240102-001.tar.gz").write_text("ccc")
        (cache_dir / "data-2401xx-001.tar.gz").write_text("bad")
        items = _list_backup_archives(cache_dir)
        names = [i["path"].name for i in items]
        assert names == ["data-240101-001.tar.gz", "data-240101-002.tar.gz", "data-240102-001.tar.gz"]
        assert items[0]["date"] == "240101"
        assert items[0]["size"] == 1


def test_archive_member_stats_counts_files():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = Path(tmp) / "data"
        _write_file(data_dir / "a.txt", 3)
        _write_file(data_dir / "sub" / "b.txt", 5)
        tar_path = Path(tmp) / "backup.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tar:
            tar.add(data_dir / "a.txt", arcname="a.txt")
            tar.add(data_dir / "sub" / "b.txt", arcname="sub/b.txt")
        with tarfile.open(tar_path, "r:gz") as tar:
            files, size = _archive_member_stats(tar)
        assert files == 2
        assert size == 8


def test_is_safe_member_blocks_traversal():
    member = tarfile.TarInfo(name="../evil.txt")
    assert _is_safe_member(member) is False


def test_is_safe_member_rejects_links_and_special_files():
    for member_type in (
        tarfile.SYMTYPE,
        tarfile.LNKTYPE,
        tarfile.CHRTYPE,
        tarfile.BLKTYPE,
        tarfile.FIFOTYPE,
    ):
        member = tarfile.TarInfo(name="pivot")
        member.type = member_type
        assert _is_safe_member(member) is False


def test_tui_backup_archives_each_member_once(tmp_path, monkeypatch):
    project = tmp_path / "mycar"
    deep = project / "data" / "tub" / "nested" / "deeper"
    _write_file(deep / "record.json", 3)
    (project / "manage.py").write_text("# manage")
    (project / "myconfig.py").write_text("# config")
    monkeypatch.chdir(project)
    monkeypatch.setattr(tui.Prompt, "ask", lambda *args, **kwargs: "")
    monkeypatch.setattr(tui.console, "clear", lambda: None)
    monkeypatch.setattr(tui.console, "print", lambda *args, **kwargs: None)

    command = tui.BackupDataCommand()
    monkeypatch.setattr(command.history_mgr, "add_action_log",
                        lambda *args, **kwargs: None)
    command.execute()

    archives = list((project / "data_cache").glob("data-*.tar.gz"))
    assert len(archives) == 1
    with tarfile.open(archives[0], "r:gz") as tar:
        names = [m.name for m in tar.getmembers() if m.isfile()]
    assert names == ["tub/nested/deeper/record.json"]


def test_is_safe_member_rejects_existing_symlink_escape(tmp_path):
    extract_path = tmp_path / "data"
    outside_path = tmp_path / "outside"
    extract_path.mkdir()
    outside_path.mkdir()
    (extract_path / "pivot").symlink_to(outside_path, target_is_directory=True)

    member = tarfile.TarInfo(name="pivot/escaped.txt")
    assert _is_safe_member(member, extract_path) is False
