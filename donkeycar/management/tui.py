#!/usr/bin/env python3
"""
Donkey Car 交互式管理终端 (DonkeyUI)
基于 rich 和 prompt_toolkit 构建
"""
import sys
import os
import json
import signal
import subprocess
import time
import threading
import queue
import shutil
import getpass
import tarfile
import tempfile
import re
import socket
import webbrowser
from donkeycar.management.data_migrator import DataMigrator
from datetime import datetime
from typing import List, Dict, Any, Optional, Callable, Tuple
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.prompt import Prompt, Confirm, IntPrompt
from rich.align import Align
from rich import box
from rich.markdown import Markdown
from rich.progress import Progress, BarColumn, TextColumn, TimeElapsedColumn, TimeRemainingColumn

try:
    from donkeycar.management.rc_file_handler import rc_handler
except Exception:
    rc_handler = None

from donkeycar.launcher.dc_discovery import find_drifter_console
from donkeycar.webui_instance import (
    find_live_instance,
    write_drive_pids,
    remove_drive_pid_file,
    sweep_orphan_processes,
    select_car_python,
    open_url_best_effort,
)
from donkeycar.deployment import collect_deployment_warnings


def _lan_host():
    """探测本机局域网 IP（UDP connect 无真实流量）；失败或仅回环时返回 localhost。

    供 Drive 页面地址使用：在 DC/SSH 等远程终端里，localhost 打不开、
    用户需要可点击的局域网地址。
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.0.8", 1027))
            ip = s.getsockname()[0]
        finally:
            s.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "localhost"

def _drive_api_token():
    """读取 Web 后端访问令牌：DRIVE_API_TOKEN 环境变量 > ~/.donkeycar/drive_api.token。

    与车端 DriveApiBridge.load_api_token、后端 auth.load_or_create_token 同源。
    后端绑 0.0.0.0 时非回环访问必须带令牌（main.py auth_middleware），
    局域网 Drive 页 URL 需要拼上 ?token= 才能过鉴权门；取不到返回 ""——
    仅回环/未配令牌时保持原样即可。
    """
    token = os.environ.get("DRIVE_API_TOKEN", "").strip()
    if token:
        return token
    try:
        return (Path.home() / ".donkeycar" / "drive_api.token").read_text(
            encoding="utf-8").strip()
    except OSError:
        return ""

def _drive_page_url(host, frontend_port):
    """拼 Drive 页面 URL：有令牌时 ?token= 放 # 之前（查询串发给服务器过鉴权门，
    后端种 Cookie 后 302 回干净 URL，HashRouter 深链不丢）；无令牌保持原样。"""
    token = _drive_api_token()
    if token:
        return f"http://{host}:{frontend_port}/?token={token}#/drive"
    return f"http://{host}:{frontend_port}/#/drive"

# 初始化 Console
console = Console()

# -----------------------------------------------------------------------------
# 历史记录管理
# -----------------------------------------------------------------------------
class HistoryManager:
    def __init__(self, history_file: str = ".donkey_history"):
        self.history_file = Path(history_file)
        self.history = self._load()

    def _load(self) -> Dict[str, Any]:
        if self.history_file.exists():
            try:
                with open(self.history_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def save(self):
        try:
            with open(self.history_file, "w", encoding="utf-8") as f:
                json.dump(self.history, f, indent=2, ensure_ascii=False)
        except Exception as e:
            console.print(f"[red]保存历史记录失败: {e}[/red]")

    def get_last_params(self, command_name: str) -> Dict[str, Any]:
        return self.history.get("commands", {}).get(command_name, {})

    def update_last_params(self, command_name: str, params: Dict[str, Any]):
        if "commands" not in self.history:
            self.history["commands"] = {}
        self.history["commands"][command_name] = params
        self.save()

    def add_command_log(self, command_str: str):
        if "log" not in self.history:
            self.history["log"] = []
        self.history["log"].append({
            "timestamp": datetime.now().isoformat(),
            "command": command_str
        })
        # 保持最近 50 条
        if len(self.history["log"]) > 50:
            self.history["log"] = self.history["log"][-50:]
        self.save()

    def add_action_log(self, action: str, result: str, detail: Optional[Dict[str, Any]] = None):
        if "actions" not in self.history:
            self.history["actions"] = []
        entry = {
            "timestamp": datetime.now().isoformat(),
            "action": action,
            "user": getpass.getuser(),
            "result": result
        }
        if detail:
            entry["detail"] = detail
        self.history["actions"].append(entry)
        if len(self.history["actions"]) > 50:
            self.history["actions"] = self.history["actions"][-50:]
        self.save()

# -----------------------------------------------------------------------------
# 辅助函数
# -----------------------------------------------------------------------------
def is_valid_mycar_folder():
    """检查当前目录是否为可用的 mycar 项目（缺 myconfig.py 时现场补齐）"""
    cwd = Path.cwd()
    return _is_valid_project_dir(cwd) and _ensure_myconfig(cwd)


def _is_valid_project_dir(project_path: Path) -> bool:
    """目录是否像 mycar 项目：有 manage.py + （config.py 或 myconfig.py）。

    myconfig.py 只是用户覆盖项，缺失不再直接判整个目录无效——交给
    _ensure_myconfig() 现场从模板补齐（曾因误删 myconfig.py 把 Drive 卡在
    「请输入项目路径」流程）。
    """
    if not (project_path / "manage.py").exists():
        return False
    return ((project_path / "config.py").exists()
            or (project_path / "myconfig.py").exists())


def _ensure_myconfig(project_path: Path) -> bool:
    """确保项目里有 myconfig.py；缺则按 createcar 口径从模板生成。"""
    if (project_path / "myconfig.py").exists():
        return True
    if not (project_path / "manage.py").exists():
        return False
    try:
        from donkeycar.management.base import write_myconfig_from_template
        write_myconfig_from_template(str(project_path))
        console.print(
            f"[yellow]未找到 myconfig.py，已从模板生成: "
            f"{project_path / 'myconfig.py'}[/yellow]")
        return True
    except Exception as e:
        console.print(f"[red]生成 myconfig.py 失败: {e}[/red]")
        return False


def _find_valid_projects(base_dir: Optional[Path] = None) -> List[Path]:
    """扫描项目根目录下一层有效的 mycar 项目。"""
    project_root = base_dir or Path(os.path.expanduser("~/projects"))
    if not project_root.exists():
        return []

    valid_projects = []
    for item in project_root.iterdir():
        if item.is_dir() and _is_valid_project_dir(item):
            valid_projects.append(item)
    return sorted(valid_projects)


def _get_last_project_path() -> Optional[Path]:
    """读取上一次打开的有效项目路径。"""
    if rc_handler is None:
        return None
    last_project = rc_handler.data.get("last_project_path")
    if not last_project:
        return None

    project_path = Path(os.path.expanduser(str(last_project)))
    if _is_valid_project_dir(project_path):
        return project_path
    return None


def _save_last_project_path(project_path: Path):
    """持久化上一次打开的项目路径。"""
    if rc_handler is None:
        return
    rc_handler.data["last_project_path"] = str(project_path)
    try:
        rc_handler.write_file()
    except Exception as e:
        console.print(f"[yellow]保存上次项目失败: {e}[/yellow]")


def _change_to_project(project_path: Path, title: str) -> bool:
    try:
        os.chdir(project_path)
        _ensure_myconfig(project_path)  # 缺 myconfig.py 时补模板，避免后续命令判无效
        _save_last_project_path(project_path)
        console.print(Panel(f"[bold green]✓ 已切换工作目录至: {project_path}[/bold green]", title=title))
        return True
    except Exception as e:
        console.print(f"[red]切换目录失败: {e}[/red]")
        return False


def _resolve_project_input(raw: str) -> Optional[Path]:
    """把用户输入的路径解析为有效 mycar 项目目录；无效时打印原因并返回 None。"""
    candidate = Path(os.path.expanduser(raw.strip()))
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    candidate = candidate.resolve()
    if _is_valid_project_dir(candidate):
        return candidate
    console.print(
        f"[red]不是有效的 mycar 项目（需同时包含 manage.py 和 myconfig.py）: {candidate}[/red]")
    return None


def _prompt_project_path() -> Optional[Path]:
    """手动输入 mycar 项目路径（项目不在默认扫描目录 ~/projects 下时的兜底入口）。"""
    console.print(
        "[dim]可直接输入 mycar 项目目录路径（相对/绝对路径均可，支持 ~），输入 '0' 取消。[/dim]")
    while True:
        raw = Prompt.ask("请输入项目路径", default="0").strip()
        if raw == "0" or not raw:
            return None
        selected = _resolve_project_input(raw)
        if selected is not None:
            return selected


def _choose_project(projects: List[Path]) -> Optional[Path]:
    console.print("[bold]发现多个有效项目:[/bold]")
    for idx, project_path in enumerate(projects, 1):
        console.print(f"{idx}. {project_path.name}")
    console.print(
        "\n[dim]提示: 输入编号选择项目，也可直接粘贴其他目录的项目路径，输入 '0' 取消[/dim]")

    while True:
        choice = Prompt.ask("请输入编号或项目路径", default="0").strip()
        if choice == "0":
            return None
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(projects):
                return projects[idx - 1]
        else:
            selected = _resolve_project_input(choice)
            if selected is not None:
                return selected
        console.print("[red]无效的选择，请重新输入[/red]")


def _auto_open_project(base_dir: Optional[Path] = None) -> bool:
    """启动 TUI 前自动打开已有项目。"""
    current_dir = Path.cwd()
    if _is_valid_project_dir(current_dir):
        _save_last_project_path(current_dir)
        return True

    last_project = _get_last_project_path()
    if last_project is not None:
        return _change_to_project(last_project, "自动恢复项目")

    projects = _find_valid_projects(base_dir)
    if not projects:
        console.print("[yellow]未找到已有 DonkeyCar 项目，已保留当前目录。[/yellow]")
        return False
    if len(projects) == 1:
        return _change_to_project(projects[0], "自动打开项目")

    selected_project = _choose_project(projects)
    if selected_project is None:
        return False
    return _change_to_project(selected_project, "项目切换成功")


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

def _delete_directory_contents(trash_dir: Path, progress_callback: Callable[[int], None]) -> List[str]:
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


def _get_bundled_web_ui_path() -> Optional[Path]:
    """获取随源码仓库提供的 Web UI 目录。"""
    web_ui_path = Path(__file__).resolve().parents[2] / "web_ui"
    if (web_ui_path / "frontend").is_dir() and (web_ui_path / "backend").is_dir():
        return web_ui_path
    return None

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

def _is_safe_member(member: tarfile.TarInfo, extract_path: Optional[Path] = None) -> bool:
    if not (member.isfile() or member.isdir()):
        return False
    member_path = Path(member.name)
    if member_path.is_absolute():
        return False
    if ".." in member_path.parts:
        return False
    if extract_path is not None:
        root = extract_path.resolve()
        target = (root / member_path).resolve()
        if target != root and root not in target.parents:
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


def _restore_terminal():
    """强制恢复终端回显和规范模式，防止子进程或信号中断导致终端状态丢失。"""
    if sys.platform == "win32":
        return
    try:
        import termios
        fd = sys.stdin.fileno()
        attr = termios.tcgetattr(fd)
        attr[3] |= termios.ECHO | termios.ICANON
        termios.tcsetattr(fd, termios.TCSAFLUSH, attr)
    except Exception:
        pass


# -----------------------------------------------------------------------------
# 命令定义基类
# -----------------------------------------------------------------------------
class CommandOption:
    def __init__(self, name: str, prompt_text: str, default: Any = None, required: bool = True, 
                 validator: Callable[[str], bool] = None, help_text: str = ""):
        self.name = name
        self.prompt_text = prompt_text
        self.default = default
        self.required = required
        self.validator = validator
        self.help_text = help_text

class DonkeyCommand:
    def __init__(self, name: str, description: str, category: str, is_favorite: bool = False, requires_mycar_folder: bool = True):
        self.name = name
        self.description = description
        self.category = category
        self.is_favorite = is_favorite
        self.requires_mycar_folder = requires_mycar_folder
        self.options: List[CommandOption] = []
        self.history_mgr = HistoryManager()

    def get_command_line(self, params: Dict[str, Any]) -> List[str]:
        raise NotImplementedError

    def on_success(self, params: Dict[str, Any]):
        """命令执行成功后的回调"""
        pass

    def execute(self):
        try:
            console.clear()
            console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))
            
            # 检查是否需要有效的 mycar 目录
            if self.requires_mycar_folder and not is_valid_mycar_folder():
                console.print(Panel(
                    "[bold red]错误：当前目录不是有效的 mycar 项目文件夹！[/bold red]\n\n"
                    "缺少关键文件：manage.py 或 myconfig.py\n"
                    "请先执行 [bold yellow]createcar[/bold yellow] 命令创建新的车辆项目。",
                    title="环境检查失败",
                    border_style="red"
                ))
                Prompt.ask("按回车键返回菜单...")
                return

            last_params = self.history_mgr.get_last_params(self.name)
            current_params = {}

            # 1. 收集参数
            for opt in self.options:
                default_val = last_params.get(opt.name, opt.default)
                prompt_text = f"{opt.prompt_text}"
                if opt.help_text:
                    console.print(f"[dim]{opt.help_text}[/dim]")
            
                while True:
                    val = Prompt.ask(prompt_text, default=str(default_val) if default_val is not None else None)
                    if not val and opt.required and default_val is None:
                        console.print("[red]此项为必填项[/red]")
                        continue
                
                    if opt.validator and val:
                        if not opt.validator(val):
                            console.print(f"[red]输入无效，请重新输入[/red]")
                            continue
                
                    current_params[opt.name] = val
                    break

            # 2. 生成预览
            cmd_list = self.get_command_line(current_params)
            cmd_str = " ".join(cmd_list)
        
            console.print("\n[bold yellow]命令预览:[/bold yellow]")
            console.print(Panel(f"[green]{cmd_str}[/green]", title="Shell Command"))

            # 3. 确认执行
            console.print("([green]y[/green]:执行 [red]n[/red]:取消 [orange1]c[/orange1]:复制命令)")
            action = Prompt.ask(
                "请选择操作", 
                choices=["y", "n", "c", "copy"], 
                default="y",
                show_choices=False
            )

            if action == "copy":
                import pyperclip
                try:
                    pyperclip.copy(cmd_str)
                    console.print("[green]✓ 命令已复制到剪贴板[/green]")
                except ImportError:
                    console.print("[red]✗ 未安装 pyperclip，无法复制。请手动复制上方命令。[/red]")
                Prompt.ask("按回车键返回...")
                return

            if action != "y":
                console.print("[yellow]操作已取消[/yellow]")
                time.sleep(1)
                return

            # 4. 执行并记录
            self.history_mgr.update_last_params(self.name, current_params)
            self.history_mgr.add_command_log(cmd_str)
        
            console.print(f"\n[bold cyan]>> [{datetime.now().strftime('%H:%M:%S')}] 开始执行...[/bold cyan]")
            try:
                # 让子进程继承真实终端 stdio，避免 Rich/TUI 的包装流缺少 fileno。
                process = subprocess.Popen(cmd_list)
                process.wait()
            
                if process.returncode == 0:
                    console.print(f"\n[bold green]✓ 执行成功 (Exit Code: 0)[/bold green]")
                    self.on_success(current_params)
                else:
                    console.print(f"\n[bold red]✗ 执行失败 (Exit Code: {process.returncode})[/bold red]")
                    console.print(f"[dim]请检查上方错误日志[/dim]")

            except KeyboardInterrupt:
                console.print("\n[yellow]操作已被用户中断[/yellow]")
            except Exception as e:
                console.print(f"\n[bold red]✗ 发生异常: {e}[/bold red]")
        
            Prompt.ask("\n按回车键返回菜单...")
        finally:
            _restore_terminal()

# -----------------------------------------------------------------------------
# 具体命令实现
# -----------------------------------------------------------------------------

class CreateCarCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Create Car", "创建新的 DonkeyCar 项目", "管理", is_favorite=False, requires_mycar_folder=False)
        self.options = [
            CommandOption("folder", "项目名称", default="mycar", help_text="将在 ~/projects/ 下创建此目录"),
            CommandOption("template", "模板名称", default=None, required=False, help_text="可选模板: basic, square 等 (留空使用默认)"),
            CommandOption("overwrite", "是否覆盖", default="n", validator=lambda x: x.lower() in ['y', 'n'], help_text="如果目录存在是否覆盖 (y/n)")
        ]

    def on_success(self, params):
        base_dir = os.path.expanduser("~/projects")
        full_path = os.path.join(base_dir, params["folder"])
        
        if os.path.exists(full_path):
            try:
                os.chdir(full_path)
                console.print(Panel(f"[bold green]✓ 已切换工作目录至: {full_path}[/bold green]\n"
                                    f"[dim]现在您可以直接运行 train 或 drive 命令了[/dim]",
                                    title="环境自动配置"))
            except Exception as e:
                console.print(f"[red]切换目录失败: {e}[/red]")
        else:
            console.print(f"[yellow]警告: 目录 {full_path} 不存在，无法切换[/yellow]")

    def get_command_line(self, params):
        base_dir = os.path.expanduser("~/projects")
        full_path = os.path.join(base_dir, params["folder"])
        cmd = ["donkey", "createcar", "--path", full_path]
        if params.get("template"):
            cmd.extend(["--template", params["template"]])
        if params.get("overwrite", "").lower() == 'y':
            cmd.append("--overwrite")
        return cmd

class OpenProjectCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Open", "打开已有 DonkeyCar 项目", "管理", is_favorite=False, requires_mycar_folder=False)
        self.options = [] # No options needed, we'll ask interactively

    def execute(self):
        console.clear()
        console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))

        base_dir = Path(os.path.expanduser("~/projects"))
        valid_projects: List[Path] = []
        if base_dir.exists():
            console.print(f"[dim]正在扫描 {base_dir} 下的项目...[/dim]")
            try:
                valid_projects = _find_valid_projects(base_dir)
            except Exception as e:
                console.print(f"[red]扫描出错: {e}[/red]")

        if not valid_projects:
            # 默认扫描目录不存在或没有项目：允许手动输入任意路径下的项目
            if base_dir.exists():
                console.print(f"[yellow]在 {base_dir} 下未找到有效的 DonkeyCar 项目。[/yellow]")
            else:
                console.print(f"[yellow]默认项目根目录 {base_dir} 不存在。[/yellow]")
            selected_project = _prompt_project_path()
            if selected_project is not None:
                _change_to_project(selected_project, "项目切换成功")
        elif len(valid_projects) == 1:
            console.print(f"[dim]仅发现一个有效项目: {valid_projects[0].name}，自动打开。[/dim]")
            _change_to_project(valid_projects[0], "自动打开项目")
        else:
            selected_project = _choose_project(valid_projects)
            if selected_project is not None:
                _change_to_project(selected_project, "项目切换成功")

        Prompt.ask("按回车键返回菜单...")

    def get_command_line(self, params):
        return [] # Not used since we override execute

class ClearDataCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Clear Data", "清空当前项目 data 目录", "数据", is_favorite=False, requires_mycar_folder=True)
        self.options = []

    def execute(self):
        console.clear()
        console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))

        if self.requires_mycar_folder and not is_valid_mycar_folder():
            console.print(Panel(
                "[bold red]错误：当前目录不是有效的 mycar 项目文件夹！[/bold red]\n\n"
                "缺少关键文件：manage.py 或 myconfig.py\n"
                "请先执行 [bold yellow]createcar[/bold yellow] 命令创建新的车辆项目。",
                title="环境检查失败",
                border_style="red"
            ))
            Prompt.ask("按回车键返回菜单...")
            return

        data_dir = Path("./data")
        if not data_dir.exists():
            console.print(Panel("[yellow]未找到 data 目录，无需清空。[/yellow]", title="状态提示"))
            self.history_mgr.add_action_log("clear_data", "skipped", {"reason": "data_dir_missing"})
            Prompt.ask("按回车键返回菜单...")
            return

        file_count, total_size = _scan_directory(data_dir)
        top_level_items = [p for p in data_dir.iterdir()]
        if not top_level_items:
            console.print(Panel("[green]data 目录已为空，无需操作。[/green]", title="状态提示"))
            self.history_mgr.add_action_log("clear_data", "skipped", {"reason": "data_dir_empty"})
            Prompt.ask("按回车键返回菜单...")
            return

        console.print(Panel(
            f"[bold]即将清空目录:[/bold] {data_dir.resolve()}\n"
            f"[bold]文件数量:[/bold] {file_count}\n"
            f"[bold]总大小:[/bold] {_human_readable_size(total_size)}",
            title="操作确认",
            border_style="yellow"
        ))

        if not Confirm.ask("确认开始?", default=False):
            self.history_mgr.add_action_log("clear_data", "cancelled")
            return

        backup_path = None
        if Confirm.ask("是否创建备份（推荐）?", default=False):
            backup_dir = Path("./data_backups")
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            archive_base = backup_dir / f"data_backup_{timestamp}"
            try:
                backup_dir.mkdir(parents=True, exist_ok=True)
                console.print("[dim]正在创建备份...[/dim]")
                backup_path = shutil.make_archive(str(archive_base), "zip", root_dir=data_dir)
                console.print(f"[green]备份已创建: {backup_path}[/green]")
            except Exception as e:
                console.print(Panel(
                    f"[red]备份失败，已中止清空: {e}[/red]",
                    title="操作失败", border_style="red"
                ))
                self.history_mgr.add_action_log("clear_data", "failed", {
                    "stage": "backup", "error": str(e)
                })
                Prompt.ask("按回车键返回菜单...")
                return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        trash_dir = data_dir.parent / f".data_trash_{timestamp}"
        moved, move_errors = _move_items_to_trash(data_dir, trash_dir)

        if move_errors:
            _restore_from_trash(trash_dir, data_dir)
            console.print(Panel(
                "[red]移动数据到临时区失败，已尝试回滚。[/red]\n"
                + "\n".join(move_errors[:10]),
                title="操作失败",
                border_style="red"
            ))
            self.history_mgr.add_action_log("clear_data", "failed", {
                "stage": "move_to_trash",
                "errors": move_errors[:20]
            })
            Prompt.ask("按回车键返回菜单...")
            return

        total_files = file_count
        progress_queue: queue.Queue = queue.Queue()

        def worker():
            errors = _delete_directory_contents(trash_dir, lambda n: progress_queue.put(("progress", n)))
            progress_queue.put(("done", errors))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        errors: List[str] = []
        with Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeElapsedColumn(),
            TimeRemainingColumn()
        ) as progress:
            total = max(1, total_files)
            task_id = progress.add_task("正在清空 data...", total=total)
            while thread.is_alive() or not progress_queue.empty():
                try:
                    msg = progress_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                if msg[0] == "progress":
                    progress.advance(task_id, msg[1])
                elif msg[0] == "done":
                    errors = msg[1]
            if total_files == 0:
                progress.advance(task_id, 1)

        if not errors:
            try:
                shutil.rmtree(trash_dir, ignore_errors=False)
            except Exception as e:
                errors.append(f"{trash_dir}: {e}")

        if errors:
            restore_errors = _restore_from_trash(trash_dir, data_dir)
            detail = {
                "errors": errors[:20],
                "restore_errors": restore_errors[:20],
                "backup_path": backup_path
            }
            console.print(Panel(
                "[red]清空过程中出现错误，已尝试回滚未删除的数据。[/red]\n"
                "建议:\n"
                "- 关闭占用文件的进程后重试\n"
                "- 检查目录权限\n"
                + (f"\n- 如需完整恢复，请使用备份: {backup_path}" if backup_path else ""),
                title="部分失败",
                border_style="red"
            ))
            self.history_mgr.add_action_log("clear_data", "partial_failed", detail)
        else:
            console.print(Panel(
                "[bold green]✓ data 目录已清空[/bold green]",
                title="操作完成",
                border_style="green"
            ))
            self.history_mgr.add_action_log("clear_data", "success", {
                "files": file_count,
                "size": total_size,
                "backup_path": backup_path
            })

        Prompt.ask("按回车键返回菜单...")

class BackupDataCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Backup Data", "备份当前项目 data 目录", "数据", is_favorite=False, requires_mycar_folder=True)
        self.options = []

    def execute(self):
        console.clear()
        console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))

        if self.requires_mycar_folder and not is_valid_mycar_folder():
            console.print(Panel(
                "[bold red]错误：当前目录不是有效的 mycar 项目文件夹！[/bold red]\n\n"
                "缺少关键文件：manage.py 或 myconfig.py\n"
                "请先执行 [bold yellow]createcar[/bold yellow] 命令创建新的车辆项目。",
                title="环境检查失败",
                border_style="red"
            ))
            Prompt.ask("按回车键返回菜单...")
            return

        data_dir = Path("./data")
        if not data_dir.exists():
            console.print(Panel("[yellow]未找到 data 目录，无法备份。[/yellow]", title="状态提示"))
            self.history_mgr.add_action_log("backup_data", "failed", {"reason": "data_dir_missing"})
            Prompt.ask("按回车键返回菜单...")
            return

        cache_dir = _get_data_cache_dir()
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            console.print(Panel(f"[red]无法创建备份目录: {cache_dir}[/red]\n{e}", title="操作失败", border_style="red"))
            self.history_mgr.add_action_log("backup_data", "failed", {"reason": "cache_dir_create_failed", "error": str(e)})
            Prompt.ask("按回车键返回菜单...")
            return

        file_count, total_size = _scan_directory(data_dir)
        try:
            usage = shutil.disk_usage(cache_dir)
            if usage.free < int(total_size * 1.1) + 1024 * 1024:
                console.print(Panel(
                    "[red]备份目录可用空间不足。[/red]\n"
                    f"需要: {_human_readable_size(int(total_size * 1.1))}，可用: {_human_readable_size(usage.free)}",
                    title="空间不足",
                    border_style="red"
                ))
                self.history_mgr.add_action_log("backup_data", "failed", {"reason": "disk_full"})
                Prompt.ask("按回车键返回菜单...")
                return
        except Exception as e:
            console.print(Panel(f"[red]无法检查磁盘空间: {e}[/red]", title="操作失败", border_style="red"))
            self.history_mgr.add_action_log("backup_data", "failed", {"reason": "disk_check_failed", "error": str(e)})
            Prompt.ask("按回车键返回菜单...")
            return

        date_str = datetime.now().strftime("%y%m%d")
        archive_path = _get_next_backup_path(cache_dir, date_str)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            with Progress(
                TextColumn("{task.description}"),
                BarColumn(),
                TextColumn("{task.completed}/{task.total}"),
                TimeElapsedColumn(),
                TimeRemainingColumn()
            ) as progress:
                total = max(1, file_count)
                task_id = progress.add_task("正在备份 data...", total=total)
                with tarfile.open(archive_path, "w:gz") as tar:
                    for root, dirs, files in os.walk(data_dir):
                        for name in dirs:
                            dir_path = Path(root) / name
                            rel = dir_path.relative_to(data_dir)
                            tar.add(dir_path, arcname=str(rel), recursive=False)
                        for name in files:
                            file_path = Path(root) / name
                            rel = file_path.relative_to(data_dir)
                            tar.add(file_path, arcname=str(rel))
                            progress.advance(task_id, 1)
        except Exception as e:
            if archive_path.exists():
                try:
                    archive_path.unlink()
                except Exception:
                    pass
            console.print(Panel(f"[red]备份失败: {e}[/red]", title="操作失败", border_style="red"))
            self.history_mgr.add_action_log("backup_data", "failed", {"error": str(e)})
            Prompt.ask("按回车键返回菜单...")
            return

        console.print(Panel(
            f"[bold green]✓ 备份完成[/bold green]\n"
            f"文件: {archive_path.name}\n"
            f"时间: {timestamp}",
            title="操作完成",
            border_style="green"
        ))
        self.history_mgr.add_action_log("backup_data", "success", {
            "file": archive_path.name,
            "size": total_size,
            "timestamp": timestamp
        })
        Prompt.ask("按回车键返回菜单...")

class RestoreDataCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Restore Data", "从备份恢复 data 目录", "数据", is_favorite=False, requires_mycar_folder=True)
        self.options = []

    def execute(self):
        console.clear()
        console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))

        if self.requires_mycar_folder and not is_valid_mycar_folder():
            console.print(Panel(
                "[bold red]错误：当前目录不是有效的 mycar 项目文件夹！[/bold red]\n\n"
                "缺少关键文件：manage.py 或 myconfig.py\n"
                "请先执行 [bold yellow]createcar[/bold yellow] 命令创建新的车辆项目。",
                title="环境检查失败",
                border_style="red"
            ))
            Prompt.ask("按回车键返回菜单...")
            return

        cache_dir = _get_data_cache_dir()
        if not cache_dir.exists() or not cache_dir.is_dir():
            console.print(Panel(f"[yellow]备份目录不存在或无效: {cache_dir}[/yellow]", title="状态提示"))
            self.history_mgr.add_action_log("restore_data", "failed", {"reason": "cache_dir_missing_or_invalid"})
            Prompt.ask("按回车键返回菜单...")
            return

        backups = _list_backup_archives(cache_dir)
        if not backups:
            console.print(Panel("[yellow]未找到符合规范的备份文件。[/yellow]", title="状态提示"))
            self.history_mgr.add_action_log("restore_data", "failed", {"reason": "no_backups"})
            Prompt.ask("按回车键返回菜单...")
            return

        table = Table(box=box.ROUNDED, show_header=True, header_style="bold magenta")
        table.add_column("No.", style="cyan", width=4, justify="right")
        table.add_column("文件名", style="green", width=28)
        table.add_column("备份日期", style="yellow", width=10)
        table.add_column("大小", style="dim", width=12)
        for idx, item in enumerate(backups, 1):
            table.add_row(str(idx), item["path"].name, item["date"], _human_readable_size(item["size"]))
        console.print(table)
        console.print("[dim]提示: 输入编号选择备份，输入 '0' 取消[/dim]")

        selected = None
        while True:
            choice = Prompt.ask("请输入编号", default="0")
            if choice == "0":
                self.history_mgr.add_action_log("restore_data", "cancelled")
                return
            if choice.isdigit():
                idx = int(choice)
                if 1 <= idx <= len(backups):
                    selected = backups[idx - 1]["path"]
                    break
            console.print("[red]无效的选择，请重新输入[/red]")

        # 验证文件格式和完整性
        if not _is_valid_archive(selected):
            console.print(Panel(
                f"[red]文件校验失败: {selected.name}[/red]\n"
                "该文件不是有效的 gzip 压缩 tar 归档，或已损坏。",
                title="错误",
                border_style="red"
            ))
            self.history_mgr.add_action_log("restore_data", "failed", {"reason": "invalid_archive", "file": selected.name})
            Prompt.ask("按回车键返回菜单...")
            return

        if not Confirm.ask(f"确认从 {selected.name} 恢复?", default=False):
            self.history_mgr.add_action_log("restore_data", "cancelled")
            return

        data_dir = Path("./data")
        data_dir.mkdir(parents=True, exist_ok=True)

        try:
            with tarfile.open(selected, "r:gz") as tar:
                total_files, total_size = _archive_member_stats(tar)
        except Exception as e:
            console.print(Panel(f"[red]无法读取备份文件: {e}[/red]", title="操作失败", border_style="red"))
            self.history_mgr.add_action_log("restore_data", "failed", {"reason": "tar_open_failed", "error": str(e)})
            Prompt.ask("按回车键返回菜单...")
            return

        try:
            usage = shutil.disk_usage(data_dir)
            if usage.free < int(total_size * 1.1) + 1024 * 1024:
                console.print(Panel(
                    "[red]当前磁盘空间不足以恢复备份。[/red]\n"
                    f"需要: {_human_readable_size(int(total_size * 1.1))}，可用: {_human_readable_size(usage.free)}",
                    title="空间不足",
                    border_style="red"
                ))
                self.history_mgr.add_action_log("restore_data", "failed", {"reason": "disk_full"})
                Prompt.ask("按回车键返回菜单...")
                return
        except Exception as e:
            console.print(Panel(f"[red]无法检查磁盘空间: {e}[/red]", title="操作失败", border_style="red"))
            self.history_mgr.add_action_log("restore_data", "failed", {"reason": "disk_check_failed", "error": str(e)})
            Prompt.ask("按回车键返回菜单...")
            return

        # 先在独立 staging 解压；失败只删 staging，原 data 完全不动。
        staging_root = Path(tempfile.mkdtemp(
            prefix=".data_restore_staging_", dir=str(data_dir.parent)))
        errors: List[str] = []
        progress_queue: queue.Queue = queue.Queue()
        staged_data = {"path": None}

        def worker():
            try:
                with tarfile.open(selected, "r:gz") as tar:
                    members = tar.getmembers()
                    has_data_prefix = bool(members) and all(
                        m.name == 'data' or m.name.startswith('data/')
                        for m in members)
                    extract_path = staging_root
                    staged_data["path"] = (
                        staging_root / "data" if has_data_prefix else staging_root)
                    for member in members:
                        if not _is_safe_member(member, extract_path):
                            errors.append(f"{member.name}: unsafe_path")
                            continue
                        if member.isdir():
                            target_dir = extract_path / member.name
                            target_dir.mkdir(parents=True, exist_ok=True)
                        else:
                            tar.extract(member, extract_path)
                            if member.isfile():
                                progress_queue.put(("progress", 1))
                if staged_data["path"] is None or not staged_data["path"].is_dir():
                    errors.append("归档内没有可恢复的 data 目录")
            except Exception as e:
                errors.append(str(e))
            progress_queue.put(("done", None))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        with Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeElapsedColumn(),
            TimeRemainingColumn()
        ) as progress:
            total = max(1, total_files)
            task_id = progress.add_task("正在恢复 data...", total=total)
            while thread.is_alive() or not progress_queue.empty():
                try:
                    msg = progress_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                if msg[0] == "progress":
                    progress.advance(task_id, msg[1])
                elif msg[0] == "done":
                    break
            if total_files == 0:
                progress.advance(task_id, 1)

        # 完整性检查在 staging 内完成；通过后才移走旧 data。
        migrator = DataMigrator()
        migration_report = {}
        staged_path = staged_data["path"]
        if not errors and staged_path is not None:
            try:
                with console.status("[bold green]正在检查数据完整性并整理目录..."):
                    migration_report = migrator.flatten_nested_data(staged_path)

                if migration_report.get("moved_files", 0) > 0:
                    console.print(f"[yellow]提示: 检测到嵌套的 data 目录，已自动迁移 {migration_report.get('moved_files')} 个文件[/yellow]")
                    if migration_report.get("errors"):
                        console.print(f"[red]迁移警告: {migration_report.get('errors')}[/red]")
            except Exception as e:
                errors.append(f"Data migration failed: {e}")
                console.print(f"[red]数据完整性检查失败: {e}[/red]")

        restored_files = _scan_directory(staged_path)[0] if staged_path and staged_path.is_dir() else 0
        if errors or (total_files > 0 and restored_files == 0):
            shutil.rmtree(staging_root, ignore_errors=True)
            console.print(Panel(
                "[red]恢复过程中出现错误，原数据未修改。[/red]"
                "建议:\n"
                "- 检查备份文件是否损坏\n"
                "- 检查目录权限\n"
                + (f"- 迁移错误: {migration_report.get('errors')}" if migration_report.get("errors") else ""),
                title="恢复失败",
                border_style="red"
            ))
            self.history_mgr.add_action_log("restore_data", "failed", {
                "errors": errors[:20],
                "restored_files": restored_files,
                "migration_errors": migration_report.get("errors")
            })
            Prompt.ask("按回车键返回菜单...")
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        trash_dir = data_dir.parent / f".data_restore_trash_{timestamp}"
        moved, move_errors = _move_items_to_trash(data_dir, trash_dir)
        if move_errors:
            _restore_from_trash(trash_dir, data_dir)
            shutil.rmtree(staging_root, ignore_errors=True)
            console.print(Panel(
                "[red]移动现有 data 到临时区失败，已尝试回滚。[/red]"
                + "\n".join(move_errors[:10]),
                title="操作失败",
                border_style="red"
            ))
            self.history_mgr.add_action_log("restore_data", "failed", {
                "stage": "move_to_trash",
                "errors": move_errors[:20]
            })
            Prompt.ask("按回车键返回菜单...")
            return

        try:
            for item in staged_path.iterdir():
                shutil.move(str(item), str(data_dir / item.name))
            shutil.rmtree(trash_dir, ignore_errors=True)
        except Exception as e:
            # 清掉半成品再恢复旧数据，避免旧目录被嵌进新目录。
            for item in list(data_dir.iterdir()):
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    item.unlink(missing_ok=True)
            _restore_from_trash(trash_dir, data_dir)
            errors.append(str(e))
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)

        if errors:
            console.print(Panel(
                "[red]替换 data 失败，已尝试回滚。[/red]\n" + "\n".join(errors[:10]),
                title="恢复失败",
                border_style="red"
            ))
            self.history_mgr.add_action_log("restore_data", "failed", {
                "errors": errors[:20],
                "restored_files": restored_files,
                "migration_errors": migration_report.get("errors")
            })
            Prompt.ask("按回车键返回菜单...")
            return

        success_msg = f"[bold green]✓ 恢复完成[/bold green]\n文件数量: {restored_files}"
        if migration_report.get("moved_files", 0) > 0:
            success_msg += f"\n[dim]自动修复嵌套目录，迁移文件: {migration_report.get('moved_files')}[/dim]"

        console.print(Panel(
            success_msg,
            title="操作完成",
            border_style="green"
        ))
        self.history_mgr.add_action_log("restore_data", "success", {
            "backup": selected.name,
            "files": restored_files,
            "migrated_files": migration_report.get("moved_files", 0)
        })

        Prompt.ask("按回车键返回菜单...")

from donkeycar.management.train_online import OnlineTrainer
from donkeycar.management.train_local import run_local_train

class TrainLocalCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Train Local", "本地训练", "训练", is_favorite=True, requires_mycar_folder=True)
        self.options = [
            CommandOption("tub", "数据目录 (Tub)", default="./data", help_text="包含训练数据的目录"),
            CommandOption("model", "模型输出路径", default=self._get_next_model_name(), help_text="训练后的模型保存路径 (自动递增)"),
            CommandOption("type", "模型类型", default="linear", help_text="可选: linear, categorical, rnn, imu, behavior, localizer, 3d"),
            CommandOption("transfer", "迁移学习模型", default=None, required=False, help_text="基础模型路径 (可选)")
        ]

    def _get_next_model_name(self, base_name="pilot"):
        """
        生成下一个自动递增的模型名称。
        默认名称: ./models/pilot_1
        如果存在，则递增为 pilot_2, pilot_3 ...
        """
        models_dir = Path("./models")
        if not models_dir.exists():
            return f"./models/{base_name}_1"

        import re
        
        # 匹配 pilot_N 目录及 pilot_N.<任意模型扩展名>（.h5/.keras/.ckpt/.onnx…）
        pattern = re.compile(rf"^{re.escape(base_name)}_(\d+)(?:\..+)?$")
        
        max_idx = 0
        for f in models_dir.glob("*"):
            if f.name.startswith('.'):
                continue
            match = pattern.match(f.name)
            if match:
                idx = int(match.group(1))
                if idx > max_idx:
                    max_idx = idx
        
        next_idx = max_idx + 1
        return f"./models/{base_name}_{next_idx}"

    def execute(self):
        # Update default model name
        for opt in self.options:
            if opt.name == "model":
                opt.default = self._get_next_model_name()
                break
        
        # Reuse base class execution flow which calls get_command_line
        super().execute()

    def get_command_line(self, params):
        # We construct the command to run the script via python -m or direct
        # But actually, we can just return the donkey command as before, 
        # OR since we have run_local_train logic in a file, we could call it.
        # However, TUI executes via subprocess.
        # Let's keep using 'donkey train' as it's the standard way, 
        # AND the user requirement was to split the module, which we did.
        # But the prompt said "refactor... into train_online and train_local".
        # So maybe we should call our new script?
        # Let's call the original donkey train for local to be safe/standard, 
        # or call python donkeycar/management/train_local.py? 
        # calling `donkey train` IS running local training.
        # But let's stick to the prompt's implication of using the new modules.
        # Actually, `run_local_train` in `train_local.py` just calls `donkey train` subprocess.
        # So we can just use the command line directly here.
        
        cmd = ["donkey", "train", "--tub", params["tub"], "--model", params["model"], "--type", params["type"]]
        if params.get("transfer"):
            cmd.extend(["--transfer", params["transfer"]])
        return cmd

class TrainOnlineCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Train Online", "云端训练（train_online.conf）", "训练", is_favorite=True, requires_mycar_folder=True)
        self.options = [] # Configuration is via file, not CLI args for simplicity as per requirements

    def execute(self):
        console.clear()
        console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))
        
        # Check env
        if self.requires_mycar_folder and not is_valid_mycar_folder():
             console.print("[red]请在有效的 mycar 项目目录下运行[/red]")
             Prompt.ask("按回车键返回...")
             return

        console.print("即将开始云端训练流程：打包 -> 上传 -> 训练 -> 下载")
        console.print("配置文件: train_online.conf (首次运行自动生成)")
        
        if not Confirm.ask("确认开始?", default=True):
            return

        try:
            # Call the OnlineTrainer logic directly
            trainer = OnlineTrainer()
            trainer.run()
        except Exception as e:
            console.print(f"[red]执行出错: {e}[/red]")
        
        Prompt.ask("\n按回车键返回菜单...")

    def get_command_line(self, params):
        return [] # Not used

class DriveCommand(DonkeyCommand):
    def __init__(self, verbose: bool = False):
        super().__init__("Drive", "打开 Web Console 驾驶控制台", "驾驶", is_favorite=True)
        self.options = []
        # -v/--verbose 启动 TUI 时保留命令预览与执行确认；默认跳过、一键直接启动
        self.verbose = verbose

    def execute(self):
        console.clear()
        console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))

        if not is_valid_mycar_folder():
            # 未进入项目时逐级回退：上次项目 -> 扫描 ~/projects -> 手动选择/输入；
            # 全部失败才退化为仅打开 Web Console（此时不启动车辆进程）
            console.print("[dim]当前目录不是有效的 mycar 项目文件夹，尝试自动进入项目...[/dim]")
            opened = False
            last_project = _get_last_project_path()
            if last_project is not None:
                opened = _change_to_project(last_project, "自动恢复上次项目")
            if not opened:
                projects = _find_valid_projects()
                if len(projects) == 1:
                    console.print(f"[dim]仅发现一个有效项目: {projects[0].name}，自动打开。[/dim]")
                    opened = _change_to_project(projects[0], "自动打开项目")
                elif projects:
                    selected_project = _choose_project(projects)
                    if selected_project is not None:
                        opened = _change_to_project(selected_project, "项目切换成功")
            if not opened:
                selected_project = _prompt_project_path()
                if selected_project is not None:
                    opened = _change_to_project(selected_project, "项目切换成功")
            if not opened:
                console.print(Panel(
                    "[yellow]未进入任何 mycar 项目。[/yellow]\n\n"
                    "仍将打开 Web Console 驾驶控制台，但不会启动车辆进程（manage.py），"
                    "驾驶页面将显示「车端离线」。\n"
                    "如需连接车辆，请先执行 [bold]open[/bold] 命令进入项目。",
                    title="提示",
                    border_style="yellow"
                ))

        current_params = {}
        car_path = Path.cwd()
        has_car_process = _is_valid_project_dir(car_path)

        # issue #127：探测存活的 Web UI 实例，存活则复用、只起车进程
        inst = find_live_instance()
        if inst:
            backend_port = inst["backend_port"]
            web_cmd = None
            console.print(
                f"[dim]检测到运行中的 Web UI 实例 "
                f"(backend=:{inst['backend_port']} frontend=:{inst['frontend_port']})，"
                "将复用已有实例，只启动车辆进程。[/dim]"
            )
        else:
            # 无实例：用默认端口（不再从 8100 漂移），由 donkey web 自行登记实例
            backend_port = self.choose_available_backend_port(8000)
            web_cmd = self.get_command_line(current_params, backend_port=backend_port)
        car_cmd = self.get_car_command_line() if has_car_process else None
        drive_api_server_url = self.get_drive_api_server_url(backend_port=backend_port)

        # 部署诊断（Tony 部署守护）：在清理/启动进程前打印所有警告；
        # 无有效项目时不检查车辆模板（car_path 传 None）
        for warning in collect_deployment_warnings(
                car_path=car_path if has_car_process else None,
                web_instance=inst):
            console.print(f"[yellow]部署警告: {warning}[/yellow]")
        # WebRTC 时延探针（docs/guide/real-car-webrtc-camera-test.md）：
        # 帧上烧入捕获时间戳，供 scripts/webrtc_loop_probe.py 闭环实测；
        # 画面左上角会出现可见时间戳，正常驾驶默认关闭。
        # 不再交互提问，需要实测时在启动 TUI 前设 DRIVE_WEBRTC_LATENCY_PROBE=1
        #（取值口径与 DriveApiBridge 的 env 解析一致）
        probe = has_car_process and os.environ.get(
            "DRIVE_WEBRTC_LATENCY_PROBE", "").strip() in ("1", "true", "True")
        current_params["latency_probe"] = probe
        cmd_str = self.get_preview_command(
            web_cmd, car_cmd, drive_api_server_url, probe=probe)

        # 默认一键直接启动（菜单选中即执行，仅保留必要交互）；
        # -v/--verbose 才展示命令预览并要求确认，供排查/复用命令时使用
        if self.verbose:
            console.print("[dim]将启动 DonkeyDrift Web UI 的 Drive 标签页，并连接当前车辆项目。[/dim]")
            console.print("\n[bold yellow]命令预览:[/bold yellow]")
            console.print(Panel(f"[green]{cmd_str}[/green]", title="Drive Processes"))

            console.print("([green]y[/green]:执行 [red]n[/red]:取消 [orange1]c[/orange1]:复制命令)")
            action = Prompt.ask(
                "请选择操作",
                choices=["y", "n", "c", "copy"],
                default="y",
                show_choices=False
            )

            if action == "copy":
                import pyperclip
                try:
                    pyperclip.copy(cmd_str)
                    console.print("[green]✓ 命令已复制到剪贴板[/green]")
                except ImportError:
                    console.print("[red]✗ 未安装 pyperclip，无法复制。请手动复制上方命令。[/red]")
                Prompt.ask("按回车键返回...")
                return

            if action != "y":
                console.print("[yellow]操作已取消[/yellow]")
                time.sleep(1)
                return

        self.history_mgr.update_last_params(self.name, current_params)
        self.history_mgr.add_command_log(cmd_str)

        if has_car_process:
            # 孤儿清扫（2026-11-09）：pid 文件外的手工/nohup 车端 + 无登记
            # uvicorn 后端一并终止，确保本次 drive 不被单实例守护拒绝、
            # 不产生双后端；清理范围见 webui_instance.sweep_orphan_processes
            swept = sweep_orphan_processes()
            cleaned = []
            if swept["car_pids"]:
                cleaned.append(f"车端 {swept['car_pids']}")
            if swept["backend_pids"]:
                cleaned.append(f"Web 后端 {swept['backend_pids']}")
            if cleaned:
                console.print(
                    "[yellow]检测到孤儿进程，已清理: "
                    + "、".join(cleaned) + "[/yellow]")

        console.print(f"\n[bold cyan]>> [{datetime.now().strftime('%H:%M:%S')}] 开始执行...[/bold cyan]")
        console.print("[bold yellow]提示: 按 ESC 键停止运行并返回菜单[/bold yellow]")

        # 用户确认后重新探测（确认期间实例状态可能变化）
        inst = find_live_instance()
        processes = []
        car_process = None
        try:
            creation_flags = self.get_creation_flags()
            # 将子进程的 stdin 重定向，避免它们干扰父进程终端（如修改回显、cbreak 等）
            web_process = None
            if inst is None:
                web_process = subprocess.Popen(
                    web_cmd,
                    stdin=subprocess.DEVNULL,
                    creationflags=creation_flags
                )
                processes.append(web_process)
                # 新起实例：TUI 不走 --dev，生产模式前端由后端托管，前端端口即后端端口
                frontend_port = backend_port
            else:
                # 复用实例：车端连回已有后端
                backend_port = inst["backend_port"]
                frontend_port = inst["frontend_port"]

            if has_car_process:
                car_env = os.environ.copy()
                car_env["DRIVE_API_SERVER_URL"] = \
                    self.get_drive_api_server_url(backend_port=backend_port)
                # 探针开关由启动 TUI 前的 shell env 决定（见上方 probe 探测）；
                # 显式归一化置 0/1，让车端子进程拿到的取值确定
                car_env["DRIVE_WEBRTC_LATENCY_PROBE"] = "1" if probe else "0"
                # 让 manage.py drive 打印的"请打开浏览器访问"提示指向真实前端端口；
                # 用局域网 IP，远程终端（DC/SSH）用户可直接点击（用户已显式设置时尊重其值）
                #（DriveApiBridge 未设置时硬编码回落 5188）
                car_env.setdefault(
                    "DRIVE_WEB_CONSOLE_URL", f"http://{_lan_host()}:{frontend_port}"
                )
                car_process = subprocess.Popen(
                    car_cmd,
                    cwd=car_path,
                    env=car_env,
                    stdin=subprocess.DEVNULL,
                    creationflags=creation_flags
                )
                processes.append(car_process)

            # 只记车进程：kill_previous_car_processes() 在无 /proc 的平台（Windows）
            # 会按 PID 文件全杀，写进 web 进程会让下次启动杀掉 Web UI（uvicorn 变
            # 孤儿 + 登记陈旧 → 双后端、页面连不到车端），见 base.py donkey drive。
            if car_process is not None:
                write_drive_pids([car_process.pid])
            else:
                remove_drive_pid_file()

            # Drive 页面地址用局域网 IP：远程终端（DC/SSH）里 localhost 打不开；
            # 带 ?token= 过 P0 鉴权门（非回环来源一律要令牌，本机用 LAN IP 亦然）
            drive_url = _drive_page_url(_lan_host(), frontend_port)
            if inst is not None:
                # 复用实例不经过 `donkey web --open`，由 TUI 直接打开 Drive 页；
                # 实例刚通过 find_live_instance() 探测，前端端口已在监听。
                # 远程/无图形会话 webbrowser 会静默失败，回退桌面 X 会话，
                # 仍失败则明确提示手动打开，不再“毫无反应”。
                if open_url_best_effort(drive_url):
                    console.print(f"[dim]已在浏览器打开 {drive_url}[/dim]")
                else:
                    console.print(
                        f"\n[bold green]当前会话无法自动拉起浏览器，"
                        f"请在浏览器打开:[/bold green] {drive_url}"
                    )
            else:
                # 新起实例由 `donkey web --open` 在本机打开；远程终端用户请在
                # 自己的浏览器打开下面的局域网地址
                console.print(
                    f"\n[bold green]Drive 页面: {drive_url}[/bold green] "
                    "[dim]（远程终端请在自己的浏览器打开此地址）[/dim]"
                )
            if probe:
                repo_root = Path(__file__).resolve().parents[2]
                console.print(
                    "\n[bold cyan]时延探针已开启[/bold cyan] "
                    "[dim]（画面含时间戳印章；探针会接管浏览器视频会话，页面自动降级 MJPEG 属预期）。"
                    "另开终端实测端到端时延:[/dim]\n"
                    f"[green]{sys.executable} {repo_root / 'scripts' / 'webrtc_loop_probe.py'} "
                    f"--backend http://127.0.0.1:{backend_port} --duration 10 "
                    "--gate-fps 58 --gate-latency-ms 60[/green]"
                )

            if web_process is None and car_process is None:
                # 复用运行中的实例且未进入项目：没有需要守护的进程，直接返回
                console.print(
                    "[yellow]未启动任何新进程（复用运行中的 Web UI 且未进入 mycar 项目）。[/yellow]")
            else:
                self.monitor_processes(web_process, car_process)
            console.print(f"\n[bold green]✓ 执行结束[/bold green]")
        except KeyboardInterrupt:
            console.print("\n[yellow]收到中断信号，正在停止...[/yellow]")
            self.stop_processes(processes)
        except Exception as e:
            console.print(f"\n[bold red]✗ 发生异常: {e}[/bold red]")
            self.stop_processes(processes)
        finally:
            self.stop_processes(processes)
            remove_drive_pid_file()
            _restore_terminal()

        Prompt.ask("\n按回车键返回菜单...")

    def get_command_line(self, params, backend_port=None):
        web_ui_path = _get_bundled_web_ui_path()
        # 首次启动常见前端依赖未装齐；这里显式带上 --install-deps，
        # 让 TUI 的“一键打开”真正具备自恢复能力。
        cmd = ["donkey", "web", "--install-deps"]
        if web_ui_path is not None:
            cmd.extend(["--path", str(web_ui_path)])
        if backend_port is not None:
            cmd.extend(["--backend-port", str(backend_port)])
        # 实车链路必须对外监听：P0 安全补强后 `donkey web` 默认仅回环
        # （resolve_backend_host），TUI 打印给用户的 Drive 页地址是局域网
        # IP（192.168.x.x），不显式传 host 会导致远程浏览器根本连不上
        # （launcher/_launch_drive 实车链路同样显式传 0.0.0.0）。
        # 非回环访问仍需令牌（auth.py P0 鉴权），URL 已自动带 ?token=。
        cmd.extend(["--backend-host",
                    os.environ.get("DRIVE_WEB_HOST", "").strip() or "0.0.0.0"])
        cmd.extend(["--open", "--route", "/drive"])
        return cmd

    def get_car_command_line(self):
        return [select_car_python(), "manage.py", "drive"]

    def choose_available_backend_port(self, preferred_port=8100):
        port = preferred_port
        while port < preferred_port + 100:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                try:
                    sock.bind(("0.0.0.0", port))
                    return port
                except OSError:
                    port += 1
        return preferred_port

    def get_drive_api_server_url(self, backend_port=8100):
        server_url = os.environ.get("DRIVE_API_SERVER_URL")
        if server_url:
            return server_url

        host = os.environ.get("DRIVE_API_PUBLIC_HOST")
        if host:
            return f"ws://{host}:{backend_port}/api/drive/ws"

        return f"ws://localhost:{backend_port}/api/drive/ws"

    def get_preview_command(self, web_cmd, car_cmd, drive_api_server_url=None,
                            probe=False):
        sections = []
        if web_cmd is None:
            sections.append("Web Console（复用已有实例，不重复启动）")
        else:
            sections.append("Web Console:\n" + " ".join(web_cmd))
        if car_cmd is not None:
            prefixes = [
                f"DRIVE_API_SERVER_URL={drive_api_server_url or self.get_drive_api_server_url()}",
            ]
            if probe:
                prefixes.append("DRIVE_WEBRTC_LATENCY_PROBE=1")
            sections.append("车辆进程:\n" + " ".join(prefixes + car_cmd))
        return "\n\n".join(sections)

    def get_creation_flags(self):
        if sys.platform == "win32":
            return subprocess.CREATE_NEW_PROCESS_GROUP
        return 0

    def stop_processes(self, processes):
        import signal

        for process in reversed(processes):
            if process and process.poll() is None:
                if sys.platform == "win32":
                    # Windows: uv shim 是 re-exec 结构，CTRL_C_EVENT 与 process.kill()
                    # 都只触及直接子进程，真正的 python/uvicorn 孙子会变孤儿继续占用
                    # 端口（drive 后端残留的根因）；且 uvicorn 优雅退出常拖满 10s
                    # 超时。直接 taskkill /T /F 强杀整棵进程树：毫秒级、不留孤儿。
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                        capture_output=True,
                    )
                else:
                    process.send_signal(signal.SIGINT)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()

    def monitor_processes(self, web_process, car_process):
        import select

        def is_esc_pressed_win():
            try:
                import msvcrt
                if msvcrt.kbhit():
                    return ord(msvcrt.getch()) == 27
            except ImportError:
                pass
            return False

        def is_esc_pressed_unix():
            try:
                fd = sys.stdin.fileno()
                if select.select([fd], [], [], 0) == ([fd], [], []):
                    # 在 cbreak 模式下必须使用 os.read，避免 Python stdin 缓冲层干扰
                    return os.read(fd, 1) == b'\x1b'
            except Exception:
                pass
            return False

        old_settings = None
        if sys.platform != "win32" and sys.stdin.isatty():
            try:
                import termios
                import tty
                old_settings = termios.tcgetattr(sys.stdin)
                tty.setcbreak(sys.stdin.fileno())
            except Exception:
                old_settings = None

        car_exit_reported = False
        try:
            # web_process 为 None 表示复用其它链路的 Web UI 实例：循环只靠 ESC/车进程退出
            while web_process is None or web_process.poll() is None:
                esc_pressed = is_esc_pressed_win() if sys.platform == "win32" else is_esc_pressed_unix()
                if esc_pressed:
                    console.print("\n[yellow]检测到 ESC 键，正在停止...[/yellow]")
                    self.stop_processes([web_process, car_process])
                    return

                if (not car_exit_reported and car_process is not None
                        and car_process.poll() is not None):
                    car_exit_code = car_process.returncode
                    if car_exit_code:
                        console.print(
                            f"\n[bold red]车辆进程已异常退出（退出码 {car_exit_code}），驾驶页面将显示「车端离线」。[/bold red]\n"
                            "[red]请向上滚动查看 manage.py 的报错输出（常见原因：配置指向的文件缺失、硬件占用等）。[/red]"
                        )
                    else:
                        console.print("\n[yellow]车辆进程已退出，Web Console 继续运行。[/yellow]")
                    car_exit_reported = True

                time.sleep(0.1)
        finally:
            if old_settings is not None:
                try:
                    import termios
                    import signal
                    # 临时屏蔽 SIGINT，防止 tcsetattr 被信号中断导致终端无法恢复
                    prev_handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
                    try:
                        termios.tcsetattr(sys.stdin, termios.TCSAFLUSH, old_settings)
                    finally:
                        signal.signal(signal.SIGINT, prev_handler)
                except Exception:
                    pass
            # 兜底：显式恢复 ECHO 和 ICANON，避免旧设置恢复失败时终端仍处于无回显状态
            _restore_terminal()

class DrifterConsoleCommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Drifter Console", "打开 Drifter Console", "驾驶", is_favorite=True, requires_mycar_folder=False)
        self.options = []

    def execute(self):
        console.clear()
        console.print(Panel(f"[bold orange1]{self.description}[/bold orange1]", title=f"配置 {self.name}"))

        with console.status("[bold]正在局域网内查找 Drifter Console...[/bold]"):
            url = find_drifter_console()

        if not url:
            console.print("[red]✗ 未找到 Drifter Console（请确认车辆已开机并与本机在同一局域网）[/red]")
            Prompt.ask("按回车键返回菜单...")
            return

        console.print(f"[green]✓ 找到 Drifter Console: {url}[/green]")
        if webbrowser.open(url):
            console.print("[dim]已在默认浏览器打开。[/dim]")
        else:
            console.print(f"[yellow]无法自动打开浏览器，请手动访问 {url}[/yellow]")
        Prompt.ask("按回车键返回菜单...")


class DonkeyUICommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Donkey UI", "启动数据筛选工具（Windows下需要WSL来运行）", "筛选", is_favorite=True, requires_mycar_folder=False)
        self.options = []

    def get_command_line(self, params):
        return ["donkey", "ui"]

class WebUICommand(DonkeyCommand):
    def __init__(self):
        super().__init__("Web", "启动 Web UI（前后端）", "筛选", is_favorite=True, requires_mycar_folder=False)
        self.options = []

    def get_command_line(self, params):
        web_ui_path = _get_bundled_web_ui_path()
        if web_ui_path is None:
            return ["donkey", "web", "--install-deps", "--open"]
        return ["donkey", "web", "--install-deps", "--path", str(web_ui_path), "--open"]

# -----------------------------------------------------------------------------
# 菜单系统
# -----------------------------------------------------------------------------
class MenuSystem:
    def __init__(self, verbose: bool = False):
        self.verbose = verbose
        self.commands: Dict[str, List[DonkeyCommand]] = {
            "管理": [CreateCarCommand(), OpenProjectCommand()],
            "数据": [ClearDataCommand(), BackupDataCommand(), RestoreDataCommand()],
            "驾驶": [DriveCommand(verbose=verbose), DrifterConsoleCommand()],
            "筛选": [WebUICommand(), DonkeyUICommand()],
            "训练": [TrainLocalCommand(), TrainOnlineCommand()],
        }
        self.flat_commands = [cmd for sublist in self.commands.values() for cmd in sublist]

    def show_main_menu(self):
        while True:
            _restore_terminal()
            console.clear()
            self._print_header()
            
            # 显示最近使用记录 (可选)
            # self._print_recent_history()

            table = Table(box=box.ROUNDED, show_header=True, header_style="bold magenta")
            table.add_column("No.", style="cyan", width=4, justify="right")
            table.add_column("分类", style="bold yellow", width=8)
            table.add_column("功能名称", style="green", width=20)
            table.add_column("描述", style="dim")

            menu_items = []
            idx = 1
            
            for category, cmds in self.commands.items():
                first = True
                for cmd in cmds:
                    # 标记常用功能
                    name_display = f"{cmd.name} [*]" if cmd.is_favorite else cmd.name
                    cat_display = category if first else ""
                    
                    table.add_row(str(idx), cat_display, name_display, cmd.description)
                    menu_items.append(cmd)
                    idx += 1
                    first = False
                table.add_section()

            console.print(table)
            console.print("[dim]提示: 输入编号选择功能，输入 '?' 显示帮助，输入 '0' 退出[/dim]")
            if self.verbose:
                console.print(
                    "[dim]详细模式(-v)：Drive 启动前显示命令预览并需确认[/dim]")

            choice = Prompt.ask("\n请选择", default="0")

            if choice == "0":
                if Confirm.ask("确定要退出吗?", default=True):
                    console.print("再见! 👋")
                    sys.exit(0)
            elif choice == "?":
                self.show_help()
            elif choice.isdigit():
                c_idx = int(choice) - 1
                if 0 <= c_idx < len(menu_items):
                    menu_items[c_idx].execute()
                else:
                    console.print(f"[red]无效的编号: {choice}[/red]")
                    time.sleep(1)
            else:
                console.print(f"[red]无效输入[/red]")
                time.sleep(1)

    def _print_header(self):
        title = Text("Donkey Car 交互式管理终端", style="bold black on orange1", justify="center")
        console.print(Panel(title, style="orange1"))
        console.print(f"[dim]当前目录: {os.getcwd()}[/dim]\n")

    def show_help(self):
        console.clear()
        md = Markdown("""
# 帮助系统

此工具旨在简化 Donkey Car 的命令行操作。

## 操作指南
- **输入编号**: 直接输入菜单左侧的数字进入相应功能。
- **参数输入**: 进入功能后，根据提示输入参数。[]内为默认值，直接回车即可使用。
- **常用功能**: 带 `*` 标记的为常用功能。
- **历史记录**: 您的输入会被自动记录，下次使用时作为默认值。
- **一键启动**: Drive 默认选中即直接启动；以 `donkey tui -v` 启动可恢复
  命令预览与执行确认。

## 常见问题
- 如果 `donkey` 命令未找到，请确保已激活 conda 环境。
- 除 Drive 一键启动外，只有在确认页面输入 `y` 才会真正执行命令。
        """)
        console.print(Panel(md, title="帮助说明", border_style="green"))
        Prompt.ask("按回车键返回...")

# -----------------------------------------------------------------------------
# 入口
# -----------------------------------------------------------------------------
def main(verbose: bool = False):
    try:
        _auto_open_project()
        app = MenuSystem(verbose=verbose)
        app.show_main_menu()
    except KeyboardInterrupt:
        _restore_terminal()
        console.print("\n[yellow]程序已中断[/yellow]")
        sys.exit(0)

if __name__ == "__main__":
    main()
