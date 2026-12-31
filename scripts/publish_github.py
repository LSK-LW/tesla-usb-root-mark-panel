#!/usr/bin/env python3
"""
一键发布本目录到 GitHub（Windows / macOS 通用，仅需 Python 3.9+ 标准库）。

用法：
  GITHUB_TOKEN=你的PAT python3 scripts/publish_github.py [--release]
或者直接运行，按提示输入 PAT。

--release 会额外把 ../dist 中的 Windows / macOS 一键安装包与可选大体积资源作为 Release v1.0.7 附件上传。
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
TAG = "v1.0.7"
API = "https://api.github.com"
SKIP_DIRS = {".git", "__pycache__", "backups", "usb_data_backup", "rootssh_runtime"}
SKIP_SUFFIX = (".bak", ".tmp", ".DS_Store", ".pyc", ".miora")
SKIP_ASSET_PREFIXES = (
    "assets/apviz-toolchain.tar.gz",
    "assets/arc10/ARC10_Model3_Offline.zip",
    "assets/arc10/ARC10_ModelY_Offline.zip",
    "assets/arc10/arc10-bundle.tar.gz",
    "assets/arc10/preview/",
)
RELEASE_ASSETS = (
    "Tesla-Mark-Panel-Windows-v1.0.7.zip",
    "Tesla-Mark-Panel-Mac-v1.0.7.dmg",
    "arc10-bundle.tar.gz",
)

RELEASE_BODY = """## 🆕 v1.0.7 · 别人（新用户）能不能用：干净环境实测 + 版本更新提醒

这一版针对「**别人装不上**」再补两块：把「别人」的环境从零模拟跑通，并加上版本更新提醒，避免大家一直用旧版。

### 一、干净环境实测：全新电脑 + 全新车机，从零走通

用发布出去的 **Windows 免 Python 压缩包** 解压到全新目录（不带任何作者本机缓存、不带 `rootssh_runtime`），车机侧模拟为**什么都没装**（没有 `/home/tesla/mark-apps.sh`、没有 `var/car-menu`、没有 PlaidBox，只有原厂四个库文件），然后按面板上的真实顺序走一遍：

1. 初次状态：`ready=False`，缺少 7 项（总控脚本、偏移表、4 个补丁副本、应用商店），符合新用户预期；
2. 点「PlaidBox 应用商店 · 安装」（`mark-apps.sh install appstore.hub`）：
   - 自动打包推送车机端脚本（1.88 MB，17 个文件）→ 写入默认 `sites.conf` → 自动从原厂文件生成 4 个补丁副本 → 安装 PlaidBox → `daemon` 就绪；
   - 车机端执行 `install appstore.hub`：启用商店 → 同步可见功能栏 → 输出应用安装状态；
3. 「智能召唤」补丁：`summon on` 刷入 3 处 → `status` 显示已刷入 → `off` 回退 3 处恢复原厂字节；
4. `appstore on`：启用挂载 → P 挡自动 `reload-ui`（非 P 挡会提示驻车后刷新）；
5. `status`：功能状态、应用状态、运行状态全部正常输出。

**结论：新用户拿 v1.0.7 的包从零开始可以完整安装，不依赖作者本机任何文件。**

### 二、新增「检查更新」与版本提示

- 面板右上角新增 **「检查更新」** 按钮，点击即查询 GitHub 最新 Release 并给出结论（已是最新 / 有新版本）。
- 打开面板时会**自动静默检查一次**：若发现新版本，顶部会出现横幅，写明新版本号、更新要点与「前往 GitHub 下载」按钮（GitHub API 被限流时自动回退读取 main 分支版本号，国内加 gh-proxy 镜像兜底）。
- README 顶部新增醒目提示：**用 v1.0.5 及更早版本出现「点安装没反应」的请升级**（旧版会把安装按钮静默禁用，且 `sites.conf` 解析有 bug）。

### 三、升级说明（给已经装过的朋友）

- 先完全退出旧版面板，**下载并解压覆盖本版安装包**（Windows 用 `Tesla-Mark-Panel-Windows-v1.0.7.zip`，macOS 用 `Tesla-Mark-Panel-Mac-v1.0.7.dmg`）。
- 车机端不需要重新做 U 盘触发；首次进「③ 应用与快捷开关」会自动更新车机脚本，保留你车上已有的自定义 `sites.conf`。
- 若你之前是 v1.0.4 及更早版本，**触发命令已更新**，请重新做一次 U 盘触发（`E:REMOVE_CMD=` 那条命令以面板当前显示的为准）。

### 下载

| 平台 | 文件 | 用法 |
| --- | --- | --- |
| **Windows 10 / 11（推荐）** | `Tesla-Mark-Panel-Windows-v1.0.7.zip` | 解压后双击 `Tesla-Mark-Panel\\INSTALL-Windows.bat`，免装 Python / pip |
| **macOS** | `Tesla-Mark-Panel-Mac-v1.0.7.dmg` | 拖进「应用程序」或双击 `INSTALL-Mac.command` |

> 仅用于自有车辆与授权安全研究，请遵守当地法律法规。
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
