#!/bin/sh
# 车机重启后自动恢复：补丁 bind 挂载 + 服务重启 + 数据值（由 fixip.sh 或手动触发）
LOG=/var/tmp/autorestore.log
exec >> "$LOG" 2>&1
echo "=== autorestore $(date) ==="
[ -e /sys/kernel/security/xpin/enforce ] && echo 0 > /sys/kernel/security/xpin/enforce
SRV=/usr/tesla/UI/bin/QtCarServer
if [ -f /var/car-menu/QtCarServer.patch ]; then
  grep -q " $SRV " /proc/mounts || mount --bind /var/car-menu/QtCarServer.patch "$SRV"
fi
grep -q " /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 " /proc/mounts || mount --bind /var/car-menu/libGUI.patch /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0
grep -q " /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0 " /proc/mounts || mount --bind /var/car-menu/libVAPI.patch /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0
grep -q " /usr/tesla/UI/lib/libQtCarUtils.so.1.0.0 " /proc/mounts || mount --bind /var/car-menu/libUtils.patch /usr/tesla/UI/lib/libQtCarUtils.so.1.0.0
RUN=/etc/sv/hermes-livestream/run
if [ -f /var/tmp/infoz_livecam_patch/hl_run.patched ]; then
  grep -q " $RUN " /proc/mounts || mount --bind /var/tmp/infoz_livecam_patch/hl_run.patched "$RUN"
fi
# /var 分区带 noexec，bind 后必须 remount,exec，否则 QtCar 起不来只剩 T 标
for t in "$SRV" /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0 /usr/tesla/UI/lib/libQtCarUtils.so.1.0.0 "$RUN"; do
  mount -o remount,exec "$t" 2>/dev/null || true
done
mkdir -p /tmp/dashcam
printf '\n' > /tmp/dashcam/remote_dashcam_enabled
chown tesla:tesla /tmp/dashcam/remote_dashcam_enabled 2>/dev/null || true
chmod 770 /tmp/dashcam/remote_dashcam_enabled 2>/dev/null || true
/sbin/sv up hermes-livestream 2>/dev/null || true
/sbin/sv restart qtcar-carserver 2>/dev/null || true
/sbin/sv restart qtcar 2>/dev/null || true
/sbin/sv restart qtcar-vehicle 2>/dev/null || true
sleep 20
for i in 1 2 3 4 5; do
  for k in FEATURE_CamViewerServiceEnabled GUI_CamViewerServiceEnabled GUI_mobileCameraAccessEnabled GUI_mobileAccessEnabled FEATURE_webcamEnabled GUI_autoshiftDR; do
    /usr/local/bin/sdv $k true >/dev/null 2>&1 || true
  done
  sleep 2
done
# --- PlaidBox 应用商店 ---
bash /opt/games/usr/appstore/bin/appstore-ctl.sh enable 2>&1 | tail -1
echo THAWED > /sys/fs/cgroup/freezer/chromium/freezer.state 2>/dev/null
# --- 补回侧载图标（PlaidBox enable 重建合并层会盖掉手工落在可见层的侧载图标）---
if [ -d /var/car-menu/sideload-icons ]; then
  _WEB=/usr/tesla/UI/assets/web-apps
  _added=0
  for _d in /var/car-menu/sideload-icons/*/; do
    [ -d "$_d" ] || continue
    _b=$(basename "$_d")
    [ -d "$_WEB/$_b" ] && continue
    cp -a "$_d" "$_WEB/$_b" 2>/dev/null && chmod -R a+rX "$_WEB/$_b" 2>/dev/null && _added=1
  done
  if [ "$_added" = 1 ]; then
    echo "侧载图标已补回，重启桌面刷新"
    /sbin/sv restart qtcar >/dev/null 2>&1 || true
  fi
fi
# --- AllPlay 无线 CarPlay（/tmp 重启即失，从持久包重新展开）---
if [ -f /var/car-menu/allplay-tesla-deploy.tar.gz ]; then
  mkdir -p /sys/fs/cgroup/memory/allplay
  echo 2147483648 > /sys/fs/cgroup/memory/allplay/memory.memsw.limit_in_bytes 2>/dev/null
  echo 2147483648 > /sys/fs/cgroup/memory/allplay/memory.limit_in_bytes 2>/dev/null
  echo $$ > /sys/fs/cgroup/memory/allplay/cgroup.procs 2>/dev/null
  cd /tmp && tar xzf /var/car-menu/allplay-tesla-deploy.tar.gz && sh /tmp/allplay-tesla/restart_media.sh 2>&1 | tail -3
fi
# --- 车辆模型管理器持久化（重启 UI / PlaidBox enable 后不失效）---
if [ -f /home/thirdparty/apviz-models/scripts/start.sh ]; then
  [ -x /home/tesla/apviz-bin-patch.sh ] && sh /home/tesla/apviz-bin-patch.sh
  [ -x /home/tesla/apviz-catalog-fix.sh ] && sh /home/tesla/apviz-catalog-fix.sh
  pgrep -x apviz-modelsd >/dev/null 2>&1 || sh /home/thirdparty/apviz-models/scripts/start.sh
fi
# --- SR 显示增强（lane-smooth-tesla）持久化恢复 + 保活 ---
if [ -f /var/car-menu/feature-state/lanesmooth.on ] && [ ! -f /var/car-menu/feature-state/lanesmooth.off ] && [ -f /home/tesla/mark-apps.sh ]; then
  sh /home/tesla/mark-apps.sh apviz on 2>&1 | tail -5
fi
mkdir -p /service/apviz-keepalive
printf '#!/bin/sh\nexec /bin/sh /home/tesla/apviz-keepalive.sh\n' > /service/apviz-keepalive/run
chmod +x /service/apviz-keepalive/run
/sbin/sv start apviz-keepalive >/dev/null 2>&1 || true
sh /home/tesla/apviz-parkfree.sh
echo "autorestore done"
