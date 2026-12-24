#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端图传闭环测试编排器。

一个命令跑通「隔离后端 → 合成图传源 → 回环探针门禁 →（可选）headless 真实
浏览器实测」，结果落历史 JSONL 供迭代对比——改一个图传参数（码率/分辨率/
编码器开关…），重跑同一场景，--compare-last 直接看指标增减，形成优化闭环。

场景（--scenarios，逗号分隔，默认前三个）：

  pipeline-320p60   合成源 320x240@60 —— 管线能力/回归门禁（真车相机路径口径）
  pipeline-480p60   合成源 640x480@60 —— 预览编码上限分辨率下的管线能力
  pipeline-960p120  合成源 1280x960@120 —— 高清预览档（画质/帧率双高，同机或高速链路口径）
  pipeline-1440p120 合成源 1920x1440@120 —— 最高预览档（仅回环/有线口径）
  simcadence-320p20 合成源 320x240@20 —— 模拟器节拍仿真（模拟器源固定 20fps）
  simcadence-480p20 合成源 640x480@20 —— 模拟器节拍 + 预览上限分辨率
  live              不起合成源，直接探测 --backend 指向的在跑车端（真实链路）
                    （须配合 --backend http://127.0.0.1:8000 使用）

门禁默认值见 SCENARIOS；--gate-fps/--gate-latency-ms 可整体覆盖。

浏览器支路（--browser）：自动探测 Chrome/Chromium/Edge，headless 打开 Drive 页，
页面自身完成 WebRTC 接入 + 像素印章采样并 POST 回后端，编排器轮询
/api/drive/webrtc/stats 直至 e2e 样本足够，取真实浏览器口径的 e2e p50/p95。

用法：
  # 全场景闭环（独立后端，不干扰在跑实例）
  env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY \
      -u all_proxy -u ALL_PROXY .venv/bin/python scripts/e2e_video_test.py

  # A/B 某个图传参数后对比
  ... scripts/e2e_video_test.py --scenarios pipeline-320p60 \
      --set DRIVE_WEBRTC_VIDEO_BITRATE=750000 --compare-last

  # 探测真实模拟器链路（车端已在跑时）
  ... scripts/e2e_video_test.py --scenarios live --backend http://127.0.0.1:8000

退出码：任一门禁失败 → 1（可作 CI 门禁）。
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HISTORY = Path.home() / ".donkeycar" / "video_pipeline_history.jsonl"

# 直连：绕过 shell 代理 env（回环目标会被代理机劫持，实测 502）
STRIP_PROXY = ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
               "all_proxy", "ALL_PROXY")

SCENARIOS = {
    "pipeline-320p60": {"fps": 60, "width": 320, "height": 240,
                        "gate_fps": 58, "gate_link_fps": 58, "gate_latency_ms": 50},
    "pipeline-480p60": {"fps": 60, "width": 640, "height": 480,
                        "gate_fps": 58, "gate_link_fps": 58, "gate_latency_ms": 50},
    "pipeline-960p120": {"fps": 120, "width": 1280, "height": 960,
                         "video_fps": 120,
                         "gate_fps": 110, "gate_link_fps": 110, "gate_latency_ms": 60,
                         "allow_no_stamp": 0,
                         "env": {"DRIVE_WEBRTC_VIDEO_BITRATE": "16000000",
                                 "DRIVE_WEBRTC_VP8_CPU_USED": "8",
                                 "DRIVE_GIL_SWITCH_MS": "1"}},
    "pipeline-1440p120": {"fps": 120, "width": 1920, "height": 1440,
                          "video_fps": 120,
                          "gate_fps": 80, "gate_link_fps": 80, "gate_latency_ms": 60,
                          "allow_no_stamp": 6,
                          "env": {"DRIVE_WEBRTC_VIDEO_BITRATE": "32000000",
                                  "DRIVE_WEBRTC_VP8_CPU_USED": "8",
                                  "DRIVE_GIL_SWITCH_MS": "1"}},
    "simcadence-320p20": {"fps": 20, "width": 320, "height": 240,
                          "gate_fps": 19, "gate_link_fps": 58, "gate_latency_ms": 50},
    "simcadence-480p20": {"fps": 20, "width": 640, "height": 480,
                          "gate_fps": 19, "gate_link_fps": 58, "gate_latency_ms": 50},
    "live": {"gate_fps": 19, "gate_link_fps": 58, "gate_latency_ms": 50},
}

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
)


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k not in STRIP_PROXY}
    if extra:
        env.update(extra)
    return env


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http_get_json(url: str, timeout: float = 3.0):
    req = urllib.request.Request(url, headers={"User-Agent": "e2e-video-test"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def http_post_json(url: str, payload: dict, timeout: float = 5.0):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "e2e-video-test"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


class Proc:
    """可 terminate 的子进程，失败时能倒出日志尾部。"""

    def __init__(self, args, cwd=None, env=None, name=""):
        self.name = name
        self.args = args
        self.log = tempfile.NamedTemporaryFile(
            prefix=f"e2evid-{name}-", suffix=".log", delete=False)
        self.proc = subprocess.Popen(
            args, cwd=cwd, env=env, stdout=self.log, stderr=subprocess.STDOUT)

    def tail(self, n: int = 25) -> str:
        try:
            self.log.flush()
            with open(self.log.name, "rb") as f:
                lines = f.read().decode(errors="replace").splitlines()
            return "\n".join(lines[-n:])
        except OSError:
            return "<log unavailable>"

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()


def wait_backend_ready(backend: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    last_err = None
    while time.monotonic() < deadline:
        try:
            http_get_json(f"{backend}/api/drive/time", timeout=2)
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            time.sleep(0.4)
    raise RuntimeError(f"后端未就绪 {backend}: {last_err!r}")


def wait_car_online(backend: str, timeout: float = 25.0) -> None:
    """轮询创建 WebRTC 会话作为「车端在线」探测（成功即弃用，由探针另建）。"""
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            http_post_json(f"{backend}/api/drive/webrtc/session",
                           {"client_id": "readiness-probe"}, timeout=3)
            return
        except urllib.error.HTTPError as exc:
            last = exc
            time.sleep(0.6)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
            time.sleep(0.6)
    raise RuntimeError(f"车端未上线: {last!r}")


def run_probe(repo_root: Path, backend: str, duration: float,
              gate_fps: float, gate_latency_ms: float) -> dict:
    out = subprocess.run(
        [sys.executable, str(repo_root / "scripts" / "webrtc_loop_probe.py"),
         "--backend", backend, "--duration", str(duration),
         "--json"],
        cwd=repo_root, env=clean_env(), capture_output=True, text=True,
        timeout=duration + 90,
    )
    if out.returncode != 0:
        raise RuntimeError(f"探针失败（exit {out.returncode}）:\n{out.stdout[-800:]}\n{out.stderr[-1500:]}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def find_chrome(explicit: str = None):
    if explicit:
        return explicit if Path(explicit).exists() else None
    for path in CHROME_CANDIDATES:
        if Path(path).exists():
            return path
    which = shutil.which("chrome") or shutil.which("chromium") or shutil.which("google-chrome")
    return which


def run_browser_leg(backend: str, chrome: str, duration: float,
                    min_samples: int = 60) -> dict:
    """headless 真实浏览器支路：页面自行接入 WebRTC 并上报 e2e 样本。

    全程采样到 duration 结束，不提前退出：浏览器上报的 fps/间隔是 2s 滑窗，
    前几秒处于抖动缓冲/码控预热期，提前截取会把预热毛刺误当稳态。稳态口径 =
    首次 e2e_samples 达标并跳过前 5 个预热窗口后的快照：fps 取均值；呈现
    间隔「稳」看窗口 p95 的中位数 + 坏窗口占比（单窗口毛刺如实暴露但不一票否决）。
    """
    user_data = tempfile.mkdtemp(prefix="e2evid-chrome-")
    args = [
        chrome,
        "--headless=new",
        "--no-first-run", "--no-default-browser-check",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--autoplay-policy=no-user-gesture-required",
        f"--user-data-dir={user_data}",
        "--window-size=1280,900",
        f"{backend}/#/drive",
    ]
    proc = subprocess.Popen(args, env=clean_env(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + duration
        stats = {}
        steady_fps = []
        steady_p95 = []
        steady_e2e = []
        steady_display_e2e = []
        warm = False
        warm_skips = 5
        while time.monotonic() < deadline:
            time.sleep(2.0)
            try:
                stats = http_get_json(f"{backend}/api/drive/webrtc/stats")
            except (urllib.error.URLError, TimeoutError, OSError):
                continue
            if stats.get("e2e_samples", 0) >= min_samples:
                warm = True
            if not warm:
                continue
            if warm_skips > 0:
                warm_skips -= 1
                continue
            if stats.get("browser_fps"):
                steady_fps.append(stats["browser_fps"])
            if stats.get("browser_p95_frame_interval_ms") is not None:
                steady_p95.append(stats["browser_p95_frame_interval_ms"])
            if stats.get("e2e_latency_p95_ms") is not None:
                steady_e2e.append(stats["e2e_latency_p95_ms"])
            if stats.get("e2e_display_p95_ms") is not None:
                steady_display_e2e.append(stats["e2e_display_p95_ms"])
        p95_sorted = sorted(steady_p95)
        p95_median = p95_sorted[len(p95_sorted) // 2] if p95_sorted else None
        bad_windows = sum(1 for v in steady_p95 if v > 25.0)
        return {
            "e2e_latency_p50_ms": stats.get("e2e_latency_p50_ms"),
            "e2e_latency_p95_ms": stats.get("e2e_latency_p95_ms"),
            "e2e_latency_max_ms": stats.get("e2e_latency_max_ms"),
            "e2e_samples": stats.get("e2e_samples", 0),
            "e2e_present_p95_ms": stats.get("e2e_present_p95_ms"),
            "e2e_display_p50_ms": stats.get("e2e_display_p50_ms"),
            "e2e_display_p95_ms": stats.get("e2e_display_p95_ms"),
            "callback_late_p95_ms": stats.get("callback_late_p95_ms"),
            "vsync_quantum_p95_ms": stats.get("vsync_quantum_p95_ms"),
            "pts_bumps": stats.get("pts_bumps"),
            "inbound_fps": stats.get("inbound_fps"),
            "browser_fps": (round(sum(steady_fps) / len(steady_fps), 2)
                            if steady_fps else stats.get("browser_fps")),
            "browser_p95_frame_interval_ms": (round(p95_median, 1)
                                              if p95_median is not None
                                              else stats.get("browser_p95_frame_interval_ms")),
            "browser_interval_bad_windows": bad_windows,
            "browser_steady_windows": len(steady_p95),
            "browser_p95_series": [round(v, 1) for v in steady_p95],
            "browser_e2e_p95_series": [round(v, 1) for v in steady_e2e],
            "browser_e2e_display_p95_series": [round(v, 1) for v in steady_display_e2e],
            "jitter_buffer_delay_ms": stats.get("jitter_buffer_delay_ms"),
            "frames_dropped": stats.get("frames_dropped"),
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(user_data, ignore_errors=True)


def evaluate_gates(scenario: dict, cfg: dict, probe: dict, browser: dict,
                   gate_fps: float, gate_latency_ms: float) -> list:
    checks = []
    fps = probe.get("stamp_fps", 0.0)
    p95 = probe.get("e2e_ms", {}).get("p95")
    checks.append(("探针帧率 ≥ 门限", fps >= gate_fps,
                   f"{fps} vs ≥{gate_fps}"))
    gate_link_fps = cfg.get("gate_link_fps")
    if gate_link_fps is not None:
        link_fps = probe.get("link_fps", 0.0)
        checks.append(("链路帧率（含补帧）≥ 门限", link_fps >= gate_link_fps,
                       f"{link_fps} vs ≥{gate_link_fps}"))
    checks.append(("探针 e2e p95 ≤ 门限", p95 is not None and p95 <= gate_latency_ms,
                   f"{p95}ms vs ≤{gate_latency_ms}ms"))
    no_stamp = probe.get("frames_without_stamp") or 0
    allow_no_stamp = cfg.get("allow_no_stamp", 0)
    checks.append(("印章缺失 ≤ 允许值", no_stamp <= allow_no_stamp,
                   f"无印章帧 {no_stamp}（允许 ≤{allow_no_stamp}）"))
    if browser is not None:
        bs = browser.get("e2e_samples") or 0
        bp95 = browser.get("e2e_latency_p95_ms")
        checks.append(("浏览器 e2e 样本足够", bs >= 60, f"samples={bs}"))
        checks.append(("浏览器 e2e p95 ≤ 门限",
                       bp95 is not None and bp95 <= gate_latency_ms,
                       f"{bp95}ms vs ≤{gate_latency_ms}ms"))
        if gate_link_fps is not None:
            bfps = browser.get("browser_fps")
            checks.append(("浏览器呈现帧率 ≥ 门限",
                           bfps is not None and bfps >= gate_link_fps,
                           f"{bfps} vs ≥{gate_link_fps}"))
        # 呈现帧间隔稳态口径（设计稿 60FPS 稳定）：窗口 p95 中位数 ≤ 25ms，
        # 且毛刺窗口（p95 > 25ms）占比 ≤ 20%——单窗口抖动如实暴露但不一票否决
        interval95 = browser.get("browser_p95_frame_interval_ms")
        checks.append(("浏览器帧间隔 p95（窗口中位数）≤ 25ms",
                       interval95 is not None and interval95 <= 25.0,
                       f"{interval95}ms vs ≤25ms"))
        total_w = browser.get("browser_steady_windows") or 0
        bad_w = browser.get("browser_interval_bad_windows") or 0
        if total_w:
            checks.append(("帧间隔毛刺窗口占比 ≤ 20%",
                           bad_w / total_w <= 0.2,
                           f"{bad_w}/{total_w}"))
    return checks


def load_history(path: Path):
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def print_compare(entries, scenario: str):
    prevs = [e for e in entries if e.get("scenario") == scenario]
    if len(prevs) < 2:
        print(f"  [对比] {scenario}: 历史样本不足，无法对比")
        return
    prev, cur = prevs[-2], prevs[-1]
    p_probe, c_probe = prev.get("probe", {}), cur.get("probe", {})
    print(f"  [对比] {scenario}（vs 上一次同场景）:")
    for label, p_val, c_val in (
        ("stamp_fps", p_probe.get("stamp_fps"), c_probe.get("stamp_fps")),
        ("link_fps", p_probe.get("link_fps"), c_probe.get("link_fps")),
        ("e2e p50", (p_probe.get("e2e_ms") or {}).get("p50"),
         (c_probe.get("e2e_ms") or {}).get("p50")),
        ("e2e p95", (p_probe.get("e2e_ms") or {}).get("p95"),
         (c_probe.get("e2e_ms") or {}).get("p95")),
    ):
        if p_val is not None and c_val is not None:
            delta = c_val - p_val
            print(f"    {label:10s} {p_val} → {c_val}（{delta:+.2f}）")


def main() -> int:
    # 低负载纪律：测试进程自降优先级（子进程继承），不抢用户前台工作
    try:
        os.nice(10)
    except (AttributeError, OSError):
        pass

    parser = argparse.ArgumentParser(description="端到端图传闭环测试编排器")
    parser.add_argument("--scenarios",
                        default="pipeline-320p60,pipeline-480p60,simcadence-320p20",
                        help="逗号分隔；可选 " + ",".join(SCENARIOS))
    parser.add_argument("--list-scenarios", action="store_true")
    parser.add_argument("--backend", default=None,
                        help="复用在跑后端（如 http://127.0.0.1:8000）；缺省自动起隔离后端")
    parser.add_argument("--duration", type=float, default=10.0,
                        help="探针采样秒数/场景（默认 10 秒，低负载纪律）")
    parser.add_argument("--browser", action="store_true", help="加跑 headless 真实浏览器支路")
    parser.add_argument("--chrome", default=None, help="浏览器可执行文件路径（缺省自动探测）")
    parser.add_argument("--set", dest="overrides", action="append", default=[],
                        metavar="K=V", help="传给合成源进程的环境变量（A/B 图传参数），可重复")
    parser.add_argument("--gate-fps", type=float, default=None, help="覆盖所有场景帧率门限")
    parser.add_argument("--gate-latency-ms", type=float, default=None, help="覆盖所有场景时延门限")
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--compare-last", action="store_true", help="与历史中同场景上一次结果对比")
    parser.add_argument("--keep-backend", action="store_true", help="调试：测试后保留隔离后端进程")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 汇总")
    args = parser.parse_args()

    if args.list_scenarios:
        for name, cfg in SCENARIOS.items():
            print(f"{name}: {cfg}")
        return 0

    names = [n.strip() for n in args.scenarios.split(",") if n.strip()]
    for n in names:
        if n not in SCENARIOS:
            parser.error(f"未知场景 {n}；可选：{','.join(SCENARIOS)}")
    if "live" in names and not args.backend:
        parser.error("live 场景必须 --backend 指向在跑后端（其车端即被测对象）")

    overrides = {}
    for item in args.overrides:
        if "=" not in item:
            parser.error(f"--set 需要 K=V 形式: {item}")
        k, v = item.split("=", 1)
        overrides[k.strip()] = v.strip()

    repo_root = REPO_ROOT
    own_backend = None
    backend = args.backend
    try:
        if backend is None:
            port = free_port()
            backend = f"http://127.0.0.1:{port}"
            print(f"[编排] 启动隔离后端 {backend} …")
            own_backend = Proc(
                [sys.executable, "-m", "uvicorn", "main:app",
                 "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                cwd=repo_root / "web_ui" / "backend",
                env=clean_env({"DRIVE_WEB_PORT": str(port)}),
                name="backend")
            wait_backend_ready(backend)
        else:
            backend = backend.rstrip("/")
            wait_backend_ready(backend)
            print(f"[编排] 复用在跑后端 {backend}")

        chrome = find_chrome(args.chrome) if args.browser else None
        if args.browser and chrome is None:
            print("[编排] 未找到 Chrome/Chromium，浏览器支路跳过"
                  "（--chrome 指定路径可强制）")
        run_stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        results = []
        all_pass = True

        for name in names:
            cfg = dict(SCENARIOS[name])
            if args.gate_fps is not None:
                cfg["gate_fps"] = args.gate_fps
            if args.gate_latency_ms is not None:
                cfg["gate_latency_ms"] = args.gate_latency_ms

            source = None
            probe = None
            browser = None
            error = None
            try:
                if name != "live":
                    print(f"[{name}] 启动合成源 {cfg['width']}x{cfg['height']}@{cfg['fps']} …")
                    source_args = [
                        sys.executable, str(repo_root / "scripts" / "synthetic_car_video.py"),
                        "--server", f"{backend.replace('http', 'ws', 1)}/api/drive/ws",
                        "--fps", str(cfg["fps"]),
                        "--width", str(cfg["width"]),
                        "--height", str(cfg["height"]),
                        "--probe",
                    ]
                    # 场景显式声明 video_fps 时才传（与内容节拍解耦的口径：
                    # 实车 DRIVE_VIDEO_FPS=60 + 模拟器 20fps 源）；否则沿用合成源默认 60
                    if "video_fps" in cfg:
                        source_args += ["--video-fps", str(cfg["video_fps"])]
                    source = Proc(source_args,
                                  cwd=repo_root,
                                  env=clean_env({**overrides, **cfg.get("env", {})}),
                                  name=f"src-{name}")
                    time.sleep(4.0)  # 等车端 WS 接入并开始推帧
                wait_car_online(backend)

                print(f"[{name}] 回环探针 {args.duration}s（门限 fps≥{cfg['gate_fps']} "
                      f"p95≤{cfg['gate_latency_ms']}ms）…")
                probe = run_probe(repo_root, backend, args.duration,
                                  cfg["gate_fps"], cfg["gate_latency_ms"])

                if args.browser and chrome is not None:
                    print(f"[{name}] headless 浏览器支路 …")
                    browser = run_browser_leg(backend, chrome,
                                              duration=max(args.duration + 20, 50))
            except Exception as exc:  # noqa: BLE001 —— 单场景失败不拦其余场景
                error = str(exc)

            checks = []
            if error is None and probe is not None:
                checks = evaluate_gates(name, cfg, probe, browser,
                                        cfg["gate_fps"], cfg["gate_latency_ms"])
                scenario_pass = all(ok for _, ok, _ in checks)
            else:
                scenario_pass = False
            all_pass = all_pass and scenario_pass

            entry = {
                "ts": run_stamp,
                "scenario": name,
                "params": {"fps": cfg.get("fps"), "width": cfg.get("width"),
                           "height": cfg.get("height"), "overrides": overrides,
                           "duration": args.duration},
                "probe": probe,
                "browser": browser,
                "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
                "pass": scenario_pass,
                "error": error,
            }
            results.append(entry)

            if not args.json:
                status = "PASS" if scenario_pass else "FAIL"
                print(f"[{name}] {status}")
                if probe:
                    e2e = probe.get("e2e_ms", {})
                    print(f"    stamp_fps={probe.get('stamp_fps')} "
                          f"link_fps={probe.get('link_fps')} "
                          f"补帧={probe.get('repeat_frames')} "
                          f"e2e p50={e2e.get('p50')}ms p95={e2e.get('p95')}ms "
                          f"max={e2e.get('max')}ms "
                          f"帧间隔 p95={probe.get('frame_interval_ms', {}).get('p95')}ms")
                if browser:
                    print(f"    浏览器: p50={browser.get('e2e_latency_p50_ms')}ms "
                          f"p95={browser.get('e2e_latency_p95_ms')}ms "
                          f"samples={browser.get('e2e_samples')} "
                          f"fps={browser.get('browser_fps')} "
                          f"inbound={browser.get('inbound_fps')}fps "
                          f"呈现间隔p95={browser.get('browser_p95_frame_interval_ms')}ms "
                          f"稳态窗口={browser.get('browser_steady_windows')} "
                          f"jb={browser.get('jitter_buffer_delay_ms')}ms")
                    print(f"    诊断: display锚 p50={browser.get('e2e_display_p50_ms')}ms "
                          f"p95={browser.get('e2e_display_p95_ms')}ms "
                          f"present锚p95={browser.get('e2e_present_p95_ms')}ms "
                          f"回调迟滞p95={browser.get('callback_late_p95_ms')}ms "
                          f"vsync量子p95={browser.get('vsync_quantum_p95_ms')}ms "
                          f"顶号={browser.get('pts_bumps')} "
                          f"e2e max={browser.get('e2e_latency_max_ms')}ms")
                series = (browser or {}).get("browser_p95_series") or []
                if series:
                    bad = sum(1 for v in series if v > 25)
                    print(f"    呈现间隔 p95 序列（每 2s 窗口）: {series} "
                          f"—— 超 25ms 窗口 {bad}/{len(series)}")
                e2e_series = (browser or {}).get("browser_e2e_p95_series") or []
                if e2e_series:
                    print(f"    浏览器 e2e p95 序列: {e2e_series}")
                for cname, ok, detail in checks:
                    print(f"    {'✓' if ok else '✗'} {cname}（{detail}）")
                if error:
                    print(f"    错误: {error}")
                    if source is not None:
                        print(f"    合成源日志尾部:\n{source.tail(12)}")
            try:
                args.history.parent.mkdir(parents=True, exist_ok=True)
                with args.history.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except OSError as exc:
                print(f"[警告] 历史写入失败: {exc}", file=sys.stderr)

            if source is not None:
                source.stop()

        if args.compare_last and not args.json:
            entries = load_history(args.history)
            for name in names:
                print_compare(entries, name)

        if not args.json:
            print(f"\n[汇总] {'全部通过' if all_pass else '存在失败'} → 历史 {args.history}")
        else:
            print(json.dumps({"pass": all_pass, "results": results},
                             ensure_ascii=False, indent=2))
        return 0 if all_pass else 1
    finally:
        if own_backend is not None:
            if args.keep_backend:
                print(f"[调试] 隔离后端保留中（pid={own_backend.proc.pid}，日志 {own_backend.log.name}）")
            else:
                own_backend.stop()


if __name__ == "__main__":
    sys.exit(main())
