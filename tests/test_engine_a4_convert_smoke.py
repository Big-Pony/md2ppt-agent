import sys
from pathlib import Path

VENDOR = Path(__file__).resolve().parent.parent / "vendor"
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))


def test_create_pptx_with_native_svg_smoke(tmp_path):
    from svg_to_pptx import create_pptx_with_native_svg
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
        'width="1280" height="720"><rect width="1280" height="720" fill="#fff"/>'
        '<text x="80" y="100" font-family="Microsoft YaHei" font-size="40" '
        'fill="#0F172A">测试</text></svg>'
    )
    p = tmp_path / "s1.svg"
    p.write_text(svg, encoding="utf-8")
    out = tmp_path / "out.pptx"
    create_pptx_with_native_svg(
        [p], out, use_native_shapes=True, use_compat_mode=False,
        enable_notes=False, transition=None, verbose=False,
    )
    assert out.exists() and out.stat().st_size > 0
