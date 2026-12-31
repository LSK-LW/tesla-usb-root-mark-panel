#!/usr/bin/env python3
"""为没有车机原生图标的模块生成统一风格的矢量图标，并注入 ui/index.html。"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "ui" / "index.html"

# id -> (短标, 渐变起色, 渐变终色, 矢量图形)
ICON_SPEC = {
    "ai.highbeam": ("HI", "#f59e0b", "#d97706", '<path d="M32 12l5 11h11l-9 7 3 11-10-7-10 7 3-11-9-7h11z" fill="#fff" opacity=".95"/>'),
    "ai.livecam": ("LC", "#06b6d4", "#0284c7", '<rect x="13" y="20" width="28" height="24" rx="5" fill="none" stroke="#fff" stroke-width="3"/><circle cx="27" cy="32" r="6" fill="#fff"/><path d="M41 27l8-5v20l-8-5z" fill="#fff"/>'),
    "ai.sentry": ("SE", "#8b5cf6", "#6366f1", '<path d="M32 12l16 6v14c0 11-7 18-16 21-9-3-16-10-16-21V18z" fill="none" stroke="#fff" stroke-width="3"/><path d="M24 32l6 6 11-12" fill="none" stroke="#fff" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>'),
    "sr.enhance": ("SR", "#10b981", "#059669", '<path d="M12 42l8-16 8 8 8-18 8 12 8-8" fill="none" stroke="#fff" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/><circle cx="36" cy="16" r="4" fill="#fff"/>'),
    "feat.autoshift": ("AS", "#3b82f6", "#1d4ed8", '<path d="M18 24h24m0 0l-6-6m6 6l-6 6M46 40H22m0 0l6-6m-6 6l6 6" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>'),
    "feat.fsdcontrol": ("FS", "#ef4444", "#b91c1c", '<circle cx="32" cy="32" r="14" fill="none" stroke="#fff" stroke-width="3"/><circle cx="32" cy="32" r="5" fill="#fff"/><path d="M32 11v6M32 47v6M11 32h6M47 32h6" stroke="#fff" stroke-width="3" stroke-linecap="round"/>'),
    "feat.summon": ("SM", "#f97316", "#ea580c", '<circle cx="32" cy="32" r="16" fill="none" stroke="#fff" stroke-width="3" stroke-dasharray="6 4"/><circle cx="32" cy="32" r="7" fill="#fff"/><path d="M32 8v8M32 48v8M8 32h8M48 32h8" stroke="#fff" stroke-width="2.5" stroke-linecap="round"/>'),
    "feat.theater": ("TH", "#ec4899", "#be185d", '<rect x="12" y="17" width="40" height="30" rx="5" fill="none" stroke="#fff" stroke-width="3"/><path d="M27 25l15 7-15 7z" fill="#fff"/>'),
    "feat.horn": ("HN", "#f43f5e", "#be123c", '<path d="M14 27h10l16-10v30L24 37H14z" fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round"/><path d="M46 24c4 3 4 13 0 16M50 19c7 6 7 20 0 26" fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round"/>'),
    "feat.livecam-car": ("CV", "#0891b2", "#0e7490", '<path d="M12 38h40l-4-11H17z" fill="none" stroke="#fff" stroke-width="3" stroke-linejoin="round"/><circle cx="21" cy="40" r="4" fill="#fff"/><circle cx="43" cy="40" r="4" fill="#fff"/><circle cx="32" cy="20" r="6" fill="#fff"/>'),
    "feat.sentry": ("SP", "#7c3aed", "#5b21b6", '<path d="M32 11l16 6v13c0 11-7 19-16 22-9-3-16-11-16-22V17z" fill="none" stroke="#fff" stroke-width="3"/><circle cx="32" cy="30" r="5" fill="#fff"/>'),
    "feat.lanesmooth": ("LN", "#14b8a6", "#0f766e", '<path d="M22 52L28 12M42 52L36 12" stroke="#fff" stroke-width="3.5" stroke-linecap="round" stroke-dasharray="7 5"/>'),
    "feat.mgr": ("MG", "#6366f1", "#4338ca", '<rect x="13" y="14" width="38" height="36" rx="5" fill="none" stroke="#fff" stroke-width="3"/><path d="M20 24h28M20 33h18M20 42h23" stroke="#fff" stroke-width="3" stroke-linecap="round"/>'),
    "feat.wifihotspot": ("WF", "#22c55e", "#15803d", '<path d="M14 26c10-9 26-9 36 0M20 34c7-6 17-6 24 0M26 42c4-3 8-3 12 0" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round"/><circle cx="32" cy="48" r="3" fill="#fff"/>'),
    "feat.usbroot": ("USB", "#64748b", "#334155", '<path d="M32 13v26M24 21l8-8 8 8M22 33h20l-4 16H26z" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'),
}


def svg_data_uri(label: str, c1: str, c2: str, glyph: str) -> str:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient></defs>'
        f'<rect width="64" height="64" rx="14" fill="url(#g)"/>'
        f'{glyph}'
        f'<text x="32" y="59" text-anchor="middle" font-family="Arial,sans-serif" font-size="9" '
        f'font-weight="700" fill="#ffffff" opacity=".85">{label}</text></svg>'
    )
    return "data:image/svg+xml;charset=utf-8," + urllib.parse.quote(svg, safe="")


def main() -> int:
    icons = {k: svg_data_uri(*v) for k, v in ICON_SPEC.items()}
    js = "const RS_FALLBACK_ICONS = " + json.dumps(icons, ensure_ascii=False, separators=(",", ":")) + ";\n"
    html = INDEX.read_text(encoding="utf-8")
    marker = "RS_APP_ITEMS.forEach((it) => {"
    if marker not in html:
        raise SystemExit("未找到注入点")
    html = re.sub(r"const RS_FALLBACK_ICONS = .*?;\n", "", html, count=1, flags=re.S)
    html = html.replace(marker, js + marker, 1)
    html = html.replace('it.icon = c ? c.icon : "";', 'it.icon = (c && c.icon) ? c.icon : (RS_FALLBACK_ICONS[it.id] || "");', 1)
    INDEX.write_text(html, encoding="utf-8")
    print(f"已注入 {len(icons)} 个矢量图标")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
