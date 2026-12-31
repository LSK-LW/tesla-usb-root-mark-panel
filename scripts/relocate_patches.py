#!/usr/bin/env python3
"""
跨固件补丁偏移重定位器。

为什么需要它：
  车机 ELF（libQtCarGUI / libQtCarVAPI / libQtCarUtils / QtCarServer）的字节偏移
  随固件版本变化。patches/sites.conf 里的偏移是针对 INFOZ 2026.26.200.11 逐点校验过的；
  换固件后必须按「原厂指令字节序列」重新定位，绝不能盲刷偏移，否则会改坏系统库。

用法（在 Mac / Windows 上，已取得目标车机的原厂 ELF 副本后）：
  python3 scripts/relocate_patches.py --bins /path/to/stock_bins --out /path/to/sites.conf

--bins 目录需要放目标车机的原厂未打补丁文件：
  libQtCarGUI.so.1.0.0 / libQtCarVAPI.so.1.0.0 / libQtCarUtils.so.1.0.0 / QtCarServer
获取方式（车机 SSH）：
  scp root@<车机IP>:/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0 ./stock_bins/
  （务必在「未刷任何补丁」的原厂状态拉取，或先卸载全部 bind 挂载再拉取）

输出：新的 sites.conf，直接覆盖车机 /var/car-menu/mark-apps-bundle/sites.conf 即可。
"""
from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONF = ROOT / "patches" / "sites.conf"
KEYS = [
    "SUMMON_SITES", "AUTOSHIFT_SITES", "LIVECAM_GUI_SITES",
    "LIVECAM_SRV_SITES", "THEATER_SITES", "HORN_SITES", "FSDCONTROL_SITES",
]
VAR_FILES = {
    "$CG": "libQtCarGUI.so.1.0.0",
    "$CV": "libQtCarVAPI.so.1.0.0",
    "$CU": "libQtCarUtils.so.1.0.0",
    "$CS": "QtCarServer",
}
# 原厂字节只有 5~6 字节（函数序言）时，全文件里会出现大量相同序列，纯字节定位不可信；
# 这些功能点改为「按符号表定位函数入口」，再用该固件的真实字节作为新的原厂串。
SYMBOL_SITES = {
    "LIVECAM_GUI_SITES": [
        "hasMobileDashcamViewer",
        "mobileDashcamViewerEnabled",
        "hasWebcamFeature",
        "hasWebcamLocale",
    ],
    "LIVECAM_SRV_SITES": [
        "hasMobileDashcamViewer",
        "mobileDashcamViewerEnabled",
        "hasWebcamFeature",
        "hasWebcamLocale",
    ],
}


class ElfIndex:
    """极简 ELF64 符号表索引：只做「符号名 -> 函数文件偏移」。"""

    def __init__(self, data: bytes):
        import struct as _s
        self.d = data
        if data[:4] != b"\x7fELF" or data[4] != 2:
            raise RuntimeError("不是 ELF64 文件")
        (self.e_phoff, self.e_shoff) = (_s.unpack_from("<Q", data, 32)[0],
                                        _s.unpack_from("<Q", data, 40)[0])
        self.e_phentsize, self.e_phnum = _s.unpack_from("<HH", data, 54)
        self.e_shentsize, self.e_shnum, self.e_shstrndx = _s.unpack_from("<HHH", data, 58)
        self.ph = []
        for i in range(self.e_phnum):
            o = self.e_phoff + i * self.e_phentsize
            p_type, _fl, p_off, p_va, p_fsz, _msz, _al = _s.unpack_from("<IIQQQQQ", data, o)
            self.ph.append((p_type, p_off, p_va, p_fsz))
        self.sh = []
        for i in range(self.e_shnum):
            o = self.e_shoff + i * self.e_shentsize
            (_n, typ, _f, _a, off, size, link, _i, _al, _es) = _s.unpack_from("<IIQQQQIIQQ", data, o)
            self.sh.append((typ, off, size, link))

    def _v2o(self, va: int):
        for t, off, pva, fsz in self.ph:
            if t == 1 and pva <= va < pva + fsz:
                return off + (va - pva)
        return None

    def _cstr(self, off: int) -> str:
        e = self.d.find(b"\x00", off)
        return self.d[off:e].decode("utf-8", "replace")

    def find(self, needle: str):
        import struct as _s
        hits = []
        for typ, off, size, link in self.sh:
            if typ not in (2, 11) or not size:
                continue
            str_off = self.sh[link][1]
            for i in range(size // 24):
                o = off + i * 24
                st_name, _info, _other, st_shndx, st_value, st_size = _s.unpack_from("<IBBHQQ", self.d, o)
                if not st_name or not st_value or not st_size or st_shndx == 0:
                    continue
                name = self._cstr(str_off + st_name)
                if needle not in name:
                    continue
                fo = self._v2o(st_value)
                if fo is not None:
                    hits.append((name, fo, st_size))
        return hits



def parse_conf(path: Path) -> dict[str, list[tuple[str, int, int, str, str]]]:
    data = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z_]+)=\"(.*)\"$", line.strip())
        if not m or m.group(1) not in KEYS:
            continue
        toks = m.group(2).split()
        sites = []
        for i in range(0, len(toks), 5):
            f, off, ln, orig, patched = toks[i:i + 5]
            sites.append((f, int(off), int(ln), orig.lower(), patched.lower()))
        data[m.group(1)] = sites
    return data


def resolve(blob: bytes, off: int, orig: bytes, label: str) -> int:
    """优先验证原偏移；不符时先小窗口搜索，再全文件唯一定位。"""
    if blob[off:off + len(orig)] == orig:
        return off
    window = 256 * 1024
    lo, hi = max(0, off - window), min(len(blob), off + window + len(orig))
    idx = blob.find(orig, lo, hi)
    if idx >= 0 and blob.find(orig, idx + 1, hi) < 0:
        return idx
    first = blob.find(orig)
    if first < 0:
        raise RuntimeError(f"{label}: 原厂字节 {orig.hex()} 在目标文件中不存在，该补丁不适用此固件")
    if blob.find(orig, first + 1) != -1:
        raise RuntimeError(f"{label}: 原厂字节 {orig.hex()} 在目标文件出现多次，无法唯一定位，需人工核对符号")
    return first


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bins", required=True, help="目标车机原厂 ELF 所在目录")
    ap.add_argument("--conf", default=str(DEFAULT_CONF), help="基线 sites.conf")
    ap.add_argument("--out", required=True, help="输出 sites.conf")
    ap.add_argument("--tolerant", action="store_true",
                    help="某个功能在当前固件找不到唯一字节时跳过该功能，其余继续生成")
    args = ap.parse_args()

    bindir = Path(args.bins)
    conf = parse_conf(Path(args.conf))
    blobs: dict[str, bytes] = {}
    for var, fname in VAR_FILES.items():
        p = bindir / fname
        if p.exists():
            blobs[var] = p.read_bytes()
            blobs[fname] = blobs[var]

    out_lines = [
        "# 由 relocate_patches.py 按目标车机原厂字节自动重定位生成",
        "# 每行五列：目标副本文件 文件偏移 长度 原厂十六进制 补丁十六进制",
    ]
    total = 0
    skipped: list[str] = []
    elf_cache: dict[int, ElfIndex] = {}

    def sym_off(blob: bytes, sym: str, orig: bytes):
        """按符号名定位函数入口；返回 (偏移, 该固件真实字节) 或 None。"""
        idx = elf_cache.get(id(blob))
        if idx is None:
            try:
                idx = ElfIndex(blob)
            except RuntimeError:
                return None
            elf_cache[id(blob)] = idx
        best = None
        for _name, fo, _sz in idx.find(sym):
            cand = blob[fo:fo + len(orig)]
            if len(cand) < len(orig):
                continue
            score = 0
            for a, b in zip(cand, orig):
                if a != b:
                    break
                score += 1
            if score >= 3 and (best is None or score > best[0]):
                best = (score, fo, cand)
        if best is None:
            return None
        return best[1], best[2]

    for key in KEYS:
        sites = conf.get(key, [])
        sym_names = SYMBOL_SITES.get(key, [])
        new_tokens = []
        try:
            for si, (f, off, ln, orig_hex, patched_hex) in enumerate(sites):
                var = f if f in VAR_FILES else None
                fname = VAR_FILES.get(var, Path(f).name)
                blob = blobs.get(var) or blobs.get(fname)
                if blob is None:
                    raise RuntimeError(f"缺少目标原厂文件 {fname}（放到 {bindir} 下）")
                orig = bytes.fromhex(orig_hex)
                if len(orig) != ln:
                    raise RuntimeError(f"{key} @ {f}:{off} 长度声明与字节不符")
                if bytes.fromhex(patched_hex)[:ln] == orig:
                    raise RuntimeError(f"{key} @ {f}:{off} 补丁字节与原厂字节相同，配置有误")
                new_off = None
                out_orig_hex = orig_hex
                if si < len(sym_names):
                    got = sym_off(blob, sym_names[si], orig)
                    if got:
                        new_off, real = got
                        # 序言里可能含随版式变化的 rip 位移，必须用本固件真实字节
                        out_orig_hex = real.hex()
                if new_off is None:
                    new_off = resolve(blob, off, orig, f"{key} @ {f}")
                new_tokens += [f, str(new_off), str(ln), out_orig_hex, patched_hex]
                total += 1
                if new_off != off or out_orig_hex != orig_hex:
                    note = "" if out_orig_hex == orig_hex else " (原厂字节按本固件更新)"
                    print(f"  {key:20} {fname}:{off} -> {new_off}{note}")
        except RuntimeError as exc:
            if not args.tolerant:
                raise
            print(f"  [跳过] {key}: {exc}")
            skipped.append(key)
            new_tokens = []
        out_lines.append(f'{key}="{" ".join(new_tokens)}"')

    out = Path(args.out)
    out.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"完成：{total} 处补丁点已按目标固件校验/重定位 -> {out}")
    if skipped:
        print("SKIPPED=" + ",".join(skipped))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
