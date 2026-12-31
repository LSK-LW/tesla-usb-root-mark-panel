#!/bin/sh
# SR 显示增强（lane-smooth-tesla）+ 车辆模型管理器 持久化保活
# SR 部分仅在用户已启用、且两层 bind 挂载意外丢失时自动恢复；
# 用户点「回退原厂」会写 /var/car-menu/feature-state/lanesmooth.off，之后不再自动恢复 SR。
# 车辆模型管理器部分保证重启 UI / PlaidBox enable / 上游刷新后：图标、守护进程、
# 双车型订阅清单（无「不适配」）与触摸映射都保持有效。
LOG=/var/tmp/apviz-keepalive.log
APVA=/usr/tesla/UI/lib/libApVizGodot.so.1.0.0
APVZ=/usr/tesla/UI/assets/ap_visualization.zip
APVCA=/var/car-menu/libApVizGodot.patch
APVCZ=/var/car-menu/ap_visualization.patch
FSTATE=/var/car-menu/feature-state
MARK=/home/tesla/mark-apps.sh
MM=/home/thirdparty/apviz-models
WEB=/usr/tesla/UI/assets/web-apps
tick=0

log(){ echo "$(date) $*" >> "$LOG"; }

apv_layers(){
  awk -v t="$1" -v p="/car-menu/$2" '$5=="/var"{k++;v=$3} $5==t{n++;d[$3]=1;if($4!=p && $4!=p"//deleted")bad=1} END{if(k!=1||bad)exit 1;for(x in d)if(x!=v)exit 1;print n+0}' /proc/self/mountinfo
}

keep_models(){
  [ -f "$MM/scripts/start.sh" ] || return 0
  # 1) 图标：重启 UI / PlaidBox sync 后若被清掉，立即从持久备份补回可见层
  if [ ! -f "$WEB/tesla.apvizmodels/webapp.json" ]; then
    SRC=/var/car-menu/sideload-icons/tesla.apvizmodels
    [ -f "$SRC/webapp.json" ] || SRC="$MM/webapp/tesla.apvizmodels"
    if [ -f "$SRC/webapp.json" ]; then
      rm -rf "$WEB/tesla.apvizmodels"
      cp -a "$SRC" "$WEB/tesla.apvizmodels" 2>/dev/null
      chmod -R a+rX "$WEB/tesla.apvizmodels" 2>/dev/null
      log "车辆模型管理器图标丢失，已从持久备份补回"
    fi
  fi
  # 2) 守护进程：被杀或重启 UI 后没起来则拉起
  if ! pgrep -x apviz-modelsd >/dev/null 2>&1; then
    log "车辆模型管理器进程不在，自动拉起"
    sh "$MM/scripts/start.sh" >> "$LOG" 2>&1
  fi
  # 3) 订阅清单：每 3 轮（约 60 秒）规范化一次，覆盖上游刷新带来的新清单
  if [ $((tick % 3)) = 0 ] && [ -x /home/tesla/apviz-catalog-fix.sh ]; then
    out=$(sh /home/tesla/apviz-catalog-fix.sh 2>&1)
    case "$out" in *"规范化 0 个"*) ;; *) log "$out" ;; esac
  fi
}

while :; do
  tick=$((tick + 1))
  sh /home/tesla/apviz-parkfree.sh
  # 车辆模型管理器触摸路径修复（event1 -> 主屏触摸）
  if [ -e /dev/input/touch ] && ! grep -q " /dev/input/event1 " /proc/mounts; then mount --bind /dev/input/touch /dev/input/event1 2>/dev/null || true; fi
  keep_models
  if [ -f "$FSTATE/lanesmooth.off" ]; then
    sleep 20; continue
  fi
  na=$(apv_layers "$APVA" libApVizGodot.patch 2>/dev/null || echo BAD)
  nz=$(apv_layers "$APVZ" ap_visualization.patch 2>/dev/null || echo BAD)
  # BAD 表示存在非预期挂载层（例如模型管理器正在切换模型），不干扰
  if [ "$na" = BAD ] || [ "$nz" = BAD ]; then
    sleep 20; continue
  fi
  if [ "$na" != 0 ] && [ "$nz" != 0 ]; then
    [ ! -f "$FSTATE/lanesmooth.on" ] && touch "$FSTATE/lanesmooth.on"
    sleep 20; continue
  fi
  [ -f "$FSTATE/lanesmooth.on" ] || { sleep 20; continue; }
  [ -f "$APVCA" ] && [ -f "$APVCZ" ] || { sleep 20; continue; }
  log "SR 增强挂载丢失(lib=$na zip=$nz)，执行自动恢复"
  sh "$MARK" apviz on >> "$LOG" 2>&1
  sleep 20
done
