#!/bin/sh
# 在车机上编译「车辆模型」App 定制版：
# - 新增 App 内「特斯拉 Model Y / Model 3」车型选择栏（写入 state.json，重启 UI 不失效）
# - 原厂模型拆成「原厂 Tesla Model Y」「原厂 Tesla Model 3」两个选项
# - 保留 requires.cars「不适配」过滤，不可选就是不可选
# - 放行 ARC 10 离线包（arc3*/arcy*）自带的完整 Ego 资源
# 用法：sh /home/tesla/build-apviz-app.sh [toolchain.tar.gz]
set -eu
PATH=$PATH:/sbin:/usr/sbin:/usr/local/bin:/usr/bin:/bin; export PATH LC_ALL=C

R=/tmp/apviz-build/root
B=/tmp/apviz-build
TOOLCHAIN=${1:-/tmp/apviz-toolchain.tar.gz}
PATCH_DIR=/tmp/apviz-build/patch
MM_HOME=/home/thirdparty/apviz-models

# 1. 工具链（若 /tmp 被清空则重新解包）
if [ ! -x "$R/usr/bin/g++-13" ] && [ -f "$TOOLCHAIN" ]; then
  mkdir -p "$R"
  tar -xzf "$TOOLCHAIN" -C "$R"
fi
[ -x "$R/usr/bin/g++-13" ] || { echo "[apviz-build] 缺少编译工具链：$TOOLCHAIN" >&2; exit 1; }
export LD_LIBRARY_PATH="$R/usr/lib/x86_64-linux-gnu:$R/lib/x86_64-linux-gnu"
export PATH="$R/usr/bin:$PATH"

# 2. 上游源码（与当前车机版本一致 0.2.0）
mkdir -p "$B/src"
if [ ! -f "$B/src/MCU2-Model-Manager-main/CMakeLists.txt" ]; then
  curl -fsSL --max-time 120 https://codeload.github.com/DooperJ/MCU2-Model-Manager/tar.gz/refs/heads/main -o "$B/mcu2.tar.gz"
  tar -xzf "$B/mcu2.tar.gz" -C "$B/src" MCU2-Model-Manager-main/src MCU2-Model-Manager-main/CMakeLists.txt
fi
if [ ! -f "$B/src/MCU2-CarPlay-main/src/ui/canvas.cpp" ]; then
  curl -fsSL --max-time 120 https://codeload.github.com/DooperJ/MCU2-CarPlay/tar.gz/refs/heads/main -o "$B/carplay.tar.gz"
  tar -xzf "$B/carplay.tar.gz" -C "$B/src" MCU2-CarPlay-main/src/common MCU2-CarPlay-main/src/ui MCU2-CarPlay-main/src/video
fi

# 3. 覆盖定制源码（来自本地软件 apviz-app-patch/）
for f in page.h page.cpp manager.h manager.cpp main.cpp; do
  [ -f "$PATCH_DIR/$f" ] || { echo "[apviz-build] 缺少补丁文件：$PATCH_DIR/$f" >&2; exit 1; }
  cp -f "$PATCH_DIR/$f" "$B/src/MCU2-Model-Manager-main/src/$f"
done

MM="$B/src/MCU2-Model-Manager-main"
CP="$B/src/MCU2-CarPlay-main"
INC="-I$MM/src -I$CP -I$R/usr/include -I$R/usr/include/freetype2"
SRC="$MM/src/util.cpp $MM/src/zip.cpp $MM/src/source.cpp $MM/src/car.cpp $MM/src/manager.cpp $MM/src/picture.cpp $MM/src/page.cpp \
     $CP/src/common/log.cpp $CP/src/ui/canvas.cpp $MM/src/main.cpp $MM/src/window.cpp $CP/src/video/gl_program.cpp"
echo "[apviz-build] 编译中…"
g++-13 -std=c++17 -O2 -pthread -Wall -Wextra \
  --sysroot="$R" -B"$R/usr/lib/gcc/x86_64-linux-gnu/13" -B"$R/usr/lib/x86_64-linux-gnu" \
  $INC -L"$R/usr/lib/x86_64-linux-gnu" \
  -o "$B/apviz-modelsd" $SRC \
  -lfreetype -ljpeg -lz -lX11 -lEGL -lGLESv2

echo "[apviz-build] 链接检查："
ldd "$B/apviz-modelsd" | grep "not found" && { echo "[apviz-build] 缺少运行库" >&2; exit 1; } || true
ls -lh "$B/apviz-modelsd"

# 4. 替换车机二进制（保留备份）并重启
[ -f "$MM_HOME/bin/apviz-modelsd.bak-before-car-select" ] || \
  cp -a "$MM_HOME/bin/apviz-modelsd" "$MM_HOME/bin/apviz-modelsd.bak-before-car-select"
cp -f "$B/apviz-modelsd" "$MM_HOME/bin/apviz-modelsd"
chmod 755 "$MM_HOME/bin/apviz-modelsd"
sh "$MM_HOME/scripts/start.sh"
sleep 3
echo "[apviz-build] 完成：$(pgrep -x apviz-modelsd | head -1)"
tail -6 /run/thirdparty/apviz-models/log
