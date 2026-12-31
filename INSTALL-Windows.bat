@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul 2>nul
title Tesla Mark Panel - 一键安装

set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"

echo ============================================================
echo   Tesla USB Root . Mark 面板 —— Windows 一键安装
echo ============================================================
echo.

set "SRC=%~dp0"
if "%SRC:~-1%"=="\" set "SRC=%SRC:~0,-1%"
if not exist "%SRC%\app.py" set "SRC=%SRC%\Tesla-Mark-Panel"
if not exist "%SRC%\app.py" (
  echo [错误] 找不到 app.py，请完整解压安装包后再运行。
  pause
  exit /b 1
)

set "DEST=%LOCALAPPDATA%\Tesla-Mark-Panel"
echo 安装目录：%DEST%
echo 源目录  ：%SRC%
echo.

rem 安装前校验源码完整性，避免把残缺目录复制到安装目录
set "MISSING="
for %%F in (app.py car_kit.py helper.py rootssh_kit.py rootssh_ops.py usb_core.py ui\index.html) do (
  if not exist "%SRC%\%%F" set "MISSING=!MISSING! %%F"
)
if defined MISSING (
  echo [错误] 源目录缺少核心文件：!MISSING!
  echo 请下载 Tesla-Mark-Panel-Windows-v1.0.9.zip（约 12.2 MB，133 个文件），
  echo 完整解压后进入 Tesla-Mark-Panel 目录再运行本文件。
  pause
  exit /b 1
)

echo 正在复制程序文件（含内嵌 Python 运行环境，请稍候）…
if not exist "%DEST%" mkdir "%DEST%" >nul 2>&1
where robocopy >nul 2>nul
if not errorlevel 1 (
  robocopy "%SRC%" "%DEST%" /E /COPY:DAT /R:1 /W:1 /NFL /NDL /NJH /NJS /XD rootssh_runtime backups >"%TEMP%\TeslaMarkPanel-robocopy.log" 2>&1
  set "RC=!ERRORLEVEL!"
  rem robocopy: 0~7 都是正常（1=成功复制了文件），只有大于等于 8 才是真实错误
  if !RC! GEQ 8 (
    echo [错误] 文件复制失败（robocopy 退出码 !RC!，大于等于 8 才是真实错误）。
    echo 常见原因：旧版面板仍在运行占用文件，或目标目录无写权限。
    echo 请先关闭所有 Tesla Mark Panel 窗口，或手动把整个程序目录复制到：%DEST%
    echo 详细复制日志：%TEMP%\TeslaMarkPanel-robocopy.log
    pause
    exit /b 1
  )
) else (
  echo [错误] 系统缺少 robocopy，请手动把整个程序目录复制到：%DEST%
  pause
  exit /b 1
)

set "MISSING="
for %%F in (app.py car_kit.py helper.py rootssh_kit.py rootssh_ops.py usb_core.py ui\index.html) do (
  if not exist "%DEST%\%%F" set "MISSING=!MISSING! %%F"
)
if defined MISSING (
  echo [错误] 安装后校验失败，缺少核心文件：!MISSING!
  echo 请关闭正在运行的面板，重新下载 Tesla-Mark-Panel-Windows-v1.0.9.zip 完整解压后重试。
  pause
  exit /b 1
)

set "PY="
if exist "%DEST%\runtime\python.exe" (
  "%DEST%\runtime\python.exe" -c "import sys,http.server,ctypes,asyncio,ssl,sqlite3; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=%DEST%\runtime\python.exe"
)
if defined PY goto :havepy
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys,http.server,ctypes,asyncio,ssl,sqlite3; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 (
    python -c "import sys,http.server,ctypes,asyncio,ssl,sqlite3; sys.exit(0 if sys.version_info >= (3,9) else 1)" >nul 2>nul
    if not errorlevel 1 set "PY=python"
  )
)
if not defined PY (
  echo [错误] 未检测到可用的 Python 3.9 及以上版本，且安装包内缺少 runtime\python.exe。
  echo 请改用 Tesla-Mark-Panel-Windows-v1.0.9.zip（内含官方嵌入式 Python 3.12.9）。
  pause
  exit /b 1
)
:havepy
echo 已检测到 Python：%PY%
echo 正在创建桌面与开始菜单快捷方式…
set "TMR_DEST=%DEST%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$dest=$env:TMR_DEST; $desktop=[Environment]::GetFolderPath('Desktop'); $menu=[Environment]::GetFolderPath('Programs'); $shell=New-Object -ComObject WScript.Shell; foreach($pair in @(@($desktop,'Tesla Mark Panel.lnk'),@($menu,'Tesla Mark Panel.lnk'))){ $lnk=$shell.CreateShortcut((Join-Path $pair[0] $pair[1])); $lnk.TargetPath=(Join-Path $dest 'START-Windows.bat'); $lnk.WorkingDirectory=$dest; $lnk.IconLocation=(Join-Path $dest 'assets\icon.ico') + ',0'; $lnk.Description='Tesla USB Root Mark Panel'; $lnk.Save() }" >nul 2>&1

(
echo @echo off
echo chcp 65001 ^>nul 2^>nul
echo echo 正在卸载 Tesla Mark Panel…
echo del /F /Q "%%USERPROFILE%%\Desktop\Tesla Mark Panel.lnk" 2^>nul
echo del /F /Q "%%APPDATA%%\Microsoft\Windows\Start Menu\Programs\Tesla Mark Panel.lnk" 2^>nul
echo cd /d "%%TEMP%%"
echo rmdir /S /Q "%DEST%" 2^>nul
echo echo 已卸载。U 盘备份目录未删除。
echo pause
) > "%DEST%\UNINSTALL-Windows.bat"

echo.
echo ============================================================
echo   安装完成！正在启动面板…
echo   以后双击桌面「Tesla Mark Panel」即可打开。
echo   卸载：运行安装目录下的 UNINSTALL-Windows.bat
echo ============================================================
echo.
cd /d "%DEST%"
start "" "START-Windows.bat"
endlocal
exit /b 0
