@echo off
chcp 65001 > nul
setlocal
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
cd /d "%~dp0"

rem 优先项目内虚拟环境，其次当前 conda 环境，最后回退 PATH 中的 python
set "PYEXE=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PYEXE=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0venv\Scripts\python.exe" set "PYEXE=%~dp0venv\Scripts\python.exe"
if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" set "PYEXE=%CONDA_PREFIX%\python.exe"

echo 🚀 正在启动 MCP 服务器（Streamable HTTP /mcp）...
"%PYEXE%" -X utf8 -m mcp_server
if errorlevel 1 (
    echo.
    echo ❌ 启动失败：请先激活安装了 fastmcp 等依赖的虚拟环境后重试
)
pause
