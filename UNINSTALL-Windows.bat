@echo off
chcp 65001 >nul 2>nul
echo 正在卸载 Tesla Mark Panel…
del /F /Q "%USERPROFILE%\Desktop\Tesla Mark Panel.lnk" 2>nul
del /F /Q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Tesla Mark Panel.lnk" 2>nul
cd /d "%TEMP%"
rmdir /S /Q "C:\Users\tykjl\AppData\Local\Tesla-Mark-Panel" 2>nul
echo 已卸载。U 盘备份目录未删除。
pause
