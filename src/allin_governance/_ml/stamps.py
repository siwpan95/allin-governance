#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""训练复现戳：语料与规则各锚在**影响它们的那些路径**的最后一次提交上。

## 为什么不能用 `rev-parse HEAD`（2026-12-01 实测踩到）

第一版就是取整仓 HEAD，结果是**假触发**：

- `02a19d47` 只删了一个误建的空文件（`权重`，0 字节），规则一字未改，
  `ml check` 却报「需重训：rules 953ee164 → 02a19d47」；
- 语料侧取的是 allin 仓 HEAD，于是**任何** allin 提交（改工具、改代码、改无关文档）
  都会要求重训。

噪声型判据比没有判据更坏：人很快学会忽略它，真需要重训那天也一起忽略了——
这与「被绕过的钩子比没有更糟，它制造了检查在跑的错觉」是同一条。

## 为什么不用内容哈希

内容哈希最精确，但：① 跨机不一致（换行符 / git 属性会让同一内容算出两个值）；
② 成本随语料线性增长；③ 它要进权重文件名（`textcnn-<docs8>-<rules8>.pt`），
变长会让文件名不可读、不可人工比对。pathspec 限定已经消掉「无关提交」这类噪声，
剩下的粒度对「要不要重训」足够。

## 口径

| 戳 | pathspec（相对各自仓根） | 为什么是这些 |
| --- | --- | --- |
| `docs_commit` | `规范` `记录/专题` `记录/交接` `事实源`（原含 `记录/记忆`，2026-12-07 解散后移除） | 正是 `load_weak_supervised` 与 `load_memory` 扫的那几处 |
| `rules_commit` | `src/allin_governance/_ml/fallback.py` | `LABELS` / `_TEXT_RULES` / `normalize_tag` 全在这一个文件里 |

判据一句话：**截指纹要截在「改了它就得重训」的那个文件上，不是截在仓上。**
"""
from __future__ import annotations

import pathlib
import subprocess

#: 语料 pathspec（相对文档枢纽根）；2026-12-07 记忆卷解散，`记录/记忆` 移除
CORPUS_PATHS = ("规范", "记录/专题", "记录/交接", "事实源")

#: 规则 pathspec（相对本仓根）—— 标签口径的唯一实现处
RULES_PATHS = ("src/allin_governance/_ml/fallback.py",)


def _last_commit(cwd: pathlib.Path, paths: tuple[str, ...]) -> str:
    """`git log -1`（pathspec 限定）。拿不到就返回空串，由调用方决定怎么报。"""
    cmd = ["git", "-C", str(cwd), "log", "-1", "--format=%h"]
    if paths:
        cmd += ["--", *paths]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def hub(docs_root: str | pathlib.Path) -> pathlib.Path:
    """文档枢纽根：接受「含 `记录/`」的枢纽根，也接受仓根（含 `docs/记录/`）。

    两层都接受的理由与 `dataset.load_memory` 相同：传错一层会静默抽到 0 条，
    而这种「安静的空结果」最难查。这里显式兜一层，不让人去猜。
    """
    root = pathlib.Path(docs_root).resolve()
    if not (root / "记录").is_dir() and (root / "docs" / "记录").is_dir():
        root = root / "docs"
    return root


def package_repo() -> pathlib.Path:
    """本包所在仓根（src/allin_governance/_ml/stamps.py → 仓根）。"""
    return pathlib.Path(__file__).resolve().parents[3]


def stamps(docs_root: str | pathlib.Path) -> dict:
    """当前语料与规则的指纹，可直接写进 meta.json / current.json。"""
    h = hub(docs_root)
    return {
        "docs_commit": _last_commit(h, CORPUS_PATHS),
        "rules_commit": _last_commit(package_repo(), RULES_PATHS),
        "probe": {"docs_paths": list(CORPUS_PATHS),
                  "rules_paths": list(RULES_PATHS),
                  "docs_hub": str(h)},
    }
