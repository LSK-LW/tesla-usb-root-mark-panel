#!/bin/sh
# 在网页面板里在线安装 / 删除 ARC10 V2 模型（Model 3 / Model Y 各 10 款）。
# 用法：
#   sh /home/tesla/arc10-install.sh                     # 安装两车型合并包（旧版兼容）
#   sh /home/tesla/arc10-install.sh MODEL_Y             # 仅安装 Model Y 10 款
#   sh /home/tesla/arc10-install.sh MODEL_3             # 仅安装 Model 3 10 款
#   sh /home/tesla/arc10-install.sh [CAR] /tmp/xxx.tar.gz  # 用本地包安装
#   sh /home/tesla/arc10-install.sh remove [CAR|all]    # 删除（默认 all）
set -eu
PATH=$PATH:/sbin:/usr/sbin:/usr/local/bin:/usr/bin:/bin; export PATH LC_ALL=C

HOME_DIR=/home/thirdparty/apviz-models
DATA="$HOME_DIR/data"
URL_BASE="https://github.com/981773252/tesla-usb-root-mark-panel/releases/download/v1.0.9"
SRC="$DATA/state/sources.json"
LINK_Y="https://github.com/arc10/ARC10_ModelY_Offline"
LINK_3="https://github.com/arc10/ARC10_Model3_Offline"

restart_mgr() {
  if [ -f "$HOME_DIR/scripts/start.sh" ]; then
    sh "$HOME_DIR/scripts/start.sh"
  fi
}

# 删除某一个车型已安装的内容（含旧版 v1 残留）
remove_one() {
  cc="$1"
  case "$cc" in
    MODEL_Y) pats="arcy"; link="$LINK_Y" ;;
    MODEL_3) pats="arc3"; link="$LINK_3" ;;
    *) return 0 ;;
  esac
  mf="$DATA/arc10-installed-$cc.list"
  if [ -f "$mf" ]; then
    while read -r e; do
      [ -n "$e" ] && rm -rf "$DATA/$e" 2>/dev/null || true
    done < "$mf"
    rm -f "$mf"
  fi
  # 旧版 v1 残留：按车型前缀清模型目录与旧平铺预览图
  rm -rf "$DATA"/models/"$pats"* 2>/dev/null || true
  rm -f "$DATA"/pictures/*.jpg 2>/dev/null || true
  # 清单里包含该车型的 catalog 文件
  for f in "$DATA"/catalog/*.json; do
    [ -f "$f" ] || continue
    if grep -q "$pats" "$f" 2>/dev/null; then rm -f "$f"; fi
  done
  # 订阅占位条目
  if [ -f "$SRC" ]; then
    sed -i "s|{\"link\":\"$link\",\"enabled\":false},*||g" "$SRC"
  fi
  if [ -f "$DATA/arc10-models.json" ] && [ "$cc" = "MODEL_Y" ]; then
    # 仅剩另一车型时保留清单供其删除使用；两车型都删完则清理
    if ! ls "$DATA"/models/arc3* >/dev/null 2>&1; then rm -f "$DATA/arc10-models.json"; fi
  fi
  # 若车机正在使用/待切换的正是被删的 ARC 模型，清空选中状态避免指向不存在的模型
  ST="$DATA/state/state.json"
  if [ -f "$ST" ] && grep -q "\"active\":\"$pats" "$ST" 2>/dev/null; then
    sed -i -E 's/"active":"[^"]*"/"active":""/; s/"content":"[^"]*"/"content":""/; s/"pending":"[^"]*"/"pending":""/' "$ST"
  fi
}

remove_arc10() {
  car="${1:-all}"
  echo "[arc10] 删除已导入的 ARC 10 模型（$car）…"
  case "$car" in
    MODEL_Y|MODEL_3) remove_one "$car" ;;
    *) remove_one MODEL_3; remove_one MODEL_Y ;;
  esac
  if [ "${1:-all}" = "all" ] || [ -z "${1:-}" ]; then
    rm -f "$DATA"/arc10-models.json "$DATA"/arc10-installed-MODEL_Y.list "$DATA"/arc10-installed-MODEL_3.list 2>/dev/null || true
  fi
  restart_mgr
  echo "[arc10] 已删除，打开车机「车辆模型」确认"
  exit 0
}

[ "${1:-}" = "remove" ] && remove_arc10 "${2:-all}"

CAR="${1:-all}"
BUNDLE_ARG="${2:-}"
case "$CAR" in
  MODEL_Y|MODEL_3|all) ;;
  *) BUNDLE_ARG="$CAR"; CAR="all" ;;
esac

# 先清掉该车型旧版本（v1 或旧 V2）残留，避免混在一起
case "$CAR" in
  MODEL_Y) remove_one MODEL_Y ;;
  MODEL_3) remove_one MODEL_3 ;;
  *) remove_one MODEL_3; remove_one MODEL_Y ;;
esac

if [ -n "$BUNDLE_ARG" ]; then
  BUNDLE="$BUNDLE_ARG"
else
  if [ "$CAR" = "all" ]; then
    BUNDLE="/tmp/arc10-bundle.tar.gz"; REMOTE="arc10-bundle.tar.gz"
  else
    BUNDLE="/tmp/arc10-bundle-$CAR.tar.gz"; REMOTE="arc10-bundle-$CAR.tar.gz"
  fi
  rm -f "$BUNDLE"
fi
if [ ! -s "$BUNDLE" ]; then
  echo "[arc10] 从项目仓库在线下载 ARC 10 模型包（$CAR）…"
  mkdir -p /tmp
  URL="$URL_BASE/$REMOTE"
  if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 2 --connect-timeout 15 -o "$BUNDLE" "$URL"
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$BUNDLE" "$URL"
  else
    echo "[arc10] 车机缺少 curl / wget，无法在线下载" >&2
    exit 1
  fi
fi
[ -s "$BUNDLE" ] || { echo "[arc10] 数据包为空或下载失败" >&2; exit 1; }

mkdir -p "$DATA/state" "$DATA/catalog" "$DATA/models" "$DATA/pictures"
tar -xzf "$BUNDLE" -C "$DATA"

# 生成按车型的安装清单（用于按车型删除）：模型目录 + 图片哈希目录 + 清单文件
for f in $(tar -tzf "$BUNDLE" | grep '^catalog/' | grep '\.json$' || true); do
  [ -f "$DATA/$f" ] || continue
  if grep -q 'arcy' "$DATA/$f" 2>/dev/null; then echo "$f" >> "$DATA/arc10-installed-MODEL_Y.list"; fi
  if grep -q 'arc3' "$DATA/$f" 2>/dev/null; then echo "$f" >> "$DATA/arc10-installed-MODEL_3.list"; fi
done
if [ -f "$DATA/arc10-models.json" ]; then
  awk -F'"' '
    /"car":/ { car=$4 }
    /"id":/ { id=$4 }
    /"pictures_id":/ {
      if (car == "" || car == "all") next
      f = "'"$DATA"'/arc10-installed-" car ".list"
      print "models/" id >> f
      print "pictures/" $4 >> f
    }' "$DATA/arc10-models.json"
  for c in MODEL_Y MODEL_3; do
    [ -f "$DATA/arc10-installed-$c.list" ] && sort -u "$DATA/arc10-installed-$c.list" -o "$DATA/arc10-installed-$c.list"
  done
fi

# 合并订阅占位条目（enabled=false，不联网；catalog 已随包导入，App 启动即显示）
[ -f "$SRC" ] || echo '{"sources":[]}' > "$SRC"
for f in $(tar -tzf "$BUNDLE" | grep '^catalog/' | grep '\.json$' || true); do
  [ -f "$DATA/$f" ] || continue
  if grep -q 'arcy' "$DATA/$f" 2>/dev/null; then link="$LINK_Y"; else link="$LINK_3"; fi
  if ! grep -Fq "\"$link\"" "$SRC"; then
    sed -i "s|\"sources\"[[:space:]]*:[[:space:]]*\[|\"sources\":[{\"link\":\"$link\",\"enabled\":false},|" "$SRC"
  fi
done

echo "[arc10] 安装完成（$CAR）："
echo "  catalog: $(ls "$DATA"/catalog/*.json 2>/dev/null | wc -l)  模型目录: $(ls -d "$DATA"/models/arc* 2>/dev/null | wc -l)  预览图: $(find "$DATA"/pictures -name '*.jpg' 2>/dev/null | wc -l)"

restart_mgr
if [ "$CAR" = "all" ]; then
  echo "[arc10] 完成，打开车机「车辆模型」即可看到 ARC 10 的 20 款模型"
else
  echo "[arc10] 完成，打开车机「车辆模型」即可看到 $CAR 的 10 款模型"
fi
