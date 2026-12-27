#!/data/data/com.termux/files/usr/bin/bash
# Termux launcher for the full 小千千 "test site" portal on a phone (no PC needed).
# Usage (from the project folder):
#   bash tools/termux_phone_brain.sh
set -eu
cd "$(dirname "$0")/.."
if ! command -v python >/dev/null 2>&1; then
  echo "未找到 python。先在 Termux 执行：pkg install python ca-certificates"
  exit 1
fi
if ! python -c "import requests, sqlite3" >/dev/null 2>&1; then
  echo "安装 requests ..."
  pip install --quiet requests || { echo "pip install requests 失败，检查手机网络后重试"; exit 1; }
fi
export PYTHONIOENCODING=utf-8
export QIANQIAN_NO_ENVFILE=1
export ASR_HEDGE_MS=0          # 手机端只用云端 ASR，不依赖 faster-whisper/numpy
echo "============================================"
echo " 小千千 测试型官网（手机端）启动中"
echo " 手机浏览器打开 http://127.0.0.1:8000 注册+填 DashScope Key"
echo " 板子连上手机热点后会自动发现本机（保持 Termux 存活/获取 wakelock）"
echo "============================================"
exec python -u -X utf8 server/portal.py
