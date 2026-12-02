from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_due_diligence_template_has_fixed_and_still_open():
    text = (ROOT / "docs/SECURITY_REMEDIATION_TEMPLATE.md").read_text(encoding="utf-8")
    assert "## Fixed" in text
    assert "## Still open" in text
    assert "不得删除 Still open" in text
    assert "行为测试" in text and "仅源码断言" in text


def test_config_evolution_has_additive_and_visibility_rules():
    text = (ROOT / "docs/CONFIG_EVOLUTION.md").read_text(encoding="utf-8")
    assert "只增字段" in text
    assert "标志门控" in text
    assert "off_reason" in text
    assert "一个概念拆成多个信号" in text
