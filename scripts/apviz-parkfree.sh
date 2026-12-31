#!/bin/sh
# 车辆模型管理器：解除「必须挂 P 挡才能切换模型」限制。
# 仅对由 start.sh 打了 APVIZ_PARK_FREE=1 标记的 apviz-modelsd 生效，其它进程读取真实挡位。
# 删除 /home/tesla/apviz-allow-drive-switch 即可恢复原厂 P 挡限制。
REAL=/home/tesla/lv.real
WRAP=/run/tesla-apviz/lv-park-free
SWITCH=/home/tesla/apviz-allow-drive-switch
START=/home/thirdparty/apviz-models/scripts/start.sh
[ -f "$REAL" ] && [ -f "$SWITCH" ] || exit 0
mkdir -p /run/tesla-apviz
cat > "$WRAP" <<"LV_EOF"
#!/bin/bash
if [ "$1" = "VAPI_shiftState" ] && [ "${APVIZ_PARK_FREE:-}" = "1" ] && [ -f /home/tesla/apviz-allow-drive-switch ]; then
  echo "\"P\""
  exit 0
fi
LV_EOF
cat "$REAL" >> "$WRAP"
chmod 755 "$WRAP"
grep -q " /usr/local/bin/lv " /proc/mounts || mount --bind "$WRAP" /usr/local/bin/lv 2>/dev/null || true
if [ -f "$START" ] && ! grep -q "APVIZ_PARK_FREE" "$START"; then
  cp -a "$START" "${START}.bak-before-parkfree"
  sed -i "/^export DISPLAY=:0/i export APVIZ_PARK_FREE=1" "$START"
fi
