#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""降级实现：**关键词规则分类器**（现有确定性逻辑，包成协议形状）。

它是 `TextCNN` 不可用时的兜底，也是标签口径的**唯一准绳** ——
两者类别名必须完全一致，否则「底座 + 降级」会给出互相矛盾的结果。

## 标签口径从哪来

`docs/记录/记忆/*.md`（已于 2026-12-07 解散，标签体系留档）的条目都带 `[tag]`（359 条 / 167 种）。167 类没法训，
所以按 `·` 前半段**归一成 5 类**（实测分布：governance 120 / agent 90 /
tooling 56 / 其他 47 / fact 24）。这套归一化不是拍的，是**语料逼出来的**。

## 这层存在的意义（不是过渡产物）

即使 TextCNN 训好了，这层也不能删：
- 权重丢了 / torch 没装 → 仍能分类；
- 模型置信度低 → 回落到规则；
- **两者不一致时是最有价值的信号**（说明模型学到的东西和规则理解不同，
  那个分歧点往往就是判据该补的地方）。
"""
from __future__ import annotations

import re
from typing import Sequence

from .protocol import SOURCE_FALLBACK, Prediction, TextClassifier

#: 类别名 —— **唯一口径**，TextCNN 的标签集合必须与它完全一致。
#:
#: 2026-12-01 从 5 类改为三分法（全哥定：合并到 agent 类，另立三分法）。
#: **为什么改**：原 5 类里 `governance` 与 `agent` 的边界被实测证明是模糊的 ——
#: 303 条分歧里 98 条落在这一对（`agent≠governance`），混淆矩阵最大格也是
#: `governance→agent 42`。两者都是「关于治理的工程经验」，区别只在「是判据还是行为」，
#: 而关键词表分不出来。改按「这条知识**是什么**」重划：
#:
#: - `criterion` 判据：将来必须照它做（规范、门禁、契约、SPEC、硬边界）
#: - `behavior`  行为：agent 怎么做（工具、脚本、流程、模型、巡检、复核）
#: - `ledger`    台账：当前的值（事实源、registry、月账、盘位、检出台账）
#:
#: 旧 5 类到新三分的映射见 `_LEGACY_MAP`。
LABELS: tuple[str, ...] = ("criterion", "behavior", "ledger", "其他")

#: 旧 5 类 → 新三分。用于 `normalize_tag` 归一历史 tag。
_LEGACY_MAP: dict[str, str] = {
    "governance": "criterion",  # 旧 governance 的主体是判据/规范
    "agent": "behavior",        # 旧 agent 的主体是行为/流程
    "tooling": "behavior",      # 工具使用也是行为
    "fact": "ledger",           # 旧 fact 就是台账
}


#: 关键词规则（降级实现）。每条 (正则, 类别, 权重)。
#: 这些词是从 359 条记忆条目里**读出来**的高频判别词，不是凭空写的。
#:
#: **权重设计借鉴 APO 的不对称**（arXiv 2506.21655 的 DADS/STCR 思想）：
#: 判据类用**更硬的词**（门禁/判据/契约，0.90）——它们几乎不会在别的语境出现；
#: 行为类词更软（0.80）——「工具/脚本/流程」在任何工程叙述里都常见，判别力弱；
#: 台账类靠**结构化名词**（registry/月账/盘位，0.85）——名词比动词更稳定。
#: 这与 APO「正样本弱约束、负样本强惩罚」的方向相反但同源：**按判别力分配权重**，
#: 而不是所有规则一律平等。
def normalize_tag(raw: str) -> str:
    """把 `[governance·判据]` 这类细分 tag 归一成本包的三分法。

    与 `LABELS` 同一口径 —— **训练标签必须经过这个函数**，
    否则模型学的是 167 类、规则给的是 4 类，永远对不上。

    2026-12-01：先看细类（`·` 之后）再看主类 —— `[governance·判据]` 的细类
    「判据」比主类「governance」更有判别力；`[agent·台账]` 同理该判 ledger。
    """
    parts = [p.strip().lower() for p in raw.split("·")]
    head = parts[0] if parts else ""
    if head in LABELS:
        return head
    detail = "·".join(parts[1:])
    if re.search(r"判据|规范|门禁|契约|铁律", detail):
        return "criterion"
    if re.search(r"台账|事实|盘位|registry|月账|索引", detail):
        return "ledger"
    return _LEGACY_MAP.get(head, "其他")


_TEXT_RULES: tuple[tuple[re.Pattern, str, float], ...] = (
    # 判据：将来必须照它做。用最硬的词，权重最高。
    (re.compile(r"门禁|判据|契约|SPEC-\d|D\d\d|黄金集|硬边界|铁律|阻断", re.I), "criterion", 0.90),
    # 行为：agent 怎么做。词面广、判别力弱，权重最低。
    (re.compile(r"agent|工具|脚本|命令|管道|流程|提示词|模型|token|推理|巡检|复核|回滚|推送|构建", re.I), "behavior", 0.80),
    # 台账：当前的值。结构化名词，权重居中。
    (re.compile(r"台账|事实源|registry|月账|交接|盘位|hostname|检出|仓数|索引|磁盘|本机", re.I), "ledger", 0.85),
)


class RuleClassifier:
    """把仓库现有的分类约定包成 `TextClassifier` 协议。"""

    name = "rule"

    def available(self) -> bool:
        return True  # 纯标准库，永远可用

    def predict(self, texts: Sequence[str],
                paths: Sequence[str] | None = None) -> list[Prediction]:
        out: list[Prediction] = []
        for i, text in enumerate(texts):
            path = paths[i] if paths and i < len(paths) else ""
            out.append(self._one(text, path))
        return out

    def _one(self, text: str, path: str = "") -> Prediction:
        hits: list[tuple[str, float]] = []
        for rx, label, w in _TEXT_RULES:
            if rx.search(text):
                hits.append((label, w))
        if hits:
            label, w = max(hits, key=lambda x: x[1])
            return Prediction(label, w, SOURCE_FALLBACK, f"kw:{label}")
        return Prediction("其他", 0.0, SOURCE_FALLBACK, "no-rule-matched")
