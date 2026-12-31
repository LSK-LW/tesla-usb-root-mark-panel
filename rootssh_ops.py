#!/usr/bin/env python3
"""车机 Root SSH 的业务操作：配置开关、自定义命令、文件管理、Mark 优化。"""
from __future__ import annotations

import atexit
import base64
import codecs
import hashlib
import csv
import io
import json
import os
import posixpath
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

import rootssh_kit as rsk

CATALOG_PATH = rsk.ASSET_DIR / "catalog.tsv"
MAX_EDIT_BYTES = 1_000_000
MAX_TRANSFER_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_CHARS = 1_000_000


class OpsError(Exception):
    """可展示给用户的错误。"""


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _tunnel_error() -> str:
    return "隧道未连通：请先在「① U 盘 / SSH 通道」启动 SSH 并完成 U 盘触发"


def _tunnel_ready() -> bool:
    """必须真正 SSH 通才算就绪（端口 2200 可连但车机僵死时不能当成已连通）。"""
    return rsk.tunnel_up()


# --------------------------------------------------------------------------- #
# 车机配置目录（catalog.tsv，320 项）
# --------------------------------------------------------------------------- #
_catalog_lock = threading.Lock()
_catalog_cache: dict = {"mtime": None, "items": []}


def load_catalog() -> list[dict]:
    with _catalog_lock:
        try:
            mtime = CATALOG_PATH.stat().st_mtime
        except OSError:
            return []
        if _catalog_cache["mtime"] == mtime and _catalog_cache["items"]:
            return [dict(it) for it in _catalog_cache["items"]]
        items: list[dict] = []
        try:
            with CATALOG_PATH.open(encoding="utf-8") as fh:
                for line in fh:
                    line = line.rstrip("\n")
                    if not line.strip():
                        continue
                    parts = line.split("\t")
                    while len(parts) < 7:
                        parts.append("")
                    key = parts[0].strip()
                    if not key:
                        continue
                    items.append({
                        "key": key, "kind": parts[1].strip(), "module": parts[2].strip(),
                        "desc": parts[3].strip(), "default": parts[4].strip(),
                        "option_on": parts[5].strip(), "option_off": parts[6].strip(),
                    })
        except OSError:
            return []
        _catalog_cache["mtime"] = mtime
        _catalog_cache["items"] = items
        return [dict(it) for it in items]


def catalog_map() -> dict:
    return {it["key"]: it for it in load_catalog()}


# --------------------------------------------------------------------------- #
# 配置读写：ldvs 读当前值 / sdv 写入并回读校验 / 备份与变更记录
# --------------------------------------------------------------------------- #
def _backup_dir() -> Path:
    path = rsk.runtime_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def initial_path() -> Path:
    return _backup_dir() / "initial_config.json"


def changes_csv() -> Path:
    return _backup_dir() / "config_changes.csv"


def _bool_same(a, b) -> bool:
    def norm(x):
        return str(x).strip().lower() in ("true", "1", "on", "yes", "开")
    return norm(a) == norm(b)


def _looks_changed(cur, ini) -> bool:
    if ini is None or cur == "":
        return False
    if _bool_same(cur, ini):
        return False
    return str(cur).strip() != str(ini).strip()


def parse_ldvs(text: str) -> dict:
    """ldvs 输出解析：兼容 key=value 与 Name,Value（逗号分隔）两种格式。"""
    vals: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.lower() in ("name,value", "name=value"):
            continue
        if "," in line:
            key, _, value = line.partition(",")
        elif "=" in line:
            key, _, value = line.partition("=")
        else:
            continue
        key, value = key.strip(), value.strip()
        if not key or " " in key:
            continue
        vals[key] = value
    return vals


def read_one(key: str) -> str | None:
    """单键快速回读：直接用 D-Bus 取一个数据值，避免全量 ldvs 的 30 秒开销。"""
    cmd = (
        "dbus-send --system --type=method_call --print-reply=literal "
        "--dest=com.tesla.Debug /Debug com.tesla.Debug.get_data_value "
        "string:%s 2>&1 | tail -1"
    ) % rsk.shq(key)
    res = rsk.run_ssh(cmd, timeout=12)
    lines = [ln.strip() for ln in (res["stdout"] or "").splitlines() if ln.strip()]
    if not lines:
        return None
    val = re.sub(r"^(boolean|string|int32|uint32|double)\s+", "", lines[-1], flags=re.I).strip()
    if not val or "Error" in val or "not found" in val.lower():
        return None
    return val


def read_live() -> tuple[dict | None, str | None]:
    res = rsk.run_ssh(
        "printf '__TRS_BEGIN__\\n'; /usr/local/bin/ldvs; printf '\\n__TRS_END__\\n'",
        timeout=60,
    )
    out = res["stdout"]
    if res["rc"] != 0 or "__TRS_BEGIN__" not in out or "__TRS_END__" not in out:
        err = (res["stderr"] or res["stdout"] or "").strip() or "隧道未连通或 ldvs 执行失败"
        if res["rc"] == 124:
            err = "隧道未连通或 ldvs 执行超时"
        return None, err[:300]
    body = out.split("__TRS_BEGIN__", 1)[1].split("__TRS_END__", 1)[0]
    return parse_ldvs(body), None


def load_initial() -> dict:
    path = initial_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("vals", {}) or {}
    except Exception:  # noqa: BLE001
        return {}


def save_initial(vals: dict) -> Path:
    path = initial_path()
    if not path.exists():
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"ts": _now_iso(), "vals": vals}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return path


def log_change(key: str, old: str, new: str, ok: bool, note: str = "") -> None:
    path = changes_csv()
    newfile = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if newfile:
            writer.writerow(["time", "key", "old", "new", "result", "note"])
        writer.writerow([_now_iso(), key, old, new, "ok" if ok else "fail", note])


def _validate_config_key(key) -> str:
    if not isinstance(key, str) or not key.strip():
        raise OpsError("缺少配置键名")
    key = key.strip()
    if key not in catalog_map():
        raise OpsError(f"配置项不在内置候选表中：{key}")
    return key


def _validate_config_value(value) -> str:
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if not value:
        raise OpsError("写入值不能为空")
    if len(value) > 128:
        raise OpsError("写入值过长（上限 128 字符）")
    if any(not (0x20 <= ord(ch) <= 0x7E) for ch in value):
        raise OpsError("写入值只能包含可打印 ASCII 字符，不能含换行或控制字符")
    return value


def write_item(key, value, live: dict | None = None) -> dict:
    """写单项：sdv 写入 → ldvs 回读校验 → 记录变更日志。"""
    try:
        key = _validate_config_key(key)
        value = _validate_config_value(value)
    except OpsError as exc:
        return {"ok": False, "msg": str(exc), "error": str(exc)}
    if live is None:
        if not _tunnel_ready():
            return {"ok": False, "msg": "离线不可写：隧道未连通", "error": "离线不可写：隧道未连通"}
        old = read_one(key) or ""
    else:
        old = live.get(key, "")
    cmd = (
        "printf '__TRS_SDV_BEGIN__\\n'; /usr/local/bin/sdv %s %s; "
        "echo \"__TRS_RC=$?\"; printf '__TRS_SDV_END__\\n'"
    ) % (rsk.shq(key), rsk.shq(value))
    res = rsk.run_ssh(cmd, timeout=25)
    out = res["stdout"]
    m = re.search(r"__TRS_RC=(-?\d+)", out)
    sdv_rc = int(m.group(1)) if m else None
    now = read_one(key) or ""
    ok = bool(sdv_rc == 0 and (now != "" or value == "") and (
        _bool_same(now, value) or str(now).strip() == str(value).strip()))
    log_change(key, old, value, ok, "sdv_rc=%s readback=%s" % (sdv_rc, now))
    detail = (out or res["stderr"] or "").strip()[:400]
    return {
        "ok": ok, "key": key, "value": value, "sdv_rc": sdv_rc, "old": old, "now": now,
        "raw": detail, "msg": "" if ok else (f"写入后回读不一致（当前 {now or '空'}）" if sdv_rc == 0 else f"sdv 返回码 {sdv_rc}"),
    }


def dump_config() -> dict:
    items = load_catalog()
    up = rsk.tunnel_up()
    live = None
    err = None
    if up:
        live, err = read_live()
    if live:
        save_initial(live)
    elif err is None and not up:
        err = None
    initial = load_initial()
    initial_exists = initial_path().exists()
    out: list[dict] = []
    changed = 0
    for it in items:
        key = it["key"]
        cur = (live or {}).get(key, it["default"])
        ini = initial.get(key)
        is_changed = _looks_changed(cur, ini)
        if is_changed:
            changed += 1
        out.append({
            "key": key, "kind": it["kind"], "module": it["module"], "desc": it["desc"],
            "default": it["default"], "current": cur, "initial": ini,
            "changed": is_changed, "editable": True,
        })
    return {
        "tunnel": up, "offline": live is None, "error": err,
        "total": len(items), "editable": len(items), "changed": changed,
        "items": out, "initial_saved": initial_exists,
        "backup_dir": str(_backup_dir()),
    }


def restore_item(key: str) -> dict:
    try:
        key = _validate_config_key(key)
    except OpsError as exc:
        return {"ok": False, "msg": str(exc), "error": str(exc)}
    initial = load_initial()
    if key not in initial:
        return {"ok": False, "msg": "无初读值（尚未在隧道连通后读取过车机配置）", "error": "无初读值"}
    res = write_item(key, initial[key])
    res["restored_value"] = initial[key]
    if res.get("ok"):
        res["msg"] = f"已还原 {key} 初读值"
    return res


def restore_all() -> dict:
    d = dump_config()
    if d["offline"]:
        return {"ok": False, "error": "离线：隧道未连通或无法读取车机当前值" + (f"（{d['error']}）" if d.get("error") else ""),
                "restored": 0, "failed": 0}
    changed = [it for it in d["items"] if it["changed"] and it["initial"] is not None]
    if not changed:
        return {"ok": True, "restored": 0, "failed": 0, "total": 0, "results": [], "message": "没有需要还原的已改动项"}
    results = []
    ok_n = bad_n = 0
    for it in changed:
        res = restore_item(it["key"])
        good = bool(res.get("ok"))
        ok_n += 1 if good else 0
        bad_n += 0 if good else 1
        results.append({"key": it["key"], "ok": good, "value": it["initial"], "msg": res.get("msg") or res.get("error") or ""})
    return {"ok": True, "restored": ok_n, "failed": bad_n, "total": len(changed), "results": results,
            "message": f"还原完成：成功 {ok_n}，失败 {bad_n}"}


def export_csv() -> dict:
    d = dump_config()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["可改", "原始键名", "当前值", "初读值", "中文说明", "模块", "类别"])
    for it in d["items"]:
        writer.writerow([
            "是" if it["editable"] else "否", it["key"], it["current"],
            it["initial"] if it["initial"] is not None else "",
            it["desc"], it["module"], it["kind"],
        ])
    content = "\ufeff" + buf.getvalue()
    export_dir = rsk.runtime_dir() / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    filename = f"tesla_config_{datetime.now():%Y%m%d_%H%M%S}.csv"
    path = export_dir / filename
    path.write_bytes(content.encode("utf-8"))
    return {"ok": True, "filename": filename, "path": str(path), "content": content,
            "count": len(d["items"]), "tunnel": d["tunnel"], "offline": d["offline"],
            "changed": d["changed"]}


def probe_car() -> dict:
    cmds = {
        "file": "file /usr/local/bin/sdv /usr/local/bin/ldvs 2>&1",
        "sdv_usage": "/usr/local/bin/sdv 2>&1 | head -40",
        "sdv_strings": "strings /usr/local/bin/sdv 2>/dev/null | grep -iE 'usage|set|value|das|config|vehicle' | head -30",
        "ldvs_head": "/usr/local/bin/ldvs 2>&1 | head -20",
    }
    out: dict = {}
    for name, cmd in cmds.items():
        res = rsk.run_ssh(cmd, timeout=20)
        out[name] = (res["stdout"] or res["stderr"] or "").strip()[:1500]
    return {"ok": True, "tunnel": rsk.tunnel_up(), "result": out}


# --------------------------------------------------------------------------- #
# 自定义命令（异步任务 + 流式输出 + 停止）
# --------------------------------------------------------------------------- #
_cmd_lock = threading.Lock()
_cmd_jobs: dict = {}
_cmd_seq = 0


def _spawn_ssh_command(cmd: str):
    exe = rsk._exe("ssh")
    args = rsk.ssh_base_args()
    return subprocess.Popen(
        [exe, *args, "root@127.0.0.1", cmd],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )


def _cmd_public(job: dict) -> dict:
    return {
        "id": job["id"], "command": job["command"], "state": job["state"],
        "output": job["output"], "rc": job["rc"], "error": job["error"],
        "started_at": job["started_at"], "finished_at": job["finished_at"],
        "elapsed": round((job["finished_at"] or time.time()) - job["started_at"], 2),
    }


def _cmd_append(job: dict, text: str) -> None:
    with _cmd_lock:
        if len(job["output"]) < MAX_OUTPUT_CHARS:
            room = MAX_OUTPUT_CHARS - len(job["output"])
            job["output"] += text[:room]


def _kill_cmd_job(job: dict, reason: str) -> None:
    proc = job.get("proc")
    if reason == "timeout":
        job["timed_out"] = True
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass


def start_command(command, timeout: float = 120) -> dict:
    if not isinstance(command, str) or not command.strip():
        return {"ok": False, "error": "请输入要执行的命令"}
    cmd = command.strip()
    if len(cmd) > 4000:
        return {"ok": False, "error": "命令过长（上限 4000 字符）"}
    if "\x00" in cmd:
        return {"ok": False, "error": "命令不能包含 NUL 字符"}
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error()}
    try:
        rsk._exe("ssh")
        rsk.ssh_base_args()
    except rsk.KitError as exc:
        return {"ok": False, "error": str(exc)}
    try:
        timeout = max(5.0, min(float(timeout or 120), 600.0))
    except (TypeError, ValueError):
        timeout = 120.0

    job_id = uuid.uuid4().hex[:10]
    job = {
        "id": job_id, "command": cmd, "state": "running", "output": "", "rc": None,
        "error": None, "started_at": time.time(), "finished_at": None, "proc": None,
        "stop_requested": False, "timed_out": False,
    }
    with _cmd_lock:
        # 清理过期任务
        if len(_cmd_jobs) > 16:
            finished = sorted((j for j in _cmd_jobs.values() if j["state"] != "running"), key=lambda j: j["started_at"])
            for old in finished[: max(0, len(_cmd_jobs) - 10)]:
                _cmd_jobs.pop(old["id"], None)
        _cmd_jobs[job_id] = job

    def runner():
        # 车机端安装类命令：先确保总控脚本 / 补丁副本 / PlaidBox 已部署到这台车
        if _needs_car_kit(cmd):
            try:
                _cmd_append(job, "[车机端] 检查补丁包与应用商店…\n")
                kit = ensure_car_kit(with_store=True)
                for line in kit.get("logs", []):
                    _cmd_append(job, line + "\n")
                if not kit.get("ok") and kit.get("error"):
                    _cmd_append(job, "[车机端] " + str(kit.get("error")) + "\n")
            except Exception as exc:  # noqa: BLE001
                _cmd_append(job, f"[车机端] 自动部署异常：{exc}\n")
        try:
            proc = _spawn_ssh_command(cmd)
        except Exception as exc:  # noqa: BLE001
            with _cmd_lock:
                job["state"] = "error"
                job["error"] = f"启动 ssh 失败：{exc}"
                job["output"] += f"[启动失败] {exc}\n"
                job["finished_at"] = time.time()
            return
        job["proc"] = proc
        if job["stop_requested"]:
            _kill_cmd_job(job, "stop")
        timer = threading.Timer(timeout, lambda: _kill_cmd_job(job, "timeout"))
        timer.daemon = True
        timer.start()
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        fd = proc.stdout.fileno() if proc.stdout is not None else None
        try:
            while fd is not None:
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                _cmd_append(job, decoder.decode(chunk))
            tail = decoder.decode(b"", final=True)
            if tail:
                _cmd_append(job, tail)
        finally:
            timer.cancel()
            try:
                rc = proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
                rc = proc.poll()
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:  # noqa: BLE001
                pass
            if job["stop_requested"]:
                _cmd_append(job, "\n[已停止]\n")
                state = "stopped"
            elif job["timed_out"]:
                _cmd_append(job, "\n[执行超时，已终止]\n")
                state = "timeout"
                job["error"] = "执行超时"
            else:
                state = "done"
            with _cmd_lock:
                job["rc"] = rc
                job["state"] = state
                job["finished_at"] = time.time()
                job["proc"] = None

    threading.Thread(target=runner, daemon=True, name=f"rootssh-cmd-{job_id}").start()
    return {"ok": True, "job": _cmd_public(job)}


def command_job_status(job_id: str) -> dict:
    with _cmd_lock:
        job = _cmd_jobs.get(str(job_id or ""))
        if not job:
            return {"ok": False, "error": "任务不存在或已过期"}
        return {"ok": True, "job": _cmd_public(job)}


def stop_command(job_id: str) -> dict:
    with _cmd_lock:
        job = _cmd_jobs.get(str(job_id or ""))
    if not job:
        return {"ok": False, "error": "任务不存在"}
    if job["state"] != "running":
        return {"ok": True, "job": _cmd_public(job), "message": "任务已结束"}
    job["stop_requested"] = True
    _kill_cmd_job(job, "stop")
    return {"ok": True, "message": "已请求停止", "job": _cmd_public(job)}


def shutdown_commands() -> None:
    with _cmd_lock:
        jobs = list(_cmd_jobs.values())
    for job in jobs:
        proc = job.get("proc")
        if job["state"] == "running" and proc is not None and proc.poll() is None:
            job["stop_requested"] = True
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass


atexit.register(shutdown_commands)


# --------------------------------------------------------------------------- #
# 文件管理（通过 SSH 的 stdin/stdout 传输，不依赖车机 scp/sftp 命令）
# --------------------------------------------------------------------------- #
def _check_remote_path(path) -> str:
    if not isinstance(path, str):
        raise OpsError("路径无效")
    path = path.strip()
    if not path:
        raise OpsError("路径不能为空")
    if any(ch in path for ch in ("\x00", "\r", "\n")):
        raise OpsError("路径不能包含控制字符")
    if not path.startswith("/"):
        raise OpsError("请输入绝对路径（以 / 开头）")
    norm = posixpath.normpath(path)
    if not norm.startswith("/"):
        raise OpsError("路径无效")
    return norm


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _remote_size(path: str) -> tuple[int | None, str | None]:
    res = rsk.run_ssh("wc -c < " + rsk.shq(path), timeout=15)
    if res["rc"] != 0:
        return None, (res["stderr"] or res["stdout"] or "无法读取文件大小").strip()[:200]
    m = re.search(r"(\d+)", res["stdout"])
    if not m:
        return None, "无法解析文件大小"
    return int(m.group(1)), None


def parse_ls_output(output: str) -> list[dict]:
    entries: list[dict] = []
    for raw in output.replace("\r", "").split("\n"):
        line = raw.rstrip()
        if not line.strip() or line.startswith("total "):
            continue
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        mode, size_raw, name = parts[0], parts[4], parts[8]
        is_link = " -> " in name
        if is_link:
            name = name.split(" -> ", 1)[0]
        if name in (".", ".."):
            continue
        try:
            size = int(size_raw)
        except ValueError:
            size = 0
        is_dir = mode.startswith("d")
        entries.append({
            "name": name, "is_dir": bool(is_dir), "is_link": bool(is_link),
            "mode": mode, "size": size, "size_human": _human_size(size),
        })
    entries.sort(key=lambda e: (0 if e["is_dir"] else 1, e["name"].lower()))
    return entries


def list_dir(path: str) -> dict:
    try:
        p = _check_remote_path(path or "/")
    except OpsError as exc:
        return {"ok": False, "error": str(exc)}
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error(), "path": p}
    res = rsk.run_ssh("LC_ALL=C ls -la " + rsk.shq(p) + " 2>&1", timeout=20)
    out = res["stdout"]
    if res["rc"] != 0 or any(x in out for x in ("Permission denied", "Connection refused", "No such file", "not found")):
        first = next((ln.strip() for ln in out.replace("\r", "").split("\n") if ln.strip()), "")
        if res["rc"] == 124:
            return {"ok": False, "error": "读取超时（隧道未连通？）", "path": p}
        return {"ok": False, "error": first or "读取目录失败（请检查路径与隧道）", "path": p}
    entries = parse_ls_output(out)
    truncated = len(entries) > 400
    if truncated:
        entries = entries[:400]
    return {"ok": True, "path": p, "entries": entries, "count": len(entries), "truncated": truncated}


def read_file(path: str, max_bytes: int = MAX_EDIT_BYTES) -> dict:
    try:
        p = _check_remote_path(path)
    except OpsError as exc:
        return {"ok": False, "error": str(exc)}
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error(), "path": p}
    size, err = _remote_size(p)
    if size is None:
        return {"ok": False, "error": f"读取失败：{err}", "path": p}
    if size > max_bytes:
        return {"ok": False, "error": f"文件过大（{_human_size(size)}，在线编辑上限 {_human_size(max_bytes)}），请用「导出选中」下载", "path": p, "size": size}
    raw = rsk.ssh_raw("cat " + rsk.shq(p), timeout=30)
    if raw["rc"] != 0:
        msg = (raw["stderr"] or raw["stdout"] or b"").decode("utf-8", "replace").strip()
        return {"ok": False, "error": msg[:300] or "读取文件失败", "path": p}
    data = raw["stdout"]
    if len(data) > max_bytes:
        return {"ok": False, "error": "文件过大，无法在线编辑", "path": p}
    if b"\x00" in data:
        return {"ok": False, "error": "这是二进制文件，不支持在线编辑；可以下载后修改", "path": p, "binary": True}
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        return {"ok": False, "error": "不是 UTF-8 文本文件，不支持在线编辑；可以下载后修改", "path": p, "binary": True}
    return {"ok": True, "path": p, "content": content, "size": len(data), "name": posixpath.basename(p)}


def save_file(path: str, content: str) -> dict:
    try:
        p = _check_remote_path(path)
    except OpsError as exc:
        return {"ok": False, "error": str(exc)}
    if not isinstance(content, str):
        content = str(content)
    data = content.encode("utf-8")
    if len(data) > MAX_EDIT_BYTES:
        return {"ok": False, "error": f"内容过大（{_human_size(len(data))}，上限 {_human_size(MAX_EDIT_BYTES)}）"}
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error(), "path": p}
    tmp = p + ".trs_new"
    up = rsk.ssh_raw("cat > " + rsk.shq(tmp), timeout=30, input_bytes=data)
    if up["rc"] != 0:
        msg = (up["stderr"] or up["stdout"] or b"").decode("utf-8", "replace").strip()
        return {"ok": False, "error": "上传新内容失败：" + (msg[:200] or "ssh 返回非零")}
    cmd = (
        "if [ -f {p} ]; then cp -a {p} {bak} 2>/dev/null; fi; "
        "cat {tmp} > {p} && rm -f {tmp} && echo __OK__"
    ).format(p=rsk.shq(p), bak=rsk.shq(p + ".bak"), tmp=rsk.shq(tmp))
    res = rsk.run_ssh(cmd, timeout=30)
    if res["rc"] == 0 and "__OK__" in res["stdout"]:
        return {"ok": True, "path": p, "backup": p + ".bak", "size": len(data),
                "message": "已保存（原文件备份为 .bak）"}
    try:
        rsk.run_ssh("rm -f " + rsk.shq(tmp), timeout=10)
    except Exception:  # noqa: BLE001
        pass
    msg = (res["output"] or "").strip()[:200]
    return {"ok": False, "error": "保存失败：" + (msg or "未知错误"), "path": p}


def restore_bak(path: str) -> dict:
    try:
        p = _check_remote_path(path)
    except OpsError as exc:
        return {"ok": False, "error": str(exc)}
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error(), "path": p, "message": _tunnel_error()}
    bak = rsk.shq(p + ".bak")
    cmd = (
        "if [ -f {bak} ]; then cat {bak} > {p} && echo __OK__; else echo __NOBAK__; fi"
    ).format(p=rsk.shq(p), bak=bak)
    res = rsk.run_ssh(cmd, timeout=30)
    if "__OK__" in res["stdout"]:
        return {"ok": True, "path": p, "message": "已从 .bak 还原"}
    return {"ok": False, "error": "没有 .bak 备份", "message": "没有 .bak 备份", "path": p}


def upload_file(dir_path: str, filename: str, content_b64: str) -> dict:
    try:
        d = _check_remote_path(dir_path or "/")
    except OpsError as exc:
        return {"ok": False, "error": str(exc)}
    name = str(filename or "").strip()
    if (not name or name in (".", "..") or "/" in name or "\\" in name
            or any(ord(ch) < 0x20 for ch in name) or len(name) > 200):
        return {"ok": False, "error": "文件名无效（不能包含路径分隔符或控制字符）"}
    if not isinstance(content_b64, str) or not content_b64:
        return {"ok": False, "error": "缺少文件内容"}
    try:
        data = base64.b64decode(content_b64, validate=True)
    except Exception:  # noqa: BLE001
        return {"ok": False, "error": "文件内容不是有效的 Base64"}
    if len(data) > MAX_TRANSFER_BYTES:
        return {"ok": False, "error": f"文件过大（{_human_size(len(data))}，上传上限 {_human_size(MAX_TRANSFER_BYTES)}）"}
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error()}
    remote = posixpath.join(d, name)
    tmp = remote + ".trs_new"
    up = rsk.ssh_raw("cat > " + rsk.shq(tmp), timeout=60, input_bytes=data)
    if up["rc"] != 0:
        msg = (up["stderr"] or up["stdout"] or b"").decode("utf-8", "replace").strip()
        return {"ok": False, "error": "上传失败：" + (msg[:200] or "ssh 返回非零")}
    cmd = (
        "if [ -f {r} ]; then cp -a {r} {bak} 2>/dev/null; fi; "
        "mv -f {t} {r} && echo __OK__"
    ).format(r=rsk.shq(remote), bak=rsk.shq(remote + ".bak"), t=rsk.shq(tmp))
    res = rsk.run_ssh(cmd, timeout=30)
    if res["rc"] == 0 and "__OK__" in res["stdout"]:
        return {"ok": True, "path": remote, "name": name, "size": len(data),
                "message": f"已上传 {name}（{_human_size(len(data))}）"}
    try:
        rsk.run_ssh("rm -f " + rsk.shq(tmp), timeout=10)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": False, "error": "上传失败：" + ((res["output"] or "").strip()[:200] or "未知错误")}


def download_file(path: str, max_bytes: int = MAX_TRANSFER_BYTES) -> dict:
    try:
        p = _check_remote_path(path)
    except OpsError as exc:
        return {"ok": False, "error": str(exc)}
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error()}
    size, err = _remote_size(p)
    if size is None:
        return {"ok": False, "error": f"导出失败：{err}"}
    if size > max_bytes:
        return {"ok": False, "error": f"文件过大（{_human_size(size)}，下载上限 {_human_size(max_bytes)}）"}
    raw = rsk.ssh_raw("cat " + rsk.shq(p), timeout=90)
    if raw["rc"] != 0:
        msg = (raw["stderr"] or raw["stdout"] or b"").decode("utf-8", "replace").strip()
        return {"ok": False, "error": "导出失败：" + (msg[:200] or "ssh 返回非零")}
    data = raw["stdout"]
    if len(data) > max_bytes:
        return {"ok": False, "error": "文件过大，无法下载"}
    return {
        "ok": True, "path": p, "filename": posixpath.basename(p) or "download.bin",
        "size": len(data), "content_base64": base64.b64encode(data).decode("ascii"),
    }


# --------------------------------------------------------------------------- #
# Mark 优化（OpenAI 兼容中转，仅从内置候选中挑选；写入仍走 sdv 并回读校验）
# --------------------------------------------------------------------------- #
_ai_cfg_lock = threading.Lock()


def _ai_config_path() -> Path:
    return rsk.runtime_dir() / "ai_config.json"


def load_ai_config_raw() -> dict:
    path = _ai_config_path()
    if not path.exists():
        return {"base_url": "", "api_key": "", "model": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}
    return {
        "base_url": str(data.get("base_url") or "").strip(),
        "api_key": str(data.get("api_key") or "").strip(),
        "model": str(data.get("model") or "").strip(),
    }


def _key_hint(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:3] + "…" + key[-4:]


def ai_public_config() -> dict:
    cfg = load_ai_config_raw()
    return {
        "base_url": cfg["base_url"], "model": cfg["model"],
        "has_key": bool(cfg["api_key"]), "key_hint": _key_hint(cfg["api_key"]),
    }


def save_ai_config(body: dict) -> dict:
    if not isinstance(body, dict):
        return {"ok": False, "error": "请求无效"}
    with _ai_cfg_lock:
        cfg = load_ai_config_raw()
        if "base_url" in body:
            cfg["base_url"] = str(body.get("base_url") or "").strip()
        if body.get("api_key"):
            cfg["api_key"] = str(body.get("api_key")).strip()
        if "model" in body:
            cfg["model"] = str(body.get("model") or "").strip()
        if cfg["base_url"] and not re.match(r"^https?://[^\s]+$", cfg["base_url"]):
            return {"ok": False, "error": "中转地址必须以 http:// 或 https:// 开头"}
        path = _ai_config_path()
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return {"ok": True, "config": ai_public_config(), "message": "优化配置已保存到本机"}


def resolve_ai_creds(body: dict) -> dict:
    saved = load_ai_config_raw()
    base = str((body or {}).get("base_url") or "").strip() or saved["base_url"]
    key = str((body or {}).get("api_key") or "").strip() or saved["api_key"]
    model = str((body or {}).get("model") or "").strip() or saved["model"]
    return {"base_url": base, "api_key": key, "model": model}


def _chat_endpoint(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if not re.match(r"^https?://[^\s/]+", base):
        raise OpsError("中转地址无效（需要以 http:// 或 https:// 开头）")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _openai_chat(base_url: str, api_key: str, model: str, messages: list, max_tokens: int, timeout: float) -> str:
    url = _chat_endpoint(base_url)
    payload = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0},
                         ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {api_key}",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        raise OpsError(f"HTTP {exc.code}：{body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise OpsError(f"连接失败：{exc.reason}") from exc
    except TimeoutError as exc:
        raise OpsError("请求超时（20 秒）") from exc
    try:
        data = json.loads(raw)
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001
        raise OpsError(f"HTTP {status} 返回格式无法识别：{raw[:160]}") from exc
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                parts.append(str(part.get("text") or part.get("content") or ""))
            else:
                parts.append(str(part))
        content = "".join(parts)
    return str(content or "")


def test_ai(body: dict) -> dict:
    creds = resolve_ai_creds(body)
    missing = [name for name, val in (("中转地址", creds["base_url"]), ("API Key", creds["api_key"]), ("模型", creds["model"])) if not val]
    if missing:
        return {"ok": False, "error": "先填 " + " / ".join(missing)}
    try:
        reply = _openai_chat(creds["base_url"], creds["api_key"], creds["model"],
                             [{"role": "user", "content": "ping"}], max_tokens=8, timeout=20)
    except OpsError as exc:
        return {"ok": False, "error": f"连接失败：{exc}"}
    return {"ok": True, "message": "连接成功（模型可用）", "reply": reply[:120]}


def suggest_value(key: str, desc: str) -> str:
    """按项性质推断写入值：语言项写 en_US，禁用类写 false，其余写 true。"""
    k = (key or "").lower()
    d = desc or ""
    if "lang" in k or "语言" in d:
        return "en_US"
    if k.startswith("disable") or "disabled" in k or d.startswith("禁用"):
        return "false"
    return "true"


def _is_cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def local_match(query: str, items: list[dict] | None = None) -> list[dict]:
    """本地关键词 / 中文二元组匹配（与原仓库「匹配候选」逻辑一致并略作增强）。"""
    q = str(query or "").strip()
    if not q:
        return []
    if items is None:
        items = load_catalog()
    words = [w for w in re.split(r"[\s,，;；/、]+", q.lower()) if w]
    extra: list[str] = []
    for w in words:
        if len(w) > 2:
            for i in range(len(w) - 1):
                if _is_cjk(w[i]) or _is_cjk(w[i + 1]):
                    extra.append(w[i:i + 2])
    all_words = words + extra
    hits: list[dict] = []
    for it in items:
        key_l = it["key"].lower()
        hay = (it["key"] + " " + it["desc"] + " " + it["module"]).lower()
        hit = any(len(w) >= 2 and w in hay for w in all_words)
        if not hit and "摄像头" in q and ("camera" in key_l or "摄像头" in it["desc"]):
            hit = True
        if not hit and "相机" in q and ("camera" in key_l or "摄像头" in it["desc"]):
            hit = True
        if not hit and "语音" in q and "语音" in it["desc"]:
            hit = True
        if not hit and "召唤" in q and "召唤" in it["desc"]:
            hit = True
        if not hit and any(x in q for x in ("英文", "语言", "中文")) and (
                "lang" in key_l or "语言" in it["desc"] or "英文" in it["desc"]):
            hit = True
        if hit:
            hits.append(it)
    return hits


def _candidate(it: dict, value: str, reason: str = "") -> dict:
    return {
        "key": it["key"], "kind": it.get("kind", ""), "module": it.get("module", ""),
        "desc": it.get("desc", ""), "default": it.get("default", ""),
        "suggested": value, "reason": reason or "",
    }


def _parse_ai_picks(content: str, items_by_key: dict) -> tuple[list[tuple[str, str, str]] | None, str]:
    """解析模型返回：{"picks":[{"key","value","reason"}]} / {"keys":[...]}。"""
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    data = None
    try:
        data = json.loads(text)
    except Exception:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(text[start:end + 1])
            except Exception:
                data = None
    picks: list[tuple[str, str, str]] = []
    reason_global = ""
    if isinstance(data, dict):
        reason_global = str(data.get("reason") or "")
        raw = data.get("picks")
        if raw is None:
            raw = data.get("keys")
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, str):
                    picks.append((entry.strip(), "", reason_global))
                elif isinstance(entry, dict):
                    picks.append((str(entry.get("key") or "").strip(), str(entry.get("value") or "").strip(),
                                  str(entry.get("reason") or reason_global)))
    elif isinstance(data, list):
        for entry in data:
            if isinstance(entry, str):
                picks.append((entry.strip(), "", ""))
            elif isinstance(entry, dict):
                picks.append((str(entry.get("key") or "").strip(), str(entry.get("value") or "").strip(),
                              str(entry.get("reason") or "")))
    if data is None:
        return None, ""
    out: list[tuple[str, str, str]] = []
    seen = set()
    for key, value, reason in picks:
        if key in items_by_key and key not in seen:
            seen.add(key)
            out.append((key, value, reason[:160]))
    return out[:12], reason_global[:200]


def _ai_pick(query: str, items: list[dict], creds: dict) -> str:
    lines = [f"{it['key']} | {it['desc']} | {it['module']} | {it['default']}" for it in items]
    system = (
        "你是特斯拉车机配置助手。只能从用户给出的候选键名列表中挑选，严禁编造键名。"
        "根据用户需求选出最相关的配置项（最多 8 个），并给出建议写入值。"
        "推荐值规则：语言类一般用 en_US，禁用类开关用 false，普通功能开关用 true；只能填英文/数字/下划线。"
        "只输出严格 JSON，不要任何解释或 Markdown："
        '{"picks":[{"key":"键名","value":"建议值","reason":"简短中文原因"}]}。'
        '没有相关项就输出 {"picks":[]}。'
    )
    user = "候选列表（键名 | 中文说明 | 模块 | 默认值）：\n" + "\n".join(lines) + "\n\n用户需求：" + query
    return _openai_chat(creds["base_url"], creds["api_key"], creds["model"],
                        [{"role": "system", "content": system}, {"role": "user", "content": user}],
                        max_tokens=1200, timeout=45)


def ai_match(body: dict) -> dict:
    query = str((body or {}).get("query") or "").strip()
    if not query:
        return {"ok": False, "error": "请填写需求，例如：摄像头实时查看"}
    if len(query) > 500:
        return {"ok": False, "error": "需求描述过长（上限 500 字）"}
    items = load_catalog()
    by_key = {it["key"]: it for it in items}
    creds = resolve_ai_creds(body or {})
    local = local_match(query, items)
    creds_ready = bool(creds["base_url"] and creds["api_key"] and creds["model"])
    use_ai = (body or {}).get("use_ai", True) is not False

    if creds_ready and use_ai:
        try:
            content = _ai_pick(query, items, creds)
            parsed, global_reason = _parse_ai_picks(content, by_key)
            if parsed is None:
                raise OpsError("模型返回内容无法解析为 JSON")
            cands = []
            for key, value, reason in parsed:
                it = by_key[key]
                if not re.match(r"^[A-Za-z0-9_.\-]{1,32}$", value or ""):
                    value = suggest_value(key, it["desc"])
                cands.append(_candidate(it, value, reason or global_reason))
            return {
                "ok": True, "query": query, "source": "ai", "candidates": cands,
                "count": len(cands), "local_count": len(local), "notice": "",
                "message": f"匹配到 {len(cands)} 个候选",
            }
        except OpsError as exc:
            # 模型调用失败时回落到本地关键词匹配，并明确提示
            ai_error = str(exc)

    cands = [_candidate(it, suggest_value(it["key"], it["desc"]), "本地关键词匹配") for it in local[:60]]
    if creds_ready and use_ai:
        notice = f"模型调用失败，已回落到本地关键词匹配：{ai_error}"
    elif not creds_ready:
        notice = "未配置模型（中转地址 / Key / 模型）；当前使用本地关键词匹配，配置后可让模型从 320 项候选里挑选"
    else:
        notice = ""
    return {
        "ok": True, "query": query, "source": "local", "candidates": cands,
        "count": len(cands), "local_count": len(local), "truncated": len(local) > 60,
        "notice": notice, "message": f"本地匹配到 {len(cands)} 个候选",
    }


def ai_write(body) -> dict:
    if isinstance(body, list):
        raw_items = body
    else:
        raw_items = (body or {}).get("items")
        if raw_items is None:
            raw_items = (body or {}).get("keys")
    if not isinstance(raw_items, list) or not raw_items:
        return {"ok": False, "error": "请先勾选候选"}
    if len(raw_items) > 50:
        return {"ok": False, "error": "一次最多写入 50 项"}
    by_key = catalog_map()
    plan: list[tuple[str, str]] = []
    for entry in raw_items:
        if isinstance(entry, str):
            key, value = entry.strip(), ""
        elif isinstance(entry, dict):
            key, value = str(entry.get("key") or "").strip(), str(entry.get("value") or "").strip()
        else:
            return {"ok": False, "error": "候选项格式无效"}
        if key not in by_key:
            return {"ok": False, "error": f"配置项不在内置候选表中：{key}"}
        if not value:
            value = suggest_value(key, by_key[key]["desc"])
        try:
            value = _validate_config_value(value)
        except OpsError as exc:
            return {"ok": False, "error": f"{key}：{exc}"}
        plan.append((key, value))
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error()}
    live, err = read_live()
    if live is None:
        return {"ok": False, "error": "离线不可写：" + (err or "")}
    results = []
    ok_n = bad_n = 0
    for key, value in plan:
        res = write_item(key, value, live=live)
        good = bool(res.get("ok"))
        if good:
            ok_n += 1
        else:
            bad_n += 1
        results.append({
            "key": key, "value": value, "ok": good, "old": res.get("old", ""),
            "now": res.get("now", ""), "error": res.get("msg") or res.get("error") or "",
        })
    return {
        "ok": True, "total": len(plan), "success": ok_n, "failed": bad_n, "results": results,
        "message": f"写入完成：成功 {ok_n}，失败 {bad_n}",
    }


# --------------------------------------------------------------------------- #
# 车机端补丁包 / 应用商店 自动部署（新用户连通隧道后首次安装即可用）
# --------------------------------------------------------------------------- #
CAR_KIT_FILES = [
    ("scripts/mark-apps.sh", "/home/tesla/mark-apps.sh", 0o755),
    ("scripts/autorestore.sh", "/home/tesla/autorestore.sh", 0o755),
    ("scripts/mark-models.sh", "/home/tesla/mark-models.sh", 0o755),
    ("scripts/apviz-register.sh", "/home/tesla/patches/apviz-register.sh", 0o755),
    ("scripts/apviz-keepalive.sh", "/home/tesla/apviz-keepalive.sh", 0o755),
    ("scripts/apviz-parkfree.sh", "/home/tesla/apviz-parkfree.sh", 0o755),
    ("scripts/apviz-bin-patch.sh", "/home/tesla/apviz-bin-patch.sh", 0o755),
    ("scripts/apviz-catalog-fix.sh", "/home/tesla/apviz-catalog-fix.sh", 0o755),
    ("scripts/arc10-install.sh", "/home/tesla/arc10-install.sh", 0o755),
    ("scripts/build-apviz-app.sh", "/home/tesla/build-apviz-app.sh", 0o755),
    ("assets/allplay-tesla-deploy.tar.gz", "/var/car-menu/allplay-tesla-deploy.tar.gz", 0o644),
]
CAR_KIT_SEED_PATCHES = [
    ("/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0", "/var/car-menu/libGUI.patch"),
    ("/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0", "/var/car-menu/libVAPI.patch"),
    ("/usr/tesla/UI/lib/libQtCarUtils.so.1.0.0", "/var/car-menu/libUtils.patch"),
    ("/usr/tesla/UI/bin/QtCarServer", "/var/car-menu/QtCarServer.patch"),
]
CAR_KIT_MARKER = "/var/car-menu/mark-kit.version"
PLAIDBOX_CTL = "/opt/games/usr/appstore/bin/appstore-ctl.sh"
PLAIDBOX_INSTALL_URL = "https://plaidbox.lolis.in/install.sh"
_kit_lock = threading.Lock()


def _kit_sources() -> list:
    out = []
    for rel, dst, mode in CAR_KIT_FILES:
        p = rsk.ROOT / rel
        if p.is_file():
            out.append((p, dst, mode))
    sites = rsk.ROOT / "patches" / "sites.conf"
    if sites.is_file():
        out.append((sites, "/var/car-menu/mark-apps-bundle/sites.conf.default", 0o644))
    patch_dir = rsk.ROOT / "apviz-app-patch"
    if patch_dir.is_dir():
        for p in sorted(patch_dir.iterdir()):
            if p.is_file() and p.suffix in (".cpp", ".h"):
                out.append((p, "/tmp/apviz-build/patch/" + p.name, 0o644))
    return out


def car_kit_version() -> str:
    h = hashlib.sha1()
    for p, dst, mode in _kit_sources():
        h.update(dst.encode("utf-8") + b"\0" + oct(mode).encode("ascii") + b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()[:16]


def _kit_tar_bytes() -> bytes:
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for p, dst, mode in _kit_sources():
            data = p.read_bytes()
            info = tarfile.TarInfo(name=dst.lstrip("/"))
            info.size = len(data)
            info.mode = mode
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _kit_remote_script(ver: str) -> str:
    chmod_list = " ".join(dst for _, dst, _ in _kit_sources() if dst.startswith("/home/tesla/") and dst.endswith(".sh"))
    seed_lines = []
    for src, dst in CAR_KIT_SEED_PATCHES:
        seed_lines.append(
            'if [ ! -s "%s" ] && [ -f "%s" ] && ! grep -q " %s " /proc/mounts 2>/dev/null; then '
            'cp -a "%s" "%s" && echo "  + 已生成补丁副本 %s"; fi'
            % (dst, src, src, src, dst, dst)
        )
    seeds = "\n".join(seed_lines)
    return "\n".join([
        "set -e",
        "mkdir -p /var/car-menu/mark-apps-bundle/livecam /var/car-menu/mark-apps-bundle/wifihotspot /var/car-menu/feature-state /home/tesla/patches /tmp/apviz-build/patch /var/car-menu/sideload-icons",
        "cat > /tmp/mark-kit.tar.gz",
        "tar -xzf /tmp/mark-kit.tar.gz -C / || { rm -f /tmp/mark-kit.tar.gz; echo MARK_KIT_TAR_FAIL; exit 1; }",
        "rm -f /tmp/mark-kit.tar.gz",
        "chmod +x " + chmod_list + " 2>/dev/null || true",
        'if [ ! -f /var/car-menu/mark-apps-bundle/sites.conf ] && [ -f /var/car-menu/mark-apps-bundle/sites.conf.default ]; then',
        '  cp -f /var/car-menu/mark-apps-bundle/sites.conf.default /var/car-menu/mark-apps-bundle/sites.conf',
        '  echo "  + 已写入默认 sites.conf（固件 2026.26.300.12 偏移表；换固件请点「适配当前固件」）"',
        "fi",
        seeds,
        "printf '%s\\n' " + rsk.shq(ver) + " > " + CAR_KIT_MARKER,
        "sh -n /home/tesla/mark-apps.sh && echo MARK_KIT_OK",
    ])


def car_kit_state() -> dict:
    """检查车机端总控脚本 / 补丁副本 / PlaidBox 是否就绪。"""
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error()}
    script = "\n".join([
        'echo "MARK_APPS=$([ -f /home/tesla/mark-apps.sh ] && echo 1 || echo 0)"',
        'echo "KIT_VER=$(head -1 /var/car-menu/mark-kit.version 2>/dev/null)"',
        'echo "SITES=$([ -f /var/car-menu/mark-apps-bundle/sites.conf ] && echo 1 || echo 0)"',
        'echo "PATCH_GUI=$([ -s /var/car-menu/libGUI.patch ] && echo 1 || echo 0)"',
        'echo "PATCH_VAPI=$([ -s /var/car-menu/libVAPI.patch ] && echo 1 || echo 0)"',
        'echo "PATCH_UTILS=$([ -s /var/car-menu/libUtils.patch ] && echo 1 || echo 0)"',
        'echo "PATCH_SERVER=$([ -s /var/car-menu/QtCarServer.patch ] && echo 1 || echo 0)"',
        'echo "PLAIDBOX=$([ -f /opt/games/usr/appstore/bin/appstore-ctl.sh ] && echo 1 || echo 0)"',
        'echo "MODELS_SH=$([ -f /home/tesla/mark-models.sh ] && echo 1 || echo 0)"',
        'echo "FW=$(head -1 /etc/customer-version 2>/dev/null)"',
    ])
    res = rsk.run_ssh(script, timeout=15)
    if res.get("rc") != 0 and not (res.get("stdout") or "").strip():
        return {"ok": False, "error": "读取车机端状态失败：" + (res.get("error") or res.get("stderr") or "ssh 无响应")[:200]}
    kv = {}
    for line in (res.get("stdout") or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()
    expected = car_kit_version()
    patches = {
        "libGUI": kv.get("PATCH_GUI") == "1",
        "libVAPI": kv.get("PATCH_VAPI") == "1",
        "libUtils": kv.get("PATCH_UTILS") == "1",
        "QtCarServer": kv.get("PATCH_SERVER") == "1",
    }
    mark_apps = kv.get("MARK_APPS") == "1"
    kit_current = mark_apps and kv.get("KIT_VER") == expected
    plaidbox = kv.get("PLAIDBOX") == "1"
    missing = []
    if not mark_apps:
        missing.append("车机总控脚本 /home/tesla/mark-apps.sh")
    elif not kit_current:
        missing.append("车机总控脚本版本过期（将自动更新）")
    if kv.get("SITES") != "1":
        missing.append("补丁偏移表 sites.conf")
    for name, ok in patches.items():
        if not ok:
            missing.append("补丁副本 " + name + ".patch")
    if not plaidbox:
        missing.append("应用商店 PlaidBox（/opt/games/usr/appstore）")
    return {
        "ok": True, "tunnel": True,
        "mark_apps": mark_apps, "kit_current": kit_current,
        "kit_version": kv.get("KIT_VER", ""), "kit_version_expected": expected,
        "sites": kv.get("SITES") == "1", "patches": patches,
        "plaidbox": plaidbox, "models_sh": kv.get("MODELS_SH") == "1",
        "firmware": kv.get("FW", ""),
        "missing": missing,
        "ready": bool(kit_current and plaidbox and kv.get("SITES") == "1" and all(patches.values())),
    }


def _download_any(urls: list, min_bytes: int = 100_000, timeout: float = 40) -> bytes | None:
    """依次尝试直连与 GitHub 加速镜像下载，全部失败返回 None。"""
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TeslaMarkPanel/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if len(data) >= min_bytes:
                return data
        except Exception:  # noqa: BLE001
            continue
    return None


def _download_plaidbox_installer() -> bytes:
    req = urllib.request.Request(PLAIDBOX_INSTALL_URL, headers={"User-Agent": "TeslaMarkPanel/1.0"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        data = resp.read()
    if len(data) < 3000 or b"#!/bin/bash" not in data[:64]:
        raise OpsError("下载到的 PlaidBox 安装脚本不完整")
    return data


def ensure_car_kit(force: bool = False, with_store: bool = True, timeout: float = 360) -> dict:
    """确保车机端总控脚本、补丁副本与 PlaidBox 应用商店就绪；返回日志与最新状态。"""
    logs = []
    with _kit_lock:
        st = car_kit_state()
        if not st.get("ok"):
            return st
        uploaded = False
        need_upload = (
            force
            or not (st.get("mark_apps") and st.get("kit_current"))
            or not st.get("sites")
            or not all(st.get("patches", {}).values())
        )
        if need_upload:
            ver = car_kit_version()
            data = _kit_tar_bytes()
            logs.append(">> 部署车机端补丁包（%d KB，版本 %s）…" % (len(data) / 1024, ver))
            up = rsk.ssh_raw(_kit_remote_script(ver), timeout=90, input_bytes=data)
            out = (up.get("stdout") or b"").decode("utf-8", "replace")
            err = (up.get("stderr") or b"").decode("utf-8", "replace")
            if up.get("rc") != 0 or "MARK_KIT_OK" not in out:
                tail = (err or out).strip()[-400:]
                return {"ok": False, "error": "部署车机端补丁包失败：" + (tail or "ssh 返回非零"), "logs": logs}
            for line in out.splitlines():
                if line.strip() and line.strip() != "MARK_KIT_OK":
                    logs.append(line)
            logs.append("   车机端补丁包部署完成")
            uploaded = True
        # 固件与内置偏移表不同（或 OTA 升级后）→ 拉原厂库自动重定位
        fw = st.get("firmware") or ""
        if fw and not fw.startswith(CAR_KIT_FW_BASELINE):
            fwinfo = _car_firmware()
            if fwinfo.get("ok") and fwinfo.get("sites_fw") != fw:
                logs.append(">> 检测到固件 " + fw + " 与内置偏移表不同，自动适配当前固件…")
                rl = relocate_car_sites(force=False)
                logs.extend(rl.get("logs") or [])
                if not rl.get("ok"):
                    logs.append("!! 固件自动适配失败：" + str(rl.get("error") or ""))
        # WiFi 热点离线包：车机直连 GitHub 常超时，由电脑端下载后推送
        wp = "/var/car-menu/mark-apps-bundle/wifihotspot/kaiser.wifihotspot-1.0.3.tpkg.tar.gz"
        have = rsk.run_ssh('[ -s "%s" ] && echo HAVE || echo MISS' % wp, timeout=15)
        if "HAVE" not in (have.get("stdout") or ""):
            logs.append(">> 车机缺少 WiFi 热点离线包，电脑端下载并推送…")
            raw_u = "https://raw.githubusercontent.com/KumamotoX/tesla-wifi-hotspot-plaidbox/main/dist/kaiser.wifihotspot-1.0.3.tpkg.tar.gz"
            data = _download_any([raw_u, "https://gh-proxy.com/" + raw_u, "https://ghproxy.net/" + raw_u], min_bytes=500_000)
            if data:
                rsk.run_ssh("mkdir -p /var/car-menu/mark-apps-bundle/wifihotspot", timeout=15)
                up = rsk.ssh_raw("cat > " + wp, timeout=120, input_bytes=data)
                if up.get("rc") == 0:
                    logs.append("   热点离线包已推送（%.1f MB）" % (len(data) / 1048576))
                else:
                    logs.append("!! 热点离线包推送失败")
            else:
                logs.append("!! 热点离线包下载失败（安装热点时车机可联网会自动再试）")
        store_installed = False
        if with_store and not st.get("plaidbox"):
            logs.append(">> 车机缺少应用商店 PlaidBox，正在安装 / 激活…")
            try:
                inst = _download_plaidbox_installer()
            except Exception as exc:  # noqa: BLE001
                logs.append("!! 下载 PlaidBox 安装脚本失败：" + str(exc))
                logs.append("   应用商店类操作暂不可用；请检查电脑网络后重试，或手动在车机执行 curl -fsSL https://plaidbox.lolis.in/install.sh | bash")
            else:
                up = rsk.ssh_raw("cat > /var/tmp/plaidbox_install.sh", timeout=60, input_bytes=inst)
                if up.get("rc") != 0:
                    logs.append("!! 上传 PlaidBox 安装脚本失败")
                else:
                    logs.append("   安装脚本已传入车机，执行安装（约 20~60 秒）…")
                    run = rsk.run_ssh("bash /var/tmp/plaidbox_install.sh 2>&1 | tail -40", timeout=timeout)
                    tail = (run.get("stdout") or run.get("stderr") or "").strip().splitlines()
                    for line in tail[-18:]:
                        logs.append("   " + line[:200])
                    store_installed = True
        st2 = car_kit_state()
        ok = bool(st2.get("ok") and st2.get("mark_apps") and st2.get("kit_current") and st2.get("plaidbox"))
        if ok:
            logs.append(">> 车机端已就绪：补丁包 + 应用商店 PlaidBox 均已安装")
        else:
            miss = "、".join(st2.get("missing") or []) or "未知项"
            logs.append("!! 车机端仍未完全就绪，缺少：" + miss)
        return {
            "ok": ok, "uploaded": uploaded, "store_installed": store_installed,
            "logs": logs, "state": st2,
            "message": "车机端已就绪" if ok else ("车机端部分就绪：" + "、".join(st2.get("missing") or [])),
        }



CAR_KIT_FW_BASELINE = "feature-2026.26.200"
CAR_KIT_STOCK_FILES = [
    ("/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0", "libQtCarGUI.so.1.0.0"),
    ("/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0", "libQtCarVAPI.so.1.0.0"),
    ("/usr/tesla/UI/lib/libQtCarUtils.so.1.0.0", "libQtCarUtils.so.1.0.0"),
    ("/usr/tesla/UI/bin/QtCarServer", "QtCarServer"),
]


def _car_firmware() -> dict:
    script = "\n".join([
        'echo "FW=$(head -1 /etc/customer-version 2>/dev/null)"',
        'echo "SITES_FW=$(head -1 /var/car-menu/sites-fw.version 2>/dev/null)"',
        'for t in /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0 /usr/tesla/UI/lib/libQtCarUtils.so.1.0.0 /usr/tesla/UI/bin/QtCarServer; do',
        '  grep -q " $t " /proc/mounts 2>/dev/null && echo "MOUNTED=$t"',
        'done',
        'echo "__END__"',
    ])
    res = rsk.run_ssh(script, timeout=15)
    out = {"ok": res.get("rc") == 0, "firmware": "", "sites_fw": "", "mounted": []}
    for line in (res.get("stdout") or "").splitlines():
        if line.startswith("FW="):
            out["firmware"] = line[3:].strip()
        elif line.startswith("SITES_FW="):
            out["sites_fw"] = line[9:].strip()
        elif line.startswith("MOUNTED="):
            out["mounted"].append(line[8:].strip())
    # 只要脚本把 __END__ 打出来了，就说明命令确实跑到了最后（grep 未命中会让 rc=1，属正常）
    ended = "__END__" in (res.get("stdout") or "")
    if ended:
        out["ok"] = True
    if not out["ok"]:
        out["error"] = (res.get("error") or res.get("stderr") or "ssh 无响应")[:200]
    return out


def relocate_car_sites(force: bool = False, timeout: float = 900) -> dict:
    """拉取车机原厂 4 个 ELF，按原厂字节重定位补丁偏移并写回 sites.conf。"""
    import shutil
    import subprocess
    import tempfile
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error()}
    fw = _car_firmware()
    if not fw.get("ok"):
        return {"ok": False, "error": "读取车机固件信息失败：" + str(fw.get("error") or "")}
    firmware = fw.get("firmware") or "unknown"
    if fw.get("mounted") and not force:
        return {"ok": False, "error": "检测到车机当前有补丁正在生效（bind 挂载），请先在面板把所有功能「关闭 / 删除」并重启车机后再适配当前固件"}
    if not force and fw.get("sites_fw") == firmware:
        return {"ok": True, "already": True, "firmware": firmware, "skipped": [],
                "message": "当前固件已适配（" + firmware + "）"}
    tmp = Path(tempfile.mkdtemp(prefix="tmr_reloc_"))
    logs = []
    try:
        logs.append(">> 拉取车机原厂库文件（约 110 MB，首次约 30~90 秒）…")
        for remote, name in CAR_KIT_STOCK_FILES:
            raw = rsk.ssh_raw("cat " + rsk.shq(remote), timeout=timeout)
            data = raw.get("stdout") or b""
            if raw.get("rc") != 0 or len(data) < 100_000:
                err = (raw.get("stderr") or b"").decode("utf-8", "replace").strip()
                return {"ok": False, "error": "拉取 " + name + " 失败：" + (err[:160] or "文件不存在或为空"), "logs": logs}
            (tmp / name).write_bytes(data)
            logs.append("   " + name + " (" + str(round(len(data) / 1048576, 1)) + " MB)")
        out_conf = tmp / "sites.conf"
        logs.append(">> 按原厂字节序列重定位补丁偏移…")
        proc = subprocess.run(
            [sys.executable, str(rsk.ROOT / "scripts" / "relocate_patches.py"),
             "--bins", str(tmp), "--out", str(out_conf), "--tolerant"],
            capture_output=True, text=True, timeout=300,
        )
        out_txt = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        for line in out_txt.splitlines()[-40:]:
            logs.append("   " + line[:220])
        if proc.returncode != 0 or not out_conf.is_file():
            return {"ok": False, "error": "重定位失败（详见日志）", "logs": logs}
        skipped = []
        for line in out_txt.splitlines():
            if line.startswith("SKIPPED="):
                skipped = [x for x in line[8:].split(",") if x]
        conf_bytes = out_conf.read_bytes()
        up = rsk.ssh_raw(
            "mkdir -p /var/car-menu/mark-apps-bundle && cat > /var/car-menu/mark-apps-bundle/sites.conf",
            timeout=60, input_bytes=conf_bytes,
        )
        if up.get("rc") != 0:
            return {"ok": False, "error": "写回车机 sites.conf 失败", "logs": logs}
        rsk.run_ssh("printf '%s\\n' " + rsk.shq(firmware) + " > /var/car-menu/sites-fw.version", timeout=15)
        if skipped:
            logs.append("   当前固件暂不适配的功能：" + "、".join(skipped))
        logs.append(">> 固件适配完成：" + firmware)
        return {"ok": True, "firmware": firmware, "skipped": skipped, "logs": logs,
                "message": "已按当前固件重定位补丁偏移" + ("；跳过不适配功能：" + "、".join(skipped) if skipped else "")}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": "固件适配异常：" + str(exc), "logs": logs}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def _needs_car_kit(command: str) -> bool:
    if not isinstance(command, str):
        return False
    tokens = (
        "/home/tesla/mark-apps.sh", "/home/tesla/mark-models.sh", "/home/tesla/apviz-",
        "apviz-", "/var/car-menu", "arc10-install", "install-car-bundle", "mark-apps.sh",
    )
    return any(t in command for t in tokens)


def push_arc10_bundle(local_path: str) -> dict:
    """把 ARC10 离线模型数据包（约 48 MB）直接推送到车机 /tmp/arc10-bundle.tar.gz。"""
    if not _tunnel_ready():
        return {"ok": False, "error": _tunnel_error()}
    if not local_path or not os.path.isfile(local_path):
        return {"ok": False, "error": "本地找不到 ARC10 数据包"}
    try:
        data = Path(local_path).read_bytes()
    except OSError as exc:
        return {"ok": False, "error": f"读取本地数据包失败：{exc}"}
    remote = "/tmp/arc10-bundle.tar.gz"
    tmp = remote + ".trs_new"
    up = rsk.ssh_raw("cat > " + rsk.shq(tmp), timeout=300, input_bytes=data)
    if up["rc"] != 0:
        msg = (up["stderr"] or up["stdout"] or b"").decode("utf-8", "replace").strip()
        return {"ok": False, "error": "上传失败：" + (msg[:200] or "ssh 返回非零")}
    mv = rsk.ssh_raw("mv -f " + rsk.shq(tmp) + " " + rsk.shq(remote), timeout=30)
    if mv["rc"] != 0:
        return {"ok": False, "error": "数据包落盘失败"}
    return {"ok": True, "path": remote, "size": len(data),
            "message": f"已推送 ARC 10 离线包 {len(data) / 1048576:.1f} MB"}
