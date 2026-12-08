"""文档证据判据的共享实现：锚点、章节、代码围栏。

为什么单独成模块
----------------
`g21-doc-audit` 判结论型文档，`g22-review-evidence` 判评审文档；两者都要解析
`path.ext:line` 锚点、按标题切章节、跳过代码围栏。判据抄两份就会漂移：
一边改了「简称按文件名唯一反查」，另一边还在按字面路径判，两份都能跑、都"看着对"。
`SPEC-004` 调试铁律 64 与 `g15`/`g19` 的拆分口径都指向同一结论——判据只写一份，
门禁 import 它。

这里的函数全部只读、无全局状态，输入由调用方给；`resolve_anchor` 的 `cache`
由调用方持有，避免同一份文档里重复读文件。
"""
from __future__ import annotations

import re
from pathlib import Path

#: `path.ext:line` 或 `path.ext:start-end`。前面的负向后顾避免把盘符路径
#: 里的 `x.py:1` 片段当成相对路径；绝对路径在 resolve_anchor 里直接放行。
ANCHOR = re.compile(
    r"(?<![A-Za-z0-9_./\\-])"
    r"([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*\.(?:py|ts|js|mjs|json|yaml|yml|md|sh|toml|txt))"
    r":(\d+)(?:-(\d+))?"
)
HEADING = re.compile(r"^#{1,6}\s+(.*\S)\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")

#: 判定域之外的重目录：判它们既慢又会把构建产物/依赖源码当成文档证据。
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "build", "dist", "__pycache__",
             ".pytest_cache", "site-packages"}


def read_text(path: Path) -> str:
    """UTF-8 显式编码；g09-python-hygiene 的硬判据。"""
    return path.read_text(encoding="utf-8", errors="replace")


def line_count(path: Path) -> int:
    try:
        text = read_text(path)
    except OSError:
        return 0
    return len(text.splitlines())


def without_fences(text: str) -> list[str]:
    """把代码围栏内整行置空，保留行号——报告里的 `// x.js:1068` 是摘录出处。"""
    inside = False
    out: list[str] = []
    for line in text.splitlines():
        if FENCE.match(line):
            inside = not inside
            out.append("")
            continue
        out.append("" if inside else line)
    return out


def sections(lines: list[str]) -> list[tuple[str, int, int]]:
    """[(标题, 起始行号(1-based), 结束行号(含))]，按文档顺序。"""
    heads = [(i, m.group(1)) for i, line in enumerate(lines) if (m := HEADING.match(line))]
    out: list[tuple[str, int, int]] = []
    for idx, (i, title) in enumerate(heads):
        end = heads[idx + 1][0] - 1 if idx + 1 < len(heads) else len(lines) - 1
        out.append((title, i + 1, end + 1))
    return out


def section_body(lines: list[str], start: int, end: int) -> list[tuple[int, str]]:
    return [(i, lines[i - 1]) for i in range(start + 1, end + 1)]


def all_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        files.append(path)
    return files


def resolve_anchor(raw: str, doc: Path, root: Path, files: list[Path],
                   cache: dict[str, int]) -> tuple[str, int]:
    """返回 (状态, 行数)；状态 ∈ ok / missing / ambiguous。

    绝对路径（盘符、`/`、`\\`）直接放行：机器特化路径属于消费仓 B' 层，
    公共核不替它猜，也不因为别的机器不存在而判红。
    """
    if raw.startswith(("/", "\\")) or ":/" in raw or "\\" in raw:
        return "ok", 0
    candidates: list[Path] = []
    for base in (root, doc.parent):
        candidate = (base / raw).resolve()
        if candidate.is_file():
            candidates.append(candidate)
            break
    if not candidates:
        by_name: dict[str, set[str]] = {}
        for path in files:
            if path.name == Path(raw).name:
                by_name.setdefault(str(path.resolve()), set()).add(path.name)
        resolved = {next(iter(v)) for v in by_name}
        if len(resolved) == 1:
            candidates.append(Path(next(iter(by_name))))
        elif len(resolved) > 1:
            return "ambiguous", 0
    if not candidates:
        return "missing", 0
    target = candidates[0]
    if str(target) not in cache:
        cache[str(target)] = line_count(target)
    return "ok", cache[str(target)]
