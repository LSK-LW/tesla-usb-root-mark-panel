@echo off
chcp 65001 >nul 2>nul
cd /d "%~dp0"
echo 即将把整个目录发布到 GitHub 仓库 tesla-usb-root-mark-panel（含 v1.0.5 Release 说明与安装包）
echo 需要 GitHub PAT（classic 勾选 repo，或 fine-grained 授予 Contents + Releases 写权限）：https://github.com/settings/tokens
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 scripts\publish_github.py --release %*
) else (
  python scripts\publish_github.py --release %*
)
set RC=%ERRORLEVEL%
echo 退出码 %RC%
pause
exit /b %RC%
