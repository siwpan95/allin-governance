"""跨仓载体声明（carriers.yml）的解析判据。

钉住三件事——它们都是「错了不会报错、只会让判据静默退化」的那种：

1. **声明缺失要说出来**：没有 carriers.yml 时返回原因，而不是空表——
   空表会让调用方以为「没有载体」，于是静默跳过。
2. **同 id 两条必须拒**：后一条会覆盖前一条，而覆盖是无声的。
3. **解析出的路径可以不存在**：位置来自声明，存在与否由判据判。
   这区分了「布局变了」与「对象真没了」——旧实现猜 `../agent/...` 时无法区分。

放在包根（而非 `_gatesuite/` 内）：`_gatesuite` 是 namespace 包（无 `__init__.py`），
pytest 的 prepend 导入模式会把它的上一级插到 `sys.path[0]`，相对导入会失败。
"""

from __future__ import annotations

from pathlib import Path

from ._gatesuite.carriers import REL, load, resolve

OK_YML = """\
version: 1
carriers:
  - id: preset-allin
    owner: agent
    path: agent/preset/allin/allin.patch.yml
    role: active
"""


def _repo(tmp_path: Path, text: str | None) -> Path:
    root = tmp_path / "allin"
    root.mkdir()
    if text is not None:
        gate = root.joinpath(*REL[:-1])
        gate.mkdir(parents=True)
        gate.joinpath(REL[-1]).write_text(text, encoding="utf-8")
    return root


def test_missing_declaration_reports_reason(tmp_path):
    root = _repo(tmp_path, None)
    table, why = load(root)
    assert table == {}
    assert "未声明跨仓载体" in why


def test_declaration_parses_all_fields(tmp_path):
    root = _repo(tmp_path, OK_YML)
    table, why = load(root)
    assert why == ""
    entry = table["preset-allin"]
    assert entry["owner"] == "agent"
    assert entry["path"] == "agent/preset/allin/allin.patch.yml"


def test_duplicate_id_is_rejected(tmp_path):
    """同 id 两条会静默覆盖，必须显式拒——这类错最难查，因为结果看起来正常。"""
    text = OK_YML + "  - id: preset-allin\n    owner: allin\n    path: x.yml\n"
    root = _repo(tmp_path, text)
    table, why = load(root)
    assert table == {}
    assert "重复" in why


def test_resolve_returns_declared_location_even_if_absent(tmp_path):
    """路径可以不存在：位置来自声明，判据据此写出「声明在哪、那里没有」。"""
    root = _repo(tmp_path, OK_YML)
    path, why, entry = resolve(root, "preset-allin")
    assert why == ""
    assert path == tmp_path / "agent" / "preset" / "allin" / "allin.patch.yml"
    assert not path.exists()
    assert entry["role"] == "active"


def test_resolve_unknown_id_says_where_to_look(tmp_path):
    root = _repo(tmp_path, OK_YML)
    path, why, entry = resolve(root, "nope")
    assert path is None
    assert "载体未声明" in why and "carriers.yml" in why
    assert entry == {}
