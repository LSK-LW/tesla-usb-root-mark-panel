#!/bin/bash
# ============================================================
#  Tesla USB Root · Mark 面板 —— macOS 一键启动
#  双击本文件：自动启动本地 Web 面板并打开浏览器
#  仅监听 127.0.0.1，不联网、不上传任何车机数据
# ============================================================
cd "$(dirname "$0")" || exit 1

echo "============================================================"
echo "  Tesla USB Root · Mark 面板（macOS）"
echo "============================================================"

if [ ! -f app.py ] || [ ! -f ui/index.html ]; then
  echo "[错误] 目录不完整：缺少 app.py 或 ui/index.html"
  echo "请把整个文件夹一起解压后再双击本文件。"
  read -r -p "按回车退出…" _
  exit 1
fi

PY=""
for c in python3 /usr/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done

if [ -z "$PY" ]; then
  echo "[错误] 未找到 Python 3.9 及以上版本。"
  echo "请到 https://www.python.org/downloads/macos/ 安装后重新双击本文件。"
  read -r -p "按回车退出…" _
  exit 1
fi

echo "使用解释器：$("$PY" -V 2>&1)"
echo "正在启动面板并打开浏览器，关闭本窗口即停止服务…"
echo "------------------------------------------------------------"
"$PY" app.py "$@"
RC=$?
if [ "$RC" -ne 0 ]; then
  echo "------------------------------------------------------------"
  echo "[提示] 服务退出码 $RC，请把上方输出截图发给维护者。"
  read -r -p "按回车退出…" _
fi
exit "$RC"
