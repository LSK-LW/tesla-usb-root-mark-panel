## 🆕 v1.0.7 · 别人（新用户）能不能用：干净环境实测 + 版本更新提醒

这一版针对「**别人装不上**」再补两块：把「别人」的环境从零模拟跑通，并加上版本更新提醒，避免大家一直用旧版。

### 一、干净环境实测：全新电脑 + 全新车机，从零走通

用发布出去的 **Windows 免 Python 压缩包** 解压到全新目录（不带任何作者本机缓存、不带 `rootssh_runtime`），车机侧模拟为**什么都没装**（没有 `/home/tesla/mark-apps.sh`、没有 `var/car-menu`、没有 PlaidBox，只有原厂四个库文件），然后按面板上的真实顺序走一遍：

1. 初次状态：`ready=False`，缺少 7 项（总控脚本、偏移表、4 个补丁副本、应用商店），符合新用户预期；
2. 点「PlaidBox 应用商店 · 安装」（`mark-apps.sh install appstore.hub`）：
   - 自动打包推送车机端脚本（1.88 MB，17 个文件）→ 写入默认 `sites.conf` → 自动从原厂文件生成 4 个补丁副本 → 安装 PlaidBox → `daemon` 就绪；
   - 车机端执行 `install appstore.hub`：启用商店 → 同步可见功能栏 → 输出应用安装状态；
3. 「智能召唤」补丁：`summon on` 刷入 3 处 → `status` 显示已刷入 → `off` 回退 3 处恢复原厂字节；
4. `appstore on`：启用挂载 → P 挡自动 `reload-ui`（非 P 挡会提示驻车后刷新）；
5. `status`：功能状态、应用状态、运行状态全部正常输出。

**结论：新用户拿 v1.0.7 的包从零开始可以完整安装，不依赖作者本机任何文件。**

### 二、新增「检查更新」与版本提示

- 面板右上角新增 **「检查更新」** 按钮，点击即查询 GitHub 最新 Release 并给出结论（已是最新 / 有新版本）。
- 打开面板时会**自动静默检查一次**：若发现新版本，顶部会出现横幅，写明新版本号、更新要点与「前往 GitHub 下载」按钮（GitHub API 被限流时自动回退读取 main 分支版本号，国内加 gh-proxy 镜像兜底）。
- README 顶部新增醒目提示：**用 v1.0.5 及更早版本出现「点安装没反应」的请升级**（旧版会把安装按钮静默禁用，且 `sites.conf` 解析有 bug）。

### 三、升级说明（给已经装过的朋友）

- 先完全退出旧版面板，**下载并解压覆盖本版安装包**（Windows 用 `Tesla-Mark-Panel-Windows-v1.0.7.zip`，macOS 用 `Tesla-Mark-Panel-Mac-v1.0.7.dmg`）。
- 车机端不需要重新做 U 盘触发；首次进「③ 应用与快捷开关」会自动更新车机脚本，保留你车上已有的自定义 `sites.conf`。
- 若你之前是 v1.0.4 及更早版本，**触发命令已更新**，请重新做一次 U 盘触发（`E:REMOVE_CMD=` 那条命令以面板当前显示的为准）。

### 下载

| 平台 | 文件 | 用法 |
| --- | --- | --- |
| **Windows 10 / 11（推荐）** | `Tesla-Mark-Panel-Windows-v1.0.7.zip` | 解压后双击 `Tesla-Mark-Panel\INSTALL-Windows.bat`，免装 Python / pip |
| **macOS** | `Tesla-Mark-Panel-Mac-v1.0.7.dmg` | 拖进「应用程序」或双击 `INSTALL-Mac.command` |

> 仅用于自有车辆与授权安全研究，请遵守当地法律法规。
