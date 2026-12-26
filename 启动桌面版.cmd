@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "output\西交通识选课规划.exe" (
    start "" "output\西交通识选课规划.exe"
    exit /b
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m desktop.app
    exit /b
)
echo 请按 README.md 安装桌面端依赖，或下载完整便携包。
pause
