"""把一批 SVG 文件转成原生可编辑 pptx（封装 vendored ppt-master svg_to_pptx）。"""
from __future__ import annotations
import sys
from pathlib import Path

_VENDOR = Path(__file__).resolve().parent.parent / "vendor"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402


def svgs_to_pptx(svg_paths, out_path) -> None:
    paths = [Path(p) for p in svg_paths]
    create_pptx_with_native_svg(
        paths, Path(out_path),
        use_native_shapes=True,
        use_compat_mode=False,
        enable_notes=False,
        transition=None,
        verbose=False,
    )
