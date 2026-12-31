# 修改说明（基于 v1.0.5，适配车机固件 2026.26.300.12）

本仓库是 [Tesla USB Root · Mark 面板](https://github.com/981773252/tesla-usb-root-mark-panel) 的社区修改版，
在原版 v1.0.5 基础上修了「实时摄像头补丁写不进去 / 写进去也假成功 / 重启后被还原」这条链路。
原版许可证与署名保持不变（见 `LICENSE`）。

## 1. 实时摄像头补丁偏移改为按符号定位

- `scripts/relocate_patches.py`：新增 ELF64 符号表解析（`ElfIndex`）与 `SYMBOL_SITES` 表，用
  `VehicleUtils::hasMobileDashcamViewer / mobileDashcamViewerEnabled / hasWebcamFeature / hasWebcamLocale`
  等符号名反查 8 处补丁点（GUI 4 处 + QtCarServer 4 处），不再只依赖硬编码偏移。
- 新增本固件补丁表（`sites.conf`，对应 `/var/car-menu/sites-fw.version` = `2026.26.300.12`）。

## 2. `mark-apps.sh` 不再「假成功」

- `putb()` 去掉 `2>/dev/null`，写入失败会报错，不再静默通过。
- 新增 `srv_quiesce()` / `srv_resume()`：写 `QtCarServer.patch` 前先 `sv down qtcar-carserver`，写完 `sv up`，
  避开进程正在映射该文件导致的 `dd: Text file busy`。
- `apply_sites` 写入后逐点回读校验，字节不符即报错，不再「全部成功」。
- livecam 数据值补写改为「五个键全部为 true 才结束」。原来是只要 `GUI_mobileCameraAccessEnabled=true`
  就 `break`，导致 `FEATURE_CamViewerServiceEnabled` / `GUI_CamViewerServiceEnabled` 长期为 false，
  App 里看不到实时摄像头入口。

## 3. 一键恢复会连实况配置一起恢复

- `rootssh/fixip.template.sh` 的 `AUTORESTORE_EOF` 内新增 livecam 补写块：车机存在
  `/var/car-menu/feature-state/livecam-car.on` 时，恢复后重写五个数据值、拉起 `hermes-livestream`、
  最多重试 6 轮，以 `GUI_CamViewerServiceEnabled=true` 作为成功判据。

## 4. 面板端（Windows）修复

- `app.py`：前端 `rsKitCheck()` 走 `POST`，补齐 POST 路由，修掉「车机端检查失败：not found」。
- `rootssh_kit.py`：
  - 下发到车机的脚本一律以 **LF** 写出（busybox ash 会把 CRLF 的 `\r` 当成命令的一部分，整份脚本解析失败）。
  - 触发命令支持极简信标，不依赖 `curl -G / --data-urlencode`。
  - ssh 子进程 stdin 统一接 `DEVNULL`，修「ssh 无响应 / 隧道未连通」。
  - 新增 `tunnel_up()`：经 2200 做一次真实 SSH 认证 + echo 探活（带缓存），不再只看端口能连。
  - 新增 `_cached_nics / _cached_deps / _warm_caches`，避免界面轮询时卡住。

## 5. 仓库卫生

- `.gitignore` 增加 `runtime/`、`dist/`、`*.bak*`、`*.log`。
- `scripts/publish_github.py` 的跳过列表同步加上 `runtime`、`*.bak*`、`*.log`，
  避免把本地 Python 运行时（约 34 MB）和密钥目录 `rootssh_runtime/`（`id_tesla`、`id_rev`、`host_rev_key`、
  `fixip_token`）上传到仓库。

## 已知限制

- 补丁偏移只对本仓库验证过的固件有效；其他固件请先用 `scripts/relocate_patches.py` 按原厂
  `libQtCarGUI.so` / `QtCarServer` 重新定位，再逐项安装。
- 车机 UI 重启会把 `GUI_sentryModeState` 从 `Idle` 打回 `Off`，需要重新置为非 `Off`。
- 中国区 App 显示实时画面还受 App 侧 `isCNUser` 门控，只改车机不够。
