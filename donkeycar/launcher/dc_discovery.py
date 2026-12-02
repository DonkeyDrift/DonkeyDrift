"""Drifter Console（ESP32 Web Console）局域网发现。

固件 v1.7.14 起默认禁用 mDNS/NetBIOS/LLMNR 名称发现
（`DISABLE_WIFI_NAME_DISCOVERY`），无法依赖 `mus4-esp.local` 主机名；
本模块通过探测 `/api/status` 的 MUS4 特征字段（`version=` / `ap_ip=`）
在局域网内定位车辆。仅依赖标准库，供 launcher server 与 tui 共用。
"""

import os
import socket
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

_AP_GATEWAY = "192.168.4.1"  # 车辆 AP 模式下的固定地址
_CACHE_TTL_S = 60.0          # 发现结果缓存秒数，避免每次点击都全网扫描
_PROBE_TIMEOUT_S = 0.6
_SCAN_WORKERS = 48

_cache = {"url": None, "expires": 0.0}
_cache_lock = threading.Lock()


def _local_lan_ip():
    """跨平台获取可用于局域网扫描的 IPv4。

    优先复用 provisioning.detect_lan_ip()（VPN/TUN 感知）；再走
    socket UDP 选路探测；最后才按平台尝试系统接口命令。
    不再依赖 Linux-only 的 ``hostname -I``。
    """
    try:
        from donkeycar.parts.provisioning import detect_lan_ip
        ip = detect_lan_ip()
        if ip:
            return ip
    except Exception:
        pass
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("192.0.2.1", 9))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        finally:
            sock.close()
    except Exception:
        pass
    if os.name == "nt":
        import subprocess
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '127.*' -and $_.IPAddress -ne '169.254.*'} | Sort-Object InterfaceMetric | Select-Object -First 1 -ExpandProperty IPAddress)"],
                text=True, stderr=subprocess.DEVNULL)
            ip = out.strip()
            if ip:
                return ip
        except Exception:
            pass
    else:
        import subprocess
        try:
            out = subprocess.check_output(
                ["hostname", "-I"], text=True, stderr=subprocess.DEVNULL).strip()
            for ip in out.split():
                if ip.startswith("192.168."):
                    return ip
            for ip in out.split():
                if not ip.startswith("127.") and not ip.startswith("198.18."):
                    return ip
        except Exception:
            pass
    return None


def _probe(ip):
    """探测 http://<ip>/api/status 是否为 MUS4 Drifter Console，是则返回首页 URL。"""
    try:
        with urllib.request.urlopen(
            f"http://{ip}/api/status", timeout=_PROBE_TIMEOUT_S
        ) as resp:
            if resp.status != 200:
                return None
            text = resp.read(4096).decode("utf-8", "ignore")
        if "version=" in text and "ap_ip=" in text:
            return f"http://{ip}/"
    except Exception:
        pass
    return None


def _scan_subnet():
    """并行扫描本机所在 /24 网段，返回首个命中的 Drifter Console URL。"""
    local_ip = _local_lan_ip()
    if not local_ip:
        return None
    prefix = local_ip.rsplit(".", 1)[0]
    candidates = [
        f"{prefix}.{i}" for i in range(1, 255)
        if f"{prefix}.{i}" != local_ip
    ]
    with ThreadPoolExecutor(max_workers=_SCAN_WORKERS) as pool:
        for url in pool.map(_probe, candidates):
            if url:
                return url
    return None


def find_drifter_console(force=False):
    """定位 Drifter Console，返回其 URL（如 http://192.168.3.x/），找不到返回 None。

    顺序：60 秒缓存 → 车辆 AP 固定地址 192.168.4.1 → 本机所在 /24 网段并行扫描。
    """
    now = time.monotonic()
    with _cache_lock:
        if not force and _cache["url"] and now < _cache["expires"]:
            return _cache["url"]

    # 先探车辆 AP 固定地址（连接车辆 AP 时立即命中，免全网扫描），
    # 未命中再并行扫描本机所在 /24 网段（车辆连家用 Wi-Fi 走 DHCP 的场景）
    url = _probe(_AP_GATEWAY)
    if url is None:
        url = _scan_subnet()

    if url:
        with _cache_lock:
            _cache["url"] = url
            _cache["expires"] = time.monotonic() + _CACHE_TTL_S
    return url
