"""Tests for _call_llm_for_diagnose method"""
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from adapters import ModelAdapter


def _make_mock_llm(multimodal=True):
    llm = MagicMock()
    llm.is_multimodal = multimodal
    llm.model_name = "test-vl-model"
    llm.soft_response_parsing = False
    return llm


def _make_orchestrator(tmp_path, llm_diagnose=None, adapter_diagnose=None):
    from orchestrator import Orchestrator
    llm = _make_mock_llm(multimodal=False)
    adapter = ModelAdapter()
    return Orchestrator(
        llm=llm, workspace=tmp_path, language="zh", adapter=adapter,
        llm_diagnose=llm_diagnose, adapter_diagnose=adapter_diagnose,
    )


@pytest.mark.asyncio
async def test_call_llm_for_diagnose_returns_report(tmp_path):
    from typings import DiagnosisReport
    diagnose_response = json.dumps({
        "issues": [{"type": "overflow", "severity": "critical", "element": "div.content", "description": "底部溢出130px", "suggested_fix": "reduce_content"}],
        "overall_assessment": "内容过多",
        "priority_fixes": ["精简文字"],
    })
    llm_diagnose = _make_mock_llm(multimodal=True)
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = diagnose_response
    mock_response.usage = None
    llm_diagnose.run = AsyncMock(return_value=mock_response)
    orch = _make_orchestrator(tmp_path, llm_diagnose=llm_diagnose, adapter_diagnose=ModelAdapter())
    report = await orch._call_llm_for_diagnose(screenshot=b"fake_png_bytes", layout_info="画布：1280×720px", error="内容高度溢出")
    assert isinstance(report, DiagnosisReport)
    assert len(report.issues) == 1
    assert report.issues[0].type == "overflow"


@pytest.mark.asyncio
async def test_call_llm_for_diagnose_returns_none_on_parse_failure(tmp_path):
    llm_diagnose = _make_mock_llm(multimodal=True)
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "This is not valid JSON at all"
    mock_response.usage = None
    llm_diagnose.run = AsyncMock(return_value=mock_response)
    orch = _make_orchestrator(tmp_path, llm_diagnose=llm_diagnose, adapter_diagnose=ModelAdapter())
    report = await orch._call_llm_for_diagnose(screenshot=b"fake", layout_info=None, error="溢出")
    assert report is None


@pytest.mark.asyncio
async def test_call_llm_for_diagnose_extracts_json_from_markdown(tmp_path):
    from typings import DiagnosisReport
    diagnose_response = '```json\n{"issues": [], "overall_assessment": "ok", "priority_fixes": []}\n```'
    llm_diagnose = _make_mock_llm(multimodal=True)
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = diagnose_response
    mock_response.usage = None
    llm_diagnose.run = AsyncMock(return_value=mock_response)
    orch = _make_orchestrator(tmp_path, llm_diagnose=llm_diagnose, adapter_diagnose=ModelAdapter())
    report = await orch._call_llm_for_diagnose(screenshot=b"fake", layout_info=None, error="test")
    assert isinstance(report, DiagnosisReport)
    assert len(report.issues) == 0
