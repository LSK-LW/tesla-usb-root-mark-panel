# 修改说明（合并原版 v1.0.9 + 本仓库修复，车机固件 2026.26.300.12）

本仓库是 [Tesla USB Root · Mark 面板](https://github.com/981773252/tesla-usb-root-mark-panel) 的社区修改版。
以原版 **v1.0.9** 为底座（含 v1.0.6 应用商店按钮修复、v1.0.7 检查更新、v1.0.8 车型同步、v1.0.9 ARC 10 V2 车辆模型），
在其上保留本仓库针对「实时摄像头补丁写不进去 / 写进去也假成功 / 重启后被还原」这条链路的修复。
原版许可证与署名保持不变（见 `LICENSE`）。

## 0. 与原版 v1.0.9 的差异（9 个文件）

| 文件 | 差异 |
| --- | --- |
| `patches/sites.conf` | **默认表换成 2026.26.300.12 实车验证偏移**（原版仍是 200.11 的旧偏移） |
| `scripts/relocate_patches.py` | 新增 ELF64 符号表定位（原版仍是硬编码偏移） |
| `scripts/mark-apps.sh` | `putb` 不吞错、`srv_quiesce`、回读校验、livecam 五键判定、补回 `;;`；新增 `feature allplay on/off/status`（300.12 适配版） |
| `scripts/autorestore.sh` | 日志路径改 `/home/tesla/autorestore.log`、哨兵三值、EAP 兜底、PlaidBox 熔断告警、AllPlay 闸门 |
| `rootssh/fixip.template.sh` | 恢复块补写实时摄像头五键并拉起 `hermes-livestream`；补哨兵 / EAP / 熔断段，内嵌 `autorestore.sh` 与 `scripts/autorestore.sh` 逐字节一致 |
| `rootssh_kit.py` | LF 强制写出、极简信标、stdin 接 `DEVNULL`、`tunnel_up()` 真实探活、缓存 |
| `rootssh_ops.py` | 安装 PlaidBox 后不再传 `--no-reload`（与 v1.0.6 行为一致） |
| `app.py` | 补 `/api/rootssh/car-kit/state` 的 POST 路由 |
| `ui/index.html` | 隧道状态不用过期快照拦按钮、全局轮询、恢复状态检查按钮、AllPlay 卡片换 300.12 版 |

## 1. 默认补丁表切到 2026.26.300.12

- `patches/sites.conf` 改为本固件实车验证过的表：`SUMMON_SITES`（3 处）、`LIVECAM_GUI_SITES`（4 处）、
  `LIVECAM_SRV_SITES`（4 处）。
- `AUTOSHIFT / THEATER / HORN / FSDCONTROL` 四组在该固件下留空（重定位器找不到唯一原厂字节）。
  `apply_sites` 对空组会直接提示「当前固件未适配此功能（sites.conf 中没有可用偏移），已取消」并返回非零，
  不会拿别的固件偏移去盲刷。
- 换固件请重新生成：`python scripts/relocate_patches.py --bins <原厂ELF目录> --out patches/sites.conf --tolerant`，
  或在面板点「适配当前固件」。

## 2. 实时摄像头补丁偏移改为按符号定位

- `scripts/relocate_patches.py`：新增 ELF64 符号表解析（`ElfIndex`）与 `SYMBOL_SITES` 表，用
  `VehicleUtils::hasMobileDashcamViewer / mobileDashcamViewerEnabled / hasWebcamFeature / hasWebcamLocale`
  等符号名反查 8 处补丁点（GUI 4 处 + QtCarServer 4 处），不再只依赖硬编码偏移；
  序言里的 rip 位移随固件变化时，改用本固件真实字节作为「原厂串」。

## 3. `mark-apps.sh` 不再「假成功」

- `putb()` 去掉 `2>/dev/null`，失败信息写入 `/tmp/putb.last` 并在报错时回显，不再静默通过。
- 新增 `srv_quiesce()` / `srv_resume()`：写 `QtCarServer.patch` 前先 `sv down qtcar-carserver`，写完 `sv up`，
  避开进程正在映射该文件导致的 `dd: Text file busy`。
- `apply_sites` 写入后逐点回读校验，字节不符即报错，不再「全部成功」。
- livecam 数据值补写改为「五个键全部为 true 才结束」。原来是只要 `GUI_mobileCameraAccessEnabled=true`
  就 `break`，导致 `FEATURE_CamViewerServiceEnabled` / `GUI_CamViewerServiceEnabled` 长期为 false，
  App 里看不到实时摄像头入口。
- 补回 livecam 分支结尾漏掉的 `;;`（原版与本仓库早期版本都缺，`bash -n` 直接语法错误）。
  修好后本文件与车机上实跑版本字节一致（SHA-256 `33c563c1…fae3`）。

## 4. 一键恢复会连实况配置一起恢复

- `rootssh/fixip.template.sh` 的 `AUTORESTORE_EOF` 内新增 livecam 补写块：车机存在
  `/var/car-menu/feature-state/livecam-car.on` 时，恢复后重写五个数据值、拉起 `hermes-livestream`，
  最多重试 6 轮，以 `GUI_CamViewerServiceEnabled=true` 作为成功判据。

## 5. 面板端（Windows）修复

- `app.py`：前端 `rsKitCheck()` 走 `POST`，补齐 POST 路由，修掉「车机端检查失败：not found」。
- `ui/index.html`：
  - 隧道状态超过 3 秒未刷新时不再拿过期 `false` 拦按钮，改为放行 + 后台立刻刷新一次；
  - 轮询改为全局常驻（切到「安装」等页签也不再停），点击安装 / 部署 / 适配前先取一次最新状态；
  - 新增「检查恢复状态」按钮，跑车机 `restore-status.sh` 并用文件大小比对判断 bind 是否生效。
- `rootssh_kit.py`：
  - 下发到车机的脚本一律以 **LF** 写出（busybox ash 会把 CRLF 的 `` 当成命令的一部分，整份脚本解析失败）。
  - 触发命令支持极简信标，不依赖 `curl -G / --data-urlencode`。
  - ssh 子进程 stdin 统一接 `DEVNULL`，修「ssh 无响应 / 隧道未连通」。
  - 新增 `tunnel_up()`：经 2200 做一次真实 SSH 认证 + echo 探活（带缓存），不再只看端口能连。
  - 新增 `_cached_nics / _cached_deps / _warm_caches`，避免界面轮询时卡住。

## 6. 仓库卫生

- `.gitignore` 增加 `runtime/`、`dist/`、`*.bak*`、`*.log`。
- `scripts/publish_github.py` 的跳过列表同步加上 `runtime`、`*.bak*`、`*.log`，
  避免把本地 Python 运行时（约 34 MB）和密钥目录 `rootssh_runtime/`（`id_tesla`、`id_rev`、`host_rev_key`、
  `fixip_token`）上传到仓库。

## 7. AllPlay（无线 CarPlay）改用 2026.26.300.12 适配版

- 原版 `mark-apps.sh` 的 `carplay` 分支走 `/var/car-menu/allplay-tesla-deploy.tar.gz` → 解到 `/tmp/allplay-tesla` → `restart_media.sh`。
  那份 `libAllPlayView.so` 没有按 300.12 重定位，图标注入不到应用栏，表现为「装上了但看不到」。
- 新增 `feature allplay on|off|status`，对接 [14cc/allplay-300.12-ssh](https://github.com/14cc/allplay-300.12-ssh)：
  - `on`：先校验 `/home/tesla/allplay-300.12/allplay-tesla/apps/AllPlayView/libAllPlayView.so` 的 SHA-256，
    不符即中止且不动车上任何文件；通过后停旧版进程、删 `/tmp/allplay-tesla`、写 `.enabled` 标记、跑 `restore.sh`，
    最后 `allplay_verify` 复核，失败自动撤销标记回滚。
  - `off`：删标记 → `rollback.sh` → 停进程 → `sv restart qtcar`。
  - `status`：输出「已装 300.12 版 / 库 300.12 适配 / 进程 N/4 / 蓝牙栈 qca 或 bluez / 开机自启 ON 或 OFF」。
- `autorestore.sh` 里改为「新版优先 + `.enabled` 闸门，旧包只在新版缺失时兜底」，所以开机不会把旧版又拉开。
- ⚠️ `restore.sh` 会把前排蓝牙栈从 `qca-tcu` 切到 `bluez-tcu`，切换期间**手机钥匙 / 蓝牙电话短暂不可用**；
  面板只提供按钮，不会替你自动点。

### 7.1 前蓝牙栈按硬件选（300.12 包默认写死 bluez-tcu 的坑）

`restore.sh` 原文把 `/usr/bin/bt-type` 无条件覆盖成 `bluez-tcu`，而 btd 与 btattach 的 `bluez-tcu)` 分支都要求
`/dev/ttyBtTcu`（TCU 主板专有的 BT UART）。INFOZ 车机的前蓝牙是 **QCA6595 平台设备**（`/sys/bus/platform/devices/BTQC6595:00`，
`bt-type` 原厂输出 `qca`，`/dev/ttyBT -> ttyS4`），没有 `ttyBtTcu` → btd 与 btattach 双双 `exit 1`，
`/var/run/btd/bt-front` 永不出��，脚本回滚后还会残留 bluez 覆盖层，**前排蓝牙/手机钥匙直接中断**。

修法（本仓库已落地）：

- `restore.sh` 增加 `BT_TARGET` 自动判定：`/dev/ttyBtTcu` 存在 → `bluez-tcu`；否则 `BTQC6595:00` 存在 → `bluez-qca`
  （btattach 已有该分支：`-B /dev/ttyBT -P qca2` + `gnnv20.bin` / `gnbtfw20.tlv`）；否则 `bluez-bcm`。
  可用 `ALLPLAY_BT_TYPE` 显式覆盖。切换前先 `umount` 旧覆盖层，避免上一轮失败残留继续生效。
- 适配器座位（front / rear）也自动判定：`BT_SEAT` 默认按 `/sys/class/bluetooth/hci*` 数量决定 ——
  只有 1 个控制器时用 `front`，多个时沿用包默认的 `rear`。原包里写死 `rear`，单控制器车 rootd 会一直报
  `no matching BlueZ BR/EDR adapter, will retry`（AllPlay 界面点不进去）。`mark-apps.sh` 另外显式传
  `ALLPLAY_BT_SEAT=front` 兜底，`autorestore.sh` 开机调用时不带变量也能走对。
- `mark-apps.sh` 增加前置闸门：检测到 `BTQC6595` 而 `restore.sh` 不支持 `ALLPLAY_BT_TYPE`（老包）时**直接拒绝**，
  打印原因并返回 1，不改动任何文件 —— 不会再出现「点了启动 → 蓝牙断十几分钟」。

实测（本车，2026-12-31）：`BT type: bluez-qca`、`bt-front=hci0`、`rootd: selected hci0 (front, BR/EDR)`、
`CarPlay Bluetooth advertising enabled on hci0`、`launcher injected into QtCar pid=…`、进程 4/4。
BlueZ 侧度量：`bluetoothctl show` → `Controller 4C:FC:AA:8E:77:BA`，`Powered: yes`。
注意：Synergy 栈的配对库（`/var/lib/btd/bt_devices.xml`，含手机钥匙条目）**不能**直接迁移到 BlueZ，
iPhone 需在 AllPlay 里重新配对一次；回滚后原生配对库会从 `.allplay-synergy-bt_devices.xml` 还原。

## 8. 「重启 + 插 U 盘」真正能跑完的自动恢复

这条链路原先有两个致命 bug，导致「面板显示开着、实际没恢复」：

- **日志路径**：旧版 `autorestore.sh` 是 `exec >> /var/tmp/autorestore.log`，而本固件根本没有 `/var/tmp` 目录，
  重定向失败会让整支脚本立即退出 —— 等于自动恢复从未执行。已改为 `/home/tesla/autorestore.log`。
- **模板反杀**：`fixip.sh` 每次运行都用内嵌 heredoc **重写** `autorestore.sh`，而模板里停的是旧版恢复块、也没有 EAP 钩子，
  手工修好的车机版本插一次盘就被覆盖回去。现模板与本仓库 `scripts/autorestore.sh` **逐字节一致**（132 行，
  SHA-256 `27ce42a8…`），且不再依赖 `/var/tmp`。

同时补齐三个缺口：

- **哨兵三值**：`GUI_sentryModeDefaultRequest` / `GUI_sentryModeCameraDetection` / `GUI_sentryModeUserAgreement`
  在 `/var/etc/datavalues/` 里并不持久，重启回默认。恢复时按 `feature-state/sentry.on` 标记重写，并补建
  `/tmp/dashcam/remote_dashcam_enabled`。
- **EAP 兜底**：`feature-state/eap.disabled` 不存在且 `/tmp/eap-keepalive.pid` 不活时 `setsid` 拉起
  `/home/thirdparty/eap-patch/eap-keepalive.sh`，与 `fixip.sh` 里的钩子互为幂等（谁先跑另一个空转）。
- **PlaidBox 熔断告警**：应用商店的 `check_usb_safe_mode`（U 盘根有 `PLAIDBOX_SAFE_MODE`）与 `crash_count >= 2`
  熔断，原先被 `| tail -1` 吞掉。现在捕获输出，命中 `USB kill-switch` / `Breaker is tripped` 时**只告警不自动
  `--force`**，并提示手动 `enable --force`。

故意**不**放进自动恢复的四项：`sshd 2222` / 反向隧道 / `revwatch.sh`（属 `fixip.sh` 通道，重复拉会打架）、
崩溃熔断不自动 `--force`、`mark-apps-bundle` 完整性不校验、WiFi 热点开关状态不恢复。

排查建议：`sh /home/tesla/restore-status.sh` 看跑没跑完；日志末尾应出现
`sentry values: GUI_sentryModeDefaultRequest=true` 与 `livecam values: …=true`。

## 已知限制

- 补丁偏移只对生成时用的固件有效。换固件（含从 300.12 回退到 200.11）必须重新跑
  `relocate_patches.py` 或点「适配当前固件」，不要沿用仓库默认表。
- 300.12 下自动换挡 / 行车观影 / 行车喇叭 / FSD 控制四组暂未定位（原厂字节不唯一），
  需要人工核对符号后才能补齐。
- 车机 UI 重启会把 `GUI_sentryModeState` 从 `Idle` 打回 `Off`，需要重新置为非 `Off`。
- `autorestore.sh` 里的 livecam 六键是**无条件**写 `true`（不跟 `livecam-car.on` 标记），所以关掉实时摄像头后开机仍会被写回；
  如需收窄，把那段包进 `[ -f /var/car-menu/feature-state/livecam-car.on ]` 闸门即可。
- 中国区 App 显示实时画面还受 App 侧 `isCNUser` 门控，只改车机不够。
