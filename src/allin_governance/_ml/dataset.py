#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""语料构建：把**记忆月账与各机月账**的条目变成分类样本。

## 为什么语料源是它俩，而不是 `docs/规范/`

先说清选型（2026-11-25 全哥点出来的）：

| 语料源 | 标签来源 | 标签质量 | **但价值** |
| --- | --- | --- | --- |
| `docs/规范/事实源/记录` | 路径 | 高 | ❌ 低 —— 按路径归类已有确定性判据，模型是多余的 |
| **`docs/记录/记忆/*.md`** | 条目里的 `[tag]` | **人工标的，高** | ✅ 高 —— agent 自己写的、会膨胀、会重复 |
| **`docs/事实源/机器/*/月账/*.md`** | 无 tag | —— | ✅ 高（但只有 28 条，暂不可训） |

真正的痛点是：**记忆是 agent 自己产出的，它只会越写越多**（已 359 条），
其中「真教训 / 流水账 / 和上月重复」混在一起没有任何判据能分。
这才是需要模型的场景。

## 标签怎么来的（免费但质量高）

条目形如 `- **2026-11-25 00:15** [docs·判据递进] **标题**：正文`。
`[tag]` 是写的时候人工标的 —— **天然监督信号**。
359 条有 167 种 tag（平均每类 2 条，没法训），所以经 `normalize_tag` 归一到三分法
（2026-12-01 起：criterion / behavior / ledger + 其他，旧 5 类的映射见 fallback._LEGACY_MAP）：
governance 120 / agent 90 / tooling 56 / 其他 47 / fact 24。

## 已知局限（必须写在这里，不写就是骗人）

1. **359 条太少**。训出来的模型准确率不会高（5 类基线 20%），
   它的价值是**验证 pipeline 通不通**，以及**暴露"数据不够"这个事实**。
2. **月账只有 28 条**，暂时不进训练集，但要一起抽 —— 它是"未来语料"的入口。
3. 记忆条目里有**大量重复**（同一件事在不同月份反复记），
   这会让训练集泄漏（同一条的变体同时进 train 和 val）。见 `split()` 的去重说明。
"""
from __future__ import annotations

import datetime as _dt
import pathlib
import re
from dataclasses import dataclass

from .fallback import normalize_tag

#: 条目行：`- **<日期 时间>** [tag] 正文…`（tag 可能在或不在）
_ENTRY = re.compile(r"^- \*\*(20\d\d-\d\d-\d\d[^*]*)\*\*\s*(?:\[([^\]]+)\])?\s*(.+)$")

#: 太短的条目没有判别信息（"已完成"、"见上"），剔掉
MIN_CHARS = 40


@dataclass
class Sample:
    text: str
    label: str
    src: str          # 来源文件（相对路径，便于人工回查）
    date: str         # 条目日期，用于按时间切分
    #: 训练权重（2026-12-01 加）。1.0 = 标签可信；低于 1 = 标签有竞争，降权。
    #: 这是 APO「正负样本不对称」在监督学习里的对应物：不确定性高的样本不该主导梯度。
    weight: float = 1.0


def _strip_md(s: str) -> str:
    """去掉 markdown 装饰：标题星号、行内代码、链接地址。保留文字本身。"""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)   # 链接 → 文字
    s = re.sub(r"[*`_]{1,3}", "", s)                  # 强调/代码标记
    s = re.sub(r"<[^>]+>", "", s)                     # 内联 HTML
    return re.sub(r"\s+", " ", s).strip()


def load_memory(docs_root: str | pathlib.Path, with_monthly: bool = True) -> list[Sample]:
    """抽记忆条目 + 各机月账条目。

    Args:
        docs_root: 文档枢纽根（含 `记录/`、`事实源/`）。
        with_monthly: 是否连月账一起抽（月账无 tag → 标 `其他`，默认只抽不用）。

    Returns:
        `Sample` 列表。无 tag 的月账条目 `label="其他"`。
    """
    root = pathlib.Path(docs_root)
    # 两种传法都接受：文档枢纽根（含 `记录/`）或仓根（含 `docs/记录/`）。
    # 传错一层就会静默抽到 0 条 —— 这种"安静的空结果"最坑，所以显式兜一层。
    if not (root / "记录").is_dir() and (root / "docs" / "记录").is_dir():
        root = root / "docs"
    out: list[Sample] = []

    mem = root / "记录" / "记忆"
    if mem.is_dir():
        for f in sorted(mem.glob("*.md")):
            for ln in f.read_text(encoding="utf-8", errors="replace").split("\n"):
                m = _ENTRY.match(ln)
                if not m:
                    continue
                date, tag, body = m.group(1), m.group(2), m.group(3)
                text = _strip_md(body)
                if len(text) < MIN_CHARS:
                    continue
                out.append(Sample(text, normalize_tag(tag) if tag else "其他",
                                  f"记录/记忆/{f.name}", date))

    if with_monthly:
        for f in sorted((root / "事实源" / "机器").glob("*/月账/*.md")):
            host = f.parent.parent.name
            for ln in f.read_text(encoding="utf-8", errors="replace").split("\n"):
                if not ln.startswith(("- ", "* ")):
                    continue
                text = _strip_md(ln[2:])
                if len(text) < MIN_CHARS:
                    continue
                # 月账条目没有 tag —— 用 `其他` 占位，**不参与训练**（见 split 的说明）
                out.append(Sample(text, "其他", f"事实源/机器/{host}/月账/{f.name}", ""))

    return out


def split(samples: list[Sample], val_ratio: float = 0.2,
          seed: int = 42) -> tuple[list[Sample], list[Sample]]:
    """按标签分层切分 train/val。

    ⚠ **去重**：记忆里同一件事常被记两次（不同月份），若不去重，
    同一条的变体会同时落进 train 和 val，val 准确率会虚高。
    这里按「归一化文本前 60 字」去重，保留最早那条。
    """
    import random

    seen: dict[str, Sample] = {}
    for s in samples:
        key = s.text[:60]
        if key not in seen or (s.date and s.date < seen[key].date):
            seen[key] = s
    uniq = sorted(seen.values(), key=lambda x: (x.date, x.text))

    by_label: dict[str, list[Sample]] = {}
    for s in uniq:
        by_label.setdefault(s.label, []).append(s)

    rnd = random.Random(seed)
    train: list[Sample] = []
    val: list[Sample] = []
    for label, items in by_label.items():
        rnd.shuffle(items)
        k = max(1, int(len(items) * val_ratio)) if len(items) > 4 else 0
        val.extend(items[:k])
        train.extend(items[k:])
    return train, val


def stats(samples: list[Sample]) -> dict[str, int]:
    from collections import Counter

    return dict(Counter(s.label for s in samples).most_common())


#: 弱监督语料的来源目录（文档枢纽内相对路径）。
#: 2026-12-01 加：load_memory 只抽 `记录/记忆/*.md`（实测仅 2 个文件）+ 月账（无 tag 被排除），
#: 可训仅 266 条（fact 类只有 20 条，直接不能训）。而这四个目录实测有 14,711 段。
_WEAK_DIRS = ("规范", "记录/专题", "记录/交接", "事实源")


def load_weak_supervised(docs_root: str | pathlib.Path) -> list[Sample]:
    """用规则给文档段落打弱监督标签，扩语料（2026-12-01 加）。

    **为什么不换标签体系**：`fallback.py` 写明「训练标签必须经过 normalize_tag，
    否则模型学的是 167 类、规则给的是 5 类，永远对不上」。换成「文档类型」标签
    会让 `router.py` 的「模型 vs 规则分歧」判断失去意义。所以这里用**现成的
    RuleClassifier** 打标，标签与规则同一口径。

    **实测覆盖率**（14,711 段，MIN_CHARS=40）：命中 5,505 条（37.4%）
    = governance 3012 / tooling 1061 / fact 805 / agent 627。
    最少类 627 条，远超「每类几十到几百条」的训练门槛。

    **价值边界**：这些标签来自规则，模型学到的是「规则的泛化」，不会超越规则；
    规则覆盖不到的段落模型也没见过标签。模型的正确用途是 router.py 写的
    「与规则不一致时两者都返回」—— 分歧点即判据缺口。

    date 取文件 mtime：`train()` 用 `if s.date` 过滤，无日期的样本会被丢掉。
    用真实 mtime 而不是造一个日期，是为了让「按时间切分」仍有意义。
    """
    from .fallback import RuleClassifier

    root = pathlib.Path(docs_root)
    if not (root / "规范").is_dir() and (root / "docs" / "规范").is_dir():
        root = root / "docs"

    from .fallback import _TEXT_RULES  # 用于判断「几组规则同时命中」

    clf = RuleClassifier()
    out: list[Sample] = []
    for rel in _WEAK_DIRS:
        d = root / rel
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*.md")):
            try:
                mtime = _dt.date.fromtimestamp(f.stat().st_mtime).isoformat()
            except OSError:
                mtime = ""
            for ln in f.read_text(encoding="utf-8", errors="replace").split("\n"):
                text = _strip_md(ln.strip().lstrip("-*#|> ").strip())
                if len(text) < MIN_CHARS:
                    continue
                pred = clf._one(text)
                if pred.label == "其他":
                    continue  # 规则没命中：不猜
                # 权重：几组规则同时命中 = 标签有竞争（既像判据又像台账），
                # 该样本的「真值」本身不确定 —— 降权，不让它主导梯度。
                # 这是 APO 的 DADS 思想在监督学习里的对应物：按不确定性分配约束强度。
                groups = {lab for rx, lab, _w in _TEXT_RULES if rx.search(text)}
                weight = 1.0 if len(groups) <= 1 else 0.6
                out.append(Sample(text, pred.label, f"{rel}/{f.name}", mtime, weight))
    return out
