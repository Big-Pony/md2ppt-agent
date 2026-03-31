"""Tests for three-level fallback routing in generate_single_slide"""
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from adapters import ModelAdapter
from typings import DesignPlan, DiagnosisReport, SlideOutline, VisualIssue


def _make_mock_llm(multimodal=False):
    llm = MagicMock()
    llm.is_multimodal = multimodal
    llm.model_name = "test-model"
    llm.soft_response_parsing = False
    return llm

def _make_plan():
    return DesignPlan(theme="test", color_scheme={"primary":"#000","secondary":"#111","accent":"#222","background":"#fff","text":"#333"}, font_families={"title":"Arial","body":"Arial"}, css_skeleton=":root{--c-bg:#fff}", slides=[])

def _make_outline():
    return SlideOutline(slide_number=1, title="测试", layout_type="key-points", key_points=["要点1"], source_paragraphs=["段落1"])

def _make_report():
    return DiagnosisReport(issues=[VisualIssue(type="overflow", severity="critical", element="div.content", description="溢出", suggested_fix="reduce_content")], overall_assessment="溢出", priority_fixes=["精简"])


@pytest.mark.asyncio
async def test_level1_diagnose_then_fix(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    llm_diagnose = _make_mock_llm(multimodal=True)
    orch = Orchestrator(llm=llm, workspace=tmp_path, language="zh", adapter=ModelAdapter(), max_retries=2, llm_diagnose=llm_diagnose, adapter_diagnose=ModelAdapter())
    good_html = '<!DOCTYPE html><html><head></head><body style="width:1280px;height:720px"><p>ok</p></body></html>'
    orch._call_llm_for_slide = AsyncMock(return_value=good_html)
    orch._call_llm_for_diagnose = AsyncMock(return_value=_make_report())
    orch._call_llm_for_slide_fix = AsyncMock(return_value=good_html)
    call_count = [0]
    async def mock_validate(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1: return (["溢出"], b"screenshot", "layout_info")
        return ([], None, None)
    with patch("orchestrator.validate_slide_visual", side_effect=mock_validate), \
         patch("orchestrator.pre_validate_html", return_value=[]), \
         patch("orchestrator.convert_html_to_pptx", new_callable=AsyncMock), \
         patch("orchestrator.render_mermaid_in_html", new_callable=AsyncMock, return_value=False):
        result = await orch.generate_single_slide(_make_plan(), _make_outline(), tmp_path)
    assert result.success
    orch._call_llm_for_diagnose.assert_called_once()
    orch._call_llm_for_slide_fix.assert_called_once()


@pytest.mark.asyncio
async def test_level2_legacy_vision_fix(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    llm_vision = _make_mock_llm(multimodal=True)
    orch = Orchestrator(llm=llm, workspace=tmp_path, language="zh", adapter=ModelAdapter(), max_retries=2, llm_vision=llm_vision, adapter_vision=ModelAdapter())
    good_html = '<!DOCTYPE html><html><head></head><body style="width:1280px;height:720px"><p>ok</p></body></html>'
    orch._call_llm_for_slide = AsyncMock(return_value=good_html)
    orch._call_llm_for_slide_fix_legacy = AsyncMock(return_value=good_html)
    call_count = [0]
    async def mock_validate(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1: return (["溢出"], b"screenshot", "layout_info")
        return ([], None, None)
    with patch("orchestrator.validate_slide_visual", side_effect=mock_validate), \
         patch("orchestrator.pre_validate_html", return_value=[]), \
         patch("orchestrator.convert_html_to_pptx", new_callable=AsyncMock), \
         patch("orchestrator.render_mermaid_in_html", new_callable=AsyncMock, return_value=False):
        result = await orch.generate_single_slide(_make_plan(), _make_outline(), tmp_path)
    assert result.success
    orch._call_llm_for_slide_fix_legacy.assert_called_once()


@pytest.mark.asyncio
async def test_level1_diagnose_fails_falls_back_to_level2(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    llm_vision = _make_mock_llm(multimodal=True)
    llm_diagnose = _make_mock_llm(multimodal=True)
    orch = Orchestrator(llm=llm, workspace=tmp_path, language="zh", adapter=ModelAdapter(), max_retries=2, llm_vision=llm_vision, adapter_vision=ModelAdapter(), llm_diagnose=llm_diagnose, adapter_diagnose=ModelAdapter())
    good_html = '<!DOCTYPE html><html><head></head><body style="width:1280px;height:720px"><p>ok</p></body></html>'
    orch._call_llm_for_slide = AsyncMock(return_value=good_html)
    orch._call_llm_for_diagnose = AsyncMock(return_value=None)
    orch._call_llm_for_slide_fix_legacy = AsyncMock(return_value=good_html)
    call_count = [0]
    async def mock_validate(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1: return (["溢出"], b"screenshot", "layout_info")
        return ([], None, None)
    with patch("orchestrator.validate_slide_visual", side_effect=mock_validate), \
         patch("orchestrator.pre_validate_html", return_value=[]), \
         patch("orchestrator.convert_html_to_pptx", new_callable=AsyncMock), \
         patch("orchestrator.render_mermaid_in_html", new_callable=AsyncMock, return_value=False):
        result = await orch.generate_single_slide(_make_plan(), _make_outline(), tmp_path)
    assert result.success
    orch._call_llm_for_diagnose.assert_called_once()
    orch._call_llm_for_slide_fix_legacy.assert_called_once()


@pytest.mark.asyncio
async def test_level3_text_only_no_screenshot(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    orch = Orchestrator(llm=llm, workspace=tmp_path, language="zh", adapter=ModelAdapter(), max_retries=2)
    bad_html = '<html><body style="width:1280px;height:720px"><label>bad</label></body></html>'
    good_html = '<!DOCTYPE html><html><head></head><body style="width:1280px;height:720px"><p>ok</p></body></html>'
    orch._call_llm_for_slide = AsyncMock(return_value=bad_html)
    orch._call_llm_for_slide_fix = AsyncMock(return_value=good_html)
    call_count = [0]
    def mock_pre_validate(html, body_size):
        call_count[0] += 1
        if call_count[0] == 1: return ["使用了禁止的标签 <label>"]
        return []
    with patch("orchestrator.pre_validate_html", side_effect=mock_pre_validate), \
         patch("orchestrator.convert_html_to_pptx", new_callable=AsyncMock), \
         patch("orchestrator.validate_slide_visual", new_callable=AsyncMock, return_value=([], None, None)), \
         patch("orchestrator.render_mermaid_in_html", new_callable=AsyncMock, return_value=False):
        result = await orch.generate_single_slide(_make_plan(), _make_outline(), tmp_path)
    assert result.success
    orch._call_llm_for_slide_fix.assert_called_once()
