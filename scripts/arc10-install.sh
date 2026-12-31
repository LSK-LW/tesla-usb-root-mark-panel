#!/bin/sh
# 在网页面板里在线安装 / 删除 ARC10 Model 3 / Model Y 模型（各 10 款）。
# 用法：
#   sh /home/tesla/arc10-install.sh              # 在线安装（优先使用 /tmp/arc10-bundle.tar.gz）
#   sh /home/tesla/arc10-install.sh remove       # 卸载 ARC10 20 款模型
set -eu
PATH=$PATH:/sbin:/usr/sbin:/usr/local/bin:/usr/bin:/bin; export PATH LC_ALL=C

HOME_DIR=/home/thirdparty/apviz-models
DATA="$HOME_DIR/data"
BUNDLE_URL="https://github.com/981773252/tesla-usb-root-mark-panel/releases/download/v1.0.3/arc10-bundle.tar.gz"
SRC="$DATA/state/sources.json"

restart_mgr() {
  if [ -f "$HOME_DIR/scripts/start.sh" ]; then
    sh "$HOME_DIR/scripts/start.sh"
  fi
}

remove_arc10() {
  echo "[arc10] 删除已导入的 ARC 10 模型…"
  rm -rf "$DATA"/models/arc3* "$DATA"/models/arcy* \
         "$DATA"/pictures/arc3* "$DATA"/pictures/arcy* \
         "$DATA"/arc10-models.json 2>/dev/null || true
  if [ -d "$DATA/catalog" ]; then
    for f in "$DATA"/catalog/*.json; do
      [ -f "$f" ] || continue
      grep -Eq 'arc(3|y)' "$f" && rm -f "$f" || true
    done
  fi
  if [ -f "$SRC" ]; then
    sed -i 's|{"link":"https://github.com/arc10/ARC10_Model3_Offline","enabled":false},*||g; s|{"link":"https://github.com/arc10/ARC10_ModelY_Offline","enabled":false},*||g' "$SRC"
  fi
  restart_mgr
  echo "[arc10] 已删除，打开车机「车辆模型」确认"
  exit 0
}

[ "${1:-}" = "remove" ] && remove_arc10

BUNDLE=${1:-/tmp/arc10-bundle.tar.gz}
if [ ! -f "$BUNDLE" ]; then
  echo "[arc10] 从项目仓库在线下载 ARC 10 模型包…"
  mkdir -p /tmp
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 2 --connect-timeout 15 -o "$BUNDLE" "$BUNDLE_URL"
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$BUNDLE" "$BUNDLE_URL"
  else
    echo "[arc10] 车机缺少 curl / wget，无法在线下载" >&2
    exit 1
  fi
fi
[ -s "$BUNDLE" ] || { echo "[arc10] 数据包为空或下载失败" >&2; exit 1; }

mkdir -p "$DATA/state" "$DATA/catalog" "$DATA/models" "$DATA/pictures"
tar -xzf "$BUNDLE" -C "$DATA"

# 合并订阅占位条目（enabled=false，不联网；catalog 已随包导入，App 启动即显示）
[ -f "$SRC" ] || echo '{"sources":[]}' > "$SRC"
for link in "https://github.com/arc10/ARC10_Model3_Offline" "https://github.com/arc10/ARC10_ModelY_Offline"; do
  if ! grep -Fq "\"$link\"" "$SRC"; then
    sed -i "s|\"sources\"[[:space:]]*:[[:space:]]*\[|\"sources\":[{\"link\":\"$link\",\"enabled\":false},|" "$SRC"
  fi
done

echo "[arc10] 安装完成："
echo "  catalog: $(ls "$DATA"/catalog/*.json | wc -l)  模型目录: $(ls -d "$DATA"/models/arc* | wc -l)  预览图: $(ls "$DATA"/pictures/*.jpg | wc -l)"

restart_mgr
echo "[arc10] 完成，打开车机「车辆模型」即可看到 ARC 10 的 20 款模型"
