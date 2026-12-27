@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 goto use_py
where python >nul 2>nul
if not errorlevel 1 goto use_python
where python3 >nul 2>nul
if not errorlevel 1 goto use_python3

echo [RankLens] 未找到 Python 3.10+。请先安装 Python，并勾选 "Add python.exe to PATH"。
pause
exit /b 1

:use_py
py -3 -m ranklens --open %*
exit /b %errorlevel%

:use_python
python -m ranklens --open %*
exit /b %errorlevel%

:use_python3
python3 -m ranklens --open %*
exit /b %errorlevel%

