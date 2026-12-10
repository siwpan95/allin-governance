#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""重建 docs 的四个别名目录（junction / symlink）。

为什么需要：g15 的 D6 判据要求别名与真身 samefile，而 junction 无法随 git 分发
（.gitignore 已忽略）。新克隆的机器执行本脚本一次即可让 D6 通过。

用法：python scripts/bootstrap_doc_aliases.py [--check]
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAIRS = [("docs/spec", "docs/规范"), ("docs/facts", "docs/事实源"),
         ("docs/records", "docs/记录"), ("docs/历史", "docs/历史")]


def same(a: Path, b: Path) -> bool:
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    bad = 0
    for alias, target in PAIRS:
        a, t = ROOT / alias, ROOT / target
        if same(a, t) or alias == target:
            print(f"OK   {alias} -> {target}")
            continue
        if check_only:
            print(f"GAP  {alias} -> {target}（未建立别名）")
            bad += 1
            continue
        a.parent.mkdir(parents=True, exist_ok=True)
        if a.exists():
            print(f"SKIP {alias} 已存在但不是别名（不动它）")
            continue
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(a), str(t)], check=False)
        else:
            a.symlink_to(t.relative_to(a.parent), target_is_directory=True)
        print(f"MADE {alias} -> {target}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
