@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [智阅卡] 首次运行，正在创建 Python 虚拟环境并安装依赖...
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 -m venv .venv
    ) else (
        python -m venv .venv
    )
    if not exist ".venv\Scripts\python.exe" (
        echo [错误] 未检测到 Python 3.11+，请先从 https://www.python.org/downloads/ 安装 Python 并勾选 Add to PATH。
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if %errorlevel% neq 0 (
        echo [错误] 依赖安装失败，请检查网络连接后重试。
        pause
        exit /b 1
    )
)

echo [智阅卡] 正在启动本地阅卷工作台...
".venv\Scripts\python.exe" -m backend.run
if %errorlevel% neq 0 pause
