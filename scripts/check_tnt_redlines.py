#!/usr/bin/env python3
"""Reference fail-loud checker for tnt red lines (TNT001-TNT004)."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

RULE_AMPLIFY = "TNT001"
RULE_COPY = "TNT002"
RULE_PROMOTE = "TNT003"
RULE_CONSUME = "TNT004"


def _annotation_name(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ""


def check_source(text: str, filename: str) -> list[str]:
    """Return 'file:line: rule: message' findings. Parse errors are raised."""
    tree = ast.parse(text, filename=filename)
    findings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name == "amplify":
                findings.append(f"{filename}:{node.lineno}: {RULE_AMPLIFY}: amplify is forbidden")
        if isinstance(node, ast.ClassDef) and node.name == "Presence":
            found = {n.name: n for n in node.body if isinstance(n, ast.FunctionDef)}
            for method in ("__copy__", "__deepcopy__"):
                fn = found.get(method)
                if fn is None or not any(isinstance(x, ast.Raise) for x in ast.walk(fn)):
                    findings.append(
                        f"{filename}:{node.lineno}: {RULE_COPY}: Presence.{method} must raise")
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        args = [a.annotation for a in node.args.args]
        ret = _annotation_name(node.returns)
        first = _annotation_name(args[0]) if args else ""
        if ret == "Presence" and first == "Proof":
            findings.append(
                f"{filename}:{node.lineno}: {RULE_PROMOTE}: Proof cannot be promoted to Presence")
        if node.name == "consume" and first not in ("", "Presence"):
            findings.append(
                f"{filename}:{node.lineno}: {RULE_CONSUME}: consume requires Presence, got {first}")
    return findings


def check_path(path: str | Path) -> list[str]:
    root = Path(path)
    files = [root] if root.is_file() else sorted(root.rglob("*.py"))
    findings: list[str] = []
    for file in files:
        if "__pycache__" in file.parts:
            continue
        findings.extend(check_source(file.read_text(encoding="utf-8"), str(file)))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="check-tnt-redlines")
    ap.add_argument("path", help="file or directory to scan")
    args = ap.parse_args(argv)
    try:
        findings = check_path(args.path)
    except Exception as exc:  # fail loud: internal error is never a pass
        print(f"CHECK_ERROR: {exc}", file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    if findings:
        return 1
    print("tnt red lines: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
