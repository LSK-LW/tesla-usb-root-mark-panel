#!/bin/sh
# 车辆模型管理器：保留上游 requires.cars 的 Model 3 / Model Y 分类
#
# 上游清单的 requires.cars 决定了「不适配」标注与按钮禁用：
#   requires.cars=MODEL_3 → 选 Model 3 车型时可选，选 Model Y 时标「不适配」且不可选
#   requires.cars=MODEL_Y → 选 Model Y 车型时可选，选 Model 3 时标「不适配」且不可选
# 本脚本只把本车原厂包 sha256 补进 base_sha256，消除「当前系统版本未测试」误报；
# 绝不改动 cars / wheels，也不放开不适配限制（不可选就是不可选）。
# do_check() 只在远端 commit 变化时重写 catalog/*.json，保持 commit 字段不变即可持久化；
# apviz-keepalive.sh 也会定期复跑，自动覆盖上游刷新带来的新清单。
set -u
CAT=/home/thirdparty/apviz-models/data/catalog
FACTORY=/run/thirdparty/apviz-models/factory/ap_visualization.zip
ZIP=/usr/tesla/UI/assets/ap_visualization.zip
# 管理器覆盖模型时 $ZIP 是当前自定义包，原厂包要从 factory 只读挂载读取
SHA=$(sha256sum "$FACTORY" 2>/dev/null | cut -d' ' -f1)
[ -n "$SHA" ] || SHA=$(sha256sum "$ZIP" 2>/dev/null | cut -d' ' -f1)
[ -n "$SHA" ] || { echo "[apviz-catalog-fix] 读不到原厂包哈希：$FACTORY" >&2; exit 1; }
LIVE=$(sha256sum "$ZIP" 2>/dev/null | cut -d' ' -f1)
INSERTS="     \\\\\"$SHA\\\\\",\\\\u000a"
if [ -n "$LIVE" ] && [ "$LIVE" != "$SHA" ]; then
  INSERTS="$INSERTS     \\\\\"$LIVE\\\\\",\\\\u000a"
fi
[ -d "$CAT" ] || { echo "[apviz-catalog-fix] 还没有订阅清单目录：$CAT" >&2; exit 0; }

changed=0
for f in "$CAT"/*.json; do
  [ -f "$f" ] || continue
  # 只备份一次，保留上游原始清单；每次都从原始清单重打，
  # 这样既保留上游 cars 分类（Model 3 / Model Y 不适配过滤），又补进本车原厂哈希
  [ -f "$f.upstream" ] || cp -f "$f" "$f.upstream"
  sed -E \
    -e "s|(\\\\\"base_sha256\\\\\": \[\\\\u000a)|\\1$INSERTS|g" \
    "$f.upstream" > "$f.tmp" && mv -f "$f.tmp" "$f" && changed=$((changed + 1))
done

echo "[apviz-catalog-fix] 本车原厂包 $(echo "$SHA" | cut -c1-12)…；更新 $changed 个订阅清单（保留 Model 3 / Model Y 分类，不适配不可选）"
