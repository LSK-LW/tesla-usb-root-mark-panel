#!/usr/bin/env python3
"""车机 Root SSH 通道后端。

提供：
  * 本机网卡/IP/MAC 探测（macOS / Linux / Windows）
  * 每套安装独立生成 SSH 密钥（id_tesla / id_rev / host_rev_key，保存在运行时目录）
  * 生成车机侧 fixip.sh（独立 sshd:2222 + revwatch 反向隧道守护）
  * 内嵌 HTTP 服务 :8000（只分发 /fixip.sh）与反向 SSH 服务 :2222（asyncssh，可选依赖）
  * 通过反向隧道（127.0.0.1:2200）执行远程命令 / 读取车机 N-2 扇区做检查
"""
from __future__ import annotations

import asyncio
import atexit
import base64
import importlib
import ipaddress
import json
import os
import platform
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
ASSET_DIR = ROOT / "rootssh"
FIXIP_TEMPLATE = ASSET_DIR / "fixip.template.sh"

TUNNEL_HOST = "127.0.0.1"
TUNNEL_PORT = 2200
TUNNEL_PORT_ALT = 2201
CAR_SSHD_PORT = 2222
SSH_USER = "root"
REV_USER = "rev"

FIXIP_CONTENT_TYPE = "text/x-shellscript; charset=utf-8"


class KitError(Exception):
    """可展示给用户的错误。"""


# --------------------------------------------------------------------------- #
# 运行时目录 / 端口
# --------------------------------------------------------------------------- #
def runtime_dir() -> Path:
    raw = os.environ.get("ROOTSSH_RUNTIME") or str(ROOT / "rootssh_runtime")
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def keys_dir() -> Path:
    path = runtime_dir() / "keys"
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _env_port(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        value = default
    return value if 1 <= value <= 65535 else default


def http_port() -> int:
    return _env_port("ROOTSSH_HTTP_PORT", 8000)


def rev_port() -> int:
    return _env_port("ROOTSSH_REV_PORT", 2222)


def key_paths() -> dict:
    base = keys_dir()
    return {
        "tesla": base / "id_tesla",
        "rev": base / "id_rev",
        "host_rev": base / "host_rev_key",
    }


def keys_exist() -> bool:
    paths = key_paths()
    return all(p.exists() and Path(str(p) + ".pub").exists() for p in paths.values())


# --------------------------------------------------------------------------- #
# SSH 密钥（每套安装唯一，不把私钥写进仓库）
# --------------------------------------------------------------------------- #
def _keygen_exe() -> str:
    exe = shutil.which("ssh-keygen")
    if exe:
        return exe
    if platform.system() == "Windows":
        root = os.environ.get("SystemRoot") or r"C:\Windows"
        candidate = Path(root) / "System32" / "OpenSSH" / "ssh-keygen.exe"
        if candidate.exists():
            return str(candidate)
    raise KitError("未找到 ssh-keygen：请确认已安装 OpenSSH 客户端（macOS/Linux 自带；Windows 10/11 自带 OpenSSH 客户端）")


def ensure_keys() -> dict:
    """确保三套密钥存在（首次运行时用 ssh-keygen 生成 ed25519 密钥）。"""
    paths = key_paths()
    specs = (("tesla", "tesla-usb-root-tesla"), ("rev", "tesla-usb-root-rev"), ("host_rev", "tesla-usb-root-host"))
    keygen = None
    for name, comment in specs:
        priv = paths[name]
        pub = Path(str(priv) + ".pub")
        if priv.exists() and pub.exists():
            try:
                os.chmod(priv, 0o600)
            except OSError:
                pass
            continue
        if keygen is None:
            keygen = _keygen_exe()
        # 只有公钥或只有私钥时先尝试修复
        if priv.exists() and not pub.exists():
            proc = subprocess.run([keygen, "-y", "-f", str(priv)], capture_output=True, text=True, timeout=15)
            if proc.returncode == 0 and proc.stdout.strip():
                pub.write_text(proc.stdout.strip() + "\n", encoding="utf-8")
                try:
                    os.chmod(priv, 0o600)
                except OSError:
                    pass
                continue
        for stale in (priv, pub):
            try:
                stale.unlink()
            except OSError:
                pass
        proc = subprocess.run(
            [keygen, "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", str(priv)],
            capture_output=True, text=True, timeout=20,
        )
        if proc.returncode != 0 or not priv.exists() or not pub.exists():
            detail = (proc.stderr or proc.stdout or "").strip() or "ssh-keygen 返回非零"
            raise KitError(f"生成 SSH 密钥失败：{detail}")
        try:
            os.chmod(priv, 0o600)
        except OSError:
            pass
    return paths


# --------------------------------------------------------------------------- #
# 本机网卡 / IP / MAC
# --------------------------------------------------------------------------- #
def _usable_ip(ip: str) -> bool:
    return not (ip.startswith("127.") or ip.startswith("169.254.") or ip == "0.0.0.0")


def is_private_ipv4(ip: str) -> bool:
    """RFC1918 私有地址（与原项目一致：10/8、172.16-31/12、192.168/16）。"""
    parts = ip.split(".")
    try:
        a, b = int(parts[0]), int(parts[1])
    except (ValueError, IndexError):
        return False
    if a == 10:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 192 and b == 168:
        return True
    return False


_VIRTUAL_IF_PREFIX = ("utun", "tun", "tap", "awdl", "llw", "bridge", "vmenet", "vmnet", "vnic", "docker", "br-", "veth", "zt", "tailscale")


def parse_ifconfig(text: str) -> list[dict]:
    """解析 macOS / Linux 的 ifconfig 输出，返回 [{name, ip, mac}]。"""
    result: list[dict] = []
    current = None
    mac = ""
    ip = ""
    for line in text.splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+):\s", line)
        if m:
            if current and ip:
                result.append({"name": current, "ip": ip, "mac": mac.lower()})
            current, mac, ip = m.group(1), "", ""
            em = re.search(r"ether ([0-9a-fA-F:]{17})", line)
            if em:
                mac = em.group(1)
            continue
        if current is None:
            continue
        em = re.search(r"ether ([0-9a-fA-F:]{17})", line)
        if em:
            mac = em.group(1)
        im = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)\s", line)
        if im:
            ip = im.group(1)
    if current and ip:
        result.append({"name": current, "ip": ip, "mac": mac.lower()})
    return result


def parse_linux_ip_addr(text: str) -> list[dict]:
    """解析 `ip -o -4 addr show`，例如 `2: eth0    inet 192.168.1.5/24 brd ...`。"""
    out: list[dict] = []
    seen = set()
    for line in text.splitlines():
        m = re.match(r"^\d+:\s+([^:@\s]+)(?:@\S+)?\s+inet\s+(\d+\.\d+\.\d+\.\d+)/", line)
        if not m:
            continue
        name, ip = m.group(1), m.group(2)
        if name in seen:
            continue
        seen.add(name)
        mac = ""
        try:
            mac = (Path("/sys/class/net") / name / "address").read_text(encoding="utf-8").strip().lower()
        except OSError:
            pass
        out.append({"name": name, "ip": ip, "mac": mac})
    return out


def parse_windows_nics(data) -> list[dict]:
    """解析 Windows PowerShell 返回的网卡 JSON（dict 或 list）。"""
    if isinstance(data, dict):
        items = data.get("nics") if "nics" in data else [data]
    elif isinstance(data, list):
        items = data
    else:
        return []
    out: list[dict] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        ip = str(item.get("ip") or "").strip()
        name = str(item.get("name") or "").strip()
        if not ip or not name:
            continue
        mac = str(item.get("mac") or "").replace("-", ":").strip().lower()
        out.append({"name": name, "ip": ip, "mac": mac, "gateway": str(item.get("gateway") or "").strip()})
    return out


def _powershell_exe() -> str:
    exe = shutil.which("powershell.exe") or shutil.which("powershell")
    if exe:
        return exe
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.exists():
        return str(candidate)
    raise KitError("未找到 powershell.exe（Windows 10/11 系统自带）")


_WIN_NIC_PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$out = @()
try {
  $cfgs = Get-NetIPConfiguration -ErrorAction Stop | Where-Object { $_.IPv4Address -and $_.NetAdapter.Status -eq 'Up' }
  foreach ($c in $cfgs) {
    $ip = @($c.IPv4Address)[0].IPAddress
    $mac = ([string]$c.NetAdapter.MacAddress).Replace('-',':').ToLower()
    $gw = ''
    try { $gw = @($c.IPv4DefaultGateway)[0].NextHop } catch { }
    $out += [pscustomobject]@{ name = [string]$c.InterfaceAlias; ip = [string]$ip; mac = [string]$mac; gateway = [string]$gw }
  }
} catch { }
if (@($out).Count -eq 0) {
  Get-CimInstance Win32_NetworkAdapterConfiguration -Filter "IPEnabled=TRUE" | ForEach-Object {
    $ip = @($_.IPAddress | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' })[0]
    if ($ip) {
      $gw = @($_.DefaultIPGateway | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' })[0]
      $out += [pscustomobject]@{ name = [string]$_.Description; ip = [string]$ip; mac = ([string]$_.MACAddress).Replace('-',':').ToLower(); gateway = [string]$gw }
    }
  }
}
$result = @{ ok = $true; nics = @($out) }
"""


def _run_windows_nics(timeout: int = 25) -> list[dict]:
    out_file = Path(tempfile.gettempdir()) / f"tesla_rootssh_nics_{uuid.uuid4().hex}.json"
    escaped = str(out_file).replace("'", "''")
    script = _WIN_NIC_PS + (
        f"\n[System.IO.File]::WriteAllText('{escaped}', ($result | ConvertTo-Json -Depth 5 -Compress), "
        "(New-Object System.Text.UTF8Encoding($false)))\n"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            [_powershell_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True, timeout=timeout,
        )
        if not out_file.exists():
            err = (proc.stderr or b"").decode("utf-8", "replace").strip()
            raise KitError(f"PowerShell 未返回网卡信息{('：' + err) if err else ''}")
        data = json.loads(out_file.read_text(encoding="utf-8-sig"))
    finally:
        try:
            out_file.unlink()
        except OSError:
            pass
    return parse_windows_nics(data)


def _default_route_ip(nics: list[dict]) -> str:
    sysname = platform.system()
    if sysname == "Darwin":
        try:
            out = subprocess.run(["route", "-n", "get", "default"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r"interface:\s*(\S+)", out)
            if m:
                for nic in nics:
                    if nic["name"] == m.group(1):
                        return nic["ip"]
        except Exception:  # noqa: BLE001
            pass
    elif sysname == "Linux":
        try:
            out = subprocess.run(["ip", "-4", "route", "get", "1.1.1.1"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)", out)
            if m:
                return m.group(1)
        except Exception:  # noqa: BLE001
            pass
    elif sysname == "Windows":
        for nic in nics:
            if nic.get("gateway"):
                return nic["ip"]
    return ""


def _enumerate_nics() -> list[dict]:
    sysname = platform.system()
    if sysname == "Windows":
        raw = _run_windows_nics()
    elif sysname == "Linux":
        out = ""
        if shutil.which("ip"):
            out = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=6).stdout
        raw = parse_linux_ip_addr(out) if out else []
        if not raw:
            out2 = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=6).stdout
            raw = parse_ifconfig(out2)
    else:
        out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=6).stdout
        raw = parse_ifconfig(out)
    out: list[dict] = []
    for item in raw:
        ip = item["ip"]
        if not _usable_ip(ip):
            continue
        out.append({
            "name": item["name"], "ip": ip, "mac": item.get("mac", ""),
            "private": is_private_ipv4(ip), "gateway": item.get("gateway", ""), "primary": False,
        })
    primary = _default_route_ip(raw)
    if primary:
        # 只有默认路由落在 RFC1918 私网地址上时才视为首选（排除 VPN utun 的 198.18 等地址）
        if not any(n["ip"] == primary and n["private"] for n in out):
            primary = ""
    if primary:
        for nic in out:
            if nic["ip"] == primary:
                nic["primary"] = True
                break
    if not any(n["primary"] for n in out):
        physical = [n for n in out if n["private"] and not n["name"].lower().startswith(_VIRTUAL_IF_PREFIX)]
        for nic in physical or [n for n in out if n["private"]]:
            nic["primary"] = True
            break
    # primary 排在最前，其次非虚拟物理网卡，再按私网优先
    out.sort(key=lambda n: (
        0 if n["primary"] else 1,
        1 if n["name"].lower().startswith(_VIRTUAL_IF_PREFIX) else 0,
        0 if n["private"] else 1,
    ))
    return out


_NIC_CACHE = {"ts": 0.0, "nics": []}
_NIC_LOCK = threading.Lock()


def list_nics(force: bool = False) -> list[dict]:
    with _NIC_LOCK:
        if not force and _NIC_CACHE["nics"] and time.time() - _NIC_CACHE["ts"] < 3.0:
            return [dict(n) for n in _NIC_CACHE["nics"]]
    try:
        nics = _enumerate_nics()
    except Exception as exc:  # noqa: BLE001
        raise KitError(f"探测本机网卡失败：{exc}") from exc
    with _NIC_LOCK:
        _NIC_CACHE["ts"] = time.time()
        _NIC_CACHE["nics"] = nics
    return [dict(n) for n in nics]


def primary_ip() -> str:
    for nic in list_nics():
        if nic.get("primary"):
            return nic["ip"]
    return ""


def find_nic(ip: str) -> dict | None:
    for nic in list_nics(force=True):
        if nic["ip"] == ip:
            return nic
    return None


# --------------------------------------------------------------------------- #
# 触发命令 / fixip.sh 生成
# --------------------------------------------------------------------------- #
def normalize_ips(ips) -> list[str]:
    if isinstance(ips, str):
        ips = [ips]
    out: list[str] = []
    for raw in ips or []:
        value = str(raw or "").strip()
        if not value:
            continue
        try:
            ipaddress.IPv4Address(value)
        except ValueError as exc:
            raise KitError(f"无效的 IPv4 地址：{value}") from exc
        if value not in out:
            out.append(value)
    return out


def _trigger_ips(ips) -> list[str]:
    """触发命令里预置的候选电脑 IP：所选网卡优先，再补本机其它私网网卡 IP。"""
    out: list[str] = []
    try:
        out.extend(normalize_ips(ips))
    except KitError:
        pass
    try:
        for nic in _cached_nics():
            ip = str(nic.get("ip") or "")
            if ip and nic.get("private") and ip not in out:
                out.append(ip)
    except Exception:  # noqa: BLE001
        pass
    return out


def _build_trigger(token: str, mac: str, ip_list, port: int) -> str:
    iplist = " ".join(ip_list)
    return (
        "/bin/sh -c 'F=/home/tesla/fixip.sh;P=$F.n;rm -f $F $P*;"
        f'(T={token};M={mac};I="{iplist}";'
        f'C(){{ curl -fs -m2 -o $P$1 "http://$1:{port}/fixip.sh?t=$T"&&mv $P$1 $F;}};'
        'G=$(ip ro|awk "/def/{print \\$3;exit}");'
        'for H in $(ip n|awk "/$M/{print\\$1}") $G $I;do C $H&&break;done;'
        '[ -s $F ]||{ S=${G%.*};for i in $(seq 254 -1 1);do (C $S.$i)&[ $((i%32)) = 0 ]&&wait;done;wait;};'
        "[ -s $F ]&&sh $F)>/dev/null 2>&1&'"
    )


def trigger_command(ips, mac: str = "") -> str:
    """生成写到 U 盘 N-2 扇区的 REMOVE_CMD 命令（≤474 字节，由 core.validate_command 复核）。

    四个关键点：
    1. 同步先删除车机上残留的旧 /home/tesla/fixip.sh（原作者/旧电脑/旧 U 盘留下的文件，
       内含旧密钥与旧 token），随后立即返回，不占用车机 udev 事件处理；绝不会因为
       下载失败而误执行老文件。
    2. 自动发现放到后台执行：按「ARP 表匹配电脑 MAC → 默认网关 → U 盘里预置的电脑 IP
       （所选网卡 + 本机其它私网网卡）→ 网关同网段 /24 32 并发、倒序（254→1）扫描」找到
       运行 HTTP 的电脑，拉到 fixip.sh 后原子 mv 覆盖再执行。每个并发写独立临时文件，
       避免相互覆盖。
    3. 子网前缀取自默认网关（`S=${G%.*}`），不会再取到 lo 的 127.0.0 导致扫描落空。
    4. 不把单个电脑 IP 写死：预置 IP 只是候选之一，换 Wi-Fi、换网段、换电脑、换 U 盘
       都能靠网关 / 同网段扫描自适配；IP 较多时按 474 字节上限尽量多写。
    """
    token = fixip_token()
    safe_mac = (mac or "").lower()
    if not re.match(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$", safe_mac):
        safe_mac = "no-mac"
    port = http_port()
    chosen: list[str] = []
    cmd = _build_trigger(token, safe_mac, chosen, port)
    if len(cmd) > 474:
        raise KitError(f"触发命令长度 {len(cmd)} 字节，超过 474 字节上限")
    for ip in _trigger_ips(ips):
        trial = _build_trigger(token, safe_mac, chosen + [ip], port)
        if len(trial) <= 474:
            chosen.append(ip)
            cmd = trial
        elif not chosen:
            raise KitError(f"触发命令长度 {len(trial)} 字节，超过 474 字节上限")
        else:
            break
    return cmd


def fixip_token() -> str:
    """fixip.sh 分发链接的随机 token（写入 runtime 目录，0600；不给未授权同网段主机）。"""
    path = runtime_dir() / "fixip_token"
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        value = ""
    if len(value) < 16:
        value = secrets.token_urlsafe(16)
        try:
            path.write_text(value + "\n", encoding="utf-8")
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except OSError:
            pass
    return value


def _fixip_ips(selected_ip: str) -> list[str]:
    ips = normalize_ips([selected_ip])
    try:
        for nic in list_nics():
            if nic["ip"] not in ips and nic["private"]:
                ips.append(nic["ip"])
    except Exception:  # noqa: BLE001
        pass
    return ips


def render_fixip(ips, mac: str = "") -> dict:
    values = normalize_ips(ips)
    if not values:
        raise KitError("没有可用的电脑 IP，无法生成 fixip.sh")
    if not FIXIP_TEMPLATE.exists():
        raise KitError(f"缺少模板文件：{FIXIP_TEMPLATE}")
    keys = ensure_keys()
    tesla_pub = " ".join(Path(str(keys["tesla"]) + ".pub").read_text(encoding="utf-8").split()[:2])
    rev_priv = keys["rev"].read_text(encoding="utf-8").strip()
    safe_mac = mac.lower() if re.match(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$", (mac or "").lower()) else "no-mac"
    text = FIXIP_TEMPLATE.read_text(encoding="utf-8")
    text = text.replace("__TESLA_AUTH_PUBKEY__", tesla_pub)
    text = text.replace("__REV_PRIVATE_KEY__", rev_priv)
    text = text.replace("__PC_MAC__", safe_mac)
    text = text.replace("__PC_IPS__", " ".join(values))
    text = text.replace("__REV_PORT__", str(rev_port()))
    text = text.replace("__HTTP_PORT__", str(http_port()))
    text = text.replace("__FIXIP_TOKEN__", fixip_token())
    if re.search(r"__[A-Z_]+__", text):
        raise KitError("fixip.sh 模板中仍有未替换的占位符")
    dst = runtime_dir() / "fixip.sh"
    # 车机 busybox ash 会把 CRLF 的 \r 当成命令的一部分（do\r / fi\r）导致整份脚本解析失败，
    # 因此必须强制以 LF 写出，不能用 write_text 走 Windows 默认的换行翻译。
    with dst.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    try:
        os.chmod(dst, 0o755)
    except OSError:
        pass
    meta = {"ips": values, "mac": "" if safe_mac == "no-mac" else safe_mac,
            "http_port": http_port(), "rev_port": rev_port(),
            "created_at": datetime.now().isoformat(timespec="seconds")}
    (runtime_dir() / "fixip_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"path": str(dst), "size": len(text.encode("utf-8")), **meta}


def fixip_meta() -> dict:
    path = runtime_dir() / "fixip.sh"
    meta_path = runtime_dir() / "fixip_meta.json"
    out = {"exists": path.exists(), "size": path.stat().st_size if path.exists() else 0}
    if meta_path.exists():
        try:
            out.update(json.loads(meta_path.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            pass
    return out


# --------------------------------------------------------------------------- #
# 内嵌 HTTP :8000（只分发 /fixip.sh）
# --------------------------------------------------------------------------- #
_http_lock = threading.Lock()
_http = {"server": None, "thread": None, "error": None, "started_at": None}
_http_logs: deque = deque(maxlen=120)


def _service_log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    _http_logs.append(line)
    try:
        with (runtime_dir() / "agent_srv.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
    except OSError:
        pass


class _FixipHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "TeslaRootSSH-Server/1.0"

    def log_message(self, fmt, *args):  # noqa: A003
        return

    def _respond(self, code: int, body: bytes, ctype: str = "text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ("/fixip.sh", "/"):
            given = (parse_qs(parsed.query).get("t") or [""])[0]
            if not given or not secrets.compare_digest(given.encode("utf-8", "replace"), fixip_token().encode("utf-8")):
                self._respond(404, b"not found")
                _service_log(f"GET /fixip.sh -> 404 (invalid token) from {self.client_address[0]}")
                return
            target = runtime_dir() / "fixip.sh"
            if target.exists():
                body = target.read_bytes()
                self._respond(200, body, FIXIP_CONTENT_TYPE)
                _service_log(f"GET /fixip.sh -> {len(body)}B from {self.client_address[0]}")
            else:
                self._respond(404, b"fixip.sh not generated")
                _service_log(f"GET /fixip.sh -> 404 (not generated) from {self.client_address[0]}")
        elif path.startswith("/b/"):
            # 极简信标：不依赖 --data-urlencode / -G，任何 curl/wget 都能打
            tag = path[3:].split("/")[0][:300]
            _service_log("BEACON: " + tag + " from " + self.client_address[0])
            self._respond(200, b"ok")
        elif path == "/diag":
            given = (parse_qs(parsed.query).get("t") or [""])[0]
            if not given or not secrets.compare_digest(given.encode("utf-8", "replace"), fixip_token().encode("utf-8")):
                self._respond(404, b"not found")
                _service_log("GET /diag -> 404 (stale car fixip.sh / token mismatch) from "
                             + self.client_address[0])
                return
            msg = (parse_qs(parsed.query).get("d") or [""])[0]
            _service_log("DIAG: " + " | ".join(msg.splitlines())[:2000])
            self._respond(200, b"ok")
            _service_log(f"GET /diag -> 200 from {self.client_address[0]}")
        elif path == "/healthz":
            self._respond(200, b"ok")
        else:
            self._respond(404, b"not found")
            _service_log(f"GET {path} -> 404 from {self.client_address[0]}")

    def do_HEAD(self):  # noqa: N802
        self.do_GET()


class _FixipServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def http_running() -> bool:
    return _http["server"] is not None and bool(_http["thread"] and _http["thread"].is_alive())


def http_start(ips, mac: str = "", bind_host: str = "0.0.0.0") -> dict:
    """生成 fixip.sh 并启动 HTTP:8000（若已启动则只刷新 fixip.sh）。"""
    info = render_fixip(ips, mac)
    with _http_lock:
        if http_running():
            _service_log("fixip.sh updated (server already running)")
            return {"ok": True, "already": True, "port": http_port(), "fixip": info}
        if not _http["server"]:
            try:
                server = _FixipServer((bind_host, http_port()), _FixipHandler)
            except OSError as exc:
                _http["error"] = f"HTTP 端口 {http_port()} 启动失败（可能被占用）：{exc}"
                return {"ok": False, "error": _http["error"], "port": http_port()}
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.15},
                                      daemon=True, name="rootssh-http")
            _http.update(server=server, thread=thread, error=None, started_at=time.time())
            thread.start()
            _service_log(f"READY http://{bind_host}:{http_port()} (serving /fixip.sh)")
        return {"ok": True, "port": http_port(), "fixip": info}


def http_stop() -> dict:
    with _http_lock:
        server = _http.get("server")
        thread = _http.get("thread")
        _http.update(server=None, thread=None)
    if server is not None:
        try:
            server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            server.server_close()
        except Exception:  # noqa: BLE001
            pass
        _service_log(f"stopped HTTP:{http_port()}")
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=1.5)
    return {"ok": True}


# --------------------------------------------------------------------------- #
# 可选依赖 asyncssh（安装到 runtime/pydeps，不污染系统 Python）
# --------------------------------------------------------------------------- #
def ensure_pydeps_path() -> Path:
    deps = runtime_dir() / "pydeps"
    # Windows 内嵌包把依赖放在 runtime/pydeps（紧邻嵌入式 python.exe）
    for candidate in (deps, ROOT / "runtime" / "pydeps"):
        if candidate.is_dir():
            value = str(candidate)
            if value not in sys.path:
                sys.path.insert(0, value)
    importlib.invalidate_caches()
    return deps


def _load_asyncssh():
    ensure_pydeps_path()
    try:
        import asyncssh  # type: ignore
        return asyncssh
    except Exception:  # noqa: BLE001
        return None


def deps_info() -> dict:
    mod = _load_asyncssh()
    return {
        "asyncssh": mod is not None,
        "version": getattr(mod, "__version__", None) if mod is not None else None,
        "pydeps": str(runtime_dir() / "pydeps"),
        "port": rev_port(),
        "pip_hint": f'"{sys.executable}" -m pip install --target "{runtime_dir() / "pydeps"}" asyncssh',
        "available": mod is not None,
    }


def install_asyncssh(progress=None) -> dict:
    """用当前 Python 的 pip 把 asyncssh 安装到 runtime/pydeps（仅本工具使用）。"""
    if _load_asyncssh() is not None:
        return {"ok": True, "deps": deps_info(), "message": "asyncssh 已内置，无需安装"}
    deps = runtime_dir() / "pydeps"
    deps.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--upgrade",
        "--target", str(deps), "asyncssh",
    ]
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    lines: list[str] = []
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", env=env)
    except OSError as exc:
        return {"ok": False, "error": f"无法运行 pip：{exc}", "logs": [], "deps": deps_info()}
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip()
            if line:
                lines.append(line)
                if progress:
                    try:
                        progress(line)
                    except Exception:  # noqa: BLE001
                        pass
        rc = proc.wait(timeout=240)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "error": "安装 asyncssh 超时（240 秒）", "logs": lines[-40:], "deps": deps_info()}
    info = deps_info()
    if rc != 0 or not info["asyncssh"]:
        tail = "\n".join(lines[-8:]) if lines else "pip 返回非零且未找到模块"
        if any("No module named pip" in x for x in lines):
            tail = ("当前 Python 没有 pip（Windows 内嵌的官方嵌入式 Python 默认不带 pip），"
                    "请重新下载最新版 Tesla-Mark-Panel-Windows-v1.0.5.zip（已内置 asyncssh 依赖），"
                    "或在终端执行 python -m ensurepip 后重试")
        return {"ok": False, "error": "安装 asyncssh 失败：" + tail, "logs": lines[-40:], "deps": info}
    return {"ok": True, "logs": lines[-30:], "deps": info, "message": "asyncssh 已安装，可启动反向 SSH 服务"}


# --------------------------------------------------------------------------- #
# 反向 SSH 服务 :2222（asyncssh）
# --------------------------------------------------------------------------- #
_rev_lock = threading.Lock()
_rev = {
    "thread": None, "loop": None, "server": None, "stop": None,
    "error": None, "started_at": None, "logs": deque(maxlen=200),
}


def _rev_log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    _rev["logs"].append(line)
    try:
        with (runtime_dir() / "rev_ssh.log").open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')} {msg}\n")
    except OSError:
        pass


def rev_running() -> bool:
    thread = _rev.get("thread")
    return bool(thread and thread.is_alive() and _rev.get("server") is not None)


def rev_start() -> dict:
    with _rev_lock:
        if rev_running():
            return {"ok": True, "already": True, "port": rev_port()}
        asyncssh = _load_asyncssh()
        if asyncssh is None:
            return {
                "ok": False, "missing_dep": True,
                "error": "缺少可选依赖 asyncssh：请点击「安装 asyncssh」或运行 pip install asyncssh 后重试",
            }
        keys = ensure_keys()

        def _pubkey_material(key_obj) -> str:
            data = key_obj.export_public_key()
            if isinstance(data, bytes):
                data = data.decode("ascii", "replace")
            return " ".join(str(data).split()[:2])

        try:
            authorized = _pubkey_material(asyncssh.import_public_key(
                Path(str(keys["rev"]) + ".pub").read_text(encoding="utf-8")
            ))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"读取反向 SSH 公钥失败：{exc}"}
        ready = threading.Event()
        info: dict = {"loop": None, "server": None, "error": None, "stop": None}

        def runner():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                async def probe_tunnel(timeout: float = 5.0) -> bool:
                    """经 2200 做一次真实 SSH 认证 + 执行，判断隧道是否真的可用。"""
                    try:
                        async with asyncssh.connect(
                            TUNNEL_HOST, TUNNEL_PORT, username=SSH_USER,
                            client_keys=[str(keys["tesla"])], known_hosts=None,
                            login_timeout=timeout, connect_timeout=timeout,
                        ) as conn:
                            res = await conn.run("true", timeout=timeout)
                            return res.exit_status == 0
                    except Exception:  # noqa: BLE001
                        return False

                async def drop_if_stale(holder):
                    """新连接到来时快速探活旧 holder：僵死就立刻释放，让车机马上接管。"""
                    ok = await probe_tunnel(4.0)
                    if not ok and info.get("holder") is holder:
                        _rev_log("probe: 旧 holder 已僵死，立即释放给重连的车机")
                        try:
                            holder.close()
                        except Exception:  # noqa: BLE001
                            pass

                class RevSSHServer(asyncssh.SSHServer):
                    def connection_made(self, conn):
                        try:
                            peer = conn.get_extra_info("peername")
                        except Exception:  # noqa: BLE001
                            peer = None
                        _rev_log(f"connection made from {peer}")
                        self._conn = conn
                        conns = info.setdefault("conns", [])
                        conns[:] = [(c, t) for c, t in conns if c is not conn][-8:]
                        conns.append((conn, time.monotonic()))

                    def connection_lost(self, exc):
                        if info.get("holder") is getattr(self, "_conn", None):
                            info["holder"] = None
                            _tunnel_probe["at"] = 0.0
                            _rev_log("2200 holder released")
                        _rev_log(f"connection lost: {exc!r}")

                    def begin_auth(self, username):
                        return True

                    def public_key_auth_supported(self):
                        return True

                    def validate_public_key(self, username, key):
                        try:
                            key_ok = _pubkey_material(key) == authorized
                        except Exception:  # noqa: BLE001
                            key_ok = False
                        ok = username == REV_USER and key_ok
                        _rev_log(f"auth key user={username} ok={ok}")
                        return ok

                    def server_requested(self, listen_host, listen_port):
                        ok = listen_host in ("127.0.0.1", "localhost", "::1") and listen_port in (TUNNEL_PORT, TUNNEL_PORT_ALT)
                        if ok:
                            holder = info.get("holder")
                            conn = getattr(self, "_conn", None)
                            if holder is not None and holder is not conn:
                                closed = False
                                try:
                                    closed = holder.is_closed()
                                except Exception:  # noqa: BLE001
                                    closed = False
                                if not closed:
                                    # 新连接到来说明车机正在重连：拒绝重复转发，同时后台快速探活
                                    # 旧 holder；若旧 holder 已僵死（车机断网/休眠残留），立刻释放，
                                    # 车机下一轮重试（约 2~5 秒）即可接管 2200。
                                    try:
                                        loop.create_task(drop_if_stale(holder))
                                    except Exception:  # noqa: BLE001
                                        pass
                                    _rev_log("server_requested: duplicate forward refused (probing holder)")
                                    return False
                                _rev_log("server_requested: replacing closed holder")
                            info["holder"] = conn
                            _tunnel_probe["at"] = 0.0
                            _rev_log(f"server_requested {listen_host}:{listen_port} allowed=True (holder acquired)")
                        else:
                            _rev_log(f"server_requested {listen_host}:{listen_port} allowed=False")
                        return ok

                async def main():
                    stop_event = asyncio.Event()
                    info["stop"] = stop_event
                    common = dict(
                        server_host_keys=[str(keys["host_rev"])], reuse_address=True, encoding=None,
                        keepalive_interval=120, keepalive_count_max=30, tcp_keepalive=True,
                    )
                    try:
                        # 新版 asyncssh（2.22+）才支持这两个参数；旧版直接传会 TypeError
                        server = await asyncssh.create_server(
                            RevSSHServer, "0.0.0.0", rev_port(),
                            max_startups=None, max_sessions=None, **common,
                        )
                    except TypeError:
                        server = await asyncssh.create_server(RevSSHServer, "0.0.0.0", rev_port(), **common)
                    info["server"] = server
                    info["loop"] = loop
                    _rev_log(f"listening on 0.0.0.0:{rev_port()}")
                    ready.set()

                    async def health_watch():
                        """真实 SSH 认证探活；连续两次失败即释放 holder，让车机新连接接管。"""
                        fails = 0
                        while not stop_event.is_set():
                            try:
                                await asyncio.sleep(5)
                            except asyncio.CancelledError:
                                break
                            if stop_event.is_set():
                                break
                            holder = info.get("holder")
                            if holder is None:
                                fails = 0
                                continue
                            ok = await probe_tunnel(5.0)
                            fails = 0 if ok else fails + 1
                            if fails >= 2 and info.get("holder") is holder:
                                _rev_log("health: 2200 连续两次真实 SSH 探活失败，释放僵死 holder")
                                try:
                                    holder.close()
                                except Exception:  # noqa: BLE001
                                    pass
                                fails = 0

                    health_task = asyncio.create_task(health_watch())
                    try:
                        await stop_event.wait()
                    finally:
                        health_task.cancel()
                        server.close()
                        try:
                            await server.wait_closed()
                        except Exception:  # noqa: BLE001
                            pass
                        _rev_log("stopped")

                loop.run_until_complete(main())
            except Exception as exc:  # noqa: BLE001
                info["error"] = str(exc)
                _rev_log(f"error: {exc}")
                ready.set()
            finally:
                try:
                    loop.close()
                except Exception:  # noqa: BLE001
                    pass

        thread = threading.Thread(target=runner, daemon=True, name="rootssh-rev")
        _rev.update(thread=thread, loop=None, server=None, stop=None, error=None, started_at=time.time(), logs=deque(maxlen=200))
        thread.start()
        ready.wait(7)
        if info["server"] is None:
            err = info["error"] or "启动超时（端口可能被占用）"
            _rev.update(thread=None, loop=None, server=None, stop=None, error=err)
            _rev_log(f"start failed: {err}")
            return {"ok": False, "error": f"反向 SSH 端口 {rev_port()} 启动失败：{err}"}
        _rev.update(thread=thread, loop=info["loop"], server=info["server"], stop=info["stop"], error=None)
        return {"ok": True, "port": rev_port()}


def rev_stop() -> dict:
    thread = _rev.get("thread")
    loop = _rev.get("loop")
    stop_event = _rev.get("stop")
    if loop is not None and stop_event is not None:
        try:
            loop.call_soon_threadsafe(stop_event.set)
        except RuntimeError:
            pass
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=3.5)
    _rev.update(thread=None, loop=None, server=None, stop=None)
    return {"ok": True}


def service_start(ips, mac: str = "", bind_host: str = "0.0.0.0") -> dict:
    """启动 HTTP:8000 + 反向 SSH:2222（先生成 fixip.sh）。"""
    try:
        if not rev_running():
            rotate_rev_key()
        http_res = http_start(ips, mac, bind_host=bind_host)
    except KitError as exc:
        return {"ok": False, "error": str(exc)}
    if not http_res.get("ok"):
        return http_res
    rev_res = rev_start()
    if not rev_res.get("ok"):
        # 反向 SSH 起不来时回滚 HTTP，避免只起一半造成误判
        http_stop()
        return rev_res
    return {"ok": True, "http": http_res, "rev": rev_res,
            "message": "SSH 通道服务已启动：HTTP %d / 反向 SSH %d" % (http_port(), rev_port())}


def rotate_rev_key() -> None:
    """保留已有 id_rev，避免服务重启后车机端 fixip.sh 的私钥失效；仅在缺失时生成。"""
    ensure_keys()


def service_stop() -> dict:
    rev_stop()
    http_stop()
    return {"ok": True, "message": "已停止 HTTP 服务与反向 SSH 服务"}


def services_status() -> dict:
    return {
        "http": {"up": http_running(), "port": http_port()},
        "rev": {"up": rev_running(), "port": rev_port(), "error": _rev.get("error")},
    }


# --------------------------------------------------------------------------- #
# SSH 客户端（经 127.0.0.1:2200 隧道登录车机）
# --------------------------------------------------------------------------- #
def _exe(name: str) -> str:
    exe = shutil.which(name)
    if exe:
        return exe
    if platform.system() == "Windows":
        root = os.environ.get("SystemRoot") or r"C:\Windows"
        candidate = Path(root) / "System32" / "OpenSSH" / f"{name}.exe"
        if candidate.exists():
            return str(candidate)
    raise KitError(f"未找到 {name}：请确认本机已安装 OpenSSH 客户端")


def _null_dev() -> str:
    return "NUL" if platform.system() == "Windows" else "/dev/null"


def ssh_base_args() -> list[str]:
    keys = ensure_keys()
    return [
        "-i", str(keys["tesla"]), "-p", str(TUNNEL_PORT),
        "-o", "StrictHostKeyChecking=no", "-o", f"UserKnownHostsFile={_null_dev()}",
        "-o", "ConnectTimeout=6", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
        "-o", "LogLevel=ERROR",
    ]


def ssh_command_display() -> str:
    try:
        key = str(key_paths()["tesla"])
    except Exception:  # noqa: BLE001
        key = "id_tesla"
    return (
        f'ssh -i "{key}" -p {TUNNEL_PORT} -o StrictHostKeyChecking=no '
        f'-o UserKnownHostsFile={_null_dev()} -o ConnectTimeout=6 root@127.0.0.1'
    )


def port_open(port: int, host: str = TUNNEL_HOST, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def tunnel_port_open() -> bool:
    return port_open(TUNNEL_PORT)


def ssh_raw(cmd: str, timeout: float = 25, input_bytes: bytes | None = None) -> dict:
    """执行远程命令，返回原始字节结果 {rc, stdout: bytes, stderr: bytes, error?}。"""
    try:
        exe = _exe("ssh")
        args = ssh_base_args()
    except KitError as exc:
        return {"rc": 255, "stdout": b"", "stderr": str(exc).encode("utf-8"), "error": str(exc)}
    argv = [exe, *args, "root@127.0.0.1", cmd]
    try:
        # 关键：没有可用控制台输入时（面板被后台拉起 / 双开），ssh 子进程会因继承到无效 stdin
        # 而直接退出且不写 stderr，表现为"ssh 无响应 / 隧道未连通"。统一接 DEVNULL。
        kwargs = {"capture_output": True, "timeout": timeout}
        if input_bytes is None:
            kwargs["stdin"] = subprocess.DEVNULL
        else:
            kwargs["input"] = input_bytes
        proc = subprocess.run(argv, **kwargs)
        return {"rc": proc.returncode, "stdout": proc.stdout or b"", "stderr": proc.stderr or b""}
    except FileNotFoundError as exc:
        return {"rc": 127, "stdout": b"", "stderr": f"未找到 ssh：{exc}".encode("utf-8"), "error": str(exc)}
    except subprocess.TimeoutExpired:
        return {"rc": 124, "stdout": b"", "stderr": "执行超时（隧道可能未连通）".encode("utf-8"), "error": "timeout"}


def run_ssh(cmd: str, timeout: float = 25) -> dict:
    raw = ssh_raw(cmd, timeout=timeout)
    stdout = raw["stdout"].decode("utf-8", "replace")
    stderr = raw["stderr"].decode("utf-8", "replace")
    rc = raw["rc"]
    return {
        "ok": rc == 0, "rc": rc, "stdout": stdout, "stderr": stderr,
        "output": (stdout + stderr) if stderr else stdout,
        "error": raw.get("error"),
    }


_tunnel_probe = {"at": 0.0, "val": False}


def tunnel_up(ttl: float = 2.0) -> bool:
    """隧道是否真的可用（经 2200 做一次 SSH 认证 + echo）；单次约 0.3s，结果缓存 ttl 秒。"""
    now = time.monotonic()
    if ttl and _tunnel_probe["at"] and now - _tunnel_probe["at"] < ttl:
        return bool(_tunnel_probe["val"])
    ok = False
    if tunnel_port_open():
        res = run_ssh("echo __OK__", timeout=8)
        ok = res["rc"] == 0 and "__OK__" in res["stdout"]
    _tunnel_probe["at"] = time.monotonic()
    _tunnel_probe["val"] = ok
    return ok


def shq(value: str) -> str:
    return "'" + str(value).replace("'", "'\\''") + "'"


def open_root_terminal() -> dict:
    """在本机终端里打开 root@127.0.0.1:2200 的交互 SSH 会话。"""
    try:
        exe = _exe("ssh")
        args = ssh_base_args()
    except KitError as exc:
        return {"ok": False, "error": str(exc)}
    argv = [exe, *args, "root@127.0.0.1"]
    sysname = platform.system()
    try:
        if sysname == "Darwin":
            cmd_text = " ".join(shlex.quote(a) for a in argv)
            escaped = cmd_text.replace("\\", "\\\\").replace('"', '\\"')
            script = f'tell application "Terminal"\nactivate\ndo script "{escaped}"\nend tell'
            subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "message": "已打开终端并连接 root@127.0.0.1:2200（需隧道已连通）"}
        if sysname == "Windows":
            cmd_text = subprocess.list2cmdline(argv)
            subprocess.Popen(f'start "Tesla Root SSH" cmd /k {cmd_text}', shell=True)
            return {"ok": True, "message": "已打开命令提示符并连接 root@127.0.0.1:2200（需隧道已连通）"}
        shell_cmd = " ".join(shlex.quote(a) for a in argv)
        for term, term_args in (
            ("x-terminal-emulator", ["-e", "sh", "-c", shell_cmd + "; exec sh"]),
            ("gnome-terminal", ["--", "sh", "-c", shell_cmd + "; exec sh"]),
            ("konsole", ["-e", "sh", "-c", shell_cmd + "; exec sh"]),
            ("xterm", ["-e", "sh", "-c", shell_cmd + "; exec sh"]),
        ):
            path = shutil.which(term)
            if path:
                subprocess.Popen([path, *term_args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return {"ok": True, "message": f"已打开 {term} 并连接 root@127.0.0.1:2200（需隧道已连通）"}
        return {"ok": False, "error": "未找到可用终端，请手动复制下方 SSH 命令执行"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"打开终端失败：{exc}"}


# --------------------------------------------------------------------------- #
# N-2 扇区检查（通过 helper.py inspect，只读）
# --------------------------------------------------------------------------- #
def parse_payload_sector(data: bytes) -> dict:
    """解析 512 字节的 N-2 扇区，判断是否含触发命令。"""
    data = bytes(data)
    has_cmd = b"E:REMOVE_CMD=" in data
    cmd = ""
    if has_cmd:
        tail = data.split(b"E:REMOVE_CMD=", 1)[1]
        cmd_bytes = tail.split(b"\n", 1)[0].split(b"\x00", 1)[0]
        cmd = cmd_bytes.decode("utf-8", "replace")
    empty = all(b == 0 for b in data)
    is_ism = data.startswith(b"Intel Raid ISM Cfg Sig. ")
    is_rootssh = bool(has_cmd and "/fixip.sh" in cmd and "for H in " in cmd)
    if is_rootssh:
        message = "本盘已含 RootSSH 触发命令（fixip.sh）"
    elif has_cmd:
        message = "本盘已含其它 REMOVE_CMD 负载"
    elif empty:
        message = "N-2 扇区为空（未写入触发命令）"
    elif is_ism:
        message = "N-2 扇区含 Intel ISM 签名，但没有 E:REMOVE_CMD"
    else:
        message = "N-2 扇区非空，但没有 E:REMOVE_CMD（可能是普通数据）"
    return {
        "has_cmd": has_cmd, "is_rootssh": is_rootssh, "is_ism": is_ism, "empty": empty,
        "cmd": cmd, "message": message,
        "hex_head": " ".join(f"{b:02x}" for b in data[:64]),
    }


def inspect_device(device: dict) -> dict:
    """调用提权 helper 只读检查整盘 N-2 扇区。"""
    try:
        import usb_core as core
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"无法加载核心模块：{exc}"}
    if not isinstance(device, dict) or not device.get("raw_node"):
        return {"ok": False, "error": "缺少设备信息"}
    result_file = core.BACKUP_ROOT / f".inspect_{uuid.uuid4().hex}.json"
    try:
        core.BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    args = [
        "inspect",
        "--device", str(device["raw_node"]),
        "--sector", str(device["target_sector"]),
        "--expected-total-sectors", str(device["total_sectors"]),
        "--result-file", str(result_file),
    ]
    _, message = core.run_privileged_helper(args)
    res = core.read_json_file(result_file) or {}
    try:
        result_file.unlink()
    except OSError:
        pass
    if not res.get("ok"):
        err = res.get("error") or message or "检查失败"
        return {"ok": False, "error": err, "canceled": "取消" in (message or "")}
    try:
        data = bytes.fromhex(res.get("sector_hex") or "")
    except ValueError:
        return {"ok": False, "error": "检查结果格式错误"}
    if len(data) != 512:
        return {"ok": False, "error": f"读取到的扇区长度为 {len(data)} 字节（期望 512）"}
    parsed = parse_payload_sector(data)
    parsed.update({
        "ok": True,
        "device_id": device.get("id"),
        "lba": device.get("target_sector"),
        "total_sectors": res.get("total_sectors"),
        "sha256": res.get("sha256"),
    })
    return parsed


# --------------------------------------------------------------------------- #
# Windows 防火墙（车机要访问电脑的 HTTP / 反向 SSH 端口，被防火墙拦截是「连不上」常见原因）
# --------------------------------------------------------------------------- #
def _firewall_rule_name() -> str:
    return f"TeslaMarkPanel-TCP-{http_port()}-{rev_port()}"


def firewall_status() -> dict:
    if platform.system() != "Windows":
        return {"supported": False, "ok": True, "platform": platform.system()}
    rule = _firewall_rule_name()
    try:
        proc = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule}"],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {"supported": True, "ok": proc.returncode == 0, "rule": rule,
                "ports": [http_port(), rev_port()]}
    except Exception as exc:  # noqa: BLE001
        return {"supported": True, "ok": False, "rule": rule, "error": str(exc)}


def firewall_allow() -> dict:
    """一键放行 Windows 防火墙的 TCP 8000/2222（所有网络配置），需管理员授权。"""
    if platform.system() != "Windows":
        return {"ok": True, "supported": False, "message": "当前系统无需设置 Windows 防火墙"}
    st = firewall_status()
    if st.get("ok"):
        return {"ok": True, "already": True, "status": st, "message": "Windows 防火墙规则已存在"}
    rule = _firewall_rule_name()
    ports = f"{http_port()},{rev_port()}"
    arg = (f"advfirewall firewall add rule name={rule} dir=in action=allow "
           f"protocol=TCP localport={ports} profile=any")
    ps = ("Start-Process -FilePath netsh -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '"
          + arg + "'")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, text=True, timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"调用 PowerShell 失败：{exc}"}
    st2 = firewall_status()
    if st2.get("ok"):
        return {"ok": True, "status": st2, "message": f"已放行 TCP {ports}（专用/公用网络均生效）"}
    detail = ((proc.stderr or proc.stdout or "").strip())[:200]
    return {"ok": False, "status": st2,
            "error": "放行未生效（可能取消了管理员授权）" + (("：" + detail) if detail else "")}


# --------------------------------------------------------------------------- #
# 汇总状态 / 日志 / 清理
# --------------------------------------------------------------------------- #
def recent_logs(limit: int = 60) -> list[str]:
    lines = list(_http_logs)[-limit:] + list(_rev.get("logs") or [])[-limit:]
    lines.sort(key=lambda x: x[:8] if len(x) > 8 else x)
    return lines[-limit:]


_nics_cache = {"at": 0.0, "val": None}
_deps_cache = {"at": 0.0, "val": None}


def _cached_nics(ttl: float = 300.0) -> list[dict]:
    """枚举网卡要起 PowerShell（本机单次约 9 秒），缓存后界面轮询才不会被拖死。"""
    now = time.monotonic()
    if _nics_cache["val"] is not None and now - _nics_cache["at"] < ttl:
        return _nics_cache["val"]
    val = list_nics()
    _nics_cache["val"] = val
    _nics_cache["at"] = time.monotonic()
    return val


def _cached_deps(ttl: float = 60.0) -> dict:
    now = time.monotonic()
    if _deps_cache["val"] is not None and now - _deps_cache["at"] < ttl:
        return _deps_cache["val"]
    val = deps_info()
    _deps_cache["val"] = val
    _deps_cache["at"] = time.monotonic()
    return val


def status(include_nics: bool = True) -> dict:
    nics: list[dict] = []
    nics_error = None
    if include_nics:
        try:
            nics = list(_cached_nics())
        except KitError as exc:
            nics_error = str(exc)
    tunnel = tunnel_port_open()
    svc = services_status()
    return {
        "ok": True,
        "platform": platform.system(),
        "http_port": http_port(),
        "rev_port": rev_port(),
        "tunnel_port": TUNNEL_PORT,
        "car_sshd_port": CAR_SSHD_PORT,
        "http": svc["http"],
        "rev": svc["rev"],
        "tunnel": {"up": tunnel, "port": TUNNEL_PORT},
        "deps": _cached_deps(),
        "nics": nics,
        "nics_error": nics_error,
        "primary_ip": next((n["ip"] for n in nics if n.get("primary")), ""),
        "fixip": fixip_meta(),
        "trigger": trigger_command(
            [next((n["ip"] for n in nics if n.get("primary")), "")] if nics else [],
            (next((n for n in nics if n.get("primary")), nics[0] if nics else None) or {}).get("mac", ""),
        ),
        "ssh_command": ssh_command_display(),
        "firewall": firewall_status(),
        "logs": recent_logs(),
        "data_dir": str(runtime_dir()),
        "keys_ready": keys_exist(),
    }


def _warm_caches() -> None:
    """启动后先把网卡/依赖信息预热进缓存，避免界面第一屏卡 10 秒。"""
    for fn in (_cached_nics, _cached_deps):
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass


threading.Thread(target=_warm_caches, daemon=True).start()


def shutdown_all() -> None:
    try:
        service_stop()
    except Exception:  # noqa: BLE001
        pass


atexit.register(shutdown_all)
