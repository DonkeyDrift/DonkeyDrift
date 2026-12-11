#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""data 目录清空 / 备份 / 恢复的纯文件操作核心（无 rich、无交互）。

从 tui.py 的 ClearData / BackupData / RestoreData 命令中抽出，供两条链路共用：

- TUI（tui.py）：rich 提示与进度条留在命令类里，文件操作调用本模块；
- Mac 图形启动器 bridge（launcher_bridge.py）：整段流程走 ``clear_data`` /
  ``backup_data`` / ``restore_data`` 一站式入口。

行为与原 tui.py 内联实现保持一致（含 tar 成员相对路径、`data/` 前缀识别、
失败回滚等细节）；命名保留 tui 原有下划线别名，旧测试导入不受影响。
"""

import os
import re
import shutil
import tarfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# 统计与工具（自 tui.py 原样迁出）
# ---------------------------------------------------------------------------


def _human_readable_size(size_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    size = float(size_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.2f} {unit}"
        size /= 1024


def _scan_directory(path: Path) -> Tuple[int, int]:
    file_count = 0
    total_size = 0
    if not path.exists():
        return file_count, total_size
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total_size += (Path(root) / name).stat().st_size
            except OSError:
                pass
            file_count += 1
    return file_count, total_size


def _move_items_to_trash(data_dir: Path, trash_dir: Path) -> Tuple[List[Path], List[str]]:
    moved = []
    errors = []
    trash_dir.mkdir(parents=True, exist_ok=True)
    for item in data_dir.iterdir():
        target = trash_dir / item.name
        try:
            shutil.move(str(item), str(target))
            moved.append(target)
        except Exception as e:
            errors.append(f"{item}: {e}")
    return moved, errors


def _restore_from_trash(trash_dir: Path, data_dir: Path) -> List[str]:
    errors = []
    data_dir.mkdir(parents=True, exist_ok=True)
    for item in trash_dir.iterdir():
        target = data_dir / item.name
        try:
            shutil.move(str(item), str(target))
        except Exception as e:
            errors.append(f"{item}: {e}")
    return errors


def _delete_directory_contents(trash_dir: Path,
                               progress_callback: Callable[[int], None]) -> List[str]:
    errors = []
    for root, dirs, files in os.walk(trash_dir, topdown=False):
        for name in files:
            path = Path(root) / name
            try:
                path.unlink()
                progress_callback(1)
            except Exception as e:
                errors.append(f"{path}: {e}")
        for name in dirs:
            path = Path(root) / name
            try:
                path.rmdir()
            except Exception as e:
                errors.append(f"{path}: {e}")
    return errors


def _get_data_cache_dir() -> Path:
    """获取数据备份缓存目录 (当前工作目录下的 data_cache)"""
    return Path.cwd() / "data_cache"


def _is_valid_archive(path: Path) -> bool:
    """检查是否为有效的 tar.gz 文件"""
    if not path.exists() or not path.is_file():
        return False
    try:
        if not tarfile.is_tarfile(path):
            return False
        # 尝试打开并读取第一个成员以确认完整性
        with tarfile.open(path, "r:gz") as tar:
            tar.next()
        return True
    except Exception:
        return False


def _get_next_backup_path(cache_dir: Path, date_str: str) -> Path:
    pattern = re.compile(rf"^data-{date_str}-(\d{{3}})\.tar\.gz$")
    max_idx = 0
    for item in cache_dir.glob(f"data-{date_str}-*.tar.gz"):
        match = pattern.match(item.name)
        if match:
            idx = int(match.group(1))
            max_idx = max(max_idx, idx)
    next_idx = max_idx + 1
    return cache_dir / f"data-{date_str}-{next_idx:03d}.tar.gz"


def _list_backup_archives(cache_dir: Path) -> List[Dict[str, Any]]:
    items = []
    if not cache_dir.exists():
        return items

    # 列出 data 开头的 tar.gz 备份；非标准历史文件仍可展示但不参与序号解析。
    pattern = re.compile(r"^data-(\d{6})-(\d{3})\.tar\.gz$")
    for item in cache_dir.glob("data*.tar.gz"):
        if not item.is_file():
            continue

        match = pattern.match(item.name)
        if match:
            date_str, seq = match.groups()
        elif item.name.startswith("data-"):
            continue
        else:
            date_str, seq = "N/A", "N/A"

        size = 0
        try:
            size = item.stat().st_size
        except OSError:
            size = 0

        items.append({
            "path": item,
            "date": date_str,
            "seq": seq,
            "size": size
        })

    items.sort(key=lambda x: x["path"].name)
    return items


def _is_safe_member(member: tarfile.TarInfo) -> bool:
    name = member.name
    member_path = Path(name)
    if member_path.is_absolute():
        return False
    if ".." in member_path.parts:
        return False
    return True


def _archive_member_stats(tar: tarfile.TarFile) -> Tuple[int, int]:
    total_files = 0
    total_size = 0
    for member in tar.getmembers():
        if member.isfile():
            total_files += 1
            total_size += member.size
    return total_files, total_size


# ---------------------------------------------------------------------------
# 一站式入口（bridge 用）与核心流程
# ---------------------------------------------------------------------------


def make_clear_backup_zip(data_dir: Path,
                          backup_dir: Optional[Path] = None) -> str:
    """清空前的 zip 快照（TUI「是否创建备份（推荐）」路径）。失败抛异常。

    与 BackupDataCommand 的 tar.gz 归档不同：这是清空前的整目录 zip 快照，
    存放在 ``<项目>/data_backups/data_backup_<时间戳>.zip``。
    """
    backup_dir = Path(backup_dir) if backup_dir is not None else Path("./data_backups")
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    archive_base = backup_dir / f"data_backup_{timestamp}"
    return shutil.make_archive(str(archive_base), "zip", root_dir=data_dir)


def clear_data(data_dir: Optional[Path] = None,
               progress_callback: Optional[Callable[[int], None]] = None) -> dict:
    """清空 data 目录核心：全部条目移入时间戳临时区后删除，失败自动回滚。

    不做交互/备份询问（备份由调用方用 ``make_clear_backup_zip`` 在此之前做）。
    返回 ``{status, reason, files, size, removed, errors, restore_errors}``：

    - status: ``success`` / ``skipped`` / ``failed`` / ``partial_failed``
    - reason: skipped 为 ``data_dir_missing`` / ``data_dir_empty``；failed 为
      ``move_to_trash``；partial_failed 为 ``delete_failed``
    - removed: 成功时实际删除的文件数（与清理前扫描数一致）
    """
    data_dir = Path(data_dir) if data_dir is not None else Path("./data")
    noop = {
        "files": 0, "size": 0, "removed": 0,
        "errors": [], "restore_errors": [],
    }
    if not data_dir.exists():
        return {"status": "skipped", "reason": "data_dir_missing", **noop}

    file_count, total_size = _scan_directory(data_dir)
    top_level_items = [p for p in data_dir.iterdir()]
    if not top_level_items:
        return {"status": "skipped", "reason": "data_dir_empty",
                "files": file_count, "size": total_size, "removed": 0,
                "errors": [], "restore_errors": []}

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    trash_dir = data_dir.parent / f".data_trash_{timestamp}"
    moved, move_errors = _move_items_to_trash(data_dir, trash_dir)
    if move_errors:
        _restore_from_trash(trash_dir, data_dir)
        return {
            "status": "failed", "reason": "move_to_trash",
            "files": file_count, "size": total_size, "removed": 0,
            "errors": move_errors[:20], "restore_errors": [],
        }

    errors = _delete_directory_contents(
        trash_dir, progress_callback or (lambda n: None))
    if not errors:
        try:
            shutil.rmtree(trash_dir, ignore_errors=False)
        except Exception as e:
            errors.append(f"{trash_dir}: {e}")

    if errors:
        restore_errors = _restore_from_trash(trash_dir, data_dir)
        return {
            "status": "partial_failed", "reason": "delete_failed",
            "files": file_count, "size": total_size, "removed": 0,
            "errors": errors[:20], "restore_errors": restore_errors[:20],
        }

    return {
        "status": "success", "reason": None,
        "files": file_count, "size": total_size, "removed": file_count,
        "errors": [], "restore_errors": [],
    }


def create_backup_archive(data_dir: Path, archive_path: Path,
                          progress_callback: Optional[Callable[[int], None]] = None) -> dict:
    """把 data 目录打成 tar.gz（walk 顺序与 tui 原实现逐字一致）。

    失败删除残留半成品归档。返回 ``{status, error, bytes, files}``。
    """
    data_dir = Path(data_dir)
    archive_path = Path(archive_path)
    file_count, _ = _scan_directory(data_dir)
    try:
        with tarfile.open(archive_path, "w:gz") as tar:
            for root, dirs, files in os.walk(data_dir):
                for name in dirs:
                    dir_path = Path(root) / name
                    rel = dir_path.relative_to(data_dir)
                    tar.add(dir_path, arcname=str(rel))
                for name in files:
                    file_path = Path(root) / name
                    rel = file_path.relative_to(data_dir)
                    tar.add(file_path, arcname=str(rel))
                    if progress_callback:
                        progress_callback(1)
    except Exception as e:
        if archive_path.exists():
            try:
                archive_path.unlink()
            except Exception:
                pass
        return {"status": "failed", "error": str(e), "bytes": 0,
                "files": file_count}

    try:
        size = archive_path.stat().st_size
    except OSError:
        size = 0
    return {"status": "success", "error": None, "bytes": size,
            "files": file_count}


def backup_data(data_dir: Optional[Path] = None,
                dest: Optional[Path] = None,
                cache_dir: Optional[Path] = None,
                progress_callback: Optional[Callable[[int], None]] = None) -> dict:
    """备份 data 为 ``data_cache/data-YYMMDD-NNN.tar.gz``（或指定 dest）。

    返回 ``{status, reason, error, archive, bytes, files, size}``：

    - status: ``success`` / ``failed``
    - reason: ``data_dir_missing`` / ``cache_dir_create_failed`` / ``disk_full`` /
      ``disk_check_failed`` / ``backup_failed``
    """
    data_dir = Path(data_dir) if data_dir is not None else Path("./data")
    base = {
        "error": None, "archive": None, "bytes": 0, "files": 0, "size": 0,
    }
    if not data_dir.exists():
        return {"status": "failed", "reason": "data_dir_missing", **base}

    cache_dir = Path(cache_dir) if cache_dir is not None else _get_data_cache_dir()
    target_dir = cache_dir if dest is None else Path(dest).parent
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return {"status": "failed", "reason": "cache_dir_create_failed",
                "error": str(e), **{k: v for k, v in base.items() if k != "error"}}

    file_count, total_size = _scan_directory(data_dir)
    try:
        usage = shutil.disk_usage(target_dir)
        if usage.free < int(total_size * 1.1) + 1024 * 1024:
            return {"status": "failed", "reason": "disk_full",
                    **base, "files": file_count, "size": total_size}
    except Exception as e:
        return {"status": "failed", "reason": "disk_check_failed",
                "error": str(e), **{k: v for k, v in base.items() if k != "error"},
                "files": file_count, "size": total_size}

    if dest is not None:
        archive_path = Path(dest)
        archive_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        date_str = datetime.now().strftime("%y%m%d")
        archive_path = _get_next_backup_path(cache_dir, date_str)

    result = create_backup_archive(data_dir, archive_path,
                                   progress_callback=progress_callback)
    if result["status"] != "success":
        return {"status": "failed", "reason": "backup_failed",
                "error": result["error"], "archive": None, "bytes": 0,
                "files": file_count, "size": total_size}

    return {"status": "success", "reason": None, "error": None,
            "archive": str(archive_path), "bytes": result["bytes"],
            "files": file_count, "size": total_size}


def restore_data_check(archive: Path, data_dir: Optional[Path] = None) -> dict:
    """恢复前置检查：归档有效性、成员统计、磁盘空间。供 TUI 在进度条前展示。

    返回 ``{status, reason, error, data_dir, total_files, total_size, free}``。
    """
    archive = Path(archive)
    data_dir = Path(data_dir) if data_dir is not None else Path("./data")
    base = {"data_dir": str(data_dir), "total_files": 0, "total_size": 0,
            "error": None, "free": None}
    if not _is_valid_archive(archive):
        return {"status": "failed", "reason": "invalid_archive", **base}

    data_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            total_files, total_size = _archive_member_stats(tar)
    except Exception as e:
        return {"status": "failed", "reason": "tar_open_failed",
                "error": str(e), **base}

    try:
        usage = shutil.disk_usage(data_dir)
        if usage.free < int(total_size * 1.1) + 1024 * 1024:
            return {"status": "failed", "reason": "disk_full", **base,
                    "total_files": total_files, "total_size": total_size,
                    "free": usage.free}
    except Exception as e:
        return {"status": "failed", "reason": "disk_check_failed",
                "error": str(e), **base,
                "total_files": total_files, "total_size": total_size}

    return {"status": "success", "reason": None, **base,
            "total_files": total_files, "total_size": total_size}


def restore_extract(archive: Path,
                    data_dir: Optional[Path] = None,
                    progress_callback: Optional[Callable[[int], None]] = None) -> dict:
    """恢复第一段：现有 data 移入临时区 → 解压归档。

    返回 ``{status, reason, errors, trash_dir, total_files}``：

    - ``move_to_trash`` 失败已回滚，``trash_dir`` 为 None；
    - 解压段的错误累积在 ``errors``（后续 ``restore_finalize`` 统一判定回滚）。
    """
    archive = Path(archive)
    data_dir = Path(data_dir) if data_dir is not None else Path("./data")
    data_dir.mkdir(parents=True, exist_ok=True)

    try:
        with tarfile.open(archive, "r:gz") as tar:
            total_files, _total_size = _archive_member_stats(tar)
    except Exception as e:
        return {"status": "failed", "reason": "tar_open_failed", "error": str(e),
                "errors": [], "trash_dir": None, "total_files": 0}

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    trash_dir = data_dir.parent / f".data_restore_trash_{timestamp}"
    moved, move_errors = _move_items_to_trash(data_dir, trash_dir)
    if move_errors:
        _restore_from_trash(trash_dir, data_dir)
        return {"status": "failed", "reason": "move_to_trash", "error": None,
                "errors": move_errors[:20], "trash_dir": None,
                "total_files": total_files}

    errors: List[str] = []
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            # Check if archive members are prefixed with 'data/'
            # This handles archives created with 'tar czf backup.tar.gz data/'
            has_data_prefix = False
            if members:
                has_data_prefix = all(m.name == 'data' or m.name.startswith('data/')
                                      for m in members)

            extract_path = data_dir.parent if has_data_prefix else data_dir

            for member in members:
                if not _is_safe_member(member):
                    errors.append(f"{member.name}: unsafe_path")
                    continue
                if member.isdir():
                    target_dir = extract_path / member.name
                    target_dir.mkdir(parents=True, exist_ok=True)
                else:
                    tar.extract(member, extract_path)
                    if member.isfile():
                        if progress_callback:
                            progress_callback(1)
    except Exception as e:
        errors.append(str(e))

    return {"status": "success", "reason": None, "error": None,
            "errors": errors, "trash_dir": trash_dir,
            "total_files": total_files}


def migrate_nested_data(data_dir: Path) -> Tuple[Dict[str, Any], Optional[BaseException]]:
    """完整性检查：自动修复嵌套的 data 目录（DataMigrator）。

    返回 ``(migration_report, exc)``；``exc`` 非 None 表示迁移抛错，此时
    report 不可信（调用方按 tui 原行为视为 ``{}``）。
    """
    try:
        from donkeycar.management.data_migrator import DataMigrator
        return DataMigrator().flatten_nested_data(Path(data_dir)), None
    except Exception as e:
        return {"errors": [str(e)]}, e


def restore_finalize(data_dir: Path, trash_dir: Optional[Path],
                     errors: List[str], total_files: int,
                     migration_report: Dict[str, Any]) -> dict:
    """恢复收尾：完整性判定，失败回滚、成功清理临时区。

    判定与 tui 原实现一致：``errors`` 非空或（归档有文件但恢复后为空）→ 回滚。
    """
    data_dir = Path(data_dir)
    restored_files, _ = _scan_directory(data_dir)
    migrated_files = migration_report.get("moved_files", 0)
    migration_errors = migration_report.get("errors")
    if errors or (total_files > 0 and restored_files == 0):
        if trash_dir is not None:
            _restore_from_trash(Path(trash_dir), data_dir)
        return {"status": "failed", "reason": "restore_failed", "error": None,
                "errors": list(errors)[:20], "restored_files": restored_files,
                "migrated_files": migrated_files,
                "migration_errors": migration_errors}

    if trash_dir is not None:
        try:
            shutil.rmtree(trash_dir, ignore_errors=True)
        except Exception:
            pass

    return {"status": "success", "reason": None, "error": None, "errors": [],
            "restored_files": restored_files, "migrated_files": migrated_files,
            "migration_errors": migration_errors}


def restore_archive(archive: Path,
                    data_dir: Optional[Path] = None,
                    progress_callback: Optional[Callable[[int], None]] = None) -> dict:
    """恢复核心（一站式）：``restore_extract`` + ``migrate_nested_data`` +
    ``restore_finalize``。调用前请先过 ``restore_data_check``。
    """
    data_dir = Path(data_dir) if data_dir is not None else Path("./data")
    extracted = restore_extract(archive, data_dir,
                                progress_callback=progress_callback)
    if extracted["status"] != "success":
        return {"status": "failed", "reason": extracted["reason"],
                "error": extracted.get("error"), "errors": extracted["errors"],
                "restored_files": 0, "migrated_files": 0,
                "migration_errors": None}
    report, exc = migrate_nested_data(data_dir)
    errors = list(extracted["errors"])
    if exc is not None:
        errors.append(f"Data migration failed: {exc}")
        report = {}
    return restore_finalize(data_dir, extracted["trash_dir"], errors,
                            extracted["total_files"], report)


def restore_data(archive: Path,
                 data_dir: Optional[Path] = None,
                 progress_callback: Optional[Callable[[int], None]] = None) -> dict:
    """一站式恢复：``restore_data_check`` + ``restore_archive``。bridge 用。"""
    check = restore_data_check(archive, data_dir)
    if check["status"] != "success":
        return {"status": "failed", "reason": check["reason"],
                "error": check.get("error"), "errors": [],
                "restored_files": 0, "migrated_files": 0,
                "migration_errors": None,
                "total_files": check.get("total_files", 0),
                "total_size": check.get("total_size", 0)}
    result = restore_archive(archive, data_dir,
                             progress_callback=progress_callback)
    result.setdefault("total_files", check.get("total_files", 0))
    result.setdefault("total_size", check.get("total_size", 0))
    return result


def list_backups(cache_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """备份归档列表（bridge 协议形状）：``[{"path","bytes","mtime"}]``。"""
    cache_dir = Path(cache_dir) if cache_dir is not None else _get_data_cache_dir()
    archives = []
    for item in _list_backup_archives(cache_dir):
        path = item["path"]
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0
        archives.append({
            "path": str(path),
            "bytes": item["size"],
            "mtime": mtime,
        })
    return archives
