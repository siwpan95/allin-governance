#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""g22-review-evidence —— 评审意见的证据与置信度门禁。

为什么需要它
------------
评审最大的风险不是「没意见」，而是**编出一条看似专业的 `file:line`**。
`评审委员会` 技能把这条写成硬规则：每条 finding 必须给 `file:line` 或可验证事实，
给不出来就必须降到 1–3 分并放进「附录·未验证」，不得当确定结论输出。
治理仓原有的 `g21` 只判审计报告的章节/锚点/数量，不判**每条意见的置信度**；
本门禁补这一层，只判头部声明 `doc-role: review` 的文档。

判据
----
R1 置信度必填   问题清单/发现/评审意见段内的条目行必须有 `置信度 n/10`。
R2 置信度范围   1–10，越界阻断（0 或 11 都是「打分器坏了」）。
R3 证据或降级   每条 finding 必须有 `file:line` 锚点，或有实测/报错/输出/git 记录
                这类可验证事实；两者都没有就必须显式写「未验证」。
R4 未验证区     标题含「未验证/附录」的段内，置信度必须 ≤3（1–3 = 纯猜测/有迹象）。
R5 锚点可解析   复用 `doc_evidence.resolve_anchor`：文件存在、行号不越界、
                同名候选多个报歧义交人工；代码块跳过。

严重程度**不判**：评审委员会用四级（严重/高/中/低），治理仓用三级
（error/warn/info）。两套词汇各有消费者，强行统一只会制造映射表；本门禁只上提
「证据 + 置信度」这条跨体系成立的部分。

退出码：0 干净 / 1 基线之外的新阻断 / 2 用法错误 / 3 环境错误。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runtime"))

import doc_evidence  # noqa: E402
import govlib  # noqa: E402
from doc_evidence import (  # noqa: E402
    ANCHOR,
    SKIP_DIRS,
    all_files,
    resolve_anchor,
    section_body,
    sections,
    without_fences,
)
from govlib import EXIT_BLOCKING, EXIT_ENV, EXIT_OK, EXIT_USAGE, Report  # noqa: E402

GATE = "g22-review-evidence"
TITLE = "review findings cite evidence and confidence"
MARKER = "doc-role: review"

FINDING_SECTIONS = ("问题清单", "发现", "评审意见", "意见清单", "问题与建议")
UNVERIFIED_SECTIONS = ("未验证", "附录")
FINDING_LINE = ("[", "- ", "* ", "1.", "2.", "3.", "4.", "5.", "6.", "7.", "8.", "9.")
VERIFIABLE = ("实测", "报错", "输出", "日志", "git ", "复现", "traceback")
CONFIDENCE = re.compile(r"置信度[^0-9]{0,6}(\d{1,2})\s*/\s*10")


def read_docs(root: Path, explicit: list[str] | None = None) -> list[Path]:
    if explicit:
        return [(root / item).resolve() for item in explicit]
    docs = root / "docs"
    if not docs.is_dir():
        return []
    return sorted(p for p in docs.rglob("*.md")
                  if p.is_file() and not any(part in SKIP_DIRS for part in p.parts))


def check_document(doc: Path, root: Path, files: list[Path], cache: dict[str, int],
                   report: Report) -> None:
    text = doc_evidence.read_text(doc)
    lines = without_fences(text)
    rel = doc.relative_to(root).as_posix() if doc.is_relative_to(root) else doc.name
    secs = sections(lines)

    # R5：先判所有锚点，和 g21 共用同一份解析判据。
    for line_no, line in enumerate(lines, 1):
        for match in ANCHOR.finditer(line):
            raw, first, last = match.group(1), int(match.group(2)), match.group(3)
            end = int(last) if last else first
            state, total = resolve_anchor(raw, doc, root, files, cache)
            if state == "missing":
                report.block("R5-anchor-missing", rel, line_no, f"{raw}:{first}")
            elif state == "ambiguous":
                report.block("R5-anchor-ambiguous", rel, line_no,
                             f"{raw}:{first}（仓内同名候选多个，交人工）")
            elif total and end > total:
                report.block("R5-line-out-of-range", rel, line_no,
                             f"{raw}:{first}（实际 {total} 行）")

    for heading, start, end in secs:
        is_findings = any(word in heading for word in FINDING_SECTIONS)
        is_unverified = any(word in heading for word in UNVERIFIED_SECTIONS)
        if not (is_findings or is_unverified):
            continue
        for line_no, line in section_body(lines, start, end):
            stripped = line.strip()
            if not stripped or not stripped.startswith(FINDING_LINE):
                continue
            score = CONFIDENCE.search(stripped)
            if not score:
                report.block("R1-confidence-missing", rel, line_no, stripped[:120])
                continue
            value = int(score.group(1))
            if value < 1 or value > 10:
                report.block("R2-confidence-range", rel, line_no,
                             f"置信度 {value}/10（只认 1–10）")
            if is_unverified and value > 3:
                report.block("R4-unverified-too-confident", rel, line_no,
                             f"未验证区给了 {value}/10（只允许 1–3）")
            has_anchor = bool(ANCHOR.search(stripped))
            has_fact = any(mark in stripped for mark in VERIFIABLE)
            if not (has_anchor or has_fact or "未验证" in stripped):
                report.block("R3-evidence-missing", rel, line_no, stripped[:120])


def scan(root: Path, *, explicit: list[str] | None = None) -> Report:
    report = Report(TITLE)
    files = all_files(root)
    cache: dict[str, int] = {}
    for doc in read_docs(root, explicit):
        if not doc.is_file():
            report.skip("missing-target")
            continue
        text = doc_evidence.read_text(doc)
        report.scanned += 1
        if MARKER not in "\n".join(text.splitlines()[:20]):
            report.exempt("unmarked-doc")
            continue
        check_document(doc, root, files, cache, report)
    return report


def selfcheck() -> int:
    check = govlib.SelfCheck(GATE)
    import tempfile
    with tempfile.TemporaryDirectory(prefix="gov-g22-") as tmp:
        root = Path(tmp)
        (root / "src").mkdir()
        (root / "src" / "sample.py").write_text("a\nb\nc\nd\ne\n", encoding="utf-8", newline="\n")
        docs = root / "docs"
        docs.mkdir()
        clean = (
            "<!-- doc-role: review -->\n# 评审意见\n\n"
            "## 问题清单\n"
            "- [重要] [置信度 8/10] 循环无锁 — 证据(src/sample.py:2 的 while)\n"
            "\n## 附录·未验证\n"
            "- [低] [置信度 2/10] 疑似还有一处 — 未验证\n"
        )
        (docs / "clean.md").write_text(clean, encoding="utf-8", newline="\n")
        report = scan(root)
        check.quiet("clean review document", bool(report.findings))

        defects = {
            "R1": clean.replace(" [置信度 8/10]", ""),
            "R2": clean.replace("[置信度 8/10]", "[置信度 11/10]"),
            "R3": clean.replace(" — 证据(src/sample.py:2 的 while)", ""),
            "R4": clean.replace("[低] [置信度 2/10]", "[低] [置信度 8/10]"),
            "R5": clean.replace("src/sample.py:2", "src/sample.py:99"),
        }
        for name, body in defects.items():
            (docs / f"{name}.md").write_text(body, encoding="utf-8", newline="\n")
            single = scan(root, explicit=[f"docs/{name}.md"])
            check.detects(name, any(f.kind.startswith(name) for f in single.findings))
            (docs / f"{name}.md").unlink()

        (docs / "unmarked.md").write_text(clean.replace(MARKER, "doc-role: note"),
                                          encoding="utf-8", newline="\n")
        exempt = scan(root, explicit=["docs/unmarked.md"])
        check.detects("unmarked review document is not judged",
                      not exempt.findings and exempt.exempted.get("unmarked-doc") == 1)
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
    print("counts: scanned=%d judged=%d baseline=%d new=%d stale=%d" % (
        report.scanned, report.scanned - report.exempted.get("unmarked-doc", 0),
        len(baseline.keys), len(new), len(ledger.stale) if ledger else 0))
    code = report.exit_code(new)
    if ledger is not None and not ledger.ok:
        code = EXIT_BLOCKING
    return code


if __name__ == "__main__":
    raise SystemExit(govlib.run_gate(main))
