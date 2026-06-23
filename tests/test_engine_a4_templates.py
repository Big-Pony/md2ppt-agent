from pathlib import Path
from engine_a4 import templates as T
from engine_a4.convert import svgs_to_pptx


def test_pool_has_26_keys():
    assert len(T.POOL_KEYS) == 26
    assert "vertical_list" in T.POOL_KEYS


def test_read_template_content_and_struct():
    svg = T.read_template("vertical_list")
    assert "<svg" in svg and "</svg>" in svg
    cover = T.read_template("cover")
    assert "<svg" in cover


def test_read_template_unknown_raises():
    import pytest
    with pytest.raises(KeyError):
        T.read_template("不存在")


def test_pool_summary_block_nonempty():
    block = T.pool_summary_block()
    assert "vertical_list" in block and "\n" in block


def test_svgs_to_pptx_from_real_template(tmp_path):
    svg = T.read_template("kpi_cards")
    p = tmp_path / "k.svg"
    p.write_text(svg, encoding="utf-8")
    out = tmp_path / "o.pptx"
    svgs_to_pptx([p], out)
    assert out.exists() and out.stat().st_size > 0
