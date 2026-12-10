"""Gate g19 -- documentation is a test suite: every claim it makes must resolve.

Docs rot in one specific direction. A command stops working because a script
moves one directory down; a path keeps being quoted long after the file was
renamed; an ``npm run <x>`` survives the script it named. Nobody notices,
because prose is not executed -- the reader discovers the lie at the worst
possible moment, in the middle of an incident.

Docs-as-tests is the cheap fix: a document is a set of assertions about the
repository, so run the assertions. This gate checks the three claims a doc
can make that this repository can actually verify:

* ``command-target`` -- a command inside a fenced block (``python x.py``,
  ``node x.js``, ``bash x.sh``) must point at a file that exists;
* ``npm-script`` -- ``npm run <name>`` must name a script that exists in the
  ``package.json`` chain (the doc's own package, up to the root one);
* ``path-ref`` -- a repository-relative path (``tools/...``, ``docs/...``) must
  point at something that exists.

Two carve-outs keep this honest instead of noisy, and both are counted so they
stay visible:

* **Frozen and foreign trees are out of scope.** ``docs/md/`` is the frozen
  history tree (the same carve-out ``docs_index`` already makes), ``vendor/``
  is somebody else's source, and ``.workbuddy/skills/`` describes *other*
  repositories' scripts. A gate that judges text it cannot resolve produces
  noise, and noise gets the gate switched off.
* **Records are snapshots, not promises.** ``docs/记录/`` is exempt from
  ``path-ref`` on purpose: a dated audit that says ``tools/pp_cli.py`` is
  describing a sibling repository *as it was that day*. 规范 and 事实源 are the
  opposite -- they claim what is true *now*, so they are judged in full.
* **A deprecated spec is evidence, not a promise.** SPEC-005 §121 fixes the
  status vocabulary as ``生效 / 草案 / 冻结 / 已废弃`` and says plainly: *废弃不删除，
  改状态并在正文首行写明替代者*. A spec marked ``已废弃`` is kept on purpose, and its
  body still names files that no longer exist -- that is the point, it describes
  something retired. Judging it would force the cruel choice between deleting
  evidence and writing fiction, so it leaves the judged corpus and is counted.

Resolution is deliberately generous before it is strict. A doc may write a
command relative to the repository root, relative to its own directory, or with
a leading ``/`` meaning "from the root" -- all three are accepted. What is never
accepted is a target that exists nowhere.

The baseline of this gate is the pilot for the **bidirectional ratchet**
(``govlib.baseline_write`` / ``govlib.baseline_check``, 口径 ADR-0011 §D1): a
one-way baseline only answers "is this finding old", and it fails silently in two
directions -- it grows whenever somebody re-freezes without reviewing (hiding new
defects in the default), and it rots when a fixed key is never pruned (until
nobody trusts the ledger). So ``--write-baseline`` refuses a **pure growth** (old
key set is a proper subset of the new one: nothing was fixed, the file just got
fatter) unless ``--allow-baseline-growth`` is given, while a mixed write -- some
fixed, some newly taken over -- is allowed but must print ``-fixed``/``+new``
first. A default run fails when a baseline key no longer fires, naming it, unless
``--pass-on-stale`` is given -- and that switch, like ``--allow-baseline-growth``,
is a **usage error (exit 2) under CI** (``CI=1`` or ``--ci``), because a
permanently passed stale key is a ledger nobody can trust. Every check run also
prints a machine-readable ``scanned=/baseline=/stale=/new=`` line: without numbers,
"12 findings" and "none" look identical in a log that only has exit codes.

The other 16 baselines are deliberately left on the one-way semantics for now
(2.4.x wires them to the same functions); flipping them all at once would turn a
batch of consuming repositories red for a policy change they never reviewed. The
key format (``count:<n>``) and the baseline header metadata of D1.1/D1.3 are also
deferred to that batch: they change 17 files' format and need a migration path,
and landing them on the single pilot would turn "pilot first" into "pilot breaks
the format".

Exit codes follow the governance vocabulary: 0 clean, 1 blocking finding,
2 usage error, 3 environment error. A refused baseline write and a stale ledger
both exit 1: the command line was legal, the policy says no. A human-only switch
under CI exits 2: there the command line itself is the problem.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runtime"))

import govlib  # noqa: E402  (path is fixed up immediately above)
from govlib import EXIT_BLOCKING, EXIT_ENV, EXIT_USAGE, Report  # noqa: E402

GATE = "g19-docs-refs"
TITLE = "governance: documentation claims resolve to something that exists"

# Trees this gate cannot judge: frozen history, foreign source, and skill packs
# that document other repositories.
OUT_OF_SCOPE = (".workbuddy/", "vendor/", "docs/md/", "docs/历史/")
# ASCII alias directories are junctions onto the Chinese category dirs; judging
# them would judge the same content twice.
ALIAS_DIRS = {"spec", "facts", "records", "历史"}
# Records are dated snapshots; they are exempt from path-ref, not from commands.
SNAPSHOT_SCOPES = ("docs/记录/", "audit-fragments/")
# Runtime evidence is produced by the gates, never committed; a doc pointing at
# it is describing output, not promising a file exists.
RUNTIME_OUTPUT = ("tools/gate/audit/",)

#: SPEC-001 铁律 6 的「门禁同源」：机器事实的「写权限」与「校验范围」都按 hostname
#: 收敛。异机分区文件既不该由本机改写（铁律 6 核心禁令），它的 path-ref / command
#: 也就不在本门禁管辖内。g20-facts 早就是这么做的（只校验 stem == hostname 那份），
#: g19 此前漏了这条 —— 于是它逼本机 agent 去改他机文件，唯一的绿法就是违反铁律 6。
#: 一个"只能靠违规满足"的门禁是坏门禁。
MACHINE_FACTS = "docs/事实源/机器/"

# SPEC-005 §121 的状态闭集：生效 / 草案 / 冻结 / 已废弃。
DEPRECATED = "已废弃"
STATUS = re.compile(r"\*\*状态\*\*\s*\*{0,2}([^\s*｜|]+)")
STATUS_SCAN_LINES = 20          # 状态写在头部，前 20 行足够，不必全文扫

FENCE = re.compile(r"^```([A-Za-z0-9]*)\s*$")
SHELLISH = ("bash", "sh", "shell", "console", "python", "bat", "ps1", "powershell")
# 扩展名按「长在前」排列 + 词尾边界：否则 `mcp-actions.jsonl` 会被 `js` 分支截成
# `mcp-actions.js`、`hooks.json` 被截成 `hooks.js` —— 门禁自己制造假红。
COMMAND = re.compile(
    r"^\s*(?:\$|>)?\s*(python3?|node|bash|sh)\s+([A-Za-z0-9_./\-]+?\.(?:mjs|jsonl|py|ts|js|sh))(?![A-Za-z0-9_.\-])")
NPM_RUN = re.compile(r"^\s*(?:\$|>)?\s*npm run ([A-Za-z0-9_:.\-]+)\b")
PATH_REF = re.compile(
    r"(?<![A-Za-z0-9_./\-])"
    r"(?:(?P<repo>[a-z0-9][a-z0-9_\-]*):)?"
    r"((?:docs|tools|scripts|platform|kernel|preset|architecture)"
    r"/[A-Za-z0-9_./\-]+?\.(?:jsonl|yaml|yml|mjs|json|md|py|sh|ts|js|ps1|txt))(?![A-Za-z0-9_.\-])")
TOP_LEVEL = ("docs", "tools", "scripts", "platform", "kernel", "preset", "architecture")


def read_text(path: Path) -> str | None:
    """One file as UTF-8 text, or None when it is missing. Encoding is explicit."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def declared_status(text: str) -> str:
    """The status a 规范 declares in its header, or '' when it declares none."""
    for line in text.splitlines()[:STATUS_SCAN_LINES]:
        match = STATUS.search(line)
        if match:
            return match.group(1)
    return ""


def corpus(root: Path, files: list[str]) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """(judged, snapshot-markdown, foreign-machine docs) as repository-relative paths.

    ``foreign`` carries ``(rel, stem)`` so the caller can report *which* machine a
    skipped file belongs to instead of dropping it silently: a gate that forgets
    what it did not look at cannot be trusted about what it did.
    """
    me = govlib.current_machine()
    judged: list[str] = []
    exempt: list[str] = []
    foreign: list[tuple[str, str]] = []
    for rel in files:
        if not rel.endswith(".md"):
            continue
        if rel.startswith(OUT_OF_SCOPE):
            continue
        parts = rel.split("/")
        if len(parts) > 2 and parts[0] == "docs" and parts[1] in ALIAS_DIRS:
            continue
        stem = machine_stem(rel)
        if stem is not None and stem.lower() != me:
            foreign.append((rel, stem))
            continue
        (exempt if rel.startswith(SNAPSHOT_SCOPES) else judged).append(rel)
    return judged, exempt, foreign


def machine_stem(rel: str) -> str | None:
    """The machine a partition doc belongs to, or None when it is not one.

    Both layouts are recognised: the 2026-11-06 one-folder-per-machine form
    ``docs/事实源/机器/<STEM>/…`` and the older flat ``docs/事实源/机器/<STEM>.md``.
    The *folder* names the machine, not the file: month ledgers and attachments
    under the same folder are equally that machine's business.
    """
    if not rel.startswith(MACHINE_FACTS):
        return None
    head = rel[len(MACHINE_FACTS):].split("/")[0]
    if head.endswith(".md"):
        head = head[:-3]
    return head or None


def resolves(root: Path, doc: str, spec: str) -> bool:
    """True when ``spec`` names a file under any of the conventions a doc may use."""
    doc_dir = (root / doc).parent
    bases = [root, doc_dir, doc_dir.parent]
    for base in bases:
        for candidate in (base / spec, base / spec.lstrip("/")):
            if candidate.is_file():
                return True
    return False


def scripts_chain(root: Path, doc: str) -> set[str]:
    """Every npm script name from the doc's own package.json up to the root one."""
    names: set[str] = set()
    directory = (root / doc).parent
    for _ in range(8):
        package = directory / "package.json"
        text = read_text(package) if package.is_file() else None
        if text:
            try:
                names.update(json.loads(text).get("scripts", {}))
            except ValueError:
                pass  # an unparsable package.json contributes nothing, and is not our claim to judge
        if directory == root:
            break
        directory = directory.parent
    return names


def scan_doc(root: Path, rel: str, report: Report, judge_paths: bool) -> None:
    text = read_text(root / rel)
    if text is None:
        report.skip(f"unreadable ({rel})")
        return
    in_fence = False
    language = ""
    for number, line in enumerate(text.splitlines(), 1):
        fence = FENCE.match(line)
        if fence:
            in_fence, language = (True, fence.group(1).lower()) if not in_fence else (False, "")
            continue
        if in_fence and language in SHELLISH:
            command = COMMAND.search(line)
            if command and not resolves(root, rel, command.group(2)):
                report.block("command-target", rel, number,
                             f"`{command.group(0).strip()}` -> no such file ({command.group(2)})")
            npm = NPM_RUN.search(line)
            if npm and npm.group(1) not in scripts_chain(root, rel):
                report.block("npm-script", rel, number,
                             f"`npm run {npm.group(1)}` -> no such script in the package.json chain")
        if judge_paths:
            for match in PATH_REF.finditer(line):
                target = match.group(2)
                repo = match.group("repo")
                if repo:
                    # 跨仓引用：历史遗留（本仓从 allin 拆出后以依赖形式回归）
                    base = Path(__import__("os").environ.get("ALLIN_REPOS_ROOT") or root.parent)
                    if (base / repo / target).is_file():
                        report.exempt("cross-repo ref")
                    else:
                        report.block("cross-repo-missing", rel, number,
                                     f"{repo}:{target} not found under {base.name}/")
                    continue
                if target.startswith(RUNTIME_OUTPUT):
                    continue
                if not resolves(root, rel, target):
                    report.block("path-ref", rel, number, f"path does not exist: {target}")


def run(root: str, args: argparse.Namespace) -> Report:
    base = Path(root)
    report = Report(title=TITLE)
    files = govlib.tracked_files(base)
    judged, snapshots, foreign = corpus(base, files)
    report.scanned = len(judged)
    # 异机分区文件：豁免但记数（skipped ≠ pass，也别静默丢弃）。
    for _rel, stem in foreign:
        report.exempt(f"other-machine facts ({stem}) — SPEC-001 铁律 6 门禁同源", 1)
    for rel in judged:
        head = read_text(base / rel) or ""
        if declared_status(head) == DEPRECATED:
            # 已废弃的规范是留档证据，不是当下承诺；判它等于逼人在「删证据」和「编内容」之间选。
            report.exempt(f"deprecated spec ({rel})", 1)
            continue
        scan_doc(base, rel, report, judge_paths=True)
    # A record may still promise a command; only its path references are a snapshot.
    for rel in snapshots:
        scan_doc(base, rel, report, judge_paths=False)
        report.exempt("record-snapshot (path-ref not judged)", 1)
    for scope in OUT_OF_SCOPE:
        count = sum(1 for rel in files
                    if rel.endswith(".md") and rel.startswith(scope))
        if count:
            report.exempt(f"out-of-scope tree ({scope})", count)
    return report


# --------------------------------------------------------------------------- #
# self-check
# --------------------------------------------------------------------------- #

FIXTURE_DOC = """# SPEC-900 fixture

```bash
python tools/{script}.py --root .
npm run {script_name}
```

See `docs/{doc}` for the detail.
"""

# 一份已废弃的规范：正文里的失效路径是留档证据，不是当下的谎话。
DEPRECATED_DOC = """# SPEC-901 fixture (deprecated)

> **编号** SPEC-901 ｜ **效力** 操作规范 ｜ **状态** 已废弃

本文描述的对象已退役，正文中这条路径指向已删除的东西：`tools/ghost.py`
"""

# 一台机器的分区文件：正文引一条"本机不存在"的脚本。他机那份必须被豁免，
# 本机那份必须被判 —— 一个把两边都放过的豁免，比没有豁免更糟。
MACHINE_DOC = """# {stem} 分区

```bash
python tools/ghost.py --root .
```

见 `docs/GHOST.md`。
"""

SELFCHECK_CASES = [
    ("clean", True),
    ("command-missing", False),
    ("npm-missing", False),
    ("path-missing", False),
    ("deprecated-spec", True),
    # SPEC-001 铁律 6「门禁同源」的两面：异机豁免，本机照判。
    ("other-machine-facts", True),
    ("own-machine-drift", False),
]


def build_fixture(kind: str, sandbox: govlib.Sandbox) -> None:
    if kind in ("other-machine-facts", "own-machine-drift"):
        # 他机用一个人造 stem（绝不会等于本机 hostname）；本机用真 hostname，
        # 用来证明豁免没有把手伸到自己身上。
        stem = "DESKTOP-OTHERBOX" if kind == "other-machine-facts" else govlib.current_machine()
        sandbox.write(f"docs/事实源/机器/{stem}/{stem}.md", MACHINE_DOC.format(stem=stem))
        return
    script = "real" if kind != "command-missing" else "ghost"
    script_name = "check" if kind != "npm-missing" else "nosuchscript"
    doc = "INDEX.md" if kind != "path-missing" else "GHOST.md"
    sandbox.write("package.json", json.dumps({"scripts": {"check": "echo hi"}}))
    sandbox.write("docs/INDEX.md", "# index\n")
    if kind != "command-missing":
        sandbox.write("tools/real.py", "print('hi')\n")
    if kind == "deprecated-spec":
        # 故意不建 tools/ghost.py：已废弃规范里的失效路径必须被豁免，而不是被修好。
        sandbox.write("docs/规范/SPEC-901-deprecated.md", DEPRECATED_DOC)
        return
    sandbox.write("docs/规范/SPEC-900-fixture.md",
                  FIXTURE_DOC.format(script=script, script_name=script_name, doc=doc))


def selfcheck() -> int:
    check = govlib.SelfCheck(gate=GATE)
    for kind, expect_clean in SELFCHECK_CASES:
        with govlib.Sandbox() as sandbox:
            build_fixture(kind, sandbox)
            report = run(str(sandbox.path), argparse.Namespace())
            flagged = bool(report.findings)
            if expect_clean:
                if flagged:
                    print(f"  detail: {[f'{f.kind}:{f.text}' for f in report.findings][:3]}")
                check.quiet(kind, flagged)
            else:
                check.detects(kind, flagged)
    # 基线棘轮的自证：单向棘轮从没被证过"它会拒绝变长"，双向棘轮把五组负对照
    # 放在 govlib 里一次定义（2.4.x 铺开时每道门禁一次调用就有同一份证明）。
    govlib.ratchet_selfcheck(check)
    return check.finish()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--root", default=None, help="work tree to judge (default: discovered from this file)")
    parser.add_argument("--quiet", action="store_true", help="print the summary line only")
    parser.add_argument("--selfcheck", action="store_true", help="inject fixtures and prove the gate works")
    govlib.add_baseline_argument(parser)
    # 试点：双向棘轮的两开关只装在 g19（2.4.x 再逐门禁接线，见 govlib.add_ratchet_argument）。
    govlib.add_ratchet_argument(parser)
    args = parser.parse_args(argv)
    govlib.configure_stdio()
    if args.selfcheck:
        return selfcheck()
    # ADR-0011 D1.4：人手开关在 CI 下是**用法错误**（exit 2），不是放行。
    # 判在参数解析这一步、判在跑判据之前 —— 宁可红在参数解析，不要绿在语义。
    human_only = govlib.ratchet_human_only(args)
    if human_only:
        print(f"USAGE ERROR: {' '.join(human_only)} 只给人用：CI（CI=1 或 --ci）下出现即用法错误。"
              "账本要收就用 --write-baseline 收账；把失真设成常态不叫放行。", file=sys.stderr)
        return EXIT_USAGE
    root = Path(args.root).resolve() if args.root else govlib.repo_root()
    if not root.is_dir():
        print(f"ENV ERROR: root 不存在：{root}")
        return EXIT_ENV
    report = run(str(root), args)
    # 2026-11-25：基线以**仓根**为基准，不再以包的安装位置为基准。
    # 旧写法 `govlib.GOVERNANCE_DIR / "baseline" / …` 在跑已安装的包时指向
    # site-packages：基线不进 git ⇒ 不可评审、不可版本化，棘轮能力整体失效。
    baseline_path = govlib.baseline_path(root, GATE, args.baseline)
    baseline = govlib.Baseline(baseline_path).load()
    if args.write_baseline:
        # 双向棘轮（2026-11-25，借鉴 ESLint bulk suppressions）：写基线默认**拒绝变长**。
        # 拒绝时不碰文件，退出非 0，并把"差几个键、差在哪、要放行加什么开关"说清楚。
        revision = govlib.baseline_write(baseline, report.findings, root,
                                         allow_growth=args.allow_baseline_growth,
                                         reason=args.reason)
        print("\n".join(revision.lines))
        return revision.code
    missing_baseline = not baseline_path.is_file()
    # strict=False：账本的缺陷（缺头 / 过期键）要**打印出来**再由本函数写进退出码；
    # 抛异常会把已经攒好的报告行丢掉（其余 18 道门禁走默认的 strict=True，见 govlib）。
    new = (list(report.findings) if (args.no_baseline or missing_baseline)
           else baseline.filter_new(report.findings, strict=False))
    # 双向棘轮的另一半：查账。基线里当下已不再命中的键 = 过期账单，默认判红。
    # --no-baseline 是"当没有棘轮"，此刻查账没有意义（和无视基线自相矛盾）。
    ledger = None
    if not args.no_baseline:
        ledger = govlib.baseline_check(baseline, report.findings, root,
                                       pass_on_stale=args.pass_on_stale,
                                       scanned=report.scanned)
        for line in ledger.lines:
            report.note(line)
    shown = Report(title=report.title, findings=report.findings if args.list_all else new,
                   exempted=report.exempted, skipped=report.skipped, notes=report.notes,
                   scanned=report.scanned)
    print(shown.render().splitlines()[0] if args.quiet else shown.render())
    if ledger is not None and args.quiet and (ledger.stale or ledger.state == govlib.BASELINE_ABSENT
                                              or not ledger.ok):
        # --quiet 只留首行；「棘轮失效」「账本过期」「基线头不完整」都不能被折掉，补到 stderr。
        for line in ledger.lines:
            print(f"  {line}", file=sys.stderr)
    code = report.exit_code(new)
    if ledger is not None and not ledger.ok:
        # 账本失真本身就是阻断项：**过期键**与**新格式缺头**都与"有没有新问题"无关。
        # 这里必须读 ledger.ok，而不是只看「有没有新问题」—— 否则一份没有签名的
        # 基线会安静地继续抑制，红不红取决于运气。
        code = EXIT_BLOCKING
    return code


if __name__ == "__main__":
    raise SystemExit(govlib.run_gate(main))
