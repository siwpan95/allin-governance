#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨仓载体的**位置解析**：判据要读的被治理对象在哪，读声明，不猜约定。

## 为什么要这一层（2026-12-01）

`g14_preset` 曾经用 `root.parent / "agent" / PRESET` 猜载体位置。大脑迁移
（`09572eeb`）把 preset 搬去 `agent` 仓之后，判据从此**全 skip**——
skip 不算 pass，但报表上看不出「它在 skip 还是在通过」。

猜路径解决不了的情况是**布局变化**：猜不到时，判据无法区分
「对象搬家了」与「对象真没了」，于是只能退化成一概不判。

所以位置收敛到 `tools/gate/carriers.yml`（唯一真相），本模块只做两件事：

1. **读声明**（不解析散文：只认 `id / owner / path / role` 四个字段）；
2. **解析路径**（相对发布区根），并把「为什么没解析到」原样带回给判据。

## 边界（与前几次踩过的坑同源）

- **不猜**：声明里没有的 id，一律返回原因，不试着按约定去找别的路径。
- **不静默**：找不到时返回**声明的位置**而不是 `None` 了事——判据要能写出
  「声明在 X，但那里没有」，这比「找不到」有用得多。
- **不引依赖**：优先用 PyYAML（门禁套件本来就依赖它），缺失时退回本文件内的
  扁平解析（本声明的形态是固定的两级列表，够用）。
"""
from __future__ import annotations

from pathlib import Path

REL = ("tools", "gate", "carriers.yml")
FIELDS = ("id", "owner", "path", "role")


def _parse_flat(text: str) -> list[dict]:
    """无 PyYAML 时的降级解析：只认 `- id: ...` 起的条目，及其后的 `k: v` 行。

    形态固定（见 carriers.yml），所以够用；读不懂的行跳过而不是猜。
    """
    entries: list[dict] = []
    current: dict | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip() if not raw.lstrip().startswith("#") else ""
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            body = stripped[2:]
            if ":" in body:
                key, value = body.split(":", 1)
                current = {key.strip(): value.strip().strip("'\"")}
                entries.append(current)
            continue
        if current is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            current[key.strip()] = value.strip().strip("'\"")
    return entries


def load(repo_root: Path) -> tuple[dict[str, dict], str]:
    """读 `<repo>/tools/gate/carriers.yml`，返回 `({id: entry}, "")` 或 `({}, 原因)`。"""
    path = Path(repo_root).joinpath(*REL)
    if not path.is_file():
        return {}, f"未声明跨仓载体：{path} 不存在"
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # noqa: PLC0415

        data = yaml.safe_load(text) or {}
        entries = data.get("carriers") or []
    except ImportError:
        entries = _parse_flat(text)
    except Exception as exc:  # noqa: BLE001  声明写坏了要说出来，不能当空表
        return {}, f"载体声明不可解析：{path}（{type(exc).__name__}: {exc}）"

    table: dict[str, dict] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        cid = str(entry["id"])
        if cid in table:
            # 同 id 两条：后一条会静默覆盖前一条，这是最坏的一种错——显式拒绝。
            return {}, f"载体声明重复：id={cid} 在 {path} 里出现了两次"
        table[cid] = entry
    return table, ""


def resolve(repo_root: Path, carrier_id: str) -> tuple[Path | None, str, dict]:
    """按声明解析载体路径。

    返回 `(路径, "")`：路径可能**不存在**（由判据判「真缺数据」），但位置来自声明；
    返回 `(None, 原因, {})`：声明本身缺失/损坏/无此 id —— 那是判据的配置问题，不是数据问题。
    """
    repo_root = Path(repo_root)
    table, why = load(repo_root)
    if why:
        return None, why, {}
    entry = table.get(carrier_id)
    if not entry:
        return None, f"载体未声明：{carrier_id}（见 {repo_root.joinpath(*REL)}）", {}
    rel = entry.get("path") or ""
    if not rel:
        return None, f"载体 {carrier_id} 未给 path", entry
    # scope 决定 path 相对谁：
    #   publish（默认）= 发布区根（各仓并排那一层）—— 跨仓载体的常态；
    #   repo            = 被判仓自己的根 —— 载体就在本仓时用这个。
    # 显式声明而不是"两个都试"：都试会在两个位置都存在时**静默选错**那个。
    scope = (entry.get("scope") or "publish").strip()
    if scope not in ("publish", "repo"):
        return None, f"载体 {carrier_id} 的 scope 非法：{scope}（只允许 publish / repo）", entry
    base = repo_root if scope == "repo" else repo_root.parent
    return base / rel, "", entry
