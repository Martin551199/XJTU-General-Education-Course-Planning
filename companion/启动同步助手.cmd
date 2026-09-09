@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -c "import playwright" >nul 2>&1
if errorlevel 1 (
  echo 首次启动，正在安装本地同步组件，请稍候...
  python -m pip install "playwright==1.62.0"
  if errorlevel 1 (
    echo 安装失败。请安装 Python 3.10 或以上版本并确认网络后重试。
    pause
    exit /b 1
  )
)
start "" /b pythonw desktop_sync.py
echo 本地同步助手已启动。请返回选课手册点击“同步最新课程”。
timeout /t 3 >nul
