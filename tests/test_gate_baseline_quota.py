"""g21–g23 基线必须走 govlib 的 v2 配额，而不是「一键一律豁免」。

锁两件事：
* `--write-baseline` 写出的行是 `count:<n>`（同一 finding 出现两次 → count:2）；
* 额度内不报，超过额度时**整组全报**（ESLint bulk suppressions 口径）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "src" / "allin_governance" / "_gatesuite"
sys.path.insert(0, str(ROOT / "runtime"))
sys.path.insert(0, str(ROOT / "gates"))

import g21_doc_audit  # noqa: E402
import govlib  # noqa: E402


def _doc(repeats: int) -> str:
    body = "".join("该缺陷导致数据丢失。\n" for _ in range(repeats))
    return (
        "<!-- doc-role: conclusion -->\n# 审计\n\n"
        "## 审计范围\n范围。\n\n"
        "## 问题清单\n严重：x\n\n"
        "## 来源\nhttps://example.org/a\n\n"
        "## 疑点\n无。\n\n"
        "## 处置建议\n" + body
    )


def test_quota_suppresses_within_limit_and_reports_all_when_exceeded(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    doc = docs / "audit.md"
    doc.write_text(_doc(2), encoding="utf-8", newline="\n")

    report = g21_doc_audit.scan(tmp_path)
    e4 = [finding for finding in report.findings if finding.kind == "E4-unsourced"]
    assert len(e4) == 2 and len({finding.key for finding in e4}) == 1

    baseline = govlib.Baseline(tmp_path / "baseline.txt")
    revision = govlib.baseline_write(baseline, report.findings, tmp_path, reason="配额锁测")
    assert revision.ok
    text = baseline.path.read_text(encoding="utf-8")
    assert "count:2 " in text

    baseline.load()
    assert baseline.filter_new(report.findings, strict=False) == []

    doc.write_text(_doc(3), encoding="utf-8", newline="\n")
    over = g21_doc_audit.scan(tmp_path)
    e4_over = [finding for finding in over.findings if finding.kind == "E4-unsourced"]
    assert len(e4_over) == 3
    assert len(baseline.filter_new(over.findings, strict=False)) == 3
