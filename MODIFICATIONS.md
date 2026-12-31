# 修改说明（合并原版 v1.0.9 + 本仓库修复，车机固件 2026.26.300.12）

本仓库是 [Tesla USB Root · Mark 面板](https://github.com/981773252/tesla-usb-root-mark-panel) 的社区修改版。
以原版 **v1.0.9** 为底座（含 v1.0.6 应用商店按钮修复、v1.0.7 检查更新、v1.0.8 车型同步、v1.0.9 ARC 10 V2 车辆模型），
在其上保留本仓库针对「实时摄像头补丁写不进去 / 写进去也假成功 / 重启后被还原」这条链路的修复。
原版许可证与署名保持不变（见 `LICENSE`）。

## 0. 与原版 v1.0.9 的差异（仅 8 个文件）

| 文件 | 差异 |
| --- | --- |
| `patches/sites.conf` | **默认表换成 2026.26.300.12 实车验证偏移**（原版仍是 200.11 的旧偏移） |
| `scripts/relocate_patches.py` | 新增 ELF64 符号表定位（原版仍是硬编码偏移） |
| `scripts/mark-apps.sh` | `putb` 不吞错、`srv_quiesce`、回读校验、livecam 五键判定、补回 `;;` |
| `rootssh/fixip.template.sh` | 恢复块补写实时摄像头五键并拉起 `hermes-livestream` |
| `rootssh_kit.py` | LF 强制写出、极简信标、stdin 接 `DEVNULL`、`tunnel_up()` 真实探活、缓存 |
| `rootssh_ops.py` | 安装 PlaidBox 后不再传 `--no-reload`（与 v1.0.6 行为一致） |
| `app.py` | 补 `/api/rootssh/car-kit/state` 的 POST 路由 |
| `ui/index.html` | 隧道状态不用过期快照拦按钮、全局轮询、恢复状态检查按钮 |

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

## 已知限制

- 补丁偏移只对生成时用的固件有效。换固件（含从 300.12 回退到 200.11）必须重新跑
  `relocate_patches.py` 或点「适配当前固件」，不要沿用仓库默认表。
- 300.12 下自动换挡 / 行车观影 / 行车喇叭 / FSD 控制四组暂未定位（原厂字节不唯一），
  需要人工核对符号后才能补齐。
- 车机 UI 重启会把 `GUI_sentryModeState` 从 `Idle` 打回 `Off`，需要重新置为非 `Off`。
- 中国区 App 显示实时画面还受 App 侧 `isCNUser` 门控，只改车机不够。
