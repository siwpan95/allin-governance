"""工作区成员登记：把「哪些目录是被治理的项目」写成一份可判的清单。

为什么需要它：`init` 能在**单个仓**里生成门禁，但一个工作区里往往并排放着多个仓。
此前没有任何地方声明「这些仓归本工作区管」——门禁扫不到它们，等于没管。

口径对齐业界（不是自创）：

* pnpm 的 ``pnpm-workspace.yaml`` 的 ``packages``、Cargo 的 ``[workspace] members``、
  ``go.work`` 的 ``use``、repo 工具的 ``manifest.xml`` —— 都是**一份清单 + 成员路径**；
* Nx 直接用 ``workspace.json`` 的 ``projects`` 映射 —— 所以这里用 JSON，零第三方解析依赖；
* 「目录里有仓但没登记」是**可判错误**，不是提示：未声明的成员不会被任何判据看见，
  静默跳过比报错更危险。

本文件是 stdlib-only，可被 `init` 拷进目标仓后独立运行：

    python tools/gate/governance/projects.py check
    python tools/gate/governance/projects.py add repos/x --name x
    python tools/gate/governance/projects.py list
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCHEMA = "governance-workspace/v1"
MANIFEST = "workspace.json"
#: 约定俗成的成员根目录（与业界同名的几类）；扫描只到这里为止，不递归。
CANDIDATE_ROOTS = ("repos", "projects", "apps", "packages", "services")


def manifest_path(root: Path) -> Path:
    return root / MANIFEST


def load(root: Path) -> dict:
    path = manifest_path(root)
    if not path.is_file():
        return {"schema": SCHEMA, "projects": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{MANIFEST} 顶层不是对象")
    data.setdefault("schema", SCHEMA)
    data.setdefault("projects", [])
    return data


def save(root: Path, data: dict) -> Path:
    data["projects"] = sorted(data["projects"], key=lambda p: str(p.get("path", "")))
    path = manifest_path(root)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


#: 兄弟目录发现的上限：单仓模式顺带看一眼相邻目录是为了「并排布局不被静默跳过」
#: （R11 实测：``projects check`` 对隔壁仓一言不发）。但发布区（几十个仓并排）不能
#: 把每次 check 变成 77 条未登记轰炸——超过上限就给一条汇总。
_SIBLING_DISCOVER_LIMIT = 8


def _discover(root: Path) -> list[Path]:
    """候选根目录下「看起来是一个仓」的子目录（有 .git 或 .hg）。"""
    found: list[Path] = []
    for base in CANDIDATE_ROOTS:
        parent = root / base
        if not parent.is_dir():
            continue
        for child in sorted(parent.iterdir()):
            if child.is_dir() and ((child / ".git").exists() or (child / ".hg").exists()):
                found.append(child.relative_to(root))
    return found


def _discover_siblings(root: Path) -> list[Path]:
    """root 的**相邻**仓（父目录下、root 之外的直接子目录）。

    并排布局（`repo-a`、`repo-b` 并排）是最常见的多仓形态，却不在任何
    CANDIDATE_ROOTS 里——单仓模式对它静默，等于 R11 的缺口仍在。

    两道闸把「好意发现」拦在不会帮倒忙的地方（均为实测踩到）：
    * 父目录条目 > 64：那是存放区/发布区/临时目录，不是并排布局——
      实测在 Temp 下扫出 32508 个「相邻仓」，每次 check 都轰炸；
    * 发现的仓 > 上限：只可能是这类形态，完全静默（沉默比 77 条红更诚实）。
    """
    siblings_dir = root.parent
    try:
        children = list(siblings_dir.iterdir())
    except OSError:
        return []
    if len(children) > 64:
        return []
    out: list[Path] = []
    for child in sorted(children):
        if child == root or not child.is_dir():
            continue
        if (child / ".git").exists() or (child / ".hg").exists():
            out.append(child)
    return out


def check(root: Path) -> list[str]:
    """返回问题列表；空列表即通过。"""
    problems: list[str] = []
    found = _discover_siblings(root)
    siblings = found if len(found) <= _SIBLING_DISCOVER_LIMIT else []
    if not manifest_path(root).is_file():
        hint = f"缺少 {MANIFEST}：工作区没有任何成员声明（先跑 projects add）"
        if siblings:
            shown = ", ".join(f"../{p.name}" for p in siblings)
            hint += (f"；另发现 {len(siblings)} 个相邻仓未纳管：{shown} "
                     "（要不要管由你定：加进清单才会被门禁看见）")
        return [hint]
    data = load(root)
    projects = data.get("projects") or []
    if not isinstance(projects, list):
        return [f"{MANIFEST} 的 projects 不是数组"]
    declared: set[str] = set()
    seen: set[str] = set()
    for item in projects:
        if not isinstance(item, dict):
            problems.append(f"projects 里有非对象条目：{item!r}")
            continue
        rel = str(item.get("path", "")).replace("\\", "/").strip("/")
        name = str(item.get("name", "")).strip()
        if not rel:
            problems.append("有条目缺 path")
            continue
        if name in seen:
            problems.append(f"成员名重复：{name}")
        seen.add(name)
        declared.add(rel)
        target = root / rel
        if not target.is_dir():
            problems.append(f"登记了但目录不存在：{rel}")
            continue
        if not ((target / ".git").exists() or (target / ".hg").exists()):
            problems.append(f"登记了但不是仓：{rel}（无 .git/.hg）")
    for found in _discover(root):
        rel = found.as_posix()
        if rel not in declared:
            problems.append(f"有仓但未登记：{rel}（它不会被任何判据看见）")
    for child in siblings:
        rel = f"../{child.name}"
        if rel not in declared:
            problems.append(f"相邻仓未登记：{rel}（登记：projects.py add {rel}）")
    return problems


def add(root: Path, target: Path, name: str = "") -> dict:
    """登记一个成员仓。**允许兄弟目录**（``../other``）：并排布局是最常见的一种。

    原实现用 ``relative_to``，成员在父目录之外时抛 ValueError（未捕获）——
    实测 ``projects add ../sibling`` 整条命令 traceback，而这正是新人第一次会敲的命令。
    改用 ``os.path.relpath``：越界就如实写成 ``../x``，`check()` 用 ``root / rel`` 照样解析。
    """
    import os

    rel = Path(os.path.relpath(target.resolve(), root.resolve())).as_posix()
    data = load(root)
    for item in data["projects"]:
        if str(item.get("path", "")).replace("\\", "/").strip("/") == rel:
            return item
    entry = {"name": name or Path(rel).name, "path": rel}
    data["projects"].append(entry)
    save(root, data)
    return entry


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="projects", description="工作区成员登记（谁被治理）")
    ap.add_argument("action", nargs="?", default="check", choices=["check", "list", "add"])
    ap.add_argument("path", nargs="?", help="add 时的目标目录")
    ap.add_argument("--name", default="")
    ap.add_argument("--root", default=".", help="工作区根（默认当前目录）")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()

    if args.action == "list":
        data = load(root)
        if not data["projects"]:
            print(f"{MANIFEST}：无成员")
            return 0
        print(f"{'name':<20}{'path':<40}存在")
        for item in data["projects"]:
            target = root / str(item.get("path", ""))
            print(f"{str(item.get('name', '')):<20}{str(item.get('path', '')):<40}"
                  f"{'是' if target.is_dir() else '**否**'}")
        return 0

    if args.action == "add":
        if not args.path:
            print("USAGE ERROR: add 需要目标目录", file=sys.stderr)
            return 2
        entry = add(root, Path(args.path), args.name)
        print(f"registered: {entry['name']} -> {entry['path']}")
        return 0

    problems = check(root)
    if not problems:
        n = len(load(root)["projects"])
        if n == 0 and (root / ".git").exists():
            print("projects: clean（单仓模式：没有成员仓，本仓由自身门禁管）")
        else:
            print(f"projects: clean（{n} 个成员）")
        return 0
    print("projects: 未通过", file=sys.stderr)
    for p in problems:
        print(f"  - {p}", file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover - 脚本形态
    raise SystemExit(main())
