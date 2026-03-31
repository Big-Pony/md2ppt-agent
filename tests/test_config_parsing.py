"""Config parsing tests for diagnose_model"""
from pathlib import Path
import yaml


def test_config_demo_has_diagnose_model_example():
    demo_path = Path(__file__).parent.parent / "config.yaml.demo"
    content = demo_path.read_text(encoding="utf-8")
    assert "diagnose_model" in content


def test_config_demo_valid_yaml():
    demo_path = Path(__file__).parent.parent / "config.yaml.demo"
    with open(demo_path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    assert isinstance(config, dict)
    assert "adapter" in config
