"""成员登记：兄弟目录必须能登记（`projects add ../sibling`）。

回归背景（2026-11-29，写新人指南时实测）：`add()` 用 `relative_to()`，成员在
工作区根之外时抛 ValueError 且未捕获 —— 整条命令 traceback。而「把隔壁那个仓也纳进来」
正是使用者第一次会敲的命令，第一个动作就崩，指南再漂亮也没用。
"""
from __future__ import annotations

import json

from allin_governance._gatesuite import projects


def _repo(path):
    path.mkdir(parents=True, exist_ok=True)
    (path / ".git").mkdir(exist_ok=True)
    return path


def test_add_sibling_records_relative_path(tmp_path):
    root = _repo(tmp_path / "ws")
    sibling = _repo(tmp_path / "other")
    entry = projects.add(root, sibling, name="other")
    assert entry["path"] == "../other"
    saved = json.loads((root / "workspace.json").read_text(encoding="utf-8"))
    assert saved["projects"][0]["path"] == "../other"


def test_check_accepts_sibling_member(tmp_path):
    root = _repo(tmp_path / "ws")
    _repo(tmp_path / "other")
    projects.add(root, tmp_path / "other")
    assert projects.check(root) == []


def test_check_reports_unregistered_member(tmp_path):
    """未登记的成员必须报错：静默跳过等于「这个仓没被任何判据看见」。"""
    root = _repo(tmp_path / "ws")
    _repo(root / "repos" / "forgot")
    # `init` 会铺一份空清单；没有清单时 check 只报「缺 workspace.json」，
    # 那是另一种状态（还没接入），不该混在一起判。
    projects.save(root, {"schema": projects.SCHEMA, "projects": []})
    problems = projects.check(root)
    assert any("未登记" in p for p in problems)


def test_add_is_idempotent(tmp_path):
    root = _repo(tmp_path / "ws")
    sibling = _repo(tmp_path / "other")
    projects.add(root, sibling)
    projects.add(root, sibling)
    saved = json.loads((root / "workspace.json").read_text(encoding="utf-8"))
    assert len(saved["projects"]) == 1
