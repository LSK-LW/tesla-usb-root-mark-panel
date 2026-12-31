#!/bin/sh
# 车辆模型管理器安全注册脚本（替代上游 MCU2-Model-Manager 的 register.sh）
#
# 上游原版会执行：
#   rm -rf /run/thirdparty/web-apps; mkdir -p $S; cp -a $TARGET/. $S/; mount --bind $S $TARGET
# 在 PlaidBox 已把 /appstore/merged-webapps 叠到 /usr/tesla/UI/assets/web-apps 时，
# 这会制造 /thirdparty/web-apps//deleted 空叠挂，把 Box 商店、工具箱等所有图标一起盖掉。
#
# 本脚本只允许「往可见层拷贝单个图标目录」，绝不 rm 整个目录、绝不做 mount --bind。
# 由 mark-models.sh install 在每次上游 install.sh 之后强制覆盖回去，防止网页端重复触发该 bug。
set -eu
APP=/home/thirdparty/apviz-models/webapp/tesla.apvizmodels
TARGET=/usr/tesla/UI/assets/web-apps
[ -d "$APP" ] || { echo "[apviz-models] 缺少图标源：$APP" >&2; exit 1; }
mkdir -p "$TARGET"
rm -rf "$TARGET/tesla.apvizmodels"
cp -a "$APP" "$TARGET/tesla.apvizmodels"
chmod -R a+rX "$TARGET/tesla.apvizmodels"
echo "[apviz-models] icon registered (safe, no overlay)"
[ "${1:-}" = --no-restart ] && exit 0
sv restart /service/qtcar >/dev/null; sleep 10
pidof QtCar >/dev/null && echo "[apviz-models] the screen is back" || { echo "[apviz-models] QtCar did not come back" >&2; exit 1; }
