"""规则 54（5 行块 md5 查重）的锁测。

判据来源：`techdebt` 技能六步体检第 4 步。这里锁三件事：
* 重复块能抓到；
* 默认不启用（30 条仓体规则的口径不变）；
* 同一段重复产生的相邻滑动窗口会被折叠，不让「2 处重复」膨胀成十几条。
"""
from __future__ import annotations

import sys
from pathlib import Path

_REPOCHECK = Path(__file__).resolve().parent.parent / "_repocheck"
if str(_REPOCHECK) not in sys.path:
    sys.path.insert(0, str(_REPOCHECK))

import scanner  # noqa: E402

BLOCK = """def normalize(value):
    value = value.strip()
    value = value.lower()
    value = value.replace("-", "_")
    return value
"""


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / "README.md").write_text("# demo\n", encoding="utf-8")
    (root / "a.py").write_text(BLOCK, encoding="utf-8")
    (root / "b.py").write_text("x = 1\n" + BLOCK, encoding="utf-8")
    return root


def _finding(result: dict, rule_id: int):
    return next((f for f in result["findings"] if f["id"] == rule_id), None)


def test_duplicate_block_is_reported(tmp_path):
    result = scanner.check_project(_repo(tmp_path), with_techdebt=True)
    finding = _finding(result, 54)
    assert finding is not None and not finding["passed"]
    assert finding["severity"] == "info"
    assert "重复" in finding["detail"]


def test_techdebt_is_opt_in(tmp_path):
    result = scanner.check_project(_repo(tmp_path))
    assert _finding(result, 54) is None


def test_clean_repo_passes(tmp_path):
    root = tmp_path / "clean"
    (root / ".git").mkdir(parents=True)
    (root / "README.md").write_text("# demo\n", encoding="utf-8")
    (root / "a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (root / "b.py").write_text("def beta():\n    return 2\n", encoding="utf-8")
    result = scanner.check_project(root, with_techdebt=True)
    finding = _finding(result, 54)
    assert finding is not None and finding["passed"]


def test_overlapping_windows_are_collapsed(tmp_path):
    root = tmp_path / "overlap"
    (root / ".git").mkdir(parents=True)
    (root / "README.md").write_text("# demo\n", encoding="utf-8")
    (root / "a.py").write_text(BLOCK, encoding="utf-8")
    (root / "b.py").write_text(BLOCK, encoding="utf-8")
    result = scanner.check_project(root, with_techdebt=True)
    detail = _finding(result, 54)["detail"]
    assert detail.startswith("1 组"), detail


def test_profile_lists_techdebt_as_opt_in():
    profile = scanner.dump_profile()
    rules = profile["techdebt_rules"]
    assert [rule["id"] for rule in rules] == [54]
    assert rules[0]["status"] == "opt-in (--techdebt)"
    assert len(profile["rules"]) == 30
