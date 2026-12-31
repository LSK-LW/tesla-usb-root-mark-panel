## 🆕 v1.0.3 · 今日凌晨更新总览（替换 v1.0.2 说明）

### 一、车辆模型管理器（重点修复）
- **修复安装后 Box 商店 / 工具箱 / 图标消失**：上游 `install.sh` 覆盖安全脚本、把同一 bind mount 当成两个目录；现改为 inode 判定 + 安全注册，绝不叠挂空目录，侧载图标自动备份补回。
- **重启 UI 不失效**：分类状态写入车机 `state.json` + 原厂过滤字节恢复持久化，守护进程自动维持图标 / 挂载层 / 分类状态。
- **保留「不适配」过滤**：不可选就是不可选，Cybertruck 等跨车型模型不会误放行；新增 **Model Y / Model 3 车型选择**，原厂模型拆分为「原厂 Tesla Model Y」「原厂 Tesla Model 3」两个选项。
- **车机 App 内也有车型选择栏**：定制版 `apviz-modelsd` 源码（`apviz-app-patch/`）支持 App 内切换 Model Y / Model 3、原厂双选项，保留 `requires.cars` 不适配过滤。
- **P 档限制解除**：`VAPI_shiftState` 包装 + `APVIZ_PARK_FREE=1`，驻车可自由切换模型；SR 显示增强与自定义模型共用挂载互斥已明确提示。

### 二、ARC 10 模型（新增 20 款，软件内一键安装 / 删除）
- 支持 **Model Y 10 款 + Model 3 10 款**（共 20 款、852 个资源文件）；每款内置 1 张缩略图（合计仅 279 KB），不依赖外网加载。
- 网页端「⑦ 车辆模型」新增 **「在线安装 ARC 10 模型」** 与 **「删除 ARC 10 模型」** 按钮：点击后车机端 `arc10-install.sh` 自动从本 Release 下载 `arc10-bundle.tar.gz` 安装或清理，无需手动传包、无需解压（该附件仅供软件内调用，不需要手动下载）。
- 车机定制版「车辆模型」App（车型选择栏、原厂 Model Y / Model 3 双选项、保留不适配过滤）由维护端直接部署进车机应用，**用户端无需编译工具链、无需自行编译安装**。

### 三、功能与稳定性修复
- 回退 FSD，仅保留行车观影补丁；放弃官方 Grok（后端按 VIN / 区域拒绝 `grok access forbidden`）。
- 网页端所有安装 / 删除真实生效，恢复 Box 商店与工具箱；安装后图标不丢、U 盘插拔后图标自动补回。
- 恢复旧 SSH 配对与隧道（热点新 IP/MAC `172.20.10.3` / `12:3e:29:72:c2:a2`）、行车喇叭功能、桌面 App 超时、SR 显示增强持久化、Root Cockpit 去重、WiFi 热点可点、触摸映射（`event2` → `event1`）。
- 蓝牙恢复原厂栈（`restore-oem-bt.sh`），已连上后不再改动。

### 四、Windows 无法运行的修复（本次重点）
1. **Windows 整合包不再依赖系统 Python**：旧版单文件安装器只带源码，电脑没装 Python 3.9+ 会直接报「未找到 Python」，很多人误以为程序坏了。现在整合包内嵌**官方嵌入式 Python 3.12.9**，解压双击即用。
2. **移除易被 Defender 误报的 base64 + `-EncodedCommand` 自解压代码**：改为明文 PowerShell 下载解压，降低「Windows 已保护你的电脑 / 文件被隔离」概率。
3. **嵌入式 Python 环境隔离**：启动前清空外部 `PYTHONHOME` / `PYTHONPATH`，设置 `PYTHONUTF8=1`，避免与已装 Python 冲突导致闪退。
4. **批处理统一 UTF-8 BOM + CRLF**：修复中文 Windows 代码页导致的乱码与路径解析失败；安装失败写日志到 `%TEMP%\TeslaMarkPanel-launch.log`。
5. **内置 asyncssh 依赖，彻底告别 pip 在线安装**：Windows 嵌入式 Python 默认不带 pip，旧版点「安装 asyncssh」必然失败；现在 Windows / macOS 两个安装包均内置 `asyncssh + cryptography + cffi` 离线依赖（macOS 为 universal2，覆盖 Python 3.9~3.15 各版本，含 macOS 系统自带 3.9.6），反向 SSH 服务与车机隧道开箱即用，无需联网、无需 pip。
6. **安装 / 启动前核心模块完整性与导入路径校验**：检查 `car_kit.py`、`helper.py`、`rootssh_kit.py`、`rootssh_ops.py`、`usb_core.py`、`ui/index.html` 是否齐全；启动前清空 `PYTHONSAFEPATH` 并显式把程序目录设为 `PYTHONPATH`，`app.py` 也会自动把自身目录插入导入路径；若缺文件或被 Windows 安全中心隔离，会直接给出明确原因与白名单提示，不再只报 `ModuleNotFoundError: No module named 'car_kit'`。
7. **安装包保持精简**：不含 82 MB 编译工具链、47.5 MB 模型包与大量预览图，ARC 10 模型与车机 App 均在软件内一键安装/删除；Windows 仍内嵌官方 Python 3.12.9，不再因缺运行环境失败。
8. **隧道自动发现 + 自动清除车机旧文件，适配每个人不同的网络**：U 盘触发命令不再写死电脑 IP，**同步先删除车机上残留的旧 `/home/tesla/fixip.sh` 后立即返回**（不占用车机 udev 事件处理，不会被超时杀掉），再把自动发现放到后台：按「ARP 匹配电脑 MAC → 默认网关 → 自身 /24 子网 32 并发、倒序（254→1）优先扫高位地址」找到电脑，各并发写独立临时文件，下载成功才原子替换执行，绝不会误跑旧脚本或相互覆盖；HTTP:8000 与反向 SSH:2222 监听全部网卡，无需挑网卡。换电脑、换 U 盘、换 Wi-Fi、换网段都不用手动清理车机；`revwatch.sh` 也会周期性自动重发现，旧 U 盘仍向后兼容。

### 五、下载与安装（只需下载对应系统的一个包）
| 系统 | 下载 | 说明 |
| --- | --- | --- |
| **Windows 10 / 11（推荐）** | `Tesla-Mark-Panel-Windows-v1.0.3.zip`（约 16.4 MB） | 解压后双击 `Tesla-Mark-Panel\INSTALL-Windows.bat`，**无需安装 Python / pip**；内嵌官方 Python 3.12.9 与 asyncssh 离线依赖，自动创建桌面图标；进软件「⑦ 车辆模型」在线安装/删除 ARC 10 |
| **macOS** | `Tesla-Mark-Panel-Mac-v1.0.3.dmg`（约 13 MB） | 拖进「应用程序」或双击 `INSTALL-Mac.command`；需系统 Python 3.9+，已内置 asyncssh 离线依赖；同样在软件内在线安装/删除 ARC 10 |

> 若 Windows 仍提示安全拦截：右键 `.bat` → 属性 → 解除锁定，或点「更多信息 → 仍要运行」；程序仅监听 `127.0.0.1`，不联网上传任何车辆数据。

### 六、实车验证范围
- ✅ **4.0 车机（INFOZ 2026.26.200.11）**：已实车通过。
- ⚠️ **阿童木等其他版本**：未测试，请勿直接照搬 `patches/sites.conf` 偏移，先按 README 第五节重定位。

### 七、图文与赞赏
- 面板第 4 个标签内置 5 张流程示意图；U 盘刷不进去点「AI 帮我刷」自动诊断权限 / MBR / 尾部空闲并修复。
- 面板首页有微信赞赏码，备注 **「赞助token持久更新开源」**，用于 token / 补丁持久更新与开源维护。
