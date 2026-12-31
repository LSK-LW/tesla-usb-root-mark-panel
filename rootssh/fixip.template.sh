#!/bin/sh
# 车机开机自动拉起：独立 sshd 2222 + 反向 SSH 隧道守护
# 放在 /home/tesla/fixip.sh（/home 重启后保留），由 U 盘命令 "sh /home/tesla/fixip.sh" 触发
# 密钥与 IP/MAC 在电脑端运行时注入。
RES=/tmp/rev_res.txt
: > "$RES"
log(){ echo "$@" >> "$RES"; }
log "=== fixip setup $(date) ==="
log "uid=$(id)"
log "owner=__PC_MAC__ __PC_IPS__"
# 分级报点：脚本卡在哪一步，电脑端 /diag 日志里立刻能看到
PF(){ G=$(echo "$1" | tr ' /:' '___' | tr -cd 'A-Za-z0-9._-' | cut -c1-180); for H in __PC_IPS__; do curl -fs -m2 "http://$H:__HTTP_PORT__/b/$G" >/dev/null 2>&1 && return 0; wget -q -T2 -O /dev/null "http://$H:__HTTP_PORT__/b/$G" >/dev/null 2>&1 && return 0; done; return 1; }
PF "P1_start_from_$0"
# 自愈：/home/tesla 可能被还原或丢失，补建目录并把本脚本落盘，保证重启后仍能触发
mkdir -p /home/tesla/.ssh /root/.ssh 2>/dev/null
if [ -f "$0" ] && [ "$0" != "/home/tesla/fixip.sh" ]; then
  cp -f "$0" /home/tesla/fixip.sh 2>/dev/null && chmod 755 /home/tesla/fixip.sh 2>/dev/null
fi
PF "P1b_fixip_$(ls -l /home/tesla/fixip.sh 2>/dev/null | awk '{print $5}')_homefree_$(df /home 2>/dev/null | tail -1 | awk '{print $4}')"
# 清理上次触发命令下载到一半的临时文件，避免残留旧脚本
rm -f /home/tesla/fixip.sh.n*
# udevd cgroup 默认仅 200MB：UDEV 触发的 ssh/revwatch 会全部计入，隧道 ssh 会被 OOM 杀掉
M=/sys/fs/cgroup/memory/udevd
[ -d "$M" ] && { echo 4294967296 > "$M/memory.memsw.limit_in_bytes" 2>/dev/null; echo 2147483648 > "$M/memory.limit_in_bytes" 2>/dev/null; }


# 先清理可能僵死的旧 sshd / revwatch，避免 2222 端口被半死进程占住
for P in $(ps -w 2>/dev/null | awk '/[s]shd/ && !/awk/ {print $1}'); do kill -9 "$P" 2>/dev/null; done
for P in $(ps -w 2>/dev/null | awk '/[r]evwatch.sh/ && !/awk/ {print $1}'); do kill -9 "$P" 2>/dev/null; done
# 旧的 -R 反向隧道 ssh 进程（id_rev）不会随 revwatch 一起退出，必须清掉，否则会占住电脑端 2200
for P in $(ps -w 2>/dev/null | awk '/[i]d_rev/ && /ssh/ {print $1}'); do kill -9 "$P" 2>/dev/null; done
# /proc 兜底：某些精简版 ps 不显示完整命令行；连旧版/系统残留的 sshd 一起清掉
for D in /proc/[0-9]*; do
  [ -r "$D/cmdline" ] || continue
  C=$(tr '\0' ' ' < "$D/cmdline" 2>/dev/null)
  P=${D##*/}
  [ "$P" = "$$" ] && continue
  case "$C" in
    *fixip.sh*|*curl*|*awk*) continue ;;
    *sshd*|*revwatch.sh*|*id_rev*)
      kill -9 "$P" 2>/dev/null
      ;;
  esac
done
rm -f /tmp/revwatch.pid /tmp/sshd_tesla.pid
sleep 2
PF "P2_cleanup_done"

mkdir -p /home/tesla/.ssh /root/.ssh /var/run/sshd /tmp
chmod 755 /var/run/sshd 2>/dev/null

cat > /home/tesla/.ssh/authorized_keys <<'EOF'
__TESLA_AUTH_PUBKEY__
EOF
cp /home/tesla/.ssh/authorized_keys /root/.ssh/authorized_keys
chmod 700 /home/tesla/.ssh /root/.ssh
chmod 600 /home/tesla/.ssh/authorized_keys /root/.ssh/authorized_keys

cat > /home/tesla/.ssh/id_rev <<'EOF'
__REV_PRIVATE_KEY__
EOF
chmod 600 /home/tesla/.ssh/id_rev

# 恢复出厂后系统 host key 可能丢失，改用 /home 下自带密钥兜底
if [ ! -f /var/etc/ssh/ssh_host_ed25519_key ]; then
  if [ ! -f /home/tesla/.ssh/host_ed25519_key ]; then
    /usr/bin/ssh-keygen -q -t ed25519 -f /home/tesla/.ssh/host_ed25519_key -N '' 2>>"$RES"
  fi
  HOSTKEY=/home/tesla/.ssh/host_ed25519_key
else
  HOSTKEY=/var/etc/ssh/ssh_host_ed25519_key
fi

cat > /home/tesla/.ssh/sshd_tesla.conf <<EOF
Port 2222
ListenAddress 127.0.0.1
HostKey $HOSTKEY
PermitRootLogin yes
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthorizedKeysFile /home/tesla/.ssh/authorized_keys
StrictModes no
MaxStartups 100:50:200
PerSourcePenalties no
LoginGraceTime 30
PidFile /tmp/sshd_tesla.pid
Subsystem sftp internal-sftp
EOF
: > /tmp/sshd_tesla.log
chmod 600 /home/tesla/.ssh/sshd_tesla.conf
chown -R tesla:tesla /home/tesla/.ssh
log "hostkey=$HOSTKEY"
/usr/sbin/sshd -t -f /home/tesla/.ssh/sshd_tesla.conf >>"$RES" 2>&1
log "sshd_test_rc=$?"
/usr/sbin/sshd -f /home/tesla/.ssh/sshd_tesla.conf -E /tmp/sshd_tesla.log >>"$RES" 2>&1
sleep 1
log "sshd2222=$(ss -lnt 2>/dev/null | grep ':2222 ' | head -1)"
log "sshd_log=$(tail -6 /tmp/sshd_tesla.log 2>/dev/null | tr '\n' ';')"
PF "P3_sshd_$(ss -lnt 2>/dev/null | grep ':2222 ' | wc -l)_listen_$(ss -lnt 2>/dev/null | grep ':2222 ' | wc -l)"
PF "P3b_key_$(ls -l /home/tesla/.ssh/id_rev 2>/dev/null | awk '{print $5}')"

cat > /home/tesla/revwatch.sh.new <<'EOF'
#!/bin/sh
PIDFILE=/tmp/revwatch.pid
if [ -f "$PIDFILE" ]; then
  P=$(cat "$PIDFILE" 2>/dev/null)
  if [ -n "$P" ] && kill -0 "$P" 2>/dev/null && [ "$P" != "$$" ]; then exit 0; fi
fi
echo $$ > "$PIDFILE"
trap 'rm -f "$PIDFILE"' EXIT
LOG=/home/tesla/revwatch.log
SSH=/usr/bin/ssh
KEY=/home/tesla/.ssh/id_rev
CONF=/home/tesla/.ssh/sshd_tesla.conf
echo "=== revwatch start $(date) ===" >> "$LOG"
# 清掉上一次残留的隧道 ssh 进程（否则会占住电脑端 2200，新连接被拒）
for P in $(ps -w 2>/dev/null | awk '/[i]d_rev/ && /ssh/ {print $1}'); do kill -9 "$P" 2>/dev/null; done
while true; do
  mkdir -p /var/run/sshd
  chmod 755 /var/run/sshd 2>/dev/null
  if ! /sbin/ss -lnt 2>/dev/null | grep -q ':2222 '; then
    /usr/sbin/sshd -f "$CONF" -E /tmp/sshd_tesla.log >> "$LOG" 2>&1
  fi
  # 自动发现电脑：ARP 按电脑 MAC → 默认网关（手机/Windows 热点时电脑即网关）
  # → U 盘里预置的电脑 IP；每 2 轮扫描本机所有非回环 /24 网段（32 并发，倒序）
  CAND=""
  IPMAC=$(ip neigh 2>/dev/null | awk '$5=="__PC_MAC__" {print $1}' | head -1)
  [ -n "$IPMAC" ] && CAND="$IPMAC "
  GW=$(ip route 2>/dev/null | awk '/default/ {print $3}' | head -1)
  [ -n "$GW" ] && CAND="$CAND $GW "
  CAND="$CAND __PC_IPS__"
  SCAN=$(( $(cat /tmp/revwatch.scan 2>/dev/null || echo 0) + 1 ))
  echo "$SCAN" > /tmp/revwatch.scan
  if [ $((SCAN % 2)) = 0 ]; then
    for SUB in $(ip -4 addr 2>/dev/null | awk '/inet /&&!/127\./&&!/169\.254\./{sub(/\.[0-9]+\/.*/,"",$2);print $2}' | sort -u); do
      for i in $(seq 254); do
        (curl -fsS -m 1 "http://$SUB.$i:__HTTP_PORT__/healthz" >/dev/null 2>&1 && echo "$SUB.$i" >> /tmp/revwatch.found) &
        [ $((i%32)) = 0 ] && wait
      done
      wait
    done
    if [ -f /tmp/revwatch.found ]; then
      CAND="$CAND $(sort -u /tmp/revwatch.found | tr '\n' ' ')"
      rm -f /tmp/revwatch.found
    fi
  fi
  CAND=$(echo $CAND | tr ' ' '\n' | grep -v '^$' | sort -u | tr '\n' ' ')
  for H in $CAND; do
    [ -n "$H" ] || continue
    echo "$(date) try $H" >> "$LOG"
    "$SSH" -N -T -i "$KEY" -p __REV_PORT__ \
      -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
      -o PreferredAuthentications=publickey -o PubkeyAuthentication=yes \
      -o ConnectTimeout=3 -o ServerAliveInterval=10 -o ServerAliveCountMax=3 \
      -o TCPKeepAlive=yes -o ExitOnForwardFailure=yes \
      -R 127.0.0.1:2200:127.0.0.1:2222 "rev@$H" >> "$LOG" 2>&1
    sleep 2
  done
  # 日志太大就截短
  if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 120000 ]; then
    tail -200 "$LOG" > /tmp/revwatch.trim && cat /tmp/revwatch.trim > "$LOG"
  fi
  sleep 2
done
EOF
chmod 755 /home/tesla/revwatch.sh.new
chown tesla:tesla /home/tesla/revwatch.sh.new
mv -f /home/tesla/revwatch.sh.new /home/tesla/revwatch.sh

if [ -f /tmp/revwatch.pid ] && kill -0 "$(cat /tmp/revwatch.pid 2>/dev/null)" 2>/dev/null; then
  log "watchdog already running pid=$(cat /tmp/revwatch.pid)"
else
  setsid /bin/sh /home/tesla/revwatch.sh >/home/tesla/revwatch.out 2>&1 </dev/null &
  log "watchdog launched pid=$!"
fi
sleep 1
log "procs=$(ps -w 2>/dev/null | grep -E 'sshd_tesla.conf|revwatch.sh' | grep -v grep | tr '\n' ';')"
log "done $(date)"
PF "P4_watchdog_$(cat /tmp/revwatch.pid 2>/dev/null)"

# ---- 备用直连 sshd (22222, 0.0.0.0) + 自动恢复钩子 ----
mkdir -p /var/run/sshd
if [ -f /home/tesla/.ssh/sshd_lan.conf ]; then
  for P in $(ps -w 2>/dev/null | awk '/[s]shd_lan/ {print $1}'); do kill -9 "$P" 2>/dev/null; done
  /usr/sbin/sshd -f /home/tesla/.ssh/sshd_lan.conf -E /tmp/sshd_lan.log >/dev/null 2>&1 || true
  log "lan_sshd=$(ss -lnt 2>/dev/null | grep ':22222 ' | head -1)"
fi
cat > /home/tesla/autorestore.sh <<'AUTORESTORE_EOF'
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
AUTORESTORE_EOF
chmod 755 /home/tesla/autorestore.sh
if [ -f /home/tesla/autorestore.sh ]; then
  setsid /bin/sh /home/tesla/autorestore.sh >/home/tesla/autorestore.log 2>&1 </dev/null &
  log "autorestore launched"
fi

# 一键恢复状态检查脚本：插盘后想知道"恢复到底跑完没有"，直接跑它
cat > /home/tesla/restore-status.sh <<'RS_EOF'
#!/bin/sh
# 一键恢复状态自检：补丁是否真挂上（用文件大小比对，不看 /proc/mounts）、服务是否在跑
echo "time=$(date)"
echo "uptime=$(cut -d. -f1 /proc/uptime)s"
if [ -f /home/tesla/autorestore.done ]; then
  echo "autorestore=$(cat /home/tesla/autorestore.done 2>/dev/null | tr '\n' ' ')"
else
  echo "autorestore=未执行(无 autorestore.done)"
fi
i=0
for P in /var/car-menu/QtCarServer.patch:/usr/tesla/UI/bin/QtCarServer \
         /var/car-menu/libGUI.patch:/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 \
         /var/car-menu/libVAPI.patch:/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0 \
         /var/car-menu/libUtils.patch:/usr/tesla/UI/lib/libQtCarUtils.so.1.0.0 ; do
  S=${P%%:*}
  T=${P#*:}
  A=$(stat -c %s "$S" 2>/dev/null)
  B=$(stat -c %s "$T" 2>/dev/null)
  if [ -n "$A" ] && [ "$A" = "$B" ]; then
    echo "patch $(basename "$T")=OK/$B"
    i=$((i+1))
  else
    echo "patch $(basename "$T")=未挂载/patch:$A target:$B"
  fi
done
echo "patch_ok=$i/4"
echo "sv=$(/sbin/sv status qtcar qtcar-carserver qtcar-vehicle 2>&1 | tr '\n' '|')"
echo "revwatch=$(ps -ef 2>/dev/null | grep -c '[r]evwatch.sh')"
echo "tunnel_ssh=$(ps -ef 2>/dev/null | grep -c '[i]d_rev')"
echo "feature_state=$(ls /var/car-menu/feature-state 2>/dev/null | tr '\n' ' ')"
RS_EOF
chmod 755 /home/tesla/restore-status.sh
# 插盘后约 80 秒自动落一份状态快照，供面板/人工直接查看
setsid /bin/sh -c 'sleep 80; /bin/sh /home/tesla/restore-status.sh > /home/tesla/autorestore.status 2>&1' >/dev/null 2>&1 </dev/null &

# 诊断回传：让电脑端看到车机侧 sshd / 守护进程真实状态
DIAG=$(cat "$RES" 2>/dev/null | tr '\n' ';' | cut -c1-900)
REVLOG=$(tail -8 /home/tesla/revwatch.log 2>/dev/null | tr '\n' ';' | cut -c1-500)
for H in __PC_IPS__; do
  curl -fsS -m 3 -G --data-urlencode "t=__FIXIP_TOKEN__" --data-urlencode "d=setup:$DIAG || revwatch:$REVLOG" \
    "http://$H:__HTTP_PORT__/diag" >/dev/null 2>&1 && break
done
# === eap-keepalive autostart (mark-panel) ===
# 车机重启后自动拉起 eap-keepalive（放 /home 才不会被一键恢复清掉）
if [ ! -f /home/thirdparty/eap-patch/disabled ]; then
  P=$(cat /tmp/eap-keepalive.pid 2>/dev/null)
  if [ -z "$P" ] || ! kill -0 "$P" 2>/dev/null; then
    setsid /bin/sh /home/thirdparty/eap-patch/eap-keepalive.sh >>/home/thirdparty/eap-patch/eap.log 2>&1 </dev/null &
  fi
fi
# === end eap-keepalive autostart ===
exit 0
