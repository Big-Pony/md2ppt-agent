"""Tests for refactored _call_llm_for_slide_fix"""
from unittest.mock import AsyncMock, MagicMock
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
    return DiagnosisReport(issues=[VisualIssue(type="overflow", severity="critical", element="div.content", description="溢出130px", suggested_fix="reduce_content")], overall_assessment="内容过多", priority_fixes=["精简文字"])


@pytest.mark.asyncio
async def test_fix_with_diagnosis_report(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    orch = Orchestrator(llm=llm, workspace=tmp_path, language="zh", adapter=ModelAdapter())
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "<html><body>fixed</body></html>"
    mock_response.usage = None
    orch._llm_text.run = AsyncMock(return_value=mock_response)
    report = _make_report()
    html = await orch._call_llm_for_slide_fix(plan=_make_plan(), outline=_make_outline(), html="<html><body>original</body></html>", diagnosis_report=report.model_dump_json(indent=2), fix_history=None)
    assert "fixed" in html
    orch._llm_text.run.assert_called_once()


@pytest.mark.asyncio
async def test_fix_legacy_with_screenshot(tmp_path):
    from orchestrator import Orchestrator
    llm_vision = _make_mock_llm(multimodal=True)
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "<html><body>fixed-legacy</body></html>"
    mock_response.usage = None
    llm_vision.run = AsyncMock(return_value=mock_response)
    llm = _make_mock_llm()
    orch = Orchestrator(llm=llm, workspace=tmp_path, language="zh", adapter=ModelAdapter(), llm_vision=llm_vision, adapter_vision=ModelAdapter())
    html = await orch._call_llm_for_slide_fix_legacy(plan=_make_plan(), outline=_make_outline(), html="<html><body>original</body></html>", error="溢出", screenshot=b"fake_png", layout_info="画布：1280×720px", fix_history=None)
    assert "fixed-legacy" in html
