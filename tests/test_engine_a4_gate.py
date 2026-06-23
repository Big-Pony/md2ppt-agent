from engine_a4 import gate

GOOD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
        'width="1280" height="720"><rect width="1280" height="720" fill="#fff"/>'
        '<text x="80" y="100" font-family="Microsoft YaHei" font-size="32">A</text></svg>')


def test_well_formed_true():
    assert gate.is_well_formed(GOOD) is True


def test_well_formed_false_on_garbage():
    assert gate.is_well_formed("<svg><rect></svg") is False


def test_forbidden_detects_mask():
    assert gate.has_forbidden('<svg><mask id="m"/></svg>') is True
    assert gate.has_forbidden(GOOD) is False


def test_validate_good():
    ok, msg = gate.validate(GOOD)
    assert ok is True and msg == "ok"


def test_validate_rejects_forbidden():
    bad = GOOD.replace("<rect", '<foreignObject/><rect')
    ok, msg = gate.validate(bad)
    assert ok is False


def test_fallback_never_blank():
    svg = gate.fallback_svg("标题", ["要点一", "要点二"])
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert "标题" in svg and "要点一" in svg
