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

def test_sibling_repos_are_visible(tmp_path, capsys):
    """R11 的并排布局：兄弟仓必须被看见，登记后归零。

    实测（2026-11-29）：单仓模式对隔壁仓一言不发——并排是最常见的多仓形态。
    """
    root = _repo(tmp_path / "c")
    for name in ("a", "b"):
        _repo(tmp_path / name)
    projects.save(root, {"schema": projects.SCHEMA, "projects": []})
    problems = projects.check(root)
    assert any("../a" in p and "相邻仓未登记" in p for p in problems), problems
    assert any("../b" in p for p in problems)
    projects.add(root, tmp_path / "a", name="a")
    projects.add(root, tmp_path / "b", name="b")
    assert projects.check(root) == []


def test_sibling_discovery_stays_quiet_in_parking_lots(tmp_path, monkeypatch):
    """两道闸都要实：

    * 父目录条目 > 64（发布区/临时目录形态）→ 完全静默——实测在 Temp 下
      扫出 32508 个「相邻仓」，一次 check 就是 3 万条红，帮倒忙；
    * 发现的仓 > 8 → 同样静默（沉默比 77 条红更诚实）。
    """
    root = _repo(tmp_path / "c")
    for i in range(70):
        (tmp_path / f"junk{i}").mkdir()
    projects.save(root, {"schema": projects.SCHEMA, "projects": []})
    assert projects.check(root) == []
    for i in range(70):
        (tmp_path / f"junk{i}").rmdir()
    for i in range(9):
        _repo(tmp_path / f"repo{i}")
    problems = projects.check(root)
    assert problems == [], problems
