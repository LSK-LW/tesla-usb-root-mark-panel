#!/usr/bin/env python3
"""
从发布目录生成 Windows / macOS 一键安装包（仅用 Python 标准库 + 系统自带打包工具）。

产物（默认写到 ../dist）：
  Tesla-Mark-Panel-Setup-Windows.bat   Windows 透明引导安装器（无 base64/EncodedCommand，自动拉取免 Python 完整包）
  Tesla-Mark-Panel-Windows-NoPython.zip Windows 免 Python 完整包（内嵌官方嵌入式 Python 3.12.9）
  Tesla-Mark-Panel-Assets-v1.0.5.zip    可选大体积资源包（ARC10 离线包 / 预览图 / 编译工具链）
  Tesla Mark Panel.app                 macOS 应用包
  INSTALL-Mac.command                  macOS 一键安装到「应用程序」
  Tesla-Mark-Panel-Mac.dmg             macOS 分发镜像
"""
from __future__ import annotations

import base64
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT.parent / "dist"
APP_NAME = "Tesla Mark Panel"
PREFIX = "Tesla-Mark-Panel/"
VERSION = "1.0.5"
REPO = "981773252/tesla-usb-root-mark-panel"
SKIP_PARTS = {"__pycache__", ".git", "rootssh_runtime", "backups"}
SKIP_SUFFIX = (".pyc", ".DS_Store", ".bak", ".tmp", ".miora")
# 大体积二进制不进基础安装包，改为 GitHub Release 单独按需下载
LARGE_ASSET_PREFIXES = (
    "assets/apviz-toolchain.tar.gz",
    "assets/arc10/ARC10_Model3_Offline.zip",
    "assets/arc10/ARC10_ModelY_Offline.zip",
    "assets/arc10/arc10-bundle.tar.gz",
    "assets/arc10/preview/",
)

SETUP_WINDOWS = f"""@echo off
setlocal EnableExtensions
chcp 65001 >nul 2>nul
title Tesla Mark Panel - 一键安装程序

echo ============================================================
echo   Tesla USB Root . Mark 面板 —— Windows 一键安装程序
echo ============================================================
echo.
echo 优先使用免 Python 完整包（内含官方嵌入式 Python 3.12.9）…
echo.

if exist "%~dp0runtime\\python.exe" if exist "%~dp0INSTALL-Windows.bat" (
  call "%~dp0INSTALL-Windows.bat"
  exit /b
)

set "URL=https://github.com/{REPO}/releases/download/v{VERSION}/Tesla-Mark-Panel-Windows-v{VERSION}.zip"
set "ZIP=%TEMP%\\tesla-mark-panel-windows.zip"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; $ErrorActionPreference='Stop'; try {{ Invoke-WebRequest -Uri '%URL%' -OutFile '%ZIP%' -UseBasicParsing -TimeoutSec 300 }} catch {{ Write-Host ('[错误] 下载失败：' + $_.Exception.Message); exit 1 }}; $tmp=Join-Path $env:TEMP ('tmr-setup-' + [guid]::NewGuid().ToString('N').Substring(0,8)); try {{ Expand-Archive -LiteralPath '%ZIP%' -DestinationPath $tmp -Force; $ins=Join-Path $tmp 'Tesla-Mark-Panel\\INSTALL-Windows.bat'; if (-not (Test-Path -LiteralPath $ins)) {{ throw '安装包缺少 INSTALL-Windows.bat' }}; & $ins }} finally {{ Remove-Item -LiteralPath '%ZIP%' -Force -ErrorAction SilentlyContinue; Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }}"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [错误] 自动安装未完成（退出码 %RC%）。
  echo 如果网络无法访问 GitHub，请手动下载：
  echo   Tesla-Mark-Panel-Windows-NoPython.zip
  echo 解压后双击 Tesla-Mark-Panel\\INSTALL-Windows.bat 即可（无需预装 Python）。
  echo 若被 Windows 安全中心拦截，请点「更多信息 - 仍要运行」。
  pause
  exit /b %RC%
)
exit /b 0
"""


def is_large_asset(rel: Path) -> bool:
    posix = rel.as_posix()
    return any(posix.startswith(p) for p in LARGE_ASSET_PREFIXES)


def payload_files() -> tuple[list[Path], list[Path]]:
    small, large = [], []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if any(part in SKIP_PARTS for part in rel.parts) or rel.name.endswith(SKIP_SUFFIX):
            continue
        (large if is_large_asset(rel) else small).append(p)
    return small, large


def bat_bytes(path: Path) -> bytes:
    """Windows 批处理统一 UTF-8（无 BOM）+ CRLF。

    UTF-8 BOM 会让首行 @echo off 失效，导致整段脚本逐行回显；
    首行与 chcp 65001 均为纯 ASCII，切码页后中文正常显示。
    """
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    raw = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return raw.replace(b"\n", b"\r\n")


def make_payload_zip(zip_path: Path) -> None:
    small, _ = payload_files()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in small:
            rel = p.relative_to(ROOT)
            data = bat_bytes(p) if p.suffix.lower() == ".bat" else p.read_bytes()
            z.writestr(PREFIX + rel.as_posix(), data)


def build_windows() -> Path:
    out = DIST / "Tesla-Mark-Panel-Setup-Windows.bat"
    out.write_bytes(b"\xef\xbb\xbf" + SETUP_WINDOWS.replace("\n", "\r\n").encode("utf-8"))
    return out


LAUNCH_SH = """#!/bin/bash
# Tesla Mark Panel macOS .app launcher
cd "$(dirname "$0")/../Resources/app" || exit 1
LOG="$HOME/Library/Logs/TeslaMarkPanel.log"
mkdir -p "$(dirname "$LOG")"

PY=""
for c in python3 /usr/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done

if [ -z "$PY" ]; then
  osascript -e 'display alert "需要 Python 3.9 或更高版本" message "请到 python.org/downloads/macos/ 安装 Python 3.9+，或安装 Xcode 命令行工具后重新打开 Tesla Mark Panel。"' >/dev/null 2>&1
  open "https://www.python.org/downloads/macos/"
  exit 1
fi

echo "启动时间：$(date)" >> "$LOG"
exec "$PY" app.py >> "$LOG" 2>&1
"""

INSTALL_MAC = """#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo "============================================================"
echo "  Tesla USB Root · Mark 面板 —— macOS 一键安装"
echo "============================================================"

APP="Tesla Mark Panel.app"
if [ ! -d "$APP" ]; then
  echo "[错误] 同目录下找不到 $APP，请完整解压后再运行。"
  read -r -p "按回车退出…" _
  exit 1
fi

echo "正在安装到 /Applications …"
if rm -rf "/Applications/$APP" 2>/dev/null; then
  :
fi
cp -R "$APP" /Applications/ || {
  echo "[错误] 复制到 /Applications 失败，请手动把 $APP 拖进「应用程序」。"
  read -r -p "按回车退出…" _
  exit 1
}
echo "安装完成！正在打开应用…"
open "/Applications/$APP"
echo "以后在「启动台 / 应用程序」中双击 Tesla Mark Panel 即可打开。"
echo "卸载：把 /Applications/$APP 拖到废纸篓。"
"""


def build_macos(zip_path: Path) -> tuple[Path, Path, Path | None]:
    # 在独立临时目录中生成精简 .app，不覆盖用户本地已装好完整资源的桌面 App
    stage = Path(tempfile.mkdtemp(prefix="tmr_dmg_"))
    appdir = stage / f"{APP_NAME}.app"
    contents = appdir / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources" / "app").mkdir(parents=True)

    plist = {
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": "com.mark.tesla-usb-root-panel",
        "CFBundleExecutable": "launch",
        "CFBundleIconFile": "icon.icns",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": "103",
        "LSMinimumSystemVersion": "10.15",
        "NSHighResolutionCapable": True,
        "CFBundleInfoDictionaryVersion": "6.0",
    }
    with (contents / "Info.plist").open("wb") as f:
        plistlib.dump(plist, f)
    shutil.copy2(ROOT / "assets" / "icon.icns", contents / "Resources" / "icon.icns")

    launcher = contents / "MacOS" / "launch"
    launcher.write_text(LAUNCH_SH, encoding="utf-8")
    launcher.chmod(0o755)

    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            rel = info.filename[len(PREFIX):]
            target = contents / "Resources" / "app" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(info))
            if rel.startswith("scripts/") or rel in ("START-Mac.command", "INSTALL-Mac.command"):
                target.chmod(0o755)

    inject_offline_deps(contents / "Resources" / "app" / "rootssh_runtime" / "pydeps", "mac")

    install_cmd = DIST / "INSTALL-Mac.command"
    install_cmd.write_text(INSTALL_MAC, encoding="utf-8")
    install_cmd.chmod(0o755)

    dmg = None
    if sys.platform == "darwin" and shutil.which("hdiutil"):
        shutil.copy2(install_cmd, stage / "INSTALL-Mac.command")
        (stage / "安装说明.txt").write_text(
            "Tesla USB Root · Mark 面板 v" + VERSION + "\n\n"
            "1. 把「Tesla Mark Panel.app」拖进「应用程序」，然后双击打开；\n"
            "   或双击 INSTALL-Mac.command 一键安装。\n"
            "2. 首次需要 Python 3.9+（python.org/downloads/macos/）。\n"
            "3. 若提示「无法打开，因为来自身份不明的开发者」：\n"
            "   在访达中右键点应用 → 打开 → 打开，一次即可。\n"
            "4. 已内置 asyncssh / cryptography / cffi 依赖，反向 SSH 服务与车机隧道开箱即用，无需 pip 或联网安装。\n"
            "5. ARC10 离线模型可在网页「⑦ 车辆模型」中一键安装或删除。\n"
            "6. 面板只监听 127.0.0.1，不联网上传数据。\n",
            encoding="utf-8",
        )
        dmg = DIST / "Tesla-Mark-Panel-Mac.dmg"
        if dmg.exists():
            dmg.unlink()
        subprocess.run(
            ["hdiutil", "create", "-volname", "Tesla Mark Panel", "-srcfolder", str(stage),
             "-ov", "-format", "UDZO", str(dmg)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
    return appdir, install_cmd, dmg


OFFLINE_DEPS = DIST / "_offline_deps"


def inject_offline_deps(target: Path, plat: str) -> int:
    """把预下载的 asyncssh / cryptography / cffi 离线依赖注入安装包，免去 pip 与联网。"""
    src = OFFLINE_DEPS / plat
    if not src.is_dir():
        return 0
    target.mkdir(parents=True, exist_ok=True)
    count = 0
    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        out = target / p.relative_to(src)
        out.parent.mkdir(parents=True, exist_ok=True)
        with p.open("rb") as fsrc, out.open("wb") as fdst:
            fdst.write(fsrc.read())
        count += 1
    return count


def build_windows_bundled(zip_path: Path) -> Path | None:
    """把官方 Windows 嵌入式 Python 与离线依赖一起打进 ZIP，做到「解压双击即用，无需预装 Python / pip」。"""
    runtime_zip = DIST / "_python_embed.zip"
    if not runtime_zip.is_file():
        return None
    out = DIST / "Tesla-Mark-Panel-Windows-NoPython.zip"
    with zipfile.ZipFile(zip_path) as src, zipfile.ZipFile(runtime_zip) as rt, \
            zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as dst:
        for info in src.infolist():
            if info.is_dir():
                continue
            dst.writestr(info, src.read(info))
        for info in rt.infolist():
            if info.is_dir():
                continue
            dst.writestr(PREFIX + "runtime/" + info.filename, rt.read(info))
        deps = OFFLINE_DEPS / "win"
        if deps.is_dir():
            for p in sorted(deps.rglob("*")):
                if p.is_file():
                    dst.writestr(PREFIX + "runtime/pydeps/" + p.relative_to(deps).as_posix(), p.read_bytes())
        dst.writestr(PREFIX + "runtime/", b"")
    return out


def build_asset_pack() -> Path:
    """把所有大体积可选资源打成单独压缩供 Release 分发，避免拉大基础安装包。"""
    _, large = payload_files()
    out = DIST / f"Tesla-Mark-Panel-Assets-v{VERSION}.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in large:
            z.write(p, p.relative_to(ROOT).as_posix())
    return out


def build_preview_zip() -> Path | None:
    """预览图单独打包（ARC10 + 原厂 Model Y），网页端首次使用时按需下载并自动解压到缓存。"""
    src = ROOT / "assets" / "arc10" / "preview"
    factory = ROOT / "assets" / "factory-y"
    if not src.is_dir() and not factory.is_dir():
        return None
    out = DIST / "arc10-preview.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        if src.is_dir():
            for p in sorted(src.rglob("*")):
                if p.is_file():
                    z.write(p, "preview/" + p.relative_to(src).as_posix())
        if factory.is_dir():
            for p in sorted(factory.rglob("*")):
                if p.is_file():
                    z.write(p, "factory/" + p.relative_to(factory).as_posix())
    return out


def main() -> int:
    DIST.mkdir(parents=True, exist_ok=True)
    zip_path = DIST / "_payload.zip"
    make_payload_zip(zip_path)
    win = build_windows()
    win_full = build_windows_bundled(zip_path)
    appdir, mac_cmd, dmg = build_macos(zip_path)
    asset_pack = build_asset_pack()
    preview_zip = build_preview_zip()
    zip_path.unlink()
    print("已生成：")
    for p in (win, win_full, appdir, mac_cmd, dmg, preview_zip, asset_pack):
        if p:
            print(f"  {p}  ({p.stat().st_size if p.is_file() else '目录'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
