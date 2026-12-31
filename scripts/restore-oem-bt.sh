#!/bin/bash
# 恢复原车前排蓝牙：退出 bluez-tcu 的 H4 冷固件 (0x0FB9)，回到原厂 Synergy 固件 (0x4D41)
# 仅可在 P 挡、车速 0、无活动蓝牙连接时执行；不影响 AllPlay 正在使用的后排 hci1
set -u

log() { echo "[restore-oem-bt] $*"; }

dv() {
    timeout 3 dbus-send --system --type=method_call --print-reply=literal \
        --reply-timeout=3000 --dest=com.tesla.Debug /Debug \
        com.tesla.Debug.get_data_value "string:$1" 2>/dev/null | awk 'NR==2{gsub(/ /,"");print}'
}

gear=$(dv VAPI_shiftState)
speed=$(dv VAPI_vehicleSpeed)
if [ "${FORCE:-0}" != "1" ]; then
    if [ "$gear" != '"P"' ]; then
        log "拒绝执行：当前挡位=$gear，必须挂 P 挡且车速为 0（用户显式授权可加 FORCE=1）"
        exit 1
    fi
    case "$speed" in
        '"0"'|'"0.'*) ;;
        *) log "拒绝执行：当前车速=$speed，必须停车"; exit 1 ;;
    esac
    log "安全检查通过：挡位=$gear 车速=$speed"
else
    log "用户显式授权 FORCE=1，跳过挡位检查（当前挡位=$gear 车速=$speed）"
fi

# 1. 恢复原厂配对库（含 iPhone A4:F6:E8:CA:79:FD 的配对记录）
if [ -d /home/tesla/bt-backup/btd.20261229-111245 ]; then
    cp -a /home/tesla/bt-backup/btd.20261229-111245/. /var/lib/btd/
    chown -R bt:bt /var/lib/btd
    chmod 600 /var/lib/btd/*.db
    log "已恢复 /var/lib/btd 原厂配对库"
fi

# 2. 卸载 /usr/bin/bt-type 的 bluez-tcu 覆盖，恢复原厂 qca-tcu
if grep -q 'tmpfs /usr/bin/bt-type' /proc/mounts; then
    umount -l /usr/bin/bt-type
    log "已卸载 bt-type 覆盖，当前栈类型=$(/usr/bin/bt-type)"
fi

# 3. 走原厂蓝牙 sleep/wake，让 TCU 退出 H4，Synergy 加载 gnbtfw20.tlv + gnnv20_tcu.bin
timeout 30 /usr/bin/bt-power sleep || log "sleep 未完全返回，继续执行 wake"
sleep 3
timeout 30 /usr/bin/bt-power wake || log "wake 未完全返回，继续重启 btd"
sleep 5

# 4. 重启前排 btd 与原厂蓝牙客户端
/sbin/sv restart btd
sleep 5
/sbin/sv restart qtcar-bluetooth
sleep 6

# 5. 验证
ver=$(gdbus call --system --timeout 3 --dest com.tesla.BluetoothStack \
    --object-path /BluetoothStack --method org.freedesktop.DBus.Properties.Get \
    com.tesla.BluetoothStack adapterHardwareVersion 2>/dev/null)
log "前排 adapterHardwareVersion=$ver（期望 19776 / 0x4D40）"
case "$ver" in
    *SOC_VER_QCA7605_V2*|*19776*|*0x4D40*) log "前排固件已恢复为原厂 Synergy（车机附近设备可搜索手机）" ;;
    *) log "前排固件仍异常：$ver，请查看 /var/log/btd/current" ;;
esac

# 6. 打开前排 Discoverable，让 iPhone 蓝牙设置页能搜到 "Tesla Model Y"
#    仅 setIncomingConnectionMode 只会打开 Connectable（Discoverable: false | Connectable: true）
gdbus call --system --timeout 5 --dest com.tesla.BluetoothStack \
    --object-path /BluetoothStack --method org.freedesktop.DBus.Properties.Set \
    com.tesla.BluetoothStack adapterDiscoverable "<true>" 2>/dev/null
sleep 1
disc=$(gdbus call --system --timeout 3 --dest com.tesla.BluetoothStack \
    --object-path /BluetoothStack --method org.freedesktop.DBus.Properties.Get \
    com.tesla.BluetoothStack adapterDiscoverable 2>/dev/null)
log "前排 adapterDiscoverable=$disc（true 表示手机可搜到 Tesla Model Y）"
log "AllPlay 后排状态：$(cat /run/allplay-rootd.adapter 2>/dev/null)"
