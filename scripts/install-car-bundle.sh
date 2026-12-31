#!/bin/bash
# ============================================================
#  把车机端总控脚本 + 补丁表部署到已经 Root 并连通 SSH 的特斯拉车机
#  用法：
#    sh scripts/install-car-bundle.sh                 # 默认 127.0.0.1:2200
#    sh scripts/install-car-bundle.sh 192.168.21.2 22 # 直连车机局域网 IP
#  环境变量：TESLA_SSH_KEY（默认 ~/.ssh/id_tesla）
# ============================================================
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="${1:-127.0.0.1}"
PORT="${2:-2200}"
KEY="${TESLA_SSH_KEY:-}"
if [ -z "$KEY" ]; then
  for k in "$HOME/.ssh/id_tesla" "$ROOT/rootssh_runtime/keys/id_tesla"; do
    if [ -f "$k" ]; then KEY="$k"; break; fi
  done
fi
[ -n "$KEY" ] || { echo "!! 找不到面板 SSH 密钥（rootssh_runtime/keys/id_tesla）；请先打开面板并启动一次 SSH 通道"; exit 1; }

SSH="ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10 -p $PORT -i $KEY root@$HOST"
SCP="scp -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -P $PORT -i $KEY"

echo "[1/4] 检查 SSH 通道…"
if ! $SSH 'echo CAR_OK' 2>/dev/null | grep -q CAR_OK; then
  echo "!! 连不上车机 $HOST:$PORT"
  echo "   请先在网页面板「① U 盘 / SSH 通道」完成 U 盘触发并启动反连，"
  echo "   或确认车机已开启 SSH 且 IP/端口/密钥正确。"
  exit 1
fi

echo "[2/4] 检查固件与补丁副本…"
$SSH 'cat /etc/customer-version 2>/dev/null; echo "---"; ls -lh /var/car-menu/libGUI.patch /var/car-menu/libVAPI.patch /var/car-menu/libUtils.patch /var/car-menu/QtCarServer.patch 2>/dev/null'

echo "[3/4] 上传 car 端脚本与补丁表…"
$SSH 'mkdir -p /var/car-menu/mark-apps-bundle/livecam /var/car-menu/mark-apps-bundle/wifihotspot /var/car-menu/feature-state /home/tesla/patches'
$SCP "$ROOT/scripts/mark-apps.sh"       root@$HOST:/home/tesla/mark-apps.sh
$SCP "$ROOT/scripts/autorestore.sh"     root@$HOST:/home/tesla/autorestore.sh
$SCP "$ROOT/scripts/mark-models.sh"     root@$HOST:/home/tesla/mark-models.sh
$SCP "$ROOT/scripts/apviz-register.sh"  root@$HOST:/home/tesla/patches/apviz-register.sh
$SCP "$ROOT/scripts/apviz-keepalive.sh" root@$HOST:/home/tesla/apviz-keepalive.sh
$SCP "$ROOT/scripts/apviz-parkfree.sh"  root@$HOST:/home/tesla/apviz-parkfree.sh
$SCP "$ROOT/scripts/apviz-bin-patch.sh" root@$HOST:/home/tesla/apviz-bin-patch.sh
$SCP "$ROOT/scripts/apviz-catalog-fix.sh" root@$HOST:/home/tesla/apviz-catalog-fix.sh
$SCP "$ROOT/scripts/arc10-install.sh"   root@$HOST:/home/tesla/arc10-install.sh
$SCP "$ROOT/scripts/build-apviz-app.sh" root@$HOST:/home/tesla/build-apviz-app.sh
$SSH 'mkdir -p /tmp/apviz-build/patch'
$SCP "$ROOT/apviz-app-patch/"*.cpp "$ROOT/apviz-app-patch/"*.h root@$HOST:/tmp/apviz-build/patch/
$SCP "$ROOT/patches/sites.conf"         root@$HOST:/var/car-menu/mark-apps-bundle/sites.conf.default
if [ -f "$ROOT/patches/kaiser.wifihotspot-1.0.3.tpkg.tar.gz" ]; then
  $SCP "$ROOT/patches/kaiser.wifihotspot-1.0.3.tpkg.tar.gz" \
    root@$HOST:/var/car-menu/mark-apps-bundle/wifihotspot/
fi

echo "[4/4] 设置权限、补齐补丁副本、启用模型管理器免 P 挡切换并打印真实功能状态…"
$SSH 'mkdir -p /var/car-menu/mark-apps-bundle/livecam /var/car-menu/mark-apps-bundle/wifihotspot /var/car-menu/feature-state /var/car-menu/sideload-icons /tmp/apviz-build/patch
for pair in "/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0:/var/car-menu/libGUI.patch" "/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0:/var/car-menu/libVAPI.patch" "/usr/tesla/UI/lib/libQtCarUtils.so.1.0.0:/var/car-menu/libUtils.patch" "/usr/tesla/UI/bin/QtCarServer:/var/car-menu/QtCarServer.patch"; do
  src=${pair%%:*}; dst=${pair##*:}
  if [ ! -s "$dst" ] && [ -f "$src" ] && ! grep -q " $src " /proc/mounts 2>/dev/null; then cp -a "$src" "$dst" && echo "  + 已生成补丁副本 $dst"; fi
done
[ -f /var/car-menu/mark-apps-bundle/sites.conf ] || cp -f /var/car-menu/mark-apps-bundle/sites.conf.default /var/car-menu/mark-apps-bundle/sites.conf 2>/dev/null || true
chmod +x /home/tesla/mark-apps.sh /home/tesla/autorestore.sh /home/tesla/mark-models.sh /home/tesla/patches/apviz-register.sh /home/tesla/apviz-keepalive.sh /home/tesla/apviz-parkfree.sh /home/tesla/apviz-bin-patch.sh /home/tesla/apviz-catalog-fix.sh /home/tesla/arc10-install.sh /home/tesla/build-apviz-app.sh
# 保存原版 lv（仅首次、且尚未被包装覆盖时）
if [ ! -f /home/tesla/lv.real ] && ! grep -q " /usr/local/bin/lv " /proc/mounts; then cp -a /usr/local/bin/lv /home/tesla/lv.real; fi
touch /home/tesla/apviz-allow-drive-switch
[ -f /home/tesla/apviz-parkfree.sh ] && sh /home/tesla/apviz-parkfree.sh
[ -f /home/tesla/apviz-bin-patch.sh ] && sh /home/tesla/apviz-bin-patch.sh
[ -f /home/tesla/apviz-catalog-fix.sh ] && sh /home/tesla/apviz-catalog-fix.sh
sh -n /home/tesla/mark-apps.sh && sh /home/tesla/mark-apps.sh feature status'
echo "完成。现在回到网页端「② 车机配置开关 / ③ 应用与快捷开关」逐个安装即可。"
