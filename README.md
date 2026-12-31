# Tesla USB Root · Mark 面板（Windows / macOS 一键版）

> **本仓库是社区修改版**：已合并原版 **v1.0.9**（应用商店按钮修复 / 检查更新 / 车辆模型 ARC 10 V2），并在其上保留本仓库的修复：实时摄像头补丁按符号表定位、补丁写入回读校验（含 `QtCarServer` 占用规避）、开机自动恢复时补写实时摄像头五键、**「重启 + 插 U 盘」能真正跑完的自动恢复**（哨兵 / 实况 / 蓝牙栈闸门、EAP 兜底、PlaidBox 熔断告警）、AllPlay（CarPlay）改用 **2026.26.300.12 适配版**。详见 [`MODIFICATIONS.md`](MODIFICATIONS.md)。
> 原作者与原版仓库：<https://github.com/981773252/tesla-usb-root-mark-panel>

一个**运行在你自己电脑上的本地网页控制台**：做 Tesla USB Root U 盘、建立反连 SSH 隧道、在车机上一键安装 / 删除功能补丁与应用。

- **不联网上传数据**：服务只监听 `127.0.0.1`，所有操作通过你自己的 U 盘 / SSH 通道发到车机。
- **安装与删除都真实有效**：每个开关对应明确的补丁字节表、数据值或官方 PlaidBox 卸载流程；不再有「点了没反应」的假开关。
- **可发给别人用**：补丁表与脚本全部随仓库提供；不同固件可按原厂字节自动重定位，不绑定某一台车。

> 仅用于已取得合法 Root 权限的自有车辆研究与个人使用。刷写前请在 **P 挡** 操作，并保留原厂文件备份；改动车机系统存在风险，请自行承担。

## ❤ 赞赏支持开源

如果这个项目帮到了你，欢迎微信扫码赞赏支持持续维护；**备注：`赞助token持久更新开源`**（面板首页「❤ 赞赏支持」卡片也可放大扫码）。

<img src="assets/sponsor-qr.jpg" width="220" alt="微信赞赏码：赞助token持久更新开源">

### 实车验证范围与「默认补丁表对应哪个固件」（请先看）

| 平台 | 状态 | 说明 |
| --- | --- | --- |
| **4.0 车机（INFOZ 2026.26.300.12）** | ✅ 已实车通过 | 本仓库默认的 `patches/sites.conf` 就是这台车上实跑过的表：智能召唤 3 处、实时摄像头 GUI 4 处 + 服务端 4 处 |
| **4.0 车机（INFOZ 2026.26.200.11，原作者的固件）** | ⚠️ 需重新定位 | 默认表已切到 300.12，旧偏移不再内置；请点面板「适配当前固件」，或用本车原厂 ELF 跑 `relocate_patches.py` 重新生成 |
| **阿童木等其他车机版本** | ⚠️ 未测试 | 不要照搬本表偏移；未适配的功能会明确提示「当前固件未适配此功能」并取消，不会盲刷 |

> **默认补丁表 = INFOZ 2026.26.300.12 的偏移。** 其中 `AUTOSHIFT_SITES` / `THEATER_SITES` / `HORN_SITES` / `FSDCONTROL_SITES` 四组在该固件下**故意留空**：重定位器在这版固件的原厂 ELF 里找不到唯一的原厂字节序列，留空比盲刷安全——点这些开关只会提示「当前固件未适配此功能」并取消，不改动任何文件。
>
> 想启用这四个功能（自动换挡 / 行车观影 / 行车喇叭 / FSD 控制）：
> 1. 先在面板「状态」确认固件版本（或 `ssh root@<车机>` 后 `cat /var/car-menu/sites-fw.version`）；
> 2. 在面板「③ 应用与快捷开关」点 **「适配当前固件」**，脚本会按本车原厂 `libQtCarGUI / libQtCarVAPI / libQtCarUtils / QtCarServer` 重新定位，四个功能按实际结果填回；
> 3. 也可以在本地跑 `python scripts/relocate_patches.py --bins <原厂ELF目录> --out patches/sites.conf --tolerant`。
>
> 车机上已有自定义 `sites.conf` 时，面板部署**不会覆盖**它；只有车机缺这个文件时才写入本仓库的默认表。

---

## 📖 图文讲解（先看这几张图）

### 面板总览与赞赏码位置

![面板功能导览与赞赏码位置](assets/docs/07-panel-overview.png)

### 应用与功能仓库图文卡片

![应用与功能仓库图文总览](assets/docs/06-apps-features.png)

### 第 1 步：Windows / macOS 一键安装成桌面应用

![一键安装成桌面应用](assets/docs/01-one-click-install.png)

### 第 2 步：U 盘 MBR 布局与 N-2 扇区

![U 盘 MBR 布局与 N-2 扇区](assets/docs/02-usb-mbr-layout.png)

### 第 3 步：驻车插拔与反连 SSH 隧道

![驻车插拔与反连 SSH 隧道](assets/docs/03-ssh-tunnel.png)

### 第 4 步：网页开关 = 真实安装 / 回退闭环

![网页开关与补丁字节校验闭环](assets/docs/04-patch-loop.png)

### 第 5 步：发给别人（跨固件重定位 + AI 刷机兜底）

![跨固件字节重定位与 AI 刷机兜底](assets/docs/05-relocate-ai.png)

> 面板内也内置了同一套图文讲解：打开面板 → 顶部第 4 个标签「图文教程 / AI 刷机」。

---

## 一·五、U 盘刷不进去怎么办：AI 刷机助手

在「U 盘 Root 写入」页点击 **「AI 帮我刷（诊断 → 自动修复 → 写入）」**，或进入「图文教程 / AI 刷机」标签：

1. **自动诊断**：读取系统权限、外接 USB 标识、512B 逻辑扇区、MBR / GPT、尾部未分配空间、卷占用、未恢复备份与上次写入报错，列出精确原因与图文修复步骤。
2. **能自动修的直接修**：卷被占用 → 自动卸载；预检通过 → 自动备份原 N-2 扇区 → 写入 → 逐字节回读校验；失败会标记为「需恢复」，不会把负载误当原始扇区备份。
3. **分区布局不对（GPT / 尾部无空闲）**：给出对应系统的精确命令；确认勾选「我已备份数据」后，助手会**只针对选中的外置 U 盘**重建为 MBR + 4G FAT32（尾部留空），然后自动重新写入。特权脚本独立复核「可移动 / 非系统盘 / USB 总线 / 容量 ≤512GB」，拒绝内置硬盘。
4. **仍然不行**：点「复制诊断报告」，把系统信息、设备预检结果与错误原文发给 AI 继续分析，避免反复来回描述。

---

## 一、快速开始（Windows / macOS 一键启动）

### 1. 下载并解压

从 GitHub 下载整包（Code → Download ZIP），**完整解压到一个不含中文空格的文件夹**，保持目录结构不变：

```
Tesla-USB-Root/
├─ START-Windows.bat        ← Windows 双击这个
├─ START-Mac.command        ← macOS 双击这个
├─ app.py                     ← 本地 Web 服务（无第三方依赖）
├─ ui/index.html              ← 面板界面
├─ car/  rootssh/  scripts/  patches/
└─ ...
```

> **⚠️ 老版本请务必升级（v1.0.6 / v1.0.9）**：如果你用的是 **v1.0.5 或更早** 的安装包，在面板里点「安装 / 启用应用商店」可能**完全没有反应**（旧版只要找不到车机配置表就把所有安装按钮静默禁用），并且车机端 `sites.conf` 解析有 bug 会导致「缺少副本」装不上。请重新下载最新版压缩包覆盖安装；面板右上角新增「检查更新」按钮，有新版本会自动提示。升级后首次进「③ 应用与快捷开关」会自动重新推送车机端脚本，**不会覆盖你车上的自定义偏移表**。

### 2. 依赖

使用发布包时**无需 pip、无需联网安装任何库**：Windows 包已内嵌官方 Python 3.12.9 与 `asyncssh / cryptography / cffi` 离线依赖；macOS 包已内嵌 `asyncssh / cryptography / cffi`（universal2 + Python 3.9~3.15 各版本后端，含系统自带 Python 3.9.6），只需系统 Python 3.9+。

- Windows：直接用 `Tesla-Mark-Panel-Windows-v1.0.9.zip`，免装 Python。
- macOS：系统自带或 <https://www.python.org/downloads/macos/>；首次双击 `.app` 如被拦截，右键 → 打开 → 打开。

### 3. 一键打开

双击对应启动文件，会自动启动本地服务并在浏览器打开地址（默认 `http://127.0.0.1:8686/`，若端口被占会自动换端口，以终端打印地址为准）。**关闭终端窗口即停止服务**。

### 3b. 一键「安装成应用」（发给测试人员推荐）

不想每次都打开终端？用对应系统的一键安装器，会把面板装到本机并创建桌面图标，以后双击图标即可打开：

| 系统              | 一键安装                                                                                      | 说明                                                                                    |
| --------------- | ----------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Windows 10 / 11（**免装 Python / pip，推荐**） | 下载 `Tesla-Mark-Panel-Windows-v1.0.9.zip`（约 16.4 MB）→ 解压 → 双击 `Tesla-Mark-Panel\INSTALL-Windows.bat` | 内嵌官方 Windows 嵌入式 Python 3.12.9 与 `asyncssh/cryptography/cffi` 离线依赖，装到 `%LOCALAPPDATA%\Tesla-Mark-Panel`，创建桌面/开始菜单图标并立即启动；ARC 10 模型进软件「⑦ 车辆模型」一键在线安装/删除 |
| macOS | 打开 `Tesla-Mark-Panel-Mac-v1.0.9.dmg`（约 13 MB），把 `Tesla Mark Panel.app` 拖进「应用程序」，或双击 `INSTALL-Mac.command` | 真正的 `.app` 应用包，内置 `asyncssh/cryptography/cffi` 离线依赖（universal2，Python 3.9~3.15，含系统自带 3.9.6），双击直接启动面板并打开浏览器，无需终端；需系统 Python 3.9+；ARC 10 模型同样在软件内一键在线安装/删除 |

> **Windows 打不开 / 闪退排查（v1.0.3 已修复）**：① 旧版单文件安装器需要系统 Python 3.9+，新版已内嵌官方 Python 3.12.9，无需预装；② 启动前自动清空 `PYTHONHOME` / `PYTHONPATH`，避免与已装 Python 冲突；③ 批处理统一 UTF-8 BOM，修复中文目录乱码；④ 被 SmartScreen 拦截时点「更多信息 → 仍要运行」；⑤ 启动日志在 `%TEMP%\TeslaMarkPanel-launch.log`。  
> **关于安装包与模型安装**：安装包只含程序本体与运行环境，不含 82 MB 编译工具链、47.5 MB 模型包与大量预览图；在软件「⑦ 车辆模型」点 **「在线安装 ARC 10 模型」** 或 **「删除 ARC 10 模型」** 即可自己安装/卸载 Model 3 / Model Y 各 10 款。车机定制版「车辆模型」App 由维护端直接部署进车机应用，用户端**不需要编译工具链、不需要自行编译安装**。  
> **系统要求**：Windows 免 Python 版无需任何预装环境；macOS 版需要 Python 3.9+（若提示安装命令行工具，按提示安装或到 python.org 下载）。  
> **安全提示**：未签名 `.bat` 可能被 Windows SmartScreen 提示，点「更多信息 → 仍要运行」；macOS 被 Gatekeeper 拦截时在「访达」中**右键点应用 → 打开 → 打开**一次即可。  
> **卸载**：Windows 运行安装目录里的 `UNINSTALL-Windows.bat`；macOS 把应用拖到废纸篓。所有 U 盘备份默认在用户主目录，不会被安装器删除。

### 4. 面板标签页与图文讲解

| 标签               | 用途                                                                         |
| ---------------- | -------------------------------------------------------------------------- |
| U 盘 Root 写入      | 制作 / 修复 Root U 盘，预检并写入 N-2 扇区，备份与恢复                                        |
| 车机 Tailscale 入口  | 生成 U 盘一键命令、打包离线包、三种车机安装方式                                                  |
| 车机 Root SSH      | ① U 盘 / SSH 通道、② 配置开关、③ 应用与快捷开关 / 功能仓库图文卡片、④ 自定义命令、⑤ 文件管理、⑥ Mark 优化、⑦ 车辆模型 |
| **图文教程 / AI 刷机** | **5 张流程示意图 + U 盘刷不进去时的 AI 自动诊断 / 修复 / 重刷**                                 |

面板内置图文流程（第 4 个标签）：① 一键安装与桌面图标 → ② U 盘 MBR 布局与 N-2 扇区位置 → ③ 驻车插拔与反连 SSH 隧道 → ④ 网页开关与补丁字节校验闭环 → ⑤ 跨固件重定位与 AI 兜底；同时在「③ 应用与快捷开关」中为每一个应用与功能仓库模块提供独立图标卡片，可直接安装 / 删除。

---

## 二、U 盘与 SSH 通道制作流程

本工具基于 [Kaiser-DMr/Tesla-USB-Root](https://github.com/Kaiser-DMr/Tesla-USB-Root) 的 U 盘 Root 方案：

1. 准备一个 **8GB 以上**、可格式化为 FAT32 / exFAT 的 U 盘（制作会清空数据，先备份）。
2. 打开面板 → **① U 盘 / SSH 通道** → 选择 U 盘 → 点击「制作 Root U 盘」（Windows 会自动请求管理员权限，macOS 会要求授权磁盘）。
3. 把 U 盘插到车机手套箱 USB 口，按面板提示在车机屏幕上触发 U 盘 Root 标记（仪表 / 中控出现 U 盘图标后拔插一次）。
4. 车机端的 `revwatch.sh` 会反连到电脑的 `2222` 端口；面板点击「启动 SSH 隧道」后，网页端即可执行车机命令（本机 `2200` → 车机反连）。
5. **车机端部署已全自动，不需要手动执行脚本**：隧道连通后，第一次点「应用与快捷开关」里的任何安装/状态按钮，或点页面上的 **「一键部署 / 修复车机端」**，面板会自动把车机端所需文件全部推送到这台车：
   - 总控脚本 `mark-apps.sh`、`autorestore.sh`、`mark-models.sh` 及 `apviz-*` / `arc10-install.sh` 等脚本；
   - 4 个可写补丁副本 `/var/car-menu/libGUI.patch`、`libVAPI.patch`、`libUtils.patch`、`QtCarServer.patch`（缺失时从车机原厂文件现场生成）；
   - 补丁偏移表 `sites.conf`（已有自定义偏移表时不会覆盖）；
   - 应用商店 **PlaidBox**（未安装时自动下载官方安装脚本到车机安装/激活）；
   - WiFi 热点离线包、AllPlay 无线 CarPlay 部署包（由电脑端下载后推送到 `/var/car-menu/`）。
   
   如果车机固件与内置偏移表（`feature-2026.26.200`）不同，或 OTA 升级后，面板会自动拉取车机 4 个原厂库文件按原厂字节重定位补丁偏移（约 1~2 分钟）；也可手动点「适配当前固件（OTA 后点此）」。个别功能在当前固件找不到唯一字节会被跳过，其余功能照常可用。

> 反连隧道依赖电脑与车机在同一网络（手机/家用 Wi-Fi 热点均可）；若 IP 变化，在面板「①」重新点启动即可。

---

## 三、功能仓库与对应补丁明细（全部可装可删）

车机端总控：`/home/tesla/mark-apps.sh`，用法 `sh /home/tesla/mark-apps.sh feature <ID> on|off|status`。

> **所有 ELF 补丁写入前都会逐点校验原厂字节，字节不匹配立即整组取消，绝不半刷；重复点击幂等，字节没变化不会重启 UI。**

| 面板功能 ID                  | 来源仓库                                                                                                  | 实际改动                                                                                                                     | 安装命令                     | 删除命令                      |
| ------------------------ | ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ | ------------------------ | ------------------------- |
| `autoshift` 自动换挡         | [ZZctines/tesla-infoz-drive-modes-tlssc](https://github.com/ZZctines/tesla-infoz-drive-modes-tlssc)   | GUI 2 处 + VAPI 2 处 ELF 补丁 + `GUI_autoshiftDR` / `VAPI_smartShiftStatus`                                                  | `feature autoshift on`   | `feature autoshift off`   |
| `summon` 智能召唤距离          | [ZZctines/tesla-infoz-smart-summon-utils](https://github.com/ZZctines/tesla-infoz-smart-summon-utils) | GUI 2 处固定 1000m + Utils 1 处关闭配置变化重启                                                                                      | `feature summon on`      | `feature summon off`      |
| `theater` 行车观影 / 剧场      | [ZZctines/tesla-infoz-theater-video](https://github.com/ZZctines/tesla-infoz-theater-video)           | GUI 12 处 ELF 补丁（逐点，不整库卸载）                                                                                                | `feature theater on`     | `feature theater off`     |
| `horn` 行车喇叭 / 自定义喇叭音效 | [Bu-TianLie/coilshift-repo](https://github.com/Bu-TianLie/coilshift-repo/tree/main/horn-in-drive)    | GUI 5 处重定位 ELF 补丁（依赖 `theater` 的 8 处外放门控），绑定挂载开机恢复，不依赖 CoilShift；仅手动开启，默认原厂 | `feature horn on`        | `feature horn off`        |
| `fsdcontrol` FSD 控制权     | [981773252/tesla-infoz-fsd-control](https://github.com/981773252/tesla-infoz-fsd-control)             | GUI 12 处 + VAPI 16 处 ELF 补丁 + `GUI_fsdControlEnabled`（默认关闭，需要时再开）                                                        | `feature fsdcontrol on`  | `feature fsdcontrol off`  |
| `livecam-car` 车侧实时摄像头    | [Bu-TianLie/tesla-cn-live-camera-mod](https://github.com/Bu-TianLie/tesla-cn-live-camera-mod)         | GUI 4 处 + QtCarServer 4 处、`hermes-livestream` 去工厂门控、`remote_dashcam_enabled`、摄像头动态值整组                                    | `feature livecam-car on` | `feature livecam-car off` |
| `sentry` 哨兵 / 远程哨兵录像     | 同上（前置条件）                                                                                              | `GUI_sentryModeDefaultRequest`、`GUI_sentryModeCameraDetection`、`GUI_sentryModeUserAgreement`、`remote_photobooth_enabled` | `feature sentry on`      | `feature sentry off`      |
| `lanesmooth` SR 显示增强     | [981773252/lane-smooth-tesla](https://github.com/981773252/lane-smooth-tesla)                         | `libApVizGodot` + `ap_visualization.zip` 绑定挂载，哈希校验后启停 apviz；开机恢复 + 保活守护自动防失效，删除后写关闭标志不再恢复 | `apviz on`               | `apviz off`               |
| `wifihotspot` 车机 WiFi 热点 | [KumamotoX/tesla-wifi-hotspot-plaidbox](https://github.com/KumamotoX/tesla-wifi-hotspot-plaidbox)     | PlaidBox L4 离线包 `kaiser.wifihotspot` 侧载 + 可见层同步；删除走官方卸载清理 AP/DHCP/路由/NAT                                                 | `feature wifihotspot on` | `feature wifihotspot off` |
| `mgr` 车辆模型管理器            | [DooperJ/MCU2-Model-Manager](https://github.com/DooperJ/MCU2-Model-Manager)                           | `mark-models.sh` 安装 / 注册 / 启动 / 停止 + 桌面图标注册与清理                                                                           | `feature mgr on`         | `feature mgr off`         |
| `appstore.hub` 及内置应用     | PlaidBox 官方应用通道                                                                                       | `install` / `remove` + 离线快照 `.tpkg.tar.gz` + 可见功能栏同步                                                                     | `install <app_id>`       | `remove <app_id>`         |

> `feat.usbroot` 是本面板的基础通道，**不可删除**（删除会导致网页端失联），面板中不提供删除按钮。  
> `livecam-own` / `ipa` 属手机端改包（LSPosed / 签名 IPA），不在车机改动。  
> `horn` 仅面向自有车辆的合规研究与个人使用：原仓库的偏移只适配 2026.8.6 / 2026.38.x，本面板的 5 处偏移是按 INFOZ 2026.26.200.11 重定位并逐点校验；其他固件请先按第五节重定位。启用 Replace Horn 会替换原厂喇叭音效，请遵守当地行人警示音法规，不得用于掩盖行人警示音；`boombox-in-drive` / `fart-in-drive` 的行驶中外放补丁未提供。

### 关于图标同步（重要）

这台车的功能栏最上层是独立叠加层 `/usr/tesla/UI/assets/web-apps`，而 PlaidBox 的 `sync` 只更新 `/run/appstore/merged-webapps`。因此 `mark-apps.sh` 的 `sync_visible_apps()` 会在每次装/删后把 **PlaidBox 生成的 merged 目录**（含正确的 `webapp.json` 端口与 `appstore-bridge.js`）同步到可见层，再 `reload-ui`。请勿直接把原始 `$SRC` 目录拷到可见层，否则可能把 Box 商店的 `29941` 地址覆盖成失效端口。

---

## 四、② 车机配置开关详情

普通配置键通过 `ldvs` 读取，写入走 `/usr/local/bin/sdv` 并回读校验；**与功能仓库关联的键会自动转为真实补丁安装 / 回退**，不再只写一个会被重启重置的数据值：

| 配置键                                                                                                                                               | 说明                                     | 开关联动                           |
| ------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------- | ------------------------------ |
| `GUI_autoshiftDR` / `VAPI_smartShiftStatus`                                                                                                       | 自动换挡                                   | → `feature autoshift on/off`   |
| `GUI_smartSummonLeashTravelMeters` / `ProximityMeters`                                                                                            | 智能召唤距离（1000m）                          | → `feature summon on/off`      |
| `FEATURE_CamViewerServiceEnabled`、`GUI_CamViewerServiceEnabled`、`GUI_mobileCameraAccessEnabled`、`GUI_mobileAccessEnabled`、`FEATURE_webcamEnabled` | 实时摄像头整组                                | → `feature livecam-car on/off` |
| `GUI_sentryModeDefaultRequest`、`GUI_sentryModeCameraDetection`、`GUI_sentryModeUserAgreement`、`GUI_silentSentryMode`                               | 哨兵模式                                   | → `feature sentry on/off`      |
| `GUI_autoHiLoBeamOnRequest`                                                                                                                       | 远光灯优化（AP 下同样生效）                        | `highbeam on/off`              |
| `MUSIC_appDismissGestureEnabled`                                                                                                                  | 红果顶栏下滑手势                               | `hongguo on/off`               |
| `FEATURE_enableGrokEarlyAccess`、`FEATURE_enableGrokForcedOverride`、`MEDIA_needAuthToken`                                                          | Grok 入口保留（受保护值走 `DataSetValueRequest`） | 由 `grok-keepalive-loop.sh` 保活  |
| 其它 `FEATURE_*` / `GUI_*` 键                                                                                                                        | 原生配置读写（注意部分为受保护值，重启可能被服务端重置）           | 直接读写并回读                        |

---

## 五、发给别人：跨固件适配流程（必读）

`patches/sites.conf` 中的偏移是 **INFOZ 2026.26.200.11** 逐点校验过的。别人的车固件不同，偏移会变，**绝不能直接照搬偏移刷入**。正确流程：

1. 让对方先把车机恢复到**未刷任何本面板补丁**的状态（或先逐项 `feature <id> off` 回退）。
2. 从车机拉取 4 个原厂文件到电脑的 `stock_bins/` 目录：
   ```bash
   mkdir -p stock_bins
   scp root@<车机IP>:/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 stock_bins/
   scp root@<车机IP>:/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0 stock_bins/
   scp root@<车机IP>:/usr/tesla/UI/lib/libQtCarUtils.so.1.0.0 stock_bins/
   scp root@<车机IP>:/usr/tesla/UI/bin/QtCarServer stock_bins/
   ```
3. 按原厂指令字节自动重定位：
   ```bash
   python3 scripts/relocate_patches.py --bins stock_bins --out my-sites.conf
   ```
   脚本会逐条验证原偏移；找不到就在小窗口 / 全文件按唯一字节序列定位；若字节不存在或不唯一会直接报错并停止（不会生成危险配置）。
4. 把生成的 `my-sites.conf` 覆盖到车机 `/var/car-menu/mark-apps-bundle/sites.conf`，然后回到网页端逐项安装。`mark-apps.sh` 会自动读取该文件覆盖内嵌偏移。
5. 任何一项安装时若出现「字节非预期，已取消，未改动任何文件」，说明这项补丁不适用当前固件，**请勿强行修改偏移**，把车上 `/etc/customer-version` 和报错发给维护者。

---

## 六、常见问题

- **Box 商店进不去 / 点开空白**：检查 `/opt/games/run/chromium/config.active` 是否指向 `/usr/tesla/UI/assets/web-apps/appstore.hub`，以及 `sv status chromium-webapp-http` 是否为 `run`、`curl http://127.0.0.1:29941/` 是否返回 200。执行 `appstore-ctl.sh reload-ui` 或重启 `chromium-webapp-http`。
- **应用装上了但启动器没有图标**：必须在装/删后执行 `sync_visible_apps()`（见第三节），再 `reload-ui`；旧的浏览器标签页刷新一次。
- **重启后开关丢失**：补丁字节与离线包存在 `/var/car-menu` 持久目录，`autorestore.sh` 会恢复 bind 挂载与动态值；`feature-state/*.off` 标记会尊重你的「已删除」选择。
- **AP 未就绪 (`AP_IFACE_FAILED`)**：热点 App 的安装 / 图标与该车的 `wlan0/phy80211` 是否暴露有关，后者是无线驱动层限制，与安装删除链路无关。
- **安装 / 删除需重启车机 UI**：黑屏约 10 秒，请在 **P 挡** 操作；字节已是目标状态时不会重启。

---

## 七、目录说明

```
scripts/mark-apps.sh          车机端总控（补丁引擎、应用装删、状态判定）
scripts/autorestore.sh        车机重启恢复脚本
scripts/mark-models.sh        车辆模型管理器脚本
scripts/install-car-bundle.sh 电脑 → 车机一键部署脚本
scripts/relocate_patches.py   跨固件补丁偏移重定位器
patches/sites.conf            已验证补丁字节表（INFOZ 2026.26.200.11）
ui/index.html                 网页端界面
car/ rootssh/                 U 盘 / SSH 通道模板与设备目录
```
