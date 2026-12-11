#!/usr/bin/env python3
"""DonkeyLauncher 的假 bridge（开发/测试用）。

按 NDJSON 协议实现全部 Wave 1/2 op（menu/preview/run、drive/web、项目、
data 清备复、drifter、train_online、shutdown）：
- stdin/stdout 每行一个 JSON 对象（UTF-8，行末 \\n）；
- 仅使用标准库，任何 python3 可运行；
- 菜单数据与 donkeycar/management/tui.py 的 TUI 菜单逐项对齐
  （编号/分类/名称/描述/kind/options）；
- 状态类 op 返回 canned 数据（含 drive/web stage 事件流），不启动任何真实进程。

其余未知 op 返回 error code=unsupported_op。
"""

import json
import sys
import time


def _opt(name, prompt, default, required, help_text):
    return {
        "name": name,
        "prompt": prompt,
        "default": default,
        "required": required,
        "help": help_text,
    }


# 11 项菜单，顺序 = TUI 表格顺序（编号 1..11）。
MENU_ITEMS = [
    {
        "no": 1,
        "id": "create_car",
        "category": "管理",
        "name": "Create Car",
        "description": "创建新的 DonkeyCar 项目",
        "kind": "generic",
        "options": [
            _opt("folder", "项目名称", "mycar", True, "将在 ~/projects/ 下创建此目录"),
            _opt("template", "模板名称", None, False, "可选模板: basic, square 等 (留空使用默认)"),
            _opt("overwrite", "是否覆盖", "n", True, "如果目录存在是否覆盖 (y/n)"),
        ],
    },
    {
        "no": 2,
        "id": "open",
        "category": "管理",
        "name": "Open",
        "description": "打开已有 DonkeyCar 项目",
        "kind": "custom",
        "options": [],
    },
    {
        "no": 3,
        "id": "clear_data",
        "category": "数据",
        "name": "Clear Data",
        "description": "清空当前项目 data 目录",
        "kind": "custom",
        "options": [],
    },
    {
        "no": 4,
        "id": "backup_data",
        "category": "数据",
        "name": "Backup Data",
        "description": "备份当前项目 data 目录",
        "kind": "custom",
        "options": [],
    },
    {
        "no": 5,
        "id": "restore_data",
        "category": "数据",
        "name": "Restore Data",
        "description": "从备份恢复 data 目录",
        "kind": "custom",
        "options": [],
    },
    {
        "no": 6,
        "id": "drive",
        "category": "驾驶",
        "name": "Drive",
        "description": "打开 Web Console 驾驶控制台",
        "kind": "custom",
        "options": [],
    },
    {
        "no": 7,
        "id": "drifter_console",
        "category": "驾驶",
        "name": "Drifter Console",
        "description": "打开 Drifter Console",
        "kind": "custom",
        "options": [],
    },
    {
        "no": 8,
        "id": "web",
        "category": "筛选",
        "name": "Web",
        "description": "启动 Web UI（前后端）",
        "kind": "custom",
        "options": [],
    },
    {
        "no": 9,
        "id": "donkey_ui",
        "category": "筛选",
        "name": "Donkey UI",
        "description": "启动数据筛选工具（Windows下需要WSL来运行）",
        "kind": "generic",
        "options": [],
    },
    {
        "no": 10,
        "id": "train_local",
        "category": "训练",
        "name": "Train Local",
        "description": "本地训练",
        "kind": "generic",
        "options": [
            _opt("tub", "数据目录 (Tub)", "./data", True, "包含训练数据的目录"),
            _opt("model", "模型输出路径", "./models/pilot_1", True, "训练后的模型保存路径 (自动递增)"),
            _opt("type", "模型类型", "linear", True, "可选: linear, categorical, rnn, imu, behavior, localizer, 3d"),
            _opt("transfer", "迁移学习模型", None, False, "基础模型路径 (可选)"),
        ],
    },
    {
        "no": 11,
        "id": "train_online",
        "category": "训练",
        "name": "Train Online",
        "description": "云端训练（train_online.conf）",
        "kind": "custom",
        "options": [],
    },
]


def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def result_ok(req_id, data):
    send({"id": req_id, "type": "result", "ok": True, "data": data, "error": None})


def result_err(req_id, code, message):
    send({
        "id": req_id,
        "type": "result",
        "ok": False,
        "data": None,
        "error": {"code": code, "message": message},
    })


def log_event(stream, source, text):
    send({
        "type": "event",
        "event": "log",
        "stream": stream,
        "source": source,
        "text": text,
    })


def status_event(domain, data):
    send({"type": "event", "event": "status", "domain": domain, "data": data})


def fake_command(item_id, params):
    """返回假 argv：参数按键名排序，便于断言稳定。"""
    cmd = ["donkey", item_id or "unknown"]
    for key in sorted(params.keys()):
        cmd.append("%s=%s" % (key, params[key]))
    return cmd


def handle(req):
    req_id = req.get("id")
    op = req.get("op")
    params = req.get("params") or {}

    if op == "menu":
        result_ok(req_id, {"items": MENU_ITEMS})
    elif op in ("preview", "run"):
        item_id = params.get("id", "")
        sub_params = params.get("params") or {}
        cmd = fake_command(item_id, sub_params)
        if op == "preview":
            result_ok(req_id, {"command": cmd})
        else:
            log_event("stdout", "task", "[fake_bridge] 开始执行 %s，参数: %s" % (item_id, json.dumps(sub_params, ensure_ascii=False, sort_keys=True)))
            log_event("stdout", "car", "[fake_bridge] 模拟车端输出行 1")
            log_event("stdout", "car", "[fake_bridge] 模拟车端输出行 2")
            log_event("stderr", "task", "[fake_bridge] 模拟错误输出（无实际子进程）")
            send({"type": "event", "event": "proc_exit", "source": "task", "code": 0, "signal": None})
            result_ok(req_id, {"exit_code": 0, "command": cmd})
    # ── drive / web ──────────────────────────────────────────────
    elif op == "drive.status":
        # canned：模拟一个正在运行的实例，便于 UI 开发看到完整状态卡。
        result_ok(req_id, {
            "running": True,
            "web": {"running": True, "pid": 4242},
            "car": {"running": True, "pid": 4243},
            "url": "http://127.0.0.1:8000/drive",
            "instance": {"pid": 4242, "frontend_port": 8000, "backend_port": 8000},
        })
    elif op == "drive.start":
        # 模拟真实 stage 流（sweeped→starting_web→web_ready→starting_car→launched）。
        for stage in ("sweeped", "starting_web", "web_ready", "starting_car"):
            status_event("drive", {"stage": stage})
            time.sleep(0.05)
        url = "http://127.0.0.1:8000/drive"
        status_event("drive", {"stage": "launched", "url": url, "reused": False,
                               "web_pid": 4242, "car_pid": 4243,
                               "backend_port": 8000})
        result_ok(req_id, {"url": url, "reused": False, "web_pid": 4242,
                           "car_pid": 4243, "backend_port": 8000})
    elif op == "drive.stop":
        stopped = ["car"]
        if params.get("stop_web"):
            stopped.append("web")
        result_ok(req_id, {"stopped": stopped})
    elif op == "web.status":
        result_ok(req_id, {"running": True, "pid": 5242, "owned": True,
                           "backend_port": 8000, "url": "http://127.0.0.1:8000/"})
    elif op == "web.start":
        status_event("web", {"stage": "starting", "backend_port": 8000})
        time.sleep(0.05)
        url = "http://127.0.0.1:8000/"
        status_event("web", {"stage": "ready", "url": url, "pid": 5242,
                             "backend_port": 8000})
        result_ok(req_id, {"url": url, "pid": 5242, "backend_port": 8000})
    elif op == "web.stop":
        result_ok(req_id, {"stopped": ["web"]})

    # ── 项目 ─────────────────────────────────────────────────────
    elif op == "projects.scan":
        result_ok(req_id, {"projects": [
            {"path": "/Users/demo/projects/mycar", "name": "mycar"},
            {"path": "/Users/demo/projects/driftcar", "name": "driftcar"},
        ]})
    elif op == "project.open":
        path = params.get("path")
        if not path:
            result_err(req_id, "invalid_params", "缺少 path")
        else:
            result_ok(req_id, {"project": path})

    # ── data 清 / 备 / 复 ────────────────────────────────────────
    elif op == "data.clear":
        if params.get("confirm") is not True:
            result_err(req_id, "confirm_required", "data.clear 需要 confirm:true")
        else:
            result_ok(req_id, {"removed": 42})
    elif op == "data.backup":
        result_ok(req_id, {
            "archive": "/Users/demo/.donkeycar/backups/mycar_data_20261211_100000.tar.gz",
            "bytes": 1048576,
        })
    elif op == "data.list_backups":
        result_ok(req_id, {"archives": [
            {"path": "/Users/demo/.donkeycar/backups/mycar_data_20261210_090000.tar.gz",
             "bytes": 524288, "mtime": 1765000000},
            {"path": "/Users/demo/.donkeycar/backups/mycar_data_20261211_090000.tar.gz",
             "bytes": 1572864, "mtime": 1765440000},
        ]})
    elif op == "data.restore":
        if not params.get("archive"):
            result_err(req_id, "invalid_params", "缺少 archive")
        else:
            result_ok(req_id, {"restored": True})

    # ── drifter / 云端训练 ────────────────────────────────────────
    elif op == "drifter.discover":
        result_ok(req_id, {"url": "http://192.168.1.50:8080"})
    elif op == "train_online.run":
        if params.get("confirm") is not True:
            result_err(req_id, "confirm_required", "train_online.run 需要 confirm:true")
        else:
            log_event("stdout", "task", "[fake_bridge] 模拟云端训练：打包 → 上传")
            log_event("stdout", "task", "[fake_bridge] 模拟云端训练：训练中…")
            log_event("stderr", "task", "[fake_bridge] 模拟警告：无真实网络上传")
            result_ok(req_id, {"exit_code": 0})

    elif op == "shutdown":
        result_ok(req_id, None)
        sys.exit(0)
    else:
        result_err(req_id, "unsupported_op", "fake_bridge 不支持 op=%s" % op)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    log_event("stdout", "bridge", "[fake_bridge] 已启动")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            log_event("stderr", "bridge", "[fake_bridge] 无法解析请求行: %s" % line)
            continue
        handle(req)


if __name__ == "__main__":
    main()
