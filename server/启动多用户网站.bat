@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo ============================================
echo   小千千 多用户网站启动中（门户 :8000）
echo   浏览器打开 http://本机IP:8000 注册/登录
echo   每个账号独立数据、独立 API Key、独立 brain 进程
echo ============================================
"..\tools\.venv\Scripts\python.exe" -u -X utf8 portal.py
pause
