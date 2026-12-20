@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo ============================================
echo   千问大小姐 brain 启动中（云端识别，秒开）
echo   板子会自动连接 http://本机IP:8000
echo ============================================
"..\tools\.venv\Scripts\python.exe" -u -X utf8 brain.py
pause
