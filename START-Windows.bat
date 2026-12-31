@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul 2>nul
cd /d "%~dp0"
title Tesla Mark Panel - 本地控制台

rem 清除外部 Python 环境变量，避免嵌入式 Python 启动失败
set "PYTHONHOME="
set "PYTHONSAFEPATH="
set "PYTHONNOUSERSITE="
set "PYTHONPATH=%CD%"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "LOG=%TEMP%\TeslaMarkPanel-launch.log"

echo ============================================================
echo   Tesla USB Root . Mark 面板（Windows 一键启动）
echo ============================================================
echo.

if not exist "app.py" (
  echo [错误] 缺少 app.py，请把整个程序完整解压后再运行本文件。
  echo 如果只下载了单文件安装器，请改用 Tesla-Mark-Panel-Windows-v1.0.5.zip。
  pause
  exit /b 1
)

rem 核心模块完整性检查：缺少任一文件会导致 ModuleNotFoundError
set "MISSING="
for %%F in (app.py car_kit.py helper.py rootssh_kit.py rootssh_ops.py usb_core.py ui\index.html) do (
  if not exist "%%F" set "MISSING=!MISSING! %%F"
)
if defined MISSING (
  echo ------------------------------------------------------------
  echo [错误] 安装不完整，缺少核心文件：!MISSING!
  echo 常见原因：下载的是 GitHub 的 Source code 源码包，或解压时中断。
  echo 请重新下载 Tesla-Mark-Panel-Windows-v1.0.5.zip（约 12.2 MB，133 个文件），
  echo 完整解压后在 Tesla-Mark-Panel 目录双击 INSTALL-Windows.bat 覆盖安装。
  echo ------------------------------------------------------------
  pause
  exit /b 1
)

(
echo === Tesla Mark Panel 启动检查 ===
echo 目录: %CD%
echo 时间: %DATE% %TIME%
) > "%LOG%" 2>&1

set "PY="
if exist "%~dp0runtime\python.exe" (
  "%~dp0runtime\python.exe" -c "import sys,http.server,ctypes,asyncio,ssl,sqlite3; sys.exit(0 if sys.version_info >= (3,9) else 1)" >>"%LOG%" 2>&1
  if not errorlevel 1 set "PY=%~dp0runtime\python.exe"
)
if defined PY goto :havepy

where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys,http.server,ctypes,asyncio,ssl,sqlite3; sys.exit(0 if sys.version_info >= (3,9) else 1)" >>"%LOG%" 2>&1
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 (
    python -c "import sys,http.server,ctypes,asyncio,ssl,sqlite3; sys.exit(0 if sys.version_info >= (3,9) else 1)" >>"%LOG%" 2>&1
    if not errorlevel 1 set "PY=python"
  )
)
if not defined PY (
  echo [错误] 未找到可用的 Python 3.9 及以上版本。
  echo 请下载 Tesla-Mark-Panel-Windows-v1.0.5.zip（内含嵌入式 Python，免安装），
  echo 解压后双击 INSTALL-Windows.bat；或安装 Python 3.9+ 并勾选 Add python.exe to PATH。
  echo 详细检查日志：%LOG%
  pause
  exit /b 1
)

:havepy
echo 正在检查核心模块导入…
"%PY%" -c "import sys,os; sys.path.insert(0,os.getcwd()); import car_kit,helper,rootssh_kit,rootssh_ops,usb_core" >>"%LOG%" 2>&1
if errorlevel 1 (
  echo ------------------------------------------------------------
  echo [错误] 核心模块导入失败，诊断信息：
  "%PY%" -c "import sys,os; print('CWD=',os.getcwd()); print('sys.path=',sys.path); print('car_kit.py exists=',os.path.isfile('car_kit.py'),'size=',os.path.getsize('car_kit.py') if os.path.isfile('car_kit.py') else -1)"
  echo 若上面显示 car_kit.py 存在却仍导入失败，多半是 Windows 安全中心
  echo 或杀毒软件实时拦截，请把此目录加入白名单/排除项后重试：
  echo %CD%
  echo ------------------------------------------------------------
  pause
  exit /b 1
)
echo 正在启动面板并自动打开浏览器（仅监听 127.0.0.1）…
echo ------------------------------------------------------------
echo 使用 Python: %PY%
"%PY%" app.py %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo ------------------------------------------------------------
  echo [提示] 服务退出码 %RC%。检查日志：%LOG%
  echo 若被 Windows 安全中心拦截，请点「更多信息 - 仍要运行」，
  echo 或将程序解压到不含中文与空格的目录后重试。
  pause
)
endlocal & exit /b %RC%
