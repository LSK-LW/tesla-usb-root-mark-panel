#!/bin/bash
cd "$(dirname "$0")" || exit 1
PY="$(command -v python3 || echo /usr/bin/python3)"
echo "即将把整个目录发布到 GitHub 仓库 tesla-usb-root-mark-panel（含 v1.0.5 Release 说明与安装包）"
echo "需要 GitHub PAT（classic 勾选 repo，或 fine-grained 授予 Contents + Releases 写权限）：https://github.com/settings/tokens"
ARGS=("$@")
if [ ${#ARGS[@]} -eq 0 ]; then ARGS=("--release"); fi
"$PY" scripts/publish_github.py "${ARGS[@]}"
RC=$?
echo "退出码 $RC"
read -r -p "按回车退出…" _
exit "$RC"
