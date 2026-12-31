#!/bin/sh
# 明天连上车机后一键完成：
# 1) 推送编译工具链与定制源码，编译并替换「车辆模型」App（车型选择 + 原厂双选项 + 保留不适配过滤）
# 2) 推送并导入 ARC 10 Model 3 / Model Y 离线包（各 10 款）
# 用法：sh scripts/apply-arc10-and-app.sh [host] [port]
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="${1:-127.0.0.1}"
PORT="${2:-2200}"
KEY="${TESLA_SSH_KEY:-$ROOT/rootssh_runtime/keys/id_tesla}"
[ -f "$KEY" ] || KEY="$HOME/.ssh/id_tesla"

SSH="ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10 -p $PORT -i $KEY root@$HOST"
SCP="scp -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -P $PORT -i $KEY"

echo "[1/5] 检查 SSH 隧道…"
$SSH 'echo CAR_OK' 2>/dev/null | grep -q CAR_OK || { echo "!! 连不上车机 $HOST:$PORT，请先连接隧道"; exit 1; }

echo "[2/5] 推送编译工具链与定制源码…"
$SSH 'mkdir -p /tmp/apviz-build/patch'
if ! $SSH '[ -x /tmp/apviz-build/root/usr/bin/g++-13 ]'; then
  $SCP "$ROOT/assets/apviz-toolchain.tar.gz" root@$HOST:/tmp/apviz-toolchain.tar.gz
fi
$SCP "$ROOT/apviz-app-patch/"*.cpp "$ROOT/apviz-app-patch/"*.h root@$HOST:/tmp/apviz-build/patch/
$SCP "$ROOT/scripts/build-apviz-app.sh" root@$HOST:/home/tesla/build-apviz-app.sh
$SCP "$ROOT/scripts/arc10-install.sh" root@$HOST:/home/tesla/arc10-install.sh
$SCP "$ROOT/scripts/mark-models.sh" root@$HOST:/home/tesla/mark-models.sh

echo "[3/5] 编译并替换车机「车辆模型」App…"
$SSH 'chmod +x /home/tesla/build-apviz-app.sh /home/tesla/arc10-install.sh /home/tesla/mark-models.sh
sh /home/tesla/build-apviz-app.sh /tmp/apviz-toolchain.tar.gz'

echo "[4/5] 推送并导入 ARC 10 离线包（各 10 款）…"
$SCP "$ROOT/assets/arc10/arc10-bundle.tar.gz" root@$HOST:/tmp/arc10-bundle.tar.gz
$SSH 'sh /home/tesla/arc10-install.sh /tmp/arc10-bundle.tar.gz'

echo "[5/5] 恢复车型分类 Model Y 并打印状态…"
$SSH 'sh /home/tesla/mark-models.sh car MODEL_Y | head -6
echo === STATUS ===
cat /home/thirdparty/apviz-models/data/state/state.json; echo
echo === APPS ===
ls /usr/tesla/UI/assets/web-apps/ | wc -l
echo === ARC10 MODELS ===
ls -d /home/thirdparty/apviz-models/models/arc* | wc -l
echo === LOG ===
tail -6 /run/thirdparty/apviz-models/log'
echo "完成。打开车机「车辆模型」即可看到车型选择栏、原厂 Model Y / Model 3 两个选项及 ARC 10 的 20 款模型。"
