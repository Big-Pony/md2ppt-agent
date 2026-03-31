"""Orchestrator init tests for diagnose_model support"""
from pathlib import Path
from unittest.mock import MagicMock
import pytest


def _make_mock_llm(multimodal=False):
    llm = MagicMock()
    llm.is_multimodal = multimodal
    llm.model_name = "test-model"
    llm.soft_response_parsing = False
    return llm


def _make_mock_adapter():
    from adapters import ModelAdapter
    return ModelAdapter()


def test_orchestrator_accepts_diagnose_params(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    adapter = _make_mock_adapter()
    llm_diagnose = _make_mock_llm(multimodal=True)
    adapter_diagnose = _make_mock_adapter()

    orch = Orchestrator(
        llm=llm,
        workspace=tmp_path,
        language="zh",
        adapter=adapter,
        llm_diagnose=llm_diagnose,
        adapter_diagnose=adapter_diagnose,
    )
    assert orch._llm_diagnose is llm_diagnose
    assert orch._adapter_diagnose is adapter_diagnose


def test_orchestrator_diagnose_defaults_to_none(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    adapter = _make_mock_adapter()

    orch = Orchestrator(
        llm=llm,
        workspace=tmp_path,
        language="zh",
        adapter=adapter,
    )
    assert orch._llm_diagnose is None


def test_orchestrator_has_diagnose_template(tmp_path):
    from orchestrator import Orchestrator
    llm = _make_mock_llm()
    adapter = _make_mock_adapter()

    orch = Orchestrator(
        llm=llm,
        workspace=tmp_path,
        language="zh",
        adapter=adapter,
    )
    assert orch._slide_diagnose_instruction_tpl is not None
    result = orch._slide_diagnose_instruction_tpl.render(
        error="test error",
        layout_info=None,
    )
    assert "test error" in result
