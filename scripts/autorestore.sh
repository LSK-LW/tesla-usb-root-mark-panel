#!/bin/sh
# 车机重启后自动恢复：补丁 bind 挂载 + 服务重启 + 数据值（由 fixip.sh 或手动触发）
# 日志必须落在确定存在且持久的路径：/var/tmp 在本固件不存在，直接 exec >> 会让整支脚本立刻退出
LOG=/home/tesla/autorestore.log
mkdir -p /home/tesla 2>/dev/null
exec >> "$LOG" 2>&1
echo "=== autorestore $(date) ==="
[ -e /sys/kernel/security/xpin/enforce ] && echo 0 > /sys/kernel/security/xpin/enforce
SRV=/usr/tesla/UI/bin/QtCarServer
# 这些目标文件在开机时就已被系统以 /dev/mapper/slc-var.crypt 单独 bind 挂载，
# 所以不能用"目标是否出现在 /proc/mounts"来判重，否则永远判定为"已挂载"而跳过补丁。
# 必须同时核对挂载源是否为 /var/car-menu 下的补丁文件。
has_patch(){ awk -v s="$1" -v t="$2" '$1==s && $2==t{f=1} END{exit !f}' /proc/mounts; }
bind_patch(){ [ -f "$1" ] || return 0; has_patch "$1" "$2" && return 0; mount --bind "$1" "$2" 2>/dev/null || true; }
bind_patch /var/car-menu/QtCarServer.patch "$SRV"
bind_patch /var/car-menu/libGUI.patch /usr/tesla/UI/lib/libQtCarGUI.so.1.0.0
bind_patch /var/car-menu/libVAPI.patch /usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0
bind_patch /var/car-menu/libUtils.patch /usr/tesla/UI/lib/libQtCarUtils.so.1.0.0
RUN=/etc/sv/hermes-livestream/run
bind_patch /var/tmp/infoz_livecam_patch/hl_run.patched "$RUN"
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
_apout=$(bash /opt/games/usr/appstore/bin/appstore-ctl.sh enable 2>&1)
echo "$_apout" | tail -1
case "$_apout" in
  *"USB kill-switch"*|*"Breaker is tripped"*)
    echo "   !! PlaidBox 未挂载：安全阀/熔断触发，应用商店与 webapp 不会出现"
    echo "      确认不是崩溃循环后再手动：appstore-ctl.sh enable --force" ;;
esac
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
# --- AllPlay 无线 CarPlay ---
# 300.12 适配版优先：它把包自解到 /tmp（重启即失），所以开机要重新 restore.sh。
# 只有当 /home/tesla/allplay-300.12/.enabled 存在（面板点过「启动 AllPlay」）才自动拉起，
# 避免用户已经「回滚原厂」后开机又被强行切蓝牙栈。
_apn=/home/tesla/allplay-300.12
_mem=allplay
_mk_mem() {
  mkdir -p /sys/fs/cgroup/memory/$_mem
  echo 2147483648 > /sys/fs/cgroup/memory/$_mem/memory.memsw.limit_in_bytes 2>/dev/null
  echo 2147483648 > /sys/fs/cgroup/memory/$_mem/memory.limit_in_bytes 2>/dev/null
  echo $$ > /sys/fs/cgroup/memory/$_mem/cgroup.procs 2>/dev/null
}
if [ -f "$_apn/restore.sh" ] && [ -f "$_apn/.enabled" ]; then
  _mk_mem
  echo ">> AllPlay 300.12 开机恢复"
  sh "$_apn/restore.sh" >>/tmp/allplay-boot.log 2>&1
  tail -2 /tmp/allplay-boot.log 2>/dev/null
elif [ -f /var/car-menu/allplay-tesla-deploy.tar.gz ] && [ ! -f "$_apn/restore.sh" ]; then
  _mk_mem
  cd /tmp && tar xzf /var/car-menu/allplay-tesla-deploy.tar.gz && sh /tmp/allplay-tesla/restart_media.sh 2>&1 | tail -3
fi
# --- SR 显示增强（lane-smooth-tesla）持久化恢复 + 保活 ---
if [ -f /var/car-menu/feature-state/lanesmooth.on ] && [ ! -f /var/car-menu/feature-state/lanesmooth.off ] && [ -f /home/tesla/mark-apps.sh ]; then
  sh /home/tesla/mark-apps.sh apviz on 2>&1 | tail -5
fi
mkdir -p /service/apviz-keepalive
printf '#!/bin/sh\nexec /bin/sh /home/tesla/apviz-keepalive.sh\n' > /service/apviz-keepalive/run
chmod +x /service/apviz-keepalive/run
/sbin/sv start apviz-keepalive >/dev/null 2>&1 || true
# --- 实时摄像头：GUI_* 数据值会被 UI 启动复位，补丁挂载后必须补写，否则 App 不出现实时摄像头入口 ---
if [ -f /var/car-menu/feature-state/livecam-car.on ] && [ ! -f /var/car-menu/feature-state/livecam-car.off ]; then
  LC="FEATURE_CamViewerServiceEnabled GUI_CamViewerServiceEnabled GUI_mobileCameraAccessEnabled GUI_mobileAccessEnabled FEATURE_webcamEnabled"
  r=0
  while [ $r -lt 6 ]; do
    for k in $LC; do
      dbus-send --system --print-reply --dest=com.tesla.CenterDisplayDbus /LocalDataValue com.tesla.LocalDataValue.DataSetValueRequest string:"$k" variant:boolean:"true" >/dev/null 2>&1
      /usr/local/bin/sdv "$k" true >/dev/null 2>&1
    done
    sleep 3
    r=$((r+1))
    v=$(dbus-send --system --print-reply=literal --dest=com.tesla.Debug /Debug com.tesla.Debug.get_data_value string:"GUI_CamViewerServiceEnabled" 2>/dev/null | tail -1 | tr -d ' \r\n')
    [ "$v" = "true" ] && break
  done
  /sbin/sv up hermes-livestream >/dev/null 2>&1
  echo "livecam values: FEATURE_CamViewerServiceEnabled=$v"
fi
# --- 哨兵模式：GUI_sentryMode* 三值不落盘（/var/etc/datavalues 只存 GUI_petModeType），必须补写 ---
if [ -f /var/car-menu/feature-state/sentry.on ] && [ ! -f /var/car-menu/feature-state/sentry.off ]; then
  mkdir -p /tmp/dashcam
  printf '\n' > /tmp/dashcam/remote_dashcam_enabled
  chown tesla:tesla /tmp/dashcam/remote_dashcam_enabled 2>/dev/null || true
  chmod 770 /tmp/dashcam/remote_dashcam_enabled 2>/dev/null || true
  for k in GUI_sentryModeDefaultRequest GUI_sentryModeCameraDetection GUI_sentryModeUserAgreement; do
    dbus-send --system --print-reply --dest=com.tesla.CenterDisplayDbus /LocalDataValue com.tesla.LocalDataValue.DataSetValueRequest string:"$k" variant:boolean:"true" >/dev/null 2>&1
    /usr/local/bin/sdv "$k" true >/dev/null 2>&1 || true
  done
  _s=$(dbus-send --system --print-reply=literal --dest=com.tesla.Debug /Debug com.tesla.Debug.get_data_value string:"GUI_sentryModeDefaultRequest" 2>/dev/null | tail -1 | tr -d ' \r\n')
  echo "sentry values: GUI_sentryModeDefaultRequest=$_s"
fi
# --- EAP keepalive 兜底：不依赖 fixip 钩子也能拉起（已被 fixip 拉起时此处空转） ---
if [ ! -f /home/thirdparty/eap-patch/disabled ] && [ -f /home/thirdparty/eap-patch/eap-keepalive.sh ]; then
  _ep=$(cat /tmp/eap-keepalive.pid 2>/dev/null)
  if [ -z "$_ep" ] || ! kill -0 "$_ep" 2>/dev/null; then
    setsid /bin/sh /home/thirdparty/eap-patch/eap-keepalive.sh >>/home/thirdparty/eap-patch/eap.log 2>&1 </dev/null &
    echo "eap-keepalive relaunched"
  fi
fi
echo "autorestore done"
printf 'ok %s\n' "$(date)" > /home/tesla/autorestore.done
