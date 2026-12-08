#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""deps_doctor.py —— 依赖体检：声明 / 实装 / 实际 import 三者对账。

为什么需要它
------------
``requirements-dev.txt`` 的注释里写着一段真实的历史：

> 此前新人只能从报错信息反推该装什么。

本仓的依赖集很小（7 个包），但**缺一个就有一类门禁静默失效**：
缺 PyYAML → g18 报 `ledger-unusable` 假红；缺 pytest-cov → 覆盖率步骤退化成普通跑测。
这些都不是"装不上就崩"，而是"装不上就少查一层"—— 比崩溃更危险。

``scripts/bootstrap.sh`` 已经会按 ``requirements-dev.txt`` 一次性装齐。本工具补的是
**装完之后**和**换机之后**的那一段：

| 场景 | 靠什么发现 |
|---|---|
| 声明了但没装（有人手动跳过了某一步） | 声明集 − 实装集 |
| 代码 import 了既没声明也没装的包 | import 集 − (声明 ∪ 实装) |
| 装了但没声明（传递依赖被误当直接依赖） | 实装集 − 声明集，且被直接 import（**这才是真问题**） |

第三类最隐蔽：某天上游把传递依赖换了，代码就突然 ImportError。

设计取舍
--------
- **只报告，不自动安装。** 自动 pip install 会掩盖「依赖清单本身错了」这个更根本的问题，
  也会在离线/受限网络下把诊断变成噪音。
- **不把「装了很多但没声明」一律判红。** .venv 里天然有传递依赖（pytest 会带一堆）；
  只有「被本仓代码直接 import 却没声明」才算问题。
- 标准库判断用 ``sys.stdlib_module_names``（3.10+），不维护手工清单。

用法
----
    python tools/deps_doctor.py                  # 检查仓内 .venv（默认 action=check）
    python tools/deps_doctor.py --python /path/to/python.exe
    python tools/deps_doctor.py --json
    python tools/deps_doctor.py --fix-hint       # 只打印「该装什么」的 pip 命令
    python tools/deps_doctor.py freshness --root /path/to/pnpm-workspace
    python tools/deps_doctor.py freshness --json # pnpm workspace 只读体检

位置参数 action 可省略，默认 check，因此既有 `deps --root ...` 调用不变。
freshness 只扫描仓根、不写文件、不联网，输出 A/B/C/D 四节：锁文件漂移、
包级链接缺失、构建产物缺失、产物新鲜度。
退出码：0 无缺失 / 1 有缺失或未声明依赖（freshness：发现陈旧迹象）/ 3 环境无法读取
（freshness：仓根无效，缺 pnpm-lock.yaml 即「不是 pnpm workspace」）。
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

#: 扫描 import 时跳过的目录：第三方内联副本与产物不算「本仓代码」。
SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    "vendor", "dist", "build", "site-packages", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "archive-fragments", "audit-fragments",
})

#: 导入名 → 发行名的常见映射（两者不同名是最常见的误判来源）。
IMPORT_TO_DIST = {
    "yaml": "PyYAML",
    "PIL": "Pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "bs4": "beautifulsoup4",
    "dotenv": "python-dotenv",
    "attr": "attrs",
    "jwt": "PyJWT",
    "dateutil": "python-dateutil",
    "git": "GitPython",
    "serial": "pyserial",
    "OpenSSL": "pyOpenSSL",
    "Crypto": "pycryptodome",
    "watchdog": "watchdog",
    "pytest_cov": "pytest-cov",
    "pip_audit": "pip-audit",
}

_REQ_LINE = re.compile(r"^\s*([A-Za-z0-9_.\-\[\]]+)")

#: requirements 文件的注释里用「包名 —— 用途」声明可选依赖（见该文件末尾那段）。
#: 它们按设计允许缺失（缺失时对应能力降级），所以单列一类，不计入「缺失」。
_OPTIONAL_LINE = re.compile(r"^#\s*([A-Za-z0-9_.\-]+)\s+——")


def normalize(name: str) -> str:
    """PEP 503 归一化：大小写、下划线/点/连字符等价。"""
    return re.sub(r"[-_.]+", "-", name).strip().lower()


def parse_requirements(path: Path) -> list[str]:
    """读 requirements 文件，返回发行名列表（忽略注释/空行/选项行）。"""
    out: list[str] = []
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = _REQ_LINE.match(line)
        if m:
            out.append(m.group(1).split("[", 1)[0])
    return out


def parse_optional(path: Path) -> set[str]:
    """解析 requirements 注释里的可选依赖名（归一化）。"""
    out: set[str] = set()
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _OPTIONAL_LINE.match(line.strip())
        if m:
            out.add(normalize(m.group(1)))
    return out


def installed_dists(py: str) -> dict[str, str]:
    """实装发行名 → 版本。用 pip list --format=json，解析比 freeze 稳。"""
    try:
        out = subprocess.run(
            [py, "-m", "pip", "list", "--format=json", "--disable-pip-version-check"],
            capture_output=True, text=True, timeout=120, errors="replace",
        )
        if out.returncode != 0:
            return {}
        data = json.loads(out.stdout)
        return {normalize(d["name"]): d["version"] for d in data}
    except Exception:
        return {}


def local_module_names(root: Path) -> set[str]:
    """本仓**自己的**模块名集合，用于把「同仓 import」从第三方里剔除。

    覆盖三类，缺一类就会误报：
    1. 所有 ``.py`` 的 stem（`tools/gate/govlib.py` → ``govlib``）
    2. 所有目录名（`packages/allin-governance/src/allin_governance/` → ``allin_governance``）
    3. ``vendor/`` 下的内联包（`vendor/cordis/` → ``cordis``）—— 它们刻意不入依赖清单，
       因为随仓分发、离线可审计。

    遍历时**不跳过 vendor**：跳过是为了「不扫它的代码」，但它的**包名**恰恰必须被收集。
    """
    names: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in {".git", "node_modules", "__pycache__", ".venv", "venv"}]
        for d in dirnames:
            names.add(d)
        for fn in filenames:
            if fn.endswith(".py"):
                names.add(fn[:-3])
    return names


def scan_imports(root: Path, local: set[str]) -> dict[str, set[str]]:
    """扫本仓 .py 的顶层 import。返回 ``import名 → {来源文件}``。"""
    found: dict[str, set[str]] = {}
    stdlib = getattr(sys, "stdlib_module_names", frozenset())
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            path = Path(dirpath) / fn
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    if node.level:  # 相对导入，跳过
                        continue
                    names = [(node.module or "").split(".")[0]]
                else:
                    continue
                for name in names:
                    if not name or name in stdlib or name.startswith("_"):
                        continue
                    # 本仓自有模块（含 vendor 内联包）不算第三方
                    if name in local:
                        continue
                    found.setdefault(name, set()).add(
                        path.relative_to(root).as_posix())
    return found


# ---------------------------------------------------------------------------
# pnpm workspace 只读体检（action=freshness）
# ---------------------------------------------------------------------------

#: 体检跳过的目录：依赖树、版本库、构建产物都不是「本仓源码」。
_FRESHNESS_SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    "dist", "build", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})
#: 源码后缀；``*.d.ts`` 是产物声明文件，混进来会让新鲜度恒红。
_SOURCE_SUFFIXES = (".ts", ".tsx", ".js", ".jsx")


def parse_importers(path: Path) -> dict[str, dict[str, str]]:
    """读 pnpm lock 的 importers → ``{importer: {dep: spec}}``。

    沿用技能脚本的缩进口径：2 空格是 importer、4 空格是依赖块、
    6 空格是依赖条目；只认 dependencies / optionalDependencies /
    devDependencies，遇到零缩进的顶层新段即停。
    """
    out: dict[str, dict[str, str]] = {}
    if not path.exists():
        return out
    in_importers = False
    cur: str | None = None
    block: str | None = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if re.match(r"^importers:\s*$", line):
            in_importers = True
            continue
        if in_importers and re.match(r"^[A-Za-z#]", line):
            break  # 离开 importers 段
        if not in_importers:
            continue
        m = re.match(r"^  (\S.*?):\s*$", line)
        if m:
            cur = m.group(1).strip().strip("'\"")
            out.setdefault(cur, {})
            block = None
            continue
        m = re.match(r"^    (dependencies|optionalDependencies|devDependencies):\s*$", line)
        if m:
            block = m.group(1)
            continue
        if re.match(r"^    \S", line):
            block = None
            continue
        if cur and block:
            m = re.match(r"^      '?(\S[^':]*?)'?:\s*(.+?)\s*$", line)
            if m:
                out[cur][m.group(1)] = m.group(2)
    return out


def _rel(root: Path, path: Path) -> str:
    """产物/源码路径统一用正斜杠相对仓根表示，便于 JSON 与测试断言。"""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _workspace_packages(root: Path) -> list[Path]:
    """仓内所有非根的 package.json（通用 pnpm workspace，不绑定 packages/*/*）。"""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in _FRESHNESS_SKIP_DIRS and not d.startswith(".")]
        if "package.json" not in filenames:
            continue
        pj = Path(dirpath) / "package.json"
        if pj.parent != root:  # 仓根自身不是产物包，C 判据不适用
            out.append(pj)
    return sorted(out, key=lambda p: _rel(root, p))


def _newest_file(root: Path, dirname: str, suffixes: tuple[str, ...]) -> dict | None:
    """所有 workspace 包的 ``<pkg>/<dirname>/`` 下最新文件（只读 stat）。"""
    newest: dict | None = None
    for pj in _workspace_packages(root):
        base = pj.parent / dirname
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in _FRESHNESS_SKIP_DIRS]
            for fn in filenames:
                if not fn.endswith(suffixes) or fn.endswith(".d.ts"):
                    continue
                path = Path(dirpath) / fn
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                if newest is None or mtime > newest["mtime"]:
                    newest = {"mtime": mtime, "path": _rel(root, path)}
    return newest


def audit_freshness(root: Path) -> dict:
    """只读扫描 pnpm workspace，返回 A/B/C/D 四节 findings 与 counts。

    口径沿用 ``dsh-stale-tree-audit.py``：A 比对 committed 与 installed 的
    importers（只在 committed = 从未安装，只在 installed = 树里已无，同名
    还比依赖差异）；B 检查声明依赖在包内 node_modules 的链接；C 检查
    lib/index.js 与 src/client → lib/client.js；D 比较 src 与 lib 最新 mtime。
    无 pnpm-lock.yaml 时 ``valid=False``（不是 pnpm workspace，不假装干净）。
    """
    root = Path(root).resolve()
    lock = root / "pnpm-lock.yaml"
    findings: dict[str, dict] = {}
    counts: dict[str, int] = {"A": 0, "B": 0, "C": 0, "D": 0, "total": 0}
    data: dict = {
        "root": str(root), "valid": True, "error": None,
        "findings": findings, "counts": counts,
    }
    if not root.is_dir() or not lock.is_file():
        data["valid"] = False
        data["error"] = f"{root} 不是 pnpm workspace：缺 pnpm-lock.yaml"
        return data

    # A. 锁文件漂移
    committed = parse_importers(lock)
    installed = parse_importers(root / "node_modules" / ".pnpm" / "lock.yaml")
    never_installed = sorted(set(committed) - set(installed))
    installed_only = sorted(set(installed) - set(committed))
    dep_drift: list[dict] = []
    for key in sorted(set(committed) & set(installed)):
        c, i = set(committed[key]), set(installed[key])
        if c != i:
            dep_drift.append({
                "importer": key,
                "committed_only": sorted(c - i),
                "installed_only": sorted(i - c),
            })
    findings["A"] = {
        "title": "锁文件漂移",
        "committed": len(committed), "installed": len(installed),
        "never_installed": never_installed,
        "installed_only": installed_only,
        "dep_drift": dep_drift,
    }
    counts["A"] = len(never_installed) + len(installed_only) + len(dep_drift)

    # B. 包级链接缺失（口径同技能脚本：dependencies + optionalDependencies）
    packages = _workspace_packages(root)
    unlinked: list[dict] = []
    parse_errors: list[dict] = []
    for pj in packages:
        try:
            manifest = json.loads(pj.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            parse_errors.append({"package": _rel(root, pj.parent), "error": str(exc)})
            continue
        declared: dict[str, str] = {}
        for field in ("dependencies", "optionalDependencies"):
            declared.update(manifest.get(field) or {})
        missing = [f"{name}@{spec}" for name, spec in sorted(declared.items())
                   if not (pj.parent / "node_modules" / name).exists()]
        if missing:
            unlinked.append({"package": _rel(root, pj.parent), "missing": missing})
    findings["B"] = {
        "title": "包级链接缺失",
        "scanned": len(packages), "packages": unlinked, "parse_errors": parse_errors,
    }
    counts["B"] = len(unlinked)

    # C. 构建产物缺失
    no_index: list[str] = []
    no_client: list[str] = []
    for pj in packages:
        pkg = pj.parent
        rel = _rel(root, pkg)
        if not (pkg / "lib" / "index.js").exists():
            no_index.append(rel)
        if (pkg / "src" / "client").is_dir() and not (pkg / "lib" / "client.js").exists():
            no_client.append(rel)
    findings["C"] = {
        "title": "构建产物缺失",
        "scanned": len(packages), "no_index": no_index, "no_client": no_client,
    }
    counts["C"] = len(no_index) + len(no_client)

    # D. 产物新鲜度（只比时间，不写任何文件）
    src = _newest_file(root, "src", _SOURCE_SUFFIXES)
    lib = _newest_file(root, "lib", (".js",))
    stale = bool(src and lib and src["mtime"] > lib["mtime"])
    findings["D"] = {
        "title": "产物新鲜度", "newest_src": src, "newest_lib": lib, "stale": stale,
    }
    counts["D"] = int(stale)
    counts["total"] = counts["A"] + counts["B"] + counts["C"] + counts["D"]
    return data


def _fmt_time(mtime: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)) if mtime is not None else "-"


def _print_freshness(data: dict) -> None:
    """按 A/B/C/D 分节打印计数与条目，不只报总数。"""
    counts = data["counts"]
    findings = data["findings"]
    a = findings["A"]
    print("=" * 72)
    print(f"pnpm workspace 体检：{data['root']}")
    print("=" * 72)
    print(f"A. 锁文件漂移：{counts['A']} 项"
          f"（committed={a['committed']} / installed={a['installed']}）")
    for label, key, sign in (
        ("只在 committed（从未安装）", "never_installed", "+"),
        ("只在 installed（树里已无）", "installed_only", "-"),
    ):
        print(f"   {label}：{len(a[key])}")
        for name in a[key]:
            print(f"       {sign} {name}")
    print(f"   同名 importer 依赖漂移：{len(a['dep_drift'])}")
    for item in a["dep_drift"]:
        left = ",".join(item["committed_only"]) or "-"
        right = ",".join(item["installed_only"]) or "-"
        print(f"       ~ {item['importer']}: committed_only={left} / installed_only={right}")
    if not counts["A"]:
        print("   [ok] importers 一致")
    print()

    b = findings["B"]
    print(f"B. 包级链接缺失：{counts['B']} 个包（扫描 {b['scanned']} 个 package.json）")
    for item in b["packages"]:
        print(f"   [!] {item['package']}（{len(item['missing'])} 条）")
        for dep in item["missing"]:
            print(f"       - {dep}")
    for item in b["parse_errors"]:
        print(f"   [parse-error] {item['package']}: {item['error']}")
    if not counts["B"] and not b["parse_errors"]:
        print("   [ok] 声明的依赖已全部链接")
    print()

    c = findings["C"]
    print(f"C. 构建产物缺失：{counts['C']} 项（扫描 {c['scanned']} 个包）")
    print(f"   缺 lib/index.js：{len(c['no_index'])}")
    for name in c["no_index"]:
        print(f"       - {name}")
    print(f"   有 src/client/ 但缺 lib/client.js：{len(c['no_client'])}")
    for name in c["no_client"]:
        print(f"       - {name}")
    if not counts["C"]:
        print("   [ok] 产物齐全")
    print()

    d = findings["D"]
    src = d["newest_src"] or {}
    lib = d["newest_lib"] or {}
    print(f"D. 产物新鲜度：{counts['D']} 项")
    print(f"   newest src : {_fmt_time(src.get('mtime'))}  ({src.get('path', '-')})")
    print(f"   newest lib : {_fmt_time(lib.get('mtime'))}  ({lib.get('path', '-')})")
    if d["stale"]:
        print("   [!] 源码比全部构建产物更新 -> 需要 pnpm run build")
    else:
        print("   [ok] 产物不早于源码")
    print()
    print("=" * 72)
    print(f"RESULT: {'STALE / INCOMPLETE' if counts['total'] else 'clean'}"
          f"  (findings={counts['total']})")
    print("=" * 72)


def _freshness_main(root_arg: str | None, as_json: bool) -> int:
    root = Path(root_arg) if root_arg else Path.cwd()
    data = audit_freshness(root)
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif not data["valid"]:
        print(f"!! {data['error']}", file=sys.stderr)
    else:
        _print_freshness(data)
    if not data["valid"]:
        return 3
    return 1 if data["counts"]["total"] else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="依赖体检：声明/实装/import 三者对账；freshness=只读 pnpm workspace 体检")
    ap.add_argument("action", nargs="?", choices=("check", "freshness"), default="check",
                    help="check=Python 依赖对账（默认）；freshness=pnpm workspace 四节体检")
    ap.add_argument("--root", default=None,
                    help="仓根（check 默认本文件上级；freshness 默认当前目录）")
    ap.add_argument("--python", default=None, help="要检查的解释器（默认仓内 .venv，否则当前）")
    ap.add_argument("--req", default=None, help="requirements 文件（默认 requirements-dev.txt）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fix-hint", action="store_true", help="只打印安装命令")
    args = ap.parse_args(argv)

    if args.action == "freshness":
        return _freshness_main(args.root, args.json)

    root = Path(args.root) if args.root else Path(__file__).resolve().parent.parent
    req_path = Path(args.req) if args.req else root / "requirements-dev.txt"

    if args.python:
        py = args.python
    else:
        cand = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        py = str(cand) if cand.exists() else sys.executable

    declared = parse_requirements(req_path)
    optional = parse_optional(req_path)
    installed = installed_dists(py)
    if not installed:
        print(f"[ERR] 读不到解释器的已装包列表：{py}", file=sys.stderr)
        return 3
    local = local_module_names(root)
    imports = scan_imports(root, local)

    declared_n = {normalize(d) for d in declared}
    missing = [d for d in declared if normalize(d) not in installed]

    # import 到的第三方 → 尝试映射到发行名，判断是否「既没声明也没装」
    undeclared: list[tuple[str, str, set[str]]] = []
    for mod, files in sorted(imports.items()):
        dist = IMPORT_TO_DIST.get(mod, mod)
        dn = normalize(dist)
        if dn in installed or normalize(mod) in installed:
            if dn not in declared_n and normalize(mod) not in declared_n:
                undeclared.append((mod, dist, files))
            continue
        # 没装：若也没声明，才是真缺失
        if dn not in declared_n:
            undeclared.append((mod, dist, files))

    if args.fix_hint:
        if missing:
            print("pip install " + " ".join(missing))
        return 1 if (missing or undeclared) else 0

    # 可选依赖单列：在 requirements 注释里以「包名 —— 用途」声明，按设计允许缺失。
    # 它们不计入「缺失」，否则每次跑都红一遍，人就会开始无视这个工具。
    optional_missing = [m for m in missing if normalize(m) in optional]
    missing = [m for m in missing if normalize(m) not in optional]
    undeclared_opt = [(m, d, f) for m, d, f in undeclared if normalize(d) in optional]
    undeclared = [(m, d, f) for m, d, f in undeclared if normalize(d) not in optional]

    if args.json:
        print(json.dumps({
            "python": py,
            "requirements": str(req_path),
            "declared": declared,
            "missing": missing,
            "imports_third_party": sorted(imports),
            "undeclared": [{"import": m, "dist": d, "files": sorted(f)[:5]}
                           for m, d, f in undeclared],
        }, ensure_ascii=False, indent=2))
        return 1 if (missing or undeclared) else 0

    print(f"解释器　：{py}")
    print(f"依赖清单：{req_path}（{len(declared)} 条）")
    print(f"实装包数：{len(installed)}")
    print(f"第三方 import：{len(imports)} 个模块")
    if optional_missing or undeclared_opt:
        names = sorted({d for _, d, _ in undeclared_opt} | set(optional_missing))
        print(f"可选依赖未装：{', '.join(names)}（对应能力降级，不阻断）")

    if missing:
        print(f"\n✗ 声明了但没装（{len(missing)}）：")
        for d in missing:
            print(f"    - {d}")
        print(f"  修：pip install {' '.join(missing)}")
    if undeclared:
        print(f"\n✗ 用了但既没声明也没装（{len(undeclared)}）：")
        for mod, dist, files in undeclared[:12]:
            where = next(iter(sorted(files)))
            print(f"    - import {mod}（发行名应为 {dist}）← {where}")
        if len(undeclared) > 12:
            print(f"    …共 {len(undeclared)}")
        print("  说明：可能是 stdlib 新模块、可选依赖内联，或真的漏了声明。")
    if not missing and not undeclared:
        print("\n依赖体检通过：声明、实装、import 三者一致。")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
