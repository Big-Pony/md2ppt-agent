"""A4 校验门：合法性/禁用特性/转换器接受 + 确定性兜底 SVG。"""
from __future__ import annotations
import re, os, tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from . import convert  # noqa: F401  导入即把 vendored svg_to_pptx 加进 sys.path
from svg_to_pptx import convert_svg_to_slide_shapes  # noqa: E402

_FORBIDDEN = re.compile(r"(<\s*foreignObject)|(<\s*mask\b)|skewX|skewY|gradientTransform", re.I)


def is_well_formed(svg: str) -> bool:
    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        return False
    return root.tag.rsplit("}", 1)[-1] == "svg"


def has_forbidden(svg: str) -> bool:
    return bool(_FORBIDDEN.search(svg))


def converter_accepts(svg: str) -> bool:
    p = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".svg", delete=False, encoding="utf-8") as f:
            f.write(svg); p = f.name
        convert_svg_to_slide_shapes(Path(p))
        return True
    except Exception:
        return False
    finally:
        if p and os.path.exists(p):
            os.unlink(p)


def validate(svg: str) -> tuple[bool, str]:
    if not is_well_formed(svg):
        return False, "非合法SVG"
    if has_forbidden(svg):
        return False, "含禁用特性(mask/foreignObject/skew/gradientTransform)"
    if not converter_accepts(svg):
        return False, "转换器拒绝"
    return True, "ok"


def _esc(x) -> str:
    return str("" if x is None else x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fallback_svg(title: str, bullets: list[str]) -> str:
    parts = [f'<text x="80" y="92" font-family="Microsoft YaHei" font-size="34" '
             f'font-weight="700" fill="#0F172A">{_esc(title) or "本页"}</text>']
    y = 180
    for b in (bullets or ["（内容待补充）"])[:8]:
        parts.append(f'<circle cx="86" cy="{y-6}" r="5" fill="#2563EB"/>')
        parts.append(f'<text x="104" y="{y}" font-family="Microsoft YaHei" font-size="22" '
                     f'fill="#334155">{_esc(str(b)[:40])}</text>')
        y += 46
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" width="1280" height="720">'
            f'<rect width="1280" height="720" fill="#FFFFFF"/>{"".join(parts)}</svg>')
