#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""g21-doc-audit —— 结论型文档的证据门禁（E1–E7）。

为什么需要另一道文档门禁
------------------------
`g15` 判「文档枢纽的形状」（登记、命名、章节锚点），`g19` 判「文档里的断言指向
存在的文件」。两者都绿时，一份审计报告仍可能：引用了不存在的 `file.py:999`、
缺「来源/疑点」章节、把「疑似」写进已确认清单、同一份事实两处数字不同。
这类缺陷不破坏索引，却让结论失效——它们需要一个只看**结论型文档**的门禁。

只判声明了体裁的文档
--------------------
本门禁不猜哪份文档是审计报告。文档头部出现 `<!-- doc-role: conclusion -->` 才入域，
其余文档记 `exempted: unmarked-doc` 并计数。理由与 `g15` 的选用制一致：
把普通 README 当审计卷判 E2（必备章节）只会制造假阳性，而假阳性会让门禁被关掉。
`SPEC-206 §3 A6` 的「可执行优先」在这里落地为：体裁是声明，声明可被机械校验。

E1–E7（来源：allin 技能库 allin-audit-doc-check）
------------------------------------------------
E1 证据锚点   `path.ext:line` 的文件存在且行号未越界；简称按文件名仓内唯一反查，
              候选先 realpath 去重；多候选报歧义交人工；代码块内的出处标注跳过。
E2 必备章节   审计范围 / 问题清单 / 来源 / 疑点 / 处置建议，按语义等价别名匹配。
E3 严重度排序 严重→高→中→低，**按章节分段判定**，跨段不比。
E4 无源结论   「导致/构成/等同于/证实存在…」既无锚点也无来源标记 ⇒ 疑似无源推测。
E5 来源可核查 有来源标记但没给 URL ⇒ 提示（不阻断，人工兜底）。
E6 数量口径   同一单位（道门禁/条规则/个技能/份文档）出现两个不同数字 ⇒ 阻断。
E7 疑点混入   「已确认问题清单」段内出现「疑似/需确认/待验证」⇒ 阻断。

豁免纪律：显式降级为疑点的措辞不算混入；字段行（`- 边界：` / `- 置信度：`）
不是结论；否定式（「不构成现时漏洞」）不是断言。每条豁免都在输出里计数。

退出码：0 干净 / 1 基线之外的新阻断 / 2 用法错误 / 3 环境错误。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runtime"))

import govlib  # noqa: E402
from govlib import EXIT_BLOCKING, EXIT_ENV, EXIT_OK, EXIT_USAGE, Finding, Report  # noqa: E402

GATE = "g21-doc-audit"
TITLE = "conclusion documents carry verifiable evidence"
MARKER = "doc-role: conclusion"

#: 原文列的同义章节标题。只收语义等价的，不收泛词——泛词会让 E2 永远绿。
SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "scope": ("审计范围", "审核范围", "评估范围与方法", "范围与方法", "检查范围"),
    "findings": ("问题清单", "发现与定级", "已确认问题", "发现清单"),
    "sources": ("来源", "证据索引", "来源与依据", "引用来源", "复测证据"),
    "doubts": ("疑点", "待验证", "未确认事项", "疑点清单"),
    "actions": ("处置建议", "建议", "修复建议", "放行口径", "整改建议"),
}
SEVERITIES = (("严重", 0), ("高", 1), ("中", 2), ("低", 3))
CONFIRMED_TITLE = ("已确认", "确认问题")
DOUBT_WORDS = ("疑似", "需确认", "待验证")
# 「说明/表明」单独出现太泛（「说明文档」「表明态度」），只认能承载结论的形态。
CONCLUSION_WORDS = ("导致", "构成", "等同于", "证实存在", "足以说明", "这说明",
                    "结果表明", "意味着")
NEGATIONS = ("不构成", "不等于", "不说明", "不意味着", "并非", "不能说明")
METADATA_FIELDS = ("边界：", "置信度：", "构成：", "影响：", "审计意见：")
SOURCE_MARKS = ("来源：", "依据：", "证据：", "见 ", "http://", "https://", "file:",
                "GHSA-", "SPEC-", "PEP ", "Warehouse", "CVE-")
#: 有稳定外部标识（公告号/规范号/PR 号）时，E5 不再要求重复贴 URL。
SOURCE_IDENTIFIERS = ("GHSA-", "CVE-", "SPEC-", "PEP ", "PR #", "Warehouse")
UNITS = ("道门禁", "条规则", "个技能", "份文档")
import doc_evidence  # noqa: E402  (path is fixed up immediately above)
from doc_evidence import (  # noqa: E402
    ANCHOR,
    SKIP_DIRS,
    all_files,
    resolve_anchor,
    section_body,
    sections,
    without_fences,
)

COUNT = re.compile(r"(\d+)\s*(道门禁|条规则|个技能|份文档)")
URL = re.compile(r"https?://\S+")


def check_document(doc: Path, root: Path, files: list[Path], cache: dict,
                   report: Report) -> None:
    text = doc_evidence.read_text(doc)
    lines = without_fences(text)
    rel = doc.relative_to(root).as_posix() if doc.is_relative_to(root) else doc.name
    secs = sections(lines)

    # E1
    for line_no, line in enumerate(lines, 1):
        for match in ANCHOR.finditer(line):
            raw, first, last = match.group(1), int(match.group(2)), match.group(3)
            end = int(last) if last else first
            state, total = resolve_anchor(raw, doc, root, files, cache)
            if state == "missing":
                report.block("E1-anchor-missing", rel, line_no, f"{raw}:{first}")
            elif state == "ambiguous":
                report.block("E1-anchor-ambiguous", rel, line_no,
                             f"{raw}:{first}（仓内同名候选多个，交人工）")
            elif total and end > total:
                report.block("E1-line-out-of-range", rel, line_no,
                             f"{raw}:{first}（实际 {total} 行）")

    # E2：语义等价别名，不要求字面一致
    found: set[str] = set()
    for key, aliases in SECTION_ALIASES.items():
        if any(any(alias in heading for alias in aliases) for heading, _, _ in secs):
            found.add(key)
    for key in SECTION_ALIASES:
        if key not in found:
            report.block("E2-missing-section", rel, 1,
                         f"缺「{key}」章节（别名：{'/'.join(SECTION_ALIASES[key])}）")

    # E3：按章节分段判定，跨段不比
    rank = dict(SEVERITIES)
    for heading, start, end in secs:
        seen: list[tuple[int, str, int]] = []
        for line_no, line in section_body(lines, start, end):
            hit = next((word for word in rank if word in line), None)
            if hit:
                seen.append((rank[hit], hit, line_no))
        for (prev_rank, prev_word, prev_line), (cur_rank, cur_word, cur_line) in zip(seen, seen[1:]):
            if cur_rank < prev_rank:
                report.block("E3-severity-order", rel, cur_line,
                             f"「{cur_word}」出现在「{prev_word}」之后（段：{heading}）")

    # E4/E5/E6/E7：逐行判据
    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            continue
        has_anchor = any(ANCHOR.finditer(line))
        has_source = any(mark in line for mark in SOURCE_MARKS)
        if any(word in stripped for word in CONCLUSION_WORDS):
            negated = any(word in stripped for word in NEGATIONS)
            metadata = stripped.startswith("- ") and any(field in stripped for field in METADATA_FIELDS)
            if not (negated or metadata or has_anchor or has_source):
                report.block("E4-unsourced", rel, line_no, stripped[:120])
        explicit_source = any(mark in line for mark in ("来源：", "依据：", "证据：", "见 "))
        if (explicit_source and not URL.search(line) and not has_anchor
                and not any(item in line for item in SOURCE_IDENTIFIERS)):
            report.warn("E5-no-url", rel, line_no, stripped[:120])
        per_unit: dict[str, set[int]] = {}
        for match in COUNT.finditer(line):
            per_unit.setdefault(match.group(2), set()).add(int(match.group(1)))
        for unit, values in per_unit.items():
            if len(values) > 1:
                report.block("E6-count-conflict", rel, line_no,
                             f"{unit} 出现多个数字：{sorted(values)}")
    for heading, start, end in secs:
        if not any(word in heading for word in CONFIRMED_TITLE):
            continue
        for line_no, line in section_body(lines, start, end):
            if any(word in line for word in DOUBT_WORDS):
                report.block("E7-doubt-in-confirmed", rel, line_no, line.strip()[:120])


def collect_docs(root: Path) -> list[Path]:
    docs = root / "docs"
    if not docs.is_dir():
        return []
    return sorted(p for p in docs.rglob("*.md")
                  if p.is_file() and not any(part in SKIP_DIRS for part in p.parts))


def scan(root: Path, *, explicit: list[str] | None = None) -> Report:
    report = Report(TITLE)
    if explicit:
        targets = [(root / item).resolve() for item in explicit]
    else:
        targets = collect_docs(root)
    files = all_files(root)
    cache: dict[str, int] = {}
    for doc in targets:
        if not doc.is_file():
            report.skip("missing-target")
            continue
        text = doc_evidence.read_text(doc)
        # scanned = 实际进入判定域的文件数（含因体裁未声明而免判的那份）。
        # 只数「判过的」会让 scope 声明与真实扫描面漂移：域内新增一份 .md
        # 若不计 scanned，registry 的 scope 就成了第二个无人校验的真相源。
        report.scanned += 1
        if MARKER not in "\n".join(text.splitlines()[:20]):
            report.exempt("unmarked-doc")
            continue
        check_document(doc, root, files, cache, report)
    return report


def selfcheck() -> int:
    check = govlib.SelfCheck(GATE)
    with tempfile.TemporaryDirectory(prefix="gov-g21-") as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "src" / "sample.py").write_text("a\nb\nc\nd\ne\n", encoding="utf-8", newline="\n")
        docs = root / "docs"
        docs.mkdir()

        clean = (
            "<!-- doc-role: conclusion -->\n# 复评报告\n\n"
            "## 审计范围\n依据：src/sample.py:2 作锚点。\n\n"
            "## 问题清单\n严重：x\n高：y\n中：z\n低：w\n\n"
            "## 来源\nhttps://example.org/advisory\n\n"
            "## 疑点\n暂无。\n\n"
            "## 处置建议\n按来源逐条复核。\n"
        )
        (docs / "clean.md").write_text(clean, encoding="utf-8", newline="\n")
        report = scan(root)
        check.quiet("clean conclusion document", bool(report.findings))

        defects = {
            "E1": clean.replace("src/sample.py:2", "src/sample.py:99"),
            "E2": clean.replace("## 来源\nhttps://example.org/advisory\n\n", ""),
            "E3": clean.replace("严重：x\n高：y", "高：y\n严重：x"),
            "E4": clean.replace("## 疑点\n暂无。", "## 疑点\n该缺陷导致数据丢失。"),
            "E6": clean.replace("## 处置建议\n按来源逐条复核。",
                                "## 处置建议\n21 道门禁、20 道门禁并存。"),
            "E7": clean.replace("## 疑点\n暂无。", "## 已确认问题清单\n疑似还有一处。"),
        }
        for name, body in defects.items():
            (docs / f"{name}.md").write_text(body, encoding="utf-8", newline="\n")
            single = scan(root, explicit=[f"docs/{name}.md"])
            check.detects(name, any(f.kind.startswith(name) for f in single.findings))
            (docs / f"{name}.md").unlink()

        unmarked = clean.replace(MARKER, "doc-role: note")
        (docs / "unmarked.md").write_text(unmarked.replace("src/sample.py:2", "src/gone.py:2"),
                                          encoding="utf-8", newline="\n")
        skipped = scan(root, explicit=["docs/unmarked.md"])
        check.detects("unmarked document is not judged",
                      not skipped.findings and skipped.exempted.get("unmarked-doc") == 1)
    return check.finish()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--root", default=None, help="被判仓根（默认从本文件发现）")
    parser.add_argument("--target", action="append", default=[],
                        help="只判指定文档（相对仓根，可重复）；缺省扫 docs/")
    parser.add_argument("--quiet", action="store_true", help="只打印汇总行")
    parser.add_argument("--selfcheck", action="store_true", help="注入缺陷证明门禁有效")
    govlib.add_baseline_argument(parser)
    govlib.add_ratchet_argument(parser)
    args = parser.parse_args(argv)

    if args.selfcheck:
        return selfcheck()

    human_only = govlib.ratchet_human_only(args)
    if human_only:
        print(f"USAGE ERROR: {' '.join(human_only)} 只给人用：CI（CI=1 或 --ci）下出现即用法错误。",
              file=sys.stderr)
        return EXIT_USAGE

    root = Path(args.root).resolve() if args.root else govlib.repo_root()
    if not root.is_dir():
        print(f"ENV ERROR: root 不存在：{root}", file=sys.stderr)
        return EXIT_ENV

    report = scan(root, explicit=args.target or None)
    baseline_path = govlib.baseline_path(root, GATE, args.baseline)
    baseline = govlib.Baseline(baseline_path).load()

    if args.write_baseline:
        revision = govlib.baseline_write(baseline, report.findings, root,
                                         allow_growth=args.allow_baseline_growth,
                                         reason=args.reason)
        print("\n".join(revision.lines))
        return revision.code

    missing = not baseline_path.is_file()
    new = (list(report.findings) if (args.no_baseline or missing)
           else baseline.filter_new(report.findings, strict=False))
    ledger = None
    if not args.no_baseline:
        ledger = govlib.baseline_check(baseline, report.findings, root,
                                       pass_on_stale=args.pass_on_stale,
                                       scanned=report.scanned)
        for line in ledger.lines:
            report.note(line)

    shown = Report(title=report.title,
                   findings=report.findings if args.list_all else new,
                   warnings=report.warnings, exempted=report.exempted,
                   skipped=report.skipped, notes=report.notes, scanned=report.scanned)
    rendered = shown.render()
    print(rendered.splitlines()[0] if args.quiet else rendered)
    counts = {"scanned": report.scanned,
              "judged": report.scanned - report.exempted.get("unmarked-doc", 0),
              "baseline": len(baseline.keys), "new": len(new),
              "stale": len(ledger.stale) if ledger else 0}
    print("counts: " + " ".join(f"{k}={v}" for k, v in counts.items()))
    code = report.exit_code(new)
    if ledger is not None and not ledger.ok:
        code = EXIT_BLOCKING
    return code


if __name__ == "__main__":
    raise SystemExit(govlib.run_gate(main))
