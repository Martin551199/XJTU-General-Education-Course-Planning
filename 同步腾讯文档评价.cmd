@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo 未找到虚拟环境 .venv，请先按 README.md 安装 Python 依赖。
    pause
    exit /b 1
)
if "%~1"=="" (
    ".venv\Scripts\python.exe" scripts\import_reviews_csv.py --pick --push
) else (
    ".venv\Scripts\python.exe" scripts\import_reviews_csv.py "%~1" --push
)
echo.
pause
