#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""g23-skill-routing —— 技能路由卫生：触发词 + INDEX 唯一来源。

为什么是公共核判据
------------------
`WorkBuddy 工作原则` 把两件事写成硬要求：① 每个技能的 `description` 必须带
「触发词：」且列 5–12 个用户真实会说的词；② 技能清单的唯一来源是自动生成的
`INDEX.md`，不得在每次注入的策略文件里再维护一份副本。这两条都是**可机械判定**
的，而且 3 个仓都在用 `.workbuddy/skills`（allin / agent / moba_battle_platform），
满足 `SPEC-206` Q1 的「≥3 处复用」。

判据
----
S1 技能入口     每个技能目录必须有 `SKILL.md`。
S2 触发词        `description` 必须含「触发词：」段，且 5–12 个；`auto_load: true`
                 的技能豁免（它每任务注入，不参与路由，不需要触发词）。
S3 名称唯一     frontmatter `name` 非空，且全库不重复。
S4 INDEX 唯一   技能根必须有 `INDEX.md`；头部自述「共 N 个技能包」与目录数一致。
S5 登记对账     INDEX 每个技能目录恰好登记一次；不得登记不存在的目录。
S6 禁止副本     `SKILL.md` 内不得出现「≥5 个技能目录名」的 Markdown 表格——
                 那是把 INDEX 抄成第二真相源的典型形态；清单请指向 INDEX。

边界：只读；技能根不存在时记 SKIP（不是通过）。本门禁不判技能正文质量、
不判 description 文案好坏，只判路由所需的两个结构事实。

退出码：0 干净 / 1 基线之外的新阻断 / 2 用法错误 / 3 环境错误。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runtime"))

import govlib  # noqa: E402
from govlib import EXIT_BLOCKING, EXIT_ENV, EXIT_OK, EXIT_USAGE, Report  # noqa: E402

GATE = "g23-skill-routing"
TITLE = "skill routing hygiene (triggers + single source index)"
SKILLS_REL = ".workbuddy/skills"
NON_SKILL_DIRS = {"assets", "docs", "__pycache__", "node_modules", ".git"}
AUTO_LOAD = re.compile(r"^auto_load\s*:\s*true\s*$", re.IGNORECASE)
TRIGGERS = re.compile(r"触发词\s*[：:]\s*(.+)", re.DOTALL)
INDEX_ROW = re.compile(r"^\|\s*\d+\s*\|\s*(?:⚡\s*)?`([^`]+)`\s*\|", re.MULTILINE)
INDEX_COUNT = re.compile(r"共\s*\*\*(\d+)\*\*\s*个技能包")
NAME = re.compile(r"^name\s*:\s*(.+?)\s*$", re.MULTILINE)
TABLE_ROW = re.compile(r"^\|\s*`?([^|`]+?)`?\s*\|", re.MULTILINE)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def frontmatter(text: str) -> dict[str, str]:
    """只解析 SKILL.md 头部 YAML 的标量字段；不引 PyYAML（运行时零三方依赖）。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    key: str | None = None
    block: list[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", line)
        if match:
            if key:
                fields[key] = " ".join(block).strip()
            key, value = match.group(1), match.group(2).strip()
            if value in {">", "|", ">-", "|-"}:
                block = []
            else:
                fields[key] = value
                key = None
                block = []
        elif key and line.startswith((" ", "\t")):
            block.append(line.strip())
    if key:
        fields[key] = " ".join(block).strip()
    return fields


def trigger_count(description: str) -> tuple[int, bool]:
    """返回 (触发词数量, 是否声明了触发词段)。"""
    match = TRIGGERS.search(description)
    if not match:
        return 0, False
    raw = match.group(1)
    words = [item.strip().strip("。.;；") for item in re.split(r"[、,，;；\n]", raw)]
    return len([word for word in words if word]), True


def skill_dirs(root: Path) -> list[Path]:
    base = root / SKILLS_REL
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir()
                  if p.is_dir() and p.name not in NON_SKILL_DIRS)


def scan(root: Path) -> Report:
    report = Report(TITLE)
    base = root / SKILLS_REL
    dirs = skill_dirs(root)
    if not base.is_dir():
        report.skip("no-skills-root")
        return report
    names: dict[str, str] = {}
    exempt_local: set[str] = set()
    index_rows: dict[str, int] = {}
    index_path = base / "INDEX.md"
    index_text = read_text(index_path) if index_path.is_file() else ""
    if index_text:
        for name in INDEX_ROW.findall(index_text):
            index_rows[name] = index_rows.get(name, 0) + 1

    for folder in dirs:
        report.scanned += 1
        skill = folder / "SKILL.md"
        if not skill.is_file():
            report.block("S1-missing-skill-md", f"{SKILLS_REL}/{folder.name}", 0,
                         "目录里没有 SKILL.md")
            continue
        text = read_text(skill)
        head = frontmatter(text)
        registered = folder.name in index_rows
        if not registered and not head.get("version", "").strip():
            # 技能库的既定口径：本机有、本仓库不收的技能不计入 INDEX。
            # 它们通常没有 version；把「未发布」与「漏登记」分开，避免用
            # 一条 S5 把 17 个本机专属技能全判红（噪音会让门禁被关掉）。
            report.exempt("local-only")
            exempt_local.add(folder.name)
            continue
        if not registered:
            report.block("S5-unregistered", f"{SKILLS_REL}/INDEX.md", 1,
                         f"{folder.name} 有 version 但未登记")
        name = head.get("name", "").strip()
        if not name:
            report.block("S3-missing-name", f"{SKILLS_REL}/{folder.name}/SKILL.md", 1,
                         "frontmatter 缺 name")
        elif name in names and names[name] != folder.name:
            report.block("S3-duplicate-name", f"{SKILLS_REL}/{folder.name}/SKILL.md", 1,
                         f"name={name} 已被 {names[name]} 使用")
        else:
            names[name] = folder.name

        if not AUTO_LOAD.search(text):
            count, declared = trigger_count(head.get("description", ""))
            if not declared:
                report.block("S2-missing-triggers", f"{SKILLS_REL}/{folder.name}/SKILL.md", 1,
                             "description 没有「触发词：」段")
            elif count < 5 or count > 12:
                report.block("S2-trigger-count", f"{SKILLS_REL}/{folder.name}/SKILL.md", 1,
                             f"触发词 {count} 个（要求 5–12）")

        # S6：SKILL.md 内的表格如果列了 ≥5 个真实技能目录名，就是清单副本。
        cells = [cell.strip() for cell in TABLE_ROW.findall(text)]
        copied = len({cell for cell in cells if cell in {d.name for d in dirs}})
        if copied >= 5:
            report.block("S6-index-copy", f"{SKILLS_REL}/{folder.name}/SKILL.md", 1,
                         f"表格里列了 {copied} 个技能目录名；清单应指向 INDEX.md")

    if not index_path.is_file():
        report.block("S4-missing-index", f"{SKILLS_REL}/INDEX.md", 0, "缺 INDEX.md")
    else:
        declared = INDEX_COUNT.search(index_text)
        if not declared:
            report.block("S4-index-count", f"{SKILLS_REL}/INDEX.md", 1,
                         "头部缺「共 **N** 个技能包」自述")
        elif int(declared.group(1)) != len(index_rows):
            report.block("S4-index-count", f"{SKILLS_REL}/INDEX.md", 1,
                         f"头部自述 {declared.group(1)} 个，INDEX 实际登记 {len(index_rows)} 个")
        for folder in dirs:
            if folder.name in exempt_local:
                continue
            hits = index_rows.get(folder.name, 0)
            if hits == 0:
                report.block("S5-unregistered", f"{SKILLS_REL}/INDEX.md", 1,
                             f"{folder.name} 未登记")
            elif hits > 1:
                report.block("S5-registered-twice", f"{SKILLS_REL}/INDEX.md", 1,
                             f"{folder.name} 登记了 {hits} 次")
        for name in index_rows:
            if not (base / name).is_dir():
                report.block("S5-stale-entry", f"{SKILLS_REL}/INDEX.md", 1,
                             f"登记了不存在的目录 {name}")
    return report


def selfcheck() -> int:
    check = govlib.SelfCheck(GATE)
    import tempfile
    with tempfile.TemporaryDirectory(prefix="gov-g23-") as tmp:
        root = Path(tmp)
        base = root / SKILLS_REL
        base.mkdir(parents=True)

        def skill(name: str, triggers: str, extra: str = "", version: bool = True) -> None:
            folder = base / name
            folder.mkdir()
            lines = ["---", "name: %s" % name, "description: |", "  %s" % triggers]
            if version:
                lines.append("version: 1.0.0")
            lines.extend([extra.rstrip("\n"), "---", "# %s" % name, ""])
            (folder / "SKILL.md").write_text("\n".join(lines),
                                             encoding="utf-8", newline="\n")

        skill("alpha", "触发词：做甲、做乙、做丙、做丁、做戊")
        skill("beta", "触发词：做己、做庚、做辛、做壬、做癸")
        # 额外 3 个真实技能，供 S6「表格抄了 ≥5 个目录名」夹具使用。
        for extra in ("copy1", "copy2", "copy3"):
            skill(extra, "触发词：a、b、c、d、e")
        # 本机专属（无 version、不进 INDEX）应被豁免，不得算漏登记。
        skill("local-only", "没有触发词也无所谓", version=False)
        rows = "".join(
            "| %d | `%s` | 1.0 | x |\n" % (index, name)
            for index, name in enumerate(("alpha", "beta", "copy1", "copy2", "copy3"), 1))
        (base / "INDEX.md").write_text(
            "# 索引\n\n> 共 **5** 个技能包\n\n" + rows,
            encoding="utf-8", newline="\n")
        report = scan(root)
        check.quiet("clean skill library", bool(report.findings))

        defects = {
            "S1": lambda: (base / "gamma").mkdir(),
            "S2": lambda: skill("delta", "没有触发词段"),
            "S3": lambda: skill("epsilon", "触发词：a、b、c、d、e", "name: alpha\n"),
            "S4": lambda: (base / "INDEX.md").write_text(
                "# 索引\n\n> 共 **9** 个技能包\n\n| 1 | `alpha` | 1.0 | x |\n",
                encoding="utf-8", newline="\n"),
            "S5": lambda: (base / "INDEX.md").write_text(
                "# 索引\n\n> 共 **2** 个技能包\n\n| 1 | `alpha` | 1.0 | x |\n",
                encoding="utf-8", newline="\n"),
            "S6": lambda: skill("zeta", "触发词：a、b、c、d、e",
                                "| alpha |\n| beta |\n| copy1 |\n| copy2 |\n| copy3 |\n"),
        }
        for name, inject in defects.items():
            backup = (base / "INDEX.md").read_text(encoding="utf-8")
            made = set()
            before = {p.name for p in base.iterdir()}
            try:
                inject()
                after = {p.name for p in base.iterdir()}
                made = after - before
                single = scan(root)
                check.detects(name, any(f.kind.startswith(name) for f in single.findings))
            finally:
                for folder in made:
                    path = base / folder
                    if path.is_dir():
                        for item in path.iterdir():
                            item.unlink()
                        path.rmdir()
                (base / "INDEX.md").write_text(backup, encoding="utf-8", newline="\n")
    return check.finish()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--root", default=None, help="被判仓根（默认从本文件发现）")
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

    report = scan(root)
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
    print("counts: scanned=%d baseline=%d new=%d stale=%d skipped=%d" % (
        report.scanned, len(baseline.keys), len(new),
        len(ledger.stale) if ledger else 0, sum(report.skipped.values())))
    code = report.exit_code(new)
    if ledger is not None and not ledger.ok:
        code = EXIT_BLOCKING
    return code


if __name__ == "__main__":
    raise SystemExit(govlib.run_gate(main))
