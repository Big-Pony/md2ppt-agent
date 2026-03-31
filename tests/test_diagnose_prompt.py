"""Diagnose prompt template rendering test"""
from pathlib import Path

import yaml
from jinja2 import Template


def test_diagnose_prompt_exists_in_design_yaml():
    design_path = Path(__file__).parent.parent / "Design.yaml"
    with open(design_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    assert "slide_diagnose_instruction" in config


def test_diagnose_prompt_renders():
    design_path = Path(__file__).parent.parent / "Design.yaml"
    with open(design_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    tpl = Template(config["slide_diagnose_instruction"])
    result = tpl.render(
        error="内容高度溢出：渲染高度 850px，超出幻灯片高度 720px",
        layout_info="画布：1280×720px\n  <div.content> (48,48)→(1232,850) ⚠️ 底边溢出+130px",
    )
    assert "内容高度溢出" in result
    assert "画布：1280×720px" in result
    assert "overflow" in result


def test_diagnose_prompt_renders_without_layout_info():
    design_path = Path(__file__).parent.parent / "Design.yaml"
    with open(design_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    tpl = Template(config["slide_diagnose_instruction"])
    result = tpl.render(error="结构验证失败", layout_info=None)
    assert "结构验证失败" in result
    assert "元素坐标快照" not in result


def test_role_config_has_diagnose_field():
    from typings import RoleConfig
    fields = RoleConfig.model_fields
    assert "slide_diagnose_instruction" in fields


def test_fix_prompt_accepts_diagnosis_report():
    design_path = Path(__file__).parent.parent / "Design.yaml"
    with open(design_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    tpl = Template(config["slide_fix_instruction"])

    class MockPlan:
        css_skeleton = ":root{--c-bg:#fff}"

    class MockSlide:
        title = "测试标题"
        layout_type = "key-points"

    result = tpl.render(
        diagnosis_report='{"issues": [{"type": "overflow"}], "overall_assessment": "溢出", "priority_fixes": ["精简文字"]}',
        fix_history=None,
        html="<html><body>test</body></html>",
        slide=MockSlide(),
        plan=MockPlan(),
    )
    assert "诊断报告" in result
    assert "overflow" in result
    assert "精简文字" in result


def test_fix_prompt_with_fix_history():
    design_path = Path(__file__).parent.parent / "Design.yaml"
    with open(design_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    tpl = Template(config["slide_fix_instruction"])

    class MockPlan:
        css_skeleton = ":root{--c-bg:#fff}"

    class MockSlide:
        title = "标题"
        layout_type = "key-points"

    result = tpl.render(
        diagnosis_report='{"issues": [], "overall_assessment": "ok", "priority_fixes": []}',
        fix_history=[
            {"attempt": 1, "error": "溢出130px"},
            {"attempt": 2, "error": "仍然溢出50px"},
        ],
        html="<html>test</html>",
        slide=MockSlide(),
        plan=MockPlan(),
    )
    assert "Attempt 1" in result
    assert "溢出130px" in result
    assert "Attempt 2" in result


def test_fix_prompt_fallback_with_error_string():
    design_path = Path(__file__).parent.parent / "Design.yaml"
    with open(design_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    tpl = Template(config["slide_fix_instruction"])

    class MockPlan:
        css_skeleton = ":root{--c-bg:#fff}"

    class MockSlide:
        title = "标题"
        layout_type = "key-points"

    result = tpl.render(
        diagnosis_report="[预校验] 使用了禁止的标签 <label>",
        fix_history=None,
        html="<html>test</html>",
        slide=MockSlide(),
        plan=MockPlan(),
    )
    assert "禁止的标签" in result
