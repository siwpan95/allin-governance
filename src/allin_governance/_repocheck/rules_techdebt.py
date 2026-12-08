"""技术债规则 54：5 行块 md5 查重（opt-in）。

来源：`techdebt` 技能六步体检的第 4 步。原脚本按「去空行、去 import/from/#,//
后的连续 5 行」做 md5，同一块出现 ≥2 次即报重复。这里保留同一口径，只做了
两件工程化处理：

* **按文件内相邻窗口折叠**：同一段 6 行重复会产生两个重叠的 5 行块；不折叠时
  一组复制粘贴会膨胀成十几条，读的人会把「重复 2 处」误读成「重复 10 处」。
* **opt-in（``--techdebt``）**：要读全部文本并逐窗口哈希，比 30 条仓体规则重；
  默认关闭，避免日常体检为此付出固定成本。

严重度定为 ``info``：重复代码是可维护性问题，不是运行隐患；把它记成 error 会让
「健康分 9.x」被一条低价值问题拉穿，那是把工具变成噪音源。
"""
from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from rulebase import CheckResult, Rule, Severity

if TYPE_CHECKING:  # pragma: no cover
    from scanctx import ProjectContext

#: 技能脚本覆盖的扩展名；只判源码，不判文档/配置的重复表格。
EXTENSIONS = (".py", ".js", ".ts", ".jsx", ".tsx", ".wxml", ".wxss", ".vue",
              ".go", ".java")
#: 技能脚本明确排除的行：导入、注释。空行先被过滤。
SKIP_PREFIXES = ("import ", "from ", "#", "//")
#: 5 行块最短字符数：低于它的块多是 `pass` / `return None` 这类骨架，
#: 报出来不会让人去重构，只会制造「重复很多」的错觉。
MIN_BLOCK_CHARS = 40
#: 单项目最多读多少文件；超限即降级为「只判前 N 个」并在 hint 里说明。
MAX_FILES = 1500
#: 折叠阈值：同一文件里两个命中起点相差 < 5 行，视为同一段重复的滑动窗口。
OVERLAP = 5


def _code_lines(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith(SKIP_PREFIXES):
            continue
        out.append((line_no, stripped))
    return out


def duplicate_blocks(ctx: "ProjectContext") -> dict:
    """返回 {block_md5: [(rel, first_line), ...]}，只保留出现 ≥2 次的块。"""
    seen: dict[str, list[tuple[str, int]]] = {}
    files = [rel for rel in ctx.files if rel.lower().endswith(EXTENSIONS)]
    for rel in files[:MAX_FILES]:
        text = ctx.text(rel)
        if not text:
            continue
        lines = _code_lines(text)
        for index in range(len(lines) - 4):
            window = lines[index:index + 5]
            block = "\n".join(line for _, line in window)
            if len(block) < MIN_BLOCK_CHARS:
                continue
            digest = hashlib.md5(block.encode("utf-8")).hexdigest()
            seen.setdefault(digest, []).append((rel, window[0][0]))

    duplicates: dict[str, list[tuple[str, int]]] = {}
    for digest, locations in seen.items():
        if len(locations) < 2:
            continue
        # 同一文件内相邻窗口折叠：只保留每簇的第一个起点。
        by_file: dict[str, list[int]] = {}
        for rel, line in locations:
            by_file.setdefault(rel, []).append(line)
        kept: list[tuple[str, int]] = []
        for rel, numbers in by_file.items():
            numbers.sort()
            last = None
            for number in numbers:
                if last is None or number - last >= OVERLAP:
                    kept.append((rel, number))
                last = number
        if len(kept) >= 2:
            duplicates[digest] = sorted(kept)
    return duplicates


def _check_duplicate_blocks(ctx: "ProjectContext") -> CheckResult:
    """规则 54：连续 5 行代码块出现 ≥2 次即疑似复制粘贴。"""
    duplicates = duplicate_blocks(ctx)
    if not duplicates:
        result = CheckResult.ok()
        if len(ctx.files) > MAX_FILES:
            return result.with_degraded(f"只判前 {MAX_FILES} 个文件（上限）")
        return result

    samples = []
    for locations in list(duplicates.values())[:5]:
        left, right = locations[0], locations[1]
        samples.append(f"{left[0]}:{left[1]} ↔ {right[0]}:{right[1]}")
    detail = f"{len(duplicates)} 组 5 行重复块；如 " + "；".join(samples)
    result = CheckResult.bad(detail)
    if len(ctx.files) > MAX_FILES:
        result = result.with_degraded(f"只判前 {MAX_FILES} 个文件（上限）")
    return result


RULES_TECHDEBT: tuple[Rule, ...] = (
    Rule(54, "techdebt.duplicate_block", "5 行块重复",
         "去空行/导入/注释后，连续 5 行代码块 md5 相同且出现 ≥2 次（复制粘贴坏味道）",
         Severity.INFO, _check_duplicate_blocks),
)
