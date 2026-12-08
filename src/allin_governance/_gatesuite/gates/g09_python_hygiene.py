"""Gate g09 -- Python-side encoding and escape discipline.

Three recorded accident classes, each now an exit code:

* ``WIN1252``/GBK defaults: ``json.load(open(path))`` reads and writes the wrong
  encoding on a Chinese Windows console, silently writing a file that later
  fails to parse. Every text open must name ``utf-8``.
* escape artefacts: a Windows-looking path inside a non-raw string turns
  ``\\a`` into BEL and ``\\d`` into a mere warning; compiling with
  ``-W error::SyntaxWarning`` promotes those silent mistakes to failures.
* console crashes: a CLI that prints non-ASCII without reconfiguring stdout dies
  with UnicodeEncodeError on a GBK console -- and never when output is piped.

Scope: tracked ``*.py`` files outside vendored and archived trees.

Exit codes follow the governance vocabulary: 0 clean, 1 blocking finding,
2 usage error, 3 environment error.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runtime"))

import govlib  # noqa: E402  (path is fixed up immediately above)
from govlib import EXIT_BLOCKING, EXIT_OK, Baseline, Report  # noqa: E402

GATE = "g09-python-hygiene"
TITLE = "governance: Python encoding, escape, and console discipline"

EXEMPT_PREFIXES = (".agents/notes/archived/", "vendor/", "node_modules/")

#: Text I/O that must name its encoding. Binary variants are excluded: they take
#: no encoding argument at all.
IO_CALL = re.compile(r"\b(open|read_text|write_text)\s*\(")
ENCODING_HINT = re.compile(r"encoding\s*=")
#: A drive-letter path; legal only inside a raw string, where ``\\d`` stays two characters.
DRIVE_PATH = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]")
RAW_PREFIX = re.compile(r"(?<![A-Za-z0-9_])(?:rb|br|rf|fr|r)$")
ANNOTATION = "gov-python: allow"
#: Lines that carry the check's own pattern definitions stay out of their own judgment.
PATTERN_DEFINITION = re.compile(r"re\.compile\(")
#: Readers that own their encoding explicitly, so callers cannot get it wrong.
#: ``docs_contract.read_text`` is the single D9–D17 judge implementation: its body
#: hard-codes ``encoding="utf-8", errors="replace", newline=""``. After P3 L-5 the
#: two duplicate wrappers (docs_index.py / g15_docs_contract.py) were removed and all
#: call sites delegate straight to it, so naming it here keeps the rule aimed at real
#: stdlib calls instead of flagging every delegation (same rationale as govlib.read_text).
SAFE_HELPERS = (
    "govlib.read_text(", "govlib.tracked_files(", "govlib.staged_blobs(",
    "docs_contract.read_text(", "doc_evidence.read_text(",
)
LITERAL = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")


def local_encoding_helpers(text: str) -> set:
    """Names of functions defined *in this file* whose body names an encoding.

    Why: a gate may define its own ``read_text(path)`` wrapper that hard-codes
    ``encoding="utf-8"`` and then call it everywhere. Judging the *call site*
    alone reports that wrapper as a defect — a false positive that trains
    people to ignore the gate (debug-53). Recognising the local helper keeps
    the rule aimed at real stdlib calls. (2026-09-28; first hit by
    ``g15_docs_contract.py``.)
    """
    names = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return names
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            segment = ast.get_source_segment(text, node) or ""
            if ENCODING_HINT.search(segment):
                names.add(node.name + "(")
    return names


def strip_literals(line: str) -> str:
    """The code skeleton of one line: quoted text and trailing comments removed.

    Prose and fixture text inside string literals mention ``open(path)`` all the
    time; only a call in real code can be an encoding defect.
    """
    without_comment = line.split("#", 1)[0] if "#" in line else line
    return LITERAL.sub("''", without_comment)


def in_raw_literal(line: str, offset: int) -> bool:
    """Whether the offset sits inside a literal whose opening quote carries an ``r`` prefix."""
    quote = max(line.rfind('"', 0, offset), line.rfind("'", 0, offset))
    if quote <= 0:
        return False
    return RAW_PREFIX.search(line[:quote]) is not None


def binary_open_lines(text: str) -> set:
    """Lines carrying an ``open()`` call whose mode is binary (``rb`` / ``wb`` / ``ab`` / ``rb+`` …).

    Why: binary mode must **not** take an ``encoding`` argument — CPython raises
    ``ValueError: binary mode doesn't take an encoding argument``. So
    ``with open(path, "rb") as fh:`` is not an encoding defect, and judging it as
    one is a false positive that trains people to ignore the gate
    (same reasoning as ``local_encoding_helpers``, debug-53).

    Judged via AST rather than by regex on the stripped line, because
    ``strip_literals`` replaces every literal with ``''`` — the mode is exactly
    the information that gets thrown away. (First hit by
    ``allin/tools/gate/product_version.py``'s ``_sha256``, 2026-12-01.)
    """
    lines = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return lines
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name != "open":
            continue
        mode = None
        if (len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)):
            mode = node.args[1].value
        for kw in node.keywords:
            if (kw.arg == "mode" and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str)):
                mode = kw.value.value
        if mode and "b" in mode:
            lines.add(node.lineno)
    return lines


def scan(root: Path, *, compile_check: bool = True) -> Report:
    """Judge every tracked Python file."""
    report = Report(title=TITLE)
    for path in govlib.tracked_files(root):
        if not path.endswith(".py") or path.startswith(EXEMPT_PREFIXES):
            continue
        text = govlib.read_text(root / path)
        if text is None:
            report.exempt("unreadable or binary")
            continue
        report.scanned += 1
        lines = text.splitlines()
        local_safe = local_encoding_helpers(text)
        binary_lines = binary_open_lines(text)
        in_docstring = False
        for index, line in enumerate(lines, start=1):
            fences = line.count('"""') + line.count("'''")
            if in_docstring:
                if fences % 2 == 1:
                    in_docstring = False
                continue
            if fences % 2 == 1 and line.lstrip().startswith(('"""', "'''", "r\"\"\"", "r'''")):
                in_docstring = True
                report.exempt("docstring prose")
                continue
            if ANNOTATION in line or PATTERN_DEFINITION.search(line):
                report.exempt("annotation or pattern definition")
                continue
            code = strip_literals(line)
            if (IO_CALL.search(code)
                    and index not in binary_lines
                    and not any(helper in code for helper in SAFE_HELPERS)
                    and not any(helper in code for helper in local_safe)):
                window = "\n".join(lines[index - 1:index + 2])
                if ENCODING_HINT.search(window) is None:
                    report.block("io-without-encoding", path, index, line)
                    continue
            for match in DRIVE_PATH.finditer(line):
                if in_raw_literal(line, match.start()):
                    report.exempt("raw string literal")
                    continue
                report.block("escaped-path-literal", path, index, line)
        if not compile_check:
            report.exempt("syntax check disabled")
            continue
        completed = subprocess.run(
            [sys.executable, "-W", "error::SyntaxWarning", "-m", "py_compile", str(root / path)],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
        )
        if completed.returncode != 0:
            detail = completed.stdout.decode("utf-8", "replace").strip().splitlines()
            report.block("syntax-warning", path, 1, detail[-1] if detail else "py_compile failed")
        else:
            report.exempt("compiles without warnings")
    return report


def selfcheck() -> int:
    """Prove each discipline fires, and that correct code stays quiet."""
    check = govlib.SelfCheck(gate=GATE)
    with govlib.Sandbox() as sandbox:
        sandbox.write("tools/read.py",
                      "import json\n"
                      "from pathlib import Path\n"
                      "def load(path: Path) -> object:\n"
                      "    return json.loads(path.read_text(encoding='utf-8'))\n"
                      "def note() -> str:\n"
                      "    return r'sample C:\\temp\\draft'\n")  # gov-paths: allow（自检夹具：raw 字面量须原样进 sandbox）
        report = scan(sandbox.path)
        check.quiet("utf-8 and raw literals", bool(report.findings))

    with govlib.Sandbox() as sandbox:
        sandbox.write("tools/bad_open.py", "import json\n"
                                           "def load(path):\n"
                                           "    return json.load(open(path))\n")
        report = scan(sandbox.path)
        check.detects("open() without an explicit encoding",
                      any(finding.kind == "io-without-encoding" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        # 二进制模式的 open() **不得**带 encoding（CPython 会直接抛
        # ValueError: binary mode doesn't take an encoding argument），
        # 所以它不是编码缺陷 —— 判红是误报（2026-12-01
        # allin/tools/gate/product_version.py 的 _sha256 首个命中者）。
        # 正例（rb 安静）与反例（文本模式仍判红）必须成对存在。
        sandbox.write("tools/binary_open.py",
                      "import hashlib\n"
                      "def digest(path):\n"
                      "    with open(path, 'rb') as handle:\n"
                      "        return hashlib.sha256(handle.read()).hexdigest()\n")
        report = scan(sandbox.path)
        check.quiet("binary-mode open() carries no encoding",
                    any(finding.kind == "io-without-encoding" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        # 同一个 open() 写成文本模式且不给 encoding —— 仍须判红（豁免不得过宽）。
        sandbox.write("tools/binary_open_text.py",
                      "def load(path):\n"
                      "    with open(path, 'r') as handle:\n"
                      "        return handle.read()\n")
        report = scan(sandbox.path)
        check.detects("text-mode open() without encoding",
                      any(finding.kind == "io-without-encoding" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        # 本文件自定义的 read_text 包装已写死 encoding：调用点不该被判红（2026-09-28
        # g15_docs_contract.py 首个命中者）。反例必须与上面那条「能抓」用例成对存在。
        sandbox.write("tools/local_helper.py",
                      "import io\n"
                      "def read_text(path):\n"
                      "    with io.open(path, 'r', encoding='utf-8') as handle:\n"
                      "        return handle.read()\n"
                      "def load(path):\n"
                      "    return read_text(path)\n")
        report = scan(sandbox.path)
        check.quiet("locally defined encoding helper",
                    any(finding.kind == "io-without-encoding" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        # 同名但**没有** encoding 的本地包装仍须判红 —— 否则豁免就过宽了（debug-53）。
        sandbox.write("tools/local_helper_bad.py",
                      "import io\n"
                      "def read_text(path):\n"
                      "    return io.open(path, 'r').read()\n"
                      "def load(path):\n"
                      "    return read_text(path)\n")
        report = scan(sandbox.path)
        check.detects("locally defined helper that drops the encoding",
                      any(finding.kind == "io-without-encoding" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        # P3 L-5：委托给 SAFE_HELPERS 里已显式 encoding 的跨模块 reader，调用点不判红。
        sandbox.write("tools/delegated_ok.py",
                      "import docs_contract\n"
                      "def load(path):\n"
                      "    return docs_contract.read_text(path)\n")
        report = scan(sandbox.path)
        check.quiet("delegation to an encoding-owning cross-module reader",
                    any(finding.kind == "io-without-encoding" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        # 成对反例：同样的委托形态，目标却**不在** SAFE_HELPERS（谁也不能证明它有
        # encoding），仍须判红 —— 证明上面的豁免是精确白名单，不是「见委托就放行」。
        sandbox.write("tools/delegated_bad.py",
                      "import unknown_reader\n"
                      "def load(path):\n"
                      "    return unknown_reader.read_text(path)\n")
        report = scan(sandbox.path)
        check.detects("delegation to an unknown reader without encoding",
                      any(finding.kind == "io-without-encoding" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        # 夹具里不写连续的盘符字面量：那会被 g01-paths 判为「写死本机路径」（2026-09-28 修，
        # 源起 g09 自检夹具被 g01 抓到 —— 修数据而不是给 g01 开豁免口子，见 RULES.md §五）。
        _drive = "C" + ":"
        sandbox.write("tools/bad_path.py", "SAMPLE = 'see /opt/logs/draft'\n"
                                           "OTHER = 'see " + _drive + "\\\\temp\\\\draft'\n")  # gov-python: allow
        report = scan(sandbox.path)
        check.detects("an escape-prone path literal",
                      any(finding.kind == "escaped-path-literal" for finding in report.findings))

    with govlib.Sandbox() as sandbox:
        sandbox.write("tools/bad_syntax.py", "SAMPLE = 'C:\\docs\\report'\n")  # gov-python: allow
        report = scan(sandbox.path)
        check.detects("a syntax warning promoted to an error",
                      any(finding.kind == "syntax-warning" for finding in report.findings))
    return check.finish()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--root", default=None, help="work tree to judge (default: discovered from this file)")
    parser.add_argument("--no-compile", dest="compile_check", action="store_false", help="skip py_compile")
    parser.add_argument("--quiet", action="store_true", help="print the summary line only")
    parser.add_argument("--selfcheck", action="store_true", help="inject fixtures and prove the gate works")
    govlib.add_baseline_argument(parser)
    args = parser.parse_args(argv)
    if args.selfcheck:
        return selfcheck()

    root = Path(args.root).resolve() if args.root else govlib.repo_root()
    baseline_path = Path(args.baseline) if args.baseline else govlib.baseline_path(root, GATE, args.baseline)
    report = scan(root, compile_check=args.compile_check)
    baseline = Baseline(baseline_path)
    if args.write_baseline:
        baseline.write(report.findings)
        print(f"{TITLE}: baseline written with {len(report.findings)} finding(s) -> {baseline_path}")
        return EXIT_OK
    if not args.no_baseline:
        baseline.load()
    new_findings = report.findings if args.no_baseline else baseline.filter_new(report.findings)
    report.findings = report.findings if args.list_all else new_findings
    print(report.render().splitlines()[0] if args.quiet else report.render())
    return report.exit_code(new_findings)


if __name__ == "__main__":
    raise SystemExit(govlib.run_gate(main))
