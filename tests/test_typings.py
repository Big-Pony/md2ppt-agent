"""DiagnosisReport data model tests"""
import pytest
from pydantic import ValidationError


def test_visual_issue_valid():
    from typings import VisualIssue
    issue = VisualIssue(
        type="overflow",
        severity="critical",
        element="div.content",
        description="主内容区底部溢出约130px",
        suggested_fix="reduce_content",
    )
    assert issue.type == "overflow"
    assert issue.severity == "critical"
    assert issue.suggested_fix == "reduce_content"


def test_visual_issue_invalid_type():
    from typings import VisualIssue
    with pytest.raises(ValidationError):
        VisualIssue(
            type="invalid_type",
            severity="critical",
            element="div",
            description="test",
            suggested_fix="reduce_content",
        )


def test_visual_issue_invalid_suggested_fix():
    from typings import VisualIssue
    with pytest.raises(ValidationError):
        VisualIssue(
            type="overflow",
            severity="critical",
            element="div",
            description="test",
            suggested_fix="invalid_fix",
        )


def test_diagnosis_report_valid():
    from typings import DiagnosisReport, VisualIssue
    report = DiagnosisReport(
        issues=[
            VisualIssue(
                type="overflow",
                severity="critical",
                element="div.content",
                description="底部溢出130px",
                suggested_fix="reduce_content",
            ),
        ],
        overall_assessment="内容过多导致纵向溢出",
        priority_fixes=["精简要点3-5的文字", "缩小间距"],
    )
    assert len(report.issues) == 1
    assert report.overall_assessment == "内容过多导致纵向溢出"
    assert len(report.priority_fixes) == 2


def test_diagnosis_report_empty_issues():
    from typings import DiagnosisReport
    report = DiagnosisReport(
        issues=[],
        overall_assessment="无明显问题",
        priority_fixes=[],
    )
    assert len(report.issues) == 0


def test_diagnosis_report_to_json():
    from typings import DiagnosisReport, VisualIssue
    report = DiagnosisReport(
        issues=[
            VisualIssue(
                type="clip",
                severity="warning",
                element="p.text",
                description="文字被裁剪",
                suggested_fix="reduce_font_size",
            ),
        ],
        overall_assessment="overflow:hidden 导致裁剪",
        priority_fixes=["降低字号"],
    )
    json_str = report.model_dump_json()
    assert "clip" in json_str
    assert "reduce_font_size" in json_str
