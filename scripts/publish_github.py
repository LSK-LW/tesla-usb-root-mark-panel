#!/usr/bin/env python3
"""
一键发布本目录到 GitHub（Windows / macOS 通用，仅需 Python 3.9+ 标准库）。

用法：
  GITHUB_TOKEN=你的PAT python3 scripts/publish_github.py [--release]
或者直接运行，按提示输入 PAT。

--release 会额外把 ../dist 中的 Windows / macOS 一键安装包与可选大体积资源作为 Release v1.0.5 附件上传。
PAT 申请：GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic)，勾选 repo 权限。
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT.parent / "dist"
REPO_NAME = "tesla-usb-root-mark-panel"
TAG = "v1.0.5"
API = "https://api.github.com"
SKIP_DIRS = {".git", "__pycache__", "backups", "usb_data_backup", "rootssh_runtime", "runtime"}
SKIP_SUFFIX = (".bak", ".tmp", ".DS_Store", ".pyc", ".miora")
SKIP_ASSET_PREFIXES = (
    "assets/apviz-toolchain.tar.gz",
    "assets/arc10/ARC10_Model3_Offline.zip",
    "assets/arc10/ARC10_ModelY_Offline.zip",
    "assets/arc10/arc10-bundle.tar.gz",
    "assets/arc10/preview/",
)
RELEASE_ASSETS = (
    "Tesla-Mark-Panel-Windows-v1.0.5.zip",
    "Tesla-Mark-Panel-Mac-v1.0.5.dmg",
    "arc10-bundle.tar.gz",
)

RELEASE_BODY = """## 🆕 v1.0.5 · 修复「隧道连不上 / 连上后应用装不上」，开源可用性修复

这一版专门解决两件事：**别人的车隧道连不上**（最严重）和**连上后应用 / 功能装不上**。全部改动都经过本地模拟车机端到端验证。

### 一、隧道连不上（触发与回连全链路修复）
1. **触发命令网段扫描永远打不中**：原来用 `ip -4 addr` 取网段前缀，在车机上会取到回环 `127.0.0`，/24 倒序扫描全打空。现在改用默认网关 `${G%.*}` 作为网段前缀，实测 4.9 秒扫到电脑（260 次尝试、32 并发倒序）。
2. **触发命令支持多个预置 IP**：按 474 字节上限自动追加本机所有私网 IP（最多 4 个），并按「ARP 里电脑 MAC → 默认网关 → 预置 IP → 网段扫描」顺序尝试；实测 ARP / 预置 IP 均 0.15 秒命中。全部不可达时会删掉旧 `fixip.sh` 且不执行。
3. **车机端回连半开连接永不退出**：`revwatch.sh` 的 ssh 参数由 `ServerAliveInterval=0` 改为 10 秒 × 3 次 + TCPKeepAlive，WiFi 断开 / 换 IP 后能自己退出重连；启动时先清理残留 `id_rev` ssh 进程；每 2 轮扫描车机所有非回环 /24 网段的 `:8000/healthz`。
4. **僵死隧道 4 秒接管**：新车机连入时若旧 holder 还在，后台立即对旧隧道做真实 SSH 探活，僵死就释放给新车机（实测 4.1 秒恢复）；`health_watch` 改为每 5 秒真实探活、连续 2 次失败释放。
5. **状态不再误报「已连通」**：`tunnel_up()` 与「应用与快捷开关」的就绪判断都改为经 2200 真实 SSH 探测（1 秒缓存），不再只看端口能连。
6. **兼容旧版 asyncssh**：部分环境（如 macOS 自带 2.21.1）不支持 `max_startups/max_sessions` 参数，之前会直接启动失败，现已降级兼容。
7. **Windows 防火墙一键放行**：新增 `TCP 8000 / 2222` 放行按钮与黄色提示条，这是别人「连不上」最常见的原因。

### 二、连上后应用 / 功能装不上
8. **修复 `sites.conf` 解析两处致命 bug**：
   - `KEY="$CG ..."` 的外层引号没剥掉、`$CG/$CV/$CU/$CS` 占位符没展开，导致 `apply_sites` 收到字面量 `"$CG` 并报「缺少副本」。
   - `sites.conf` 是单行空格分隔多组，而 `sites_state/apply_sites` 按「一行一组」读取，导致把后面所有补丁当成同一组、报「字节非预期」。
   - 现在统一剥引号 → 展开占位符 → 按每行 5 列重排，实测 `summon on / status / off`、`autoshift on / off`、补丁副本自愈全部通过。
9. **失败原因不再被吞**：`apply_sites` 失败时的「缺少副本 / 字节非预期 / 未适配」提示现在会正常显示在面板日志里。
10. **保留 v1.0.4 的自动部署能力**：车机端脚本自动推送、4 个补丁副本自动从原厂文件生成、PlaidBox 自动安装、WiFi 热点与 AllPlay 部署包自动下载推送、跨固件 tolerant 重定位（跳过不适用功能，其余照常可用）。

### 下载与安装
| 系统 | 下载 | 说明 |
| --- | --- | --- |
| **Windows 10 / 11（推荐）** | `Tesla-Mark-Panel-Windows-v1.0.5.zip` | 解压后双击 `Tesla-Mark-Panel\\INSTALL-Windows.bat`，免装 Python / pip |
| **macOS** | `Tesla-Mark-Panel-Mac-v1.0.5.dmg` | 拖进「应用程序」或双击 `INSTALL-Mac.command` |

> 升级后请先完全退出旧版面板再启动，并重新用 U 盘做一次触发（触发命令已更新）。首次进入「③ 应用与快捷开关」会自动检查并部署 / 更新车机端（需 P 挡），不会覆盖你的自定义偏移表。

---

### 历史版本要点
- **v1.0.4**：自动部署车机端脚本、自动生成补丁副本、PlaidBox / 热点 / AllPlay 自动安装、跨固件自动重定位、车机端就绪横幅。
- **v1.0.3**：车辆模型管理器修复、ARC 10 模型 20 款在线安装 / 删除、Windows 免 Python 整合包、隧道自动发现。
"""


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def req(method: str, path: str, token: str, body: dict | None = None,
        raw: bytes | None = None, content_type: str | None = None, retries: int = 3):
    data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "mark-tesla-usb-root-publisher",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if content_type:
        headers["Content-Type"] = content_type
    url = path if path.startswith("https://") else API + path
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(r, timeout=180) as resp:
                text = resp.read().decode("utf-8")
                return json.loads(text) if text else {}
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")
            raise RuntimeError(f"{method} {path} 失败 HTTP {e.code}: {msg[:400]}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt + 1 >= retries:
                raise RuntimeError(f"{method} {path} 网络失败：{e}") from e
            time.sleep(2 * (attempt + 1))
    return {}


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN") or getpass.getpass("请输入 GitHub PAT（需要 repo 写权限）：").strip()
    if not token:
        print("未输入 PAT，已取消。")
        return 1

    me = req("GET", "/user", token)
    owner = me["login"]
    print(f"账号：{owner}")

    try:
        repo = req("GET", f"/repos/{owner}/{REPO_NAME}", token)
        print(f"仓库已存在：{repo['html_url']}")
    except RuntimeError as e:
        if "HTTP 404" not in str(e):
            raise
        repo = req("POST", "/user/repos", token, {
            "name": REPO_NAME,
            "description": "Tesla USB Root Mark 面板：Windows/macOS 一键启动 + U盘Root/SSH + 车机功能补丁可装可删",
            "private": False,
            "auto_init": True,
        })
        print(f"已创建公开仓库：{repo['html_url']}")

    files = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        posix = rel.as_posix()
        if any(part in SKIP_DIRS for part in rel.parts) or rel.name.endswith(SKIP_SUFFIX):
            continue
        if ".bak" in rel.name or rel.name.endswith(".log"):
            continue
        if any(posix.startswith(pref) for pref in SKIP_ASSET_PREFIXES):
            continue
        if rel.name == "publish_github.py":
            continue
        files.append((posix, p))
    print(f"检查 {len(files)} 个文件…")

    uploaded = skipped = 0
    for rel, p in files:
        data = p.read_bytes()
        sha = git_blob_sha1(data)
        try:
            existing = req("GET", f"/repos/{owner}/{REPO_NAME}/contents/{rel}", token)
            if existing.get("sha") == sha:
                skipped += 1
                continue
            payload = {"message": f"publish: {rel}", "content": base64.b64encode(data).decode("ascii"),
                       "sha": existing["sha"]}
        except RuntimeError as e:
            if "HTTP 404" not in str(e):
                raise
            payload = {"message": f"publish: {rel}", "content": base64.b64encode(data).decode("ascii")}
        req("PUT", f"/repos/{owner}/{REPO_NAME}/contents/{rel}", token, payload)
        uploaded += 1
        print(f"  ✓ {rel}")
    print(f"源码同步完成：上传 {uploaded}，未变更跳过 {skipped}")

    if "--release" in sys.argv:
        assets = [DIST / name for name in RELEASE_ASSETS if (DIST / name).is_file()]
        try:
            rel_info = req("GET", f"/repos/{owner}/{REPO_NAME}/releases/tags/{TAG}", token)
            req("PATCH", f"/repos/{owner}/{REPO_NAME}/releases/{rel_info['id']}", token, {
                "name": f"Tesla Mark Panel {TAG} · Windows / macOS 精简安装包（ARC10 在软件内在线安装）",
                "body": RELEASE_BODY, "draft": False, "prerelease": False,
            })
            print("已更新 Release 说明")
        except RuntimeError as e:
            if "HTTP 404" not in str(e):
                raise
            rel_info = req("POST", f"/repos/{owner}/{REPO_NAME}/releases", token, {
                "tag_name": TAG,
                "name": f"Tesla Mark Panel {TAG} · Windows / macOS 精简安装包（ARC10 在软件内在线安装）",
                "body": RELEASE_BODY,
                "draft": False,
                "prerelease": False,
            })
        existing_assets = {a["name"]: a["id"] for a in rel_info.get("assets", [])}
        for asset in assets:
            if asset.name in existing_assets:
                req("DELETE", f"/repos/{owner}/{REPO_NAME}/releases/assets/{existing_assets[asset.name]}", token)
                print(f"  - 更新 Release 附件：{asset.name}")
            url = f"https://uploads.github.com/repos/{owner}/{REPO_NAME}/releases/{rel_info['id']}/assets?name={urllib.parse.quote(asset.name)}"
            req("POST", url, token, raw=asset.read_bytes(),
                content_type="application/octet-stream")
            print(f"  ↑ Release 附件：{asset.name}")
        print("Release 地址：" + rel_info["html_url"])

    print("\n发布完成：" + repo["html_url"])
    print("Windows 双击 INSTALL-Windows.bat（免 Python）；macOS 打开 Tesla-Mark-Panel-Mac.dmg 即可使用。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as ex:
        print(f"\n发布失败：{ex}", file=sys.stderr)
        sys.exit(1)
