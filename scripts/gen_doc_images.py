#!/usr/bin/env python3
"""生成 README 直接内嵌的图文讲解图片（深色科技风，GitHub 深浅色模式均清晰）。"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "docs"
OUT.mkdir(parents=True, exist_ok=True)

FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_BOLD = "/System/Library/Fonts/STHeiti Medium.ttc"
BG = (13, 17, 23)
CARD = (22, 27, 34)
CARD2 = (28, 35, 45)
LINE = (48, 54, 61)
TEXT = (230, 237, 243)
MUTED = (139, 148, 158)
CYAN = (56, 189, 248)
GREEN = (52, 211, 153)
AMBER = (245, 158, 11)
RED = (248, 113, 113)
PURPLE = (167, 139, 250)
W = 1200


def f(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT, size)


def text(d, xy, s, size=18, color=TEXT, bold=False, anchor=None):
    d.text(xy, s, font=f(size, bold), fill=color, anchor=anchor)


def wrap(d, s, font, max_w):
    lines, cur = [], ""
    for ch in s:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if d.textlength(cur + ch, font=font) > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def paragraph(d, xy, s, size=17, color=MUTED, max_w=500, line_h=26):
    font = f(size)
    x, y = xy
    for line in wrap(d, s, font, max_w):
        d.text((x, y), line, font=font, fill=color)
        y += line_h
    return y


def canvas(height, title, subtitle, num):
    im = Image.new("RGB", (W, height), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 5], fill=CYAN)
    d.rounded_rectangle([40, 30, 92, 82], radius=14, fill=(20, 60, 88), outline=CYAN, width=2)
    text(d, (66, 56), num, 24, CYAN, True, "mm")
    text(d, (112, 32), title, 30, TEXT, True)
    text(d, (112, 72), subtitle, 16, MUTED)
    d.line([40, 108, W - 40, 108], fill=LINE, width=1)
    return im, d


def card(d, box, accent=CYAN):
    d.rounded_rectangle(box, radius=16, fill=CARD, outline=LINE, width=2)
    d.rounded_rectangle([box[0], box[1], box[0] + 6, box[3]], radius=3, fill=accent)


def arrow(d, x1, y, x2, color=CYAN):
    d.line([x1, y, x2 - 12, y], fill=color, width=3)
    d.polygon([(x2, y), (x2 - 14, y - 8), (x2 - 14, y + 8)], fill=color)


def save(im, name):
    p = OUT / name
    im.save(p, "PNG", optimize=True)
    print(f"  {p.name}  {im.size}  {p.stat().st_size // 1024}KB")


# ---------- 01 一键安装 ----------
def make_01():
    im, d = canvas(560, "一键安装成桌面应用", "Windows / macOS 双平台，下载后双击即可，无需命令行", "01")
    cols = [
        (40, "Windows 10 / 11", GREEN, [
            "① 下载 Windows-NoPython.zip（约 11 MB）",
            "② 解压后双击 INSTALL-Windows.bat",
            "③ 自动安装到 %LOCALAPPDATA%\\Tesla-Mark-Panel",
            "④ 桌面 / 开始菜单出现「Tesla Mark Panel」图标",
            "⑤ 以后双击图标 → 自动开浏览器进面板",
        ], "已内置官方 Python 3.12.9，干净电脑零依赖"),
        (620, "macOS", CYAN, [
            "① 下载 Tesla-Mark-Panel-Mac.dmg（约 0.9 MB）",
            "② 打开镜像，把 Tesla Mark Panel.app 拖入「应用程序」",
            "③ 首次：访达中右键应用 → 打开 → 打开",
            "④ 双击 .app 自动启动本地服务并打开浏览器",
            "⑤ 关闭浏览器标签即可退出",
        ], "真正的 .app，需要系统 Python 3.9+"),
    ]
    for x, title, ac, steps, foot in cols:
        card(d, (x, 130, x + 540, 520), ac)
        text(d, (x + 26, 150), title, 22, ac, True)
        y = 196
        for s in steps:
            for line in wrap(d, s, f(16), 480):
                text(d, (x + 26, y), line, 16, TEXT)
                y += 25
            y += 10
        d.line([x + 26, 452, x + 514, 452], fill=LINE, width=1)
        paragraph(d, (x + 26, 466), foot, 15, MUTED, 480, 22)
    save(im, "01-one-click-install.png")


# ---------- 02 U盘布局 ----------
def make_02():
    im, d = canvas(560, "U 盘 MBR 布局与 N-2 扇区", "制作前务必备份 U 盘数据；面板自动备份原始 N-2 扇区，随时一键恢复", "02")
    card(d, (40, 130, 1160, 400), CYAN)
    text(d, (68, 150), "8GB 以上外置 U 盘（512B 逻辑扇区 / MBR 分区表）", 19, TEXT, True)
    x, y, h = 68, 200, 96
    segs = [
        (200, "MBR 引导区", "512 B", (30, 64, 92), CYAN),
        (320, "FAT32 分区 TESLA", "4096 MB（放 U 盘 Root 文件）", (22, 78, 62), GREEN),
        (260, "尾部未分配空间", "剩余容量，供车机挂载使用", (48, 44, 30), AMBER),
        (160, "N-2 扇区", "512 B 负载标记", (84, 38, 44), RED),
    ]
    for w, name, desc, fill, ac in segs:
        d.rounded_rectangle([x, y, x + w - 6, y + h], radius=10, fill=fill, outline=ac, width=2)
        text(d, (x + 10, y + 18), name, 16, TEXT, True)
        for line in wrap(d, desc, f(12), w - 24):
            text(d, (x + 10, y + 46), line, 12, MUTED)
            break
        x += w
    text(d, (68, 320), "写入流程：预检外设/扇区/布局 → 备份原 N-2 扇区 → 写入 512B 负载 → 逐字节回读校验（SHA-256）", 16, TEXT)
    text(d, (68, 352), "若布局是 GPT 或尾部无空闲：AI 刷机助手可在二次确认后只对该外置 U 盘重建 MBR + 4G FAT32，再自动重刷。", 15, MUTED)
    card(d, (40, 420, 1160, 530), GREEN)
    text(d, (68, 440), "插拔触发", 19, GREEN, True)
    paragraph(d, (68, 472), "U 盘插入车机手套箱 USB 口 → 中控出现 U 盘图标后拔插一次 → 车机端 revwatch.sh 启动并反连电脑 2222 端口。请保持在 P 挡。", 16, TEXT, 1040, 24)
    save(im, "02-usb-mbr-layout.png")


# ---------- 03 SSH 隧道 ----------
def make_03():
    im, d = canvas(460, "驻车插拔 → 反连 SSH 隧道", "车机主动连电脑，无需知道车机 IP；隧道建立后网页即可直接管理车机", "03")
    boxes = [
        (40, "电脑（本地网页控制台）", CYAN, ["127.0.0.1:8686 面板", "监听反连 2222", "本地转发 2200 → 车机 SSH"]),
        (440, "手机 / 家用 Wi-Fi", GREEN, ["车机与电脑同一网络", "IP 变化只需重新点启动", "不经过任何第三方服务器"]),
        (840, "车机（4.0 车机实测）", PURPLE, ["手套箱 USB 插 U 盘", "revwatch.sh 反连 2222", "mark-apps.sh 执行装/删"]),
    ]
    for x, title, ac, lines in boxes:
        card(d, (x, 140, x + 320, 340), ac)
        text(d, (x + 22, 165), title, 19, ac, True)
        y = 214
        for s in lines:
            text(d, (x + 22, y), "• " + s, 15, TEXT)
            y += 34
    arrow(d, 368, 240, 432, GREEN)
    arrow(d, 768, 240, 832, PURPLE)
    card(d, (40, 365, 1160, 430), AMBER)
    text(d, (66, 385), "网页端「① U 盘 / SSH 通道」→ 启动 SSH 隧道 → 显示「已连接」→ 切到「③ 车机 Root SSH」即可读写开关、安装/删除应用与补丁。", 16, TEXT)
    save(im, "03-ssh-tunnel.png")


# ---------- 04 补丁闭环 ----------
def make_04():
    im, d = canvas(540, "网页开关 = 真实安装 / 回退闭环", "每一个开关都对应明确补丁字节表或 PlaidBox 流程，状态按车机实际字节回读判定", "04")
    steps = [
        ("① 点击开启/删除", "网页发指令到车机\nmark-apps.sh feature <ID> on/off", CYAN),
        ("② 全量字节预检", "逐点校验原厂字节\n任一不符整组取消，绝不半刷", AMBER),
        ("③ 写入 / 挂载", "绑定挂载 / PlaidBox 侧载\n同步可见层图标并 reload-ui", GREEN),
        ("④ 回读校验", "按实际字节与应用注册\n判定真实状态，回显网页", PURPLE),
    ]
    x = 40
    for i, (title, desc, ac) in enumerate(steps):
        card(d, (x, 140, x + 258, 360), ac)
        text(d, (x + 20, 165), title, 18, ac, True)
        paragraph(d, (x + 20, 212), desc, 15, TEXT, 220, 26)
        text(d, (x + 20, 320), "幂等 · 不重复重启", 13, MUTED)
        if i < 3:
            arrow(d, x + 262, 250, x + 296, ac)
        x += 300
    card(d, (40, 390, 1160, 505), RED)
    text(d, (66, 410), "安全边界", 19, RED, True)
    paragraph(d, (66, 444), "FSD 控制权补丁默认保持原厂（按作者要求已回退）；feat.usbroot 是基础通道不可删除；所有安装/删除前自动保留原厂文件与扇区备份，重启后 autorestore.sh 按已删除标记恢复。", 15, TEXT, 1060, 24)
    save(im, "04-patch-loop.png")


# ---------- 05 跨固件与 AI ----------
def make_05():
    im, d = canvas(520, "发给别人：跨固件重定位 + AI 刷机兜底", "不绑定某一台车、不照搬偏移；不同固件先按原厂字节定位，刷不进去交给 AI 自动诊断", "05")
    card(d, (40, 130, 590, 480), CYAN)
    text(d, (66, 152), "A · 跨固件字节重定位", 21, CYAN, True)
    y = 200
    for s in [
        "1. 先把车机恢复到未刷本面板补丁状态",
        "2. scp 拉取 4 个原厂 ELF 到 stock_bins/",
        "3. python3 scripts/relocate_patches.py \\",
        "      --bins stock_bins --out my-sites.conf",
        "4. 覆盖车机 /var/car-menu/mark-apps-bundle/sites.conf",
        "5. 网页逐项安装；字节不唯一/不存在直接拒绝",
    ]:
        text(d, (66, y), s, 15, TEXT)
        y += 38
    card(d, (620, 130, 1160, 480), GREEN)
    text(d, (646, 152), "B · U 盘刷不进去 → AI 帮我刷", 21, GREEN, True)
    y = 200
    for s in [
        "1. 面板「AI 帮我刷」自动诊断权限 / USB 外设",
        "   512B 扇区 / MBR / 尾部空闲 / 卷占用 / 备份",
        "2. 卷被占用 → 自动卸载并重试写入",
        "3. 布局不对 → 二次确认后只重建外置 U 盘",
        "   特权脚本独立复核非系统盘 / USB 总线 / ≤512GB",
        "4. 仍失败 → 一键复制诊断报告发给 AI 继续分析",
    ]:
        text(d, (646, y), s, 15, TEXT)
        y += 38
    save(im, "05-relocate-ai.png")


# ---------- 06 应用与功能图文卡片 ----------
APPS = [
    ("自动换挡", "autoshift", "GUI+VAPI 4 处补丁", GREEN),
    ("智能召唤", "summon", "召唤距离 1000m", CYAN),
    ("行车观影", "theater", "GUI 12 处逐点补丁", PURPLE),
    ("实时摄像头", "livecam-car", "GUI+QtCarServer 8 处", AMBER),
    ("哨兵模式", "sentry", "默认开启+远景录像", RED),
    ("SR 显示增强", "lanesmooth", "车道平滑绑定挂载", CYAN),
    ("WiFi 热点", "wifihotspot", "PlaidBox L4 侧载", GREEN),
    ("车辆模型管理", "mgr", "模型注册与图标清理", PURPLE),
    ("应用商店 Box", "appstore.hub", "29941 可见层同步", AMBER),
    ("FSD 控制权", "fsdcontrol", "默认回退原厂", MUTED),
]


def make_06():
    rows = (len(APPS) + 4) // 5
    h = 220 + rows * 130
    im, d = canvas(h, "应用与功能仓库图文总览", "面板「③ 车机 Root SSH → 应用与快捷开关」中每个模块都有独立图标卡片，点一下即安装 / 删除", "06")
    cw, ch, gx, gy = 210, 108, 18, 14
    start_x, start_y = 40, 135
    for i, (name, fid, desc, ac) in enumerate(APPS):
        r, c = divmod(i, 5)
        x = start_x + c * (cw + gx)
        y = start_y + r * (ch + gy)
        d.rounded_rectangle([x, y, x + cw, y + ch], radius=14, fill=CARD, outline=LINE, width=2)
        d.rounded_rectangle([x + 14, y + 14, x + 62, y + 62], radius=12, fill=ac)
        text(d, (x + 38, y + 38), name[0], 24, BG, True, "mm")
        text(d, (x + 74, y + 18), name, 17, TEXT, True)
        text(d, (x + 74, y + 45), fid, 12, ac)
        text(d, (x + 14, y + 76), desc, 13, MUTED)
    save(im, "06-apps-features.png")


# ---------- 07 面板导览 ----------
def make_07():
    im, d = canvas(560, "面板功能导览与赞赏码位置", "打开面板后顶部有 4 个标签，右侧有赞赏支持卡片；首页即可查看图文讲解与 AI 刷机", "07")
    card(d, (40, 130, 760, 520), CYAN)
    text(d, (66, 150), "浏览器打开 http://127.0.0.1:8686/", 19, CYAN, True)
    tabs = [
        ("① U 盘 Root 写入", "制作 U 盘 / AI 帮我刷 / 备份与恢复", CYAN),
        ("② 车机 Tailscale 入口", "生成一键命令与离线包", GREEN),
        ("③ 车机 Root SSH", "通道 · 配置开关 · 应用图文卡片 · 命令 · 文件", PURPLE),
        ("④ 图文教程 / AI 刷机", "5 张流程示意图 + 自动诊断修复", AMBER),
    ]
    y = 200
    for name, desc, ac in tabs:
        d.rounded_rectangle([66, y, 734, y + 62], radius=10, fill=CARD2, outline=ac, width=2)
        text(d, (84, y + 10), name, 17, ac, True)
        text(d, (84, y + 36), desc, 13, MUTED)
        y += 74
    card(d, (790, 130, 1160, 520), RED)
    text(d, (816, 150), "赞赏支持开源", 19, RED, True)
    try:
        qr = Image.open(ROOT / "assets" / "sponsor-qr.jpg").convert("RGB")
        qr.thumbnail((220, 240), Image.LANCZOS)
        im.paste(qr, (816 + (320 - qr.width) // 2, 195))
    except Exception as exc:
        text(d, (816, 220), "assets/sponsor-qr.jpg", 16, MUTED)
        print("qr skip:", exc)
    text(d, (975, 462), "备注：赞助token持久更新开源", 13, TEXT, False, "mm")
    text(d, (975, 490), "顶栏「❤ 赞赏支持」可放大", 12, MUTED, False, "mm")
    save(im, "07-panel-overview.png")


if __name__ == "__main__":
    make_01()
    make_02()
    make_03()
    make_04()
    make_05()
    make_06()
    make_07()
    print("done")
