#!/bin/sh
# 车辆模型管理器（MCU2-Model-Manager v0.2.0 apviz-modelsd）车机侧安全二进制补丁
#
# 保留上游 unfit() 的车型 / 轮毂「不适配」判定与界面「不适配」按钮禁用：
#   不适配的模型明确标注、不可勾选（不可选就是不可选）。
# 只做两处最小改动：
#   1) 0x7c321: "load_ego" -> "load_egX"，关闭从 apviz 日志抓车型，
#      使车型完全由 state.json 的 car（面板 Model 3 / Model Y 选项）决定，
#      这样切换车型分类后重启 UI 也不会被日志覆盖回 MODEL_Y；
#   2) 0xbcd15 / 0xbac88: 原厂模型卡片文案由硬编码 Tesla Model 3 改为 3 / Y 通用。
#
# 全部为等长/短于原串的原地字节补丁，不改指令长度、不写原厂分区；
# 仅修改 /home/thirdparty/apviz-models/bin/apviz-modelsd，并保留原始备份
# apviz-modelsd.factory。重复执行幂等；需要更换运行中的二进制时先停守护进程。
set -eu
MM=/home/thirdparty/apviz-models
BIN="$MM/bin/apviz-modelsd"
RUN=/run/thirdparty/apviz-models
BAK="$MM/bin/apviz-modelsd.factory"
TMP="$MM/bin/apviz-modelsd.patched"

[ -f "$BIN" ] || { echo "[apviz-bin-patch] 找不到 $BIN（模型管理器未安装）" >&2; exit 1; }
if [ ! -f "$BAK" ]; then
  cp -a "$BIN" "$BAK"
fi

# 车型切换：把「原厂模型」卡片副标题写成 Tesla Model Y / Tesla Model 3（等长 13 字节）
if [ "${1:-}" = MODEL_3 ] || [ "${1:-}" = MODEL_Y ]; then
  LABEL="Tesla Model ${1#MODEL_}"
  WAS_UP=0
  pgrep -x apviz-modelsd >/dev/null 2>&1 && WAS_UP=1
  [ "$WAS_UP" = 1 ] && [ -f "$MM/scripts/stop.sh" ] && sh "$MM/scripts/stop.sh" >/dev/null 2>&1 || true
  printf '%s\000' "$LABEL" | dd of="$BIN" bs=1 seek=$((0xbcd15)) conv=notrunc 2>/dev/null
  mkdir -p "$RUN"
  cp -f "$BIN" "$RUN/apviz-modelsd"
  [ "$WAS_UP" = 1 ] && [ -f "$MM/scripts/start.sh" ] && sh "$MM/scripts/start.sh" >/dev/null 2>&1 || true
  echo "[apviz-bin-patch] 原厂模型卡片已设为 $LABEL（车型分类仍按 state.json car=$1）"
  exit 0
fi
# 若之前打过「放开车型限制」的补丁，先把两条跳转指令恢复成原厂字节
if [ "$(dd if="$BAK" bs=1 skip=$((0x283e6)) count=6 2>/dev/null | od -An -tx1 | tr -d ' \n')" = "909090909090" ]; then
  echo "[apviz-bin-patch] 检测到旧的「放开不适配限制」补丁，先恢复车型/轮毂过滤"
  cp -f "$BAK" "$MM/bin/apviz-modelsd.factory.upstream" 2>/dev/null || true
  # 用原包里的同版本二进制恢复原厂字节（SHA256SUMS 校验过的 release 原件）
  REL=/tmp/model-manager/MCU2-Model-Manager/bin/apviz-modelsd
  if [ -f "$REL" ]; then
    cp -f "$REL" "$BAK"
  else
    echo "[apviz-bin-patch] 找不到原版二进制 $REL，无法恢复过滤，请重装管理器" >&2
    exit 1
  fi
fi

# 幂等：已是目标状态跳过
if [ "$(dd if="$BAK" bs=1 skip=$((0x7c321)) count=1 2>/dev/null | od -An -tx1 | tr -d ' \n')" = "58" ]; then
  echo "[apviz-bin-patch] 已是车型分类补丁状态（保留不适配过滤），跳过"
  exit 0
fi

check_at() {
  off=$1; want=$2
  got=$(dd if="$TMP" bs=1 skip="$((off))" count=$(( ${#want} / 2 )) 2>/dev/null | od -An -tx1 | tr -d ' \n')
  [ "$got" = "$want" ] || { echo "[apviz-bin-patch] 偏移 $off 字节不匹配（got=$got want=$want），已中止" >&2; rm -f "$TMP"; exit 1; }
}
cp -f "$BAK" "$TMP"
check_at $((0x283e6)) 0f8554010000
check_at $((0x2840a)) 0f85c8000000
check_at $((0x7c321)) 6f

printf 'X'                       | dd of="$TMP" bs=1 seek=$((0x7c321)) conv=notrunc 2>/dev/null
printf 'Tesla 3 / Y\000\000'     | dd of="$TMP" bs=1 seek=$((0xbcd15)) conv=notrunc 2>/dev/null
printf '车机自带的原厂模型。'     | dd of="$TMP" bs=1 seek=$((0xbac88)) conv=notrunc 2>/dev/null

chmod 755 "$TMP"
WAS_UP=0
pgrep -x apviz-modelsd >/dev/null 2>&1 && WAS_UP=1
[ "$WAS_UP" = 1 ] && [ -f "$MM/scripts/stop.sh" ] && sh "$MM/scripts/stop.sh" >/dev/null 2>&1 || true
mv -f "$TMP" "$BIN"
mkdir -p "$RUN"
cp -f "$BIN" "$RUN/apviz-modelsd"
[ "$WAS_UP" = 1 ] && [ -f "$MM/scripts/start.sh" ] && sh "$MM/scripts/start.sh" >/dev/null 2>&1 || true

echo "[apviz-bin-patch] 车型分类补丁已生效：保留「不适配」过滤，车型以面板 Model 3 / Model Y 选择为准"
