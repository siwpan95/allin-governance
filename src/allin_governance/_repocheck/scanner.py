"""repocheck —— 仓库体检对外门面。

本模块只暴露稳定 API，规则实现分散在 ``rules_*.py``，渲染在 ``report.py``。
**不 import tkinter**，所以无显示器环境（CI / 命令行）里 ``import scanner``
是安全的，也便于单独做单元测试。

主要对外函数
------------
``discover_projects(root, ...)``
    识别根目录下的一级子目录里哪些是「项目」。
``check_project(path, ...)``
    对单个项目跑全部 30 条规则，返回结构化结果（含健康分）。
``scan(root, ...)``
    发现 + 逐个体检，返回结果列表。
``dump_profile()``
    装配自省：规则清单、可选依赖能力、评分公式（agent 审计入口）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Iterable

from report import render_text
from rulebase import (
    CAP_FULL,
    CAP_NO_GIT,
    CAP_PARTIAL,
    RANK,
    WEIGHTS,
    Rule,
    run_rules,
    score,
)
from rules_ci import RULES_CI
from rules_core import RULES_CORE
from rules_docs import RULES_DOCS
from rules_gate import RULES_GATE, has_gate_suite
from rules_tests import RULES_TESTS
from rules_misc import RULES_MISC
from rules_techdebt import RULES_TECHDEBT
from rules_vcs import RULES_VCS
from scanctx import ProjectContext

__version__ = "2.2.0"
SCHEMA_VERSION = 2

#: 默认排除的目录名（不扫描、不识别为项目、检查项目时跳过）。
#: 注意：这里排除的是**文件系统索引**；「构建产物是否被 git 跟踪」由规则 21
#: 走 ``git ls-files`` 判定，不依赖本集合，所以不会因为排除而漏检。
DEFAULT_EXCLUDE = frozenset({
    "__pycache__",
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "_cleanup_trash",
    "node_modules",
    "dist",
    "build",
    # 虚拟环境与包安装目录：不排除会让索引和 import 扫描爆炸
    ".venv",
    "venv",
    ".tox",
    ".eggs",
    "site-packages",
    "__pypackages__",
    # 常见构建/缓存/IDE 目录
    "target",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".idea",
    ".vscode",
    ".cache",
})

#: 判定为「项目」的显式标记文件（出现在目录自身即算）。
PROJECT_MARKER_FILES = ("package.json", "Cargo.toml", "pyproject.toml")

#: 全部检查规则。id 必须从 1 连续（``--skip-rules`` 与 agent 按 id 引用）。
#: 各 ``rules_*.py`` 只负责自己的 id 段，这里按 id 排序拼装 —— 执行顺序即 id 顺序。
RULES: tuple[Rule, ...] = tuple(sorted(
    (*RULES_CORE, *RULES_DOCS, *RULES_VCS, *RULES_CI, *RULES_MISC),
    key=lambda r: r.id,
))


def _validate_rules(rules: tuple[Rule, ...]) -> None:
    """规则 id 必须 1..N 连续且无重复，否则装配期直接失败。"""
    ids = [r.id for r in rules]
    if ids != list(range(1, len(rules) + 1)):
        raise RuntimeError(f"规则 id 必须从 1 连续且唯一，实际：{ids}")
    keys = [r.key for r in rules]
    if len(set(keys)) != len(keys):
        raise RuntimeError(f"规则 key 重复：{keys}")


_validate_rules(RULES)


# ---------------------------------------------------------------------------
# 项目发现
# ---------------------------------------------------------------------------

def _merge_exclude(exclude: Iterable[str] | None) -> frozenset[str]:
    """把用户排除项并入默认排除集。"""
    merged = set(DEFAULT_EXCLUDE)
    if exclude:
        merged |= set(exclude)
    return frozenset(merged)


def discover_projects(root: str | os.PathLike, exclude: Iterable[str] | None = None,
                      max_py_depth: int = 2) -> list[str]:
    """识别根目录下的「项目」。

    判定规则：``root`` 的直接一级子目录（排除 ``exclude`` 中的名字）中，
    满足以下任一条件即视为项目：

    * 自身含 ``.git``；
    * 自身含 ``package.json`` / ``Cargo.toml`` / ``pyproject.toml``；
    * 其子树（限定深度 ``max_py_depth``）内存在任意 ``.py`` 文件。

    参数
    ----
    root: 根目录路径。
    exclude: 额外排除的目录名；会与 :data:`DEFAULT_EXCLUDE` 合并。
    max_py_depth: 为寻找 ``.py`` 而向下扫描的最大层级（顶层为 0）。

    返回
    ----
    list[str]: 各项目目录路径字符串，按名称（小写）排序。
    """
    merged = _merge_exclude(exclude)
    root_path = Path(root)
    if not root_path.is_dir():
        return []

    projects: list[str] = []
    try:
        children = sorted(root_path.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for child in children:
        try:
            if not child.is_dir() or child.name in merged:
                continue
        except OSError:
            continue
        if _is_project(child, merged, max_py_depth):
            projects.append(str(child))
    return projects


#: 「这是多项目仓」的显式标记。有其一才自动发现子项目；都没有就当单仓。
#: 依据：主流工具一律以**清单声明**判定 workspace（npm/yarn 的 `workspaces`、
#: pnpm-workspace.yaml、lerna.json、nx.json、rush.json、go.work、Cargo 的 [workspace]），
#: 没有标记就回落到「单 scope 项目」，从不靠目录长相猜。
WORKSPACE_MARKERS = (
    "pnpm-workspace.yaml", "lerna.json", "nx.json", "rush.json", "go.work",
)


def declares_workspace(root: Path) -> bool:
    """根目录是否**显式声明**自己是多项目仓（而不是「看起来像」）。"""
    for name in WORKSPACE_MARKERS:
        if (root / name).exists():
            return True
    pkg = root / "package.json"
    if pkg.is_file():
        try:
            import json
            if (json.loads(pkg.read_text(encoding="utf-8", errors="replace")).get("workspaces")):
                return True
        except Exception:                              # noqa: BLE001  坏 json 不算声明
            pass
    cargo = root / "Cargo.toml"
    if cargo.is_file():
        try:
            if "[workspace]" in cargo.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            pass
    return False


def _is_project(directory: Path, exclude: frozenset[str], max_py_depth: int) -> bool:
    """判断单个目录是否像一个项目（见 :func:`discover_projects`）。"""
    if (directory / ".git").exists():
        return True
    for marker in PROJECT_MARKER_FILES:
        if (directory / marker).exists():
            return True

    # os.walk 按目录**逐个** yield，enumerate 给的是「第几个 yield」而不是
    # 「第几层」。存在多个兄弟目录时序号会远大于真实层级：旧实现因此把第
    # max_py_depth+2 个起的子目录一律跳过 .py 检查，使「.py 只放在靠后
    # 子目录（如 tools/、tests/）」且无 .git / 无 marker 的仓被整个漏检。
    # 深度必须由路径层级算出（2026-11-15 实战校验发现，见回归用例）。
    base = Path(directory).resolve()
    for dirpath, dirnames, filenames in os.walk(base):
        depth = len(Path(dirpath).relative_to(base).parts)
        dirnames[:] = [d for d in dirnames if d not in exclude]
        if depth > max_py_depth:
            # 超过深度限制：既不下钻，也不检查本层文件
            # （旧实现先截断再检查，等于多扫了一层，与文档语义不符）
            dirnames[:] = []
            continue
        if any(f.endswith(".py") for f in filenames):
            return True
    return False


# ---------------------------------------------------------------------------
# 单项目体检
# ---------------------------------------------------------------------------

def check_project(path: str | os.PathLike, exclude: Iterable[str] | None = None,
                  *, skip_ids: Iterable[int] = (), with_gates: bool = False,
                  only_gates: bool = False, with_tests: bool = False,
                  with_techdebt: bool = False) -> dict:
    """对一个项目跑全部规则，返回结构化结果。

    返回字典结构
    -------------
    ``name`` / ``path``
    ``issues``          仅 error/warn 级未通过项，形如 ``"标签：细节"``
    ``findings``        全部规则判定（含通过项），供 JSON / HTML / agent 使用
    ``score`` / ``pass_rate``
    ``severity_counts`` 未通过项的严重度计数
    ``skipped``         被跳过的规则及原因
    ``rule_errors``     规则自身异常
    ``metrics``         统计指标

    注意：import 断裂风险为静态启发式，只标记那些既不在项目内部、
    也不在标准库、也不在常见第三方清单中的顶层模块，**不执行代码**。
    """
    merged = _merge_exclude(exclude)
    proj = Path(path)
    ctx = ProjectContext(proj, merged)
    # 门禁规则族**按项目裁剪**：只有自带治理套件的仓才追加这 20 条。
    # 若改成「一律注册、无套件时 SKIP」，20 条 SKIP 会把每个仓的分数上限压到 9.0
    # （见 rulebase.CAP_PARTIAL 的口径），发布区健康分 9.5 会整体塌到 9.0 ——
    # 那是把「没这套东西」错记成「有东西没测」。
    rules = RULES
    if (with_gates or only_gates) and has_gate_suite(proj):
        # ``only_gates``：只要门禁结论，不掺仓体卫生规则。给「用 repocheck 当治理
        # 门禁的单一入口」用 —— 仓体卫生本来就是另一步（run_all_gates.sh 第 3 步
        # 的 repocheck）的职责，两步混在一起会让「门禁红」与「仓体脏」无法区分。
        rules = RULES_GATE if only_gates else RULES + RULES_GATE
    # 测试规则族（51-53）**不按套件裁剪**：任何项目都可能自带测试，
    # 与「有没有治理套件」无关。默认关闭是因为它要拉子进程跑 pytest。
    if with_tests:
        rules = tuple(rules) + RULES_TESTS
    # 技术债查重（54）同样 opt-in：要读全部源码并逐窗口哈希，默认关闭。
    if with_techdebt:
        rules = tuple(rules) + RULES_TECHDEBT
    run = run_rules(ctx, rules, skip_ids=frozenset(skip_ids))

    # 跳过项从分母剔除，但必须压上限，否则「越残缺分越高」
    cap = CAP_FULL
    git_reason = ctx.git.block_reason()
    if git_reason == "no-dotgit":
        cap = CAP_NO_GIT
    elif git_reason:
        cap = CAP_PARTIAL
    if run.degraded_ids or run.errors or ctx.truncated:
        cap = min(cap, CAP_PARTIAL)

    value, pass_rate = score(run.findings, cap=cap)

    counts = {"error": 0, "warn": 0, "info": 0}
    issues: list[str] = []
    for finding in sorted(run.findings, key=lambda f: (-RANK[f.severity], f.id)):
        if finding.passed:
            continue
        counts[finding.severity] += 1
        if finding.severity in ("error", "warn"):
            suffix = f"：{finding.detail}" if finding.detail else ""
            issues.append(f"{finding.label}{suffix}")

    has_git = (proj / ".git").exists()
    # Path(".").name 是空串，GUI/报告里会显示成 `==   (.)`，这里兜一下
    name = proj.name or proj.resolve().name or str(proj)
    metrics = {
        "py_files": len(ctx.py_files),
        "total_files": ctx.total_files,
        "findings_count": sum(1 for f in run.findings if not f.passed),
        "issues_count": len(issues),
        "has_git": has_git,
        "git_ok": ctx.git.ok,
        "git_files": len(ctx.git.ls_files),
        "skipped_count": len(run.skipped),
        "degraded": bool(run.degraded_ids),
        "truncated": ctx.truncated,
        "score": value,
        "pass_rate": pass_rate,
    }
    return {
        "name": name,
        "path": str(proj),
        "issues": issues,
        "findings": [f.to_dict() for f in run.findings],
        "score": value,
        "pass_rate": pass_rate,
        "severity_counts": counts,
        "skipped": run.skipped,
        "rule_errors": run.errors,
        "metrics": metrics,
    }


def _safe_check(proj: str, exclude: Iterable[str] | None,
                skip_ids: Iterable[int], with_gates: bool = False,
                only_gates: bool = False, with_tests: bool = False,
                with_techdebt: bool = False) -> dict:
    """单个项目出错不中断整体扫描，转为一条伪问题。"""
    try:
        return check_project(proj, exclude=exclude, skip_ids=skip_ids,
                             with_gates=with_gates, only_gates=only_gates,
                             with_tests=with_tests, with_techdebt=with_techdebt)
    except Exception as exc:  # noqa: BLE001 - 兜底，避免一个项目毁掉整次扫描
        return {
            "name": os.path.basename(proj),
            "path": proj,
            "issues": [f"检查出错：{exc}"],
            "findings": [],
            "score": 0.0,
            "pass_rate": 0.0,
            "severity_counts": {"error": 1, "warn": 0, "info": 0},
            "skipped": [],
            "rule_errors": [{"id": 0, "label": "check_project", "error": str(exc)}],
            "metrics": {},
        }


def scan(root: str | os.PathLike, *, exclude: Iterable[str] | None = None,
         depth: int = 2, skip_ids: Iterable[int] = (),
         workers: int = 1, progress=None, with_gates: bool = False,
         include_self: bool = False, only_gates: bool = False,
         with_tests: bool = False, with_techdebt: bool = False,
         single_repo: bool = True) -> list[dict]:
    """发现项目并逐个体检。

    ``workers > 1`` 时按项目并发（IO 与子进程为主，GIL 影响很小）。
    ``progress`` 为 ``callable(已完成数, 总数, 当前项目路径)``，供 GUI 显示进度。

    若根目录下没发现任何子项目、而根目录本身就像一个项目（有 ``.git`` 或
    marker 文件），则把根目录本身当作单个项目体检 —— 这样 ``cd myrepo`` 之后
    ``repocheck .`` 才符合直觉。

    ``include_self``（2026-11-23，``--self``）：**即使发现了子项目，也把根目录本身
    作为一个项目体检**。存在的理由：monorepo 的仓根恰恰是「治理规则由谁持有」的那一层，
    只查子目录会导致门禁规则族（``--gates``）恒不生效 —— 因为门禁套件在仓根，
    而仓根从来不是被检查的「项目」。这不是方便开关，是让仓根可被评估的唯一途径。
    """
    root_path = Path(root)
    # 根自己就是 git 仓、且没声明 workspace ⇒ 它是**一个项目**，子目录不是「项目」。
    # 旧行为会把 agent/agent、agent/tests 之类的包目录当独立项目，报「无 .git / 无 README」
    # ——那不是发现，是误判（2026-11-29 用户在 agent 上实测）。
    # 多项目仓请显式 `--profile monorepo`（allin 的门禁就是这么调的）。
    single_repo = bool(single_repo) and (root_path / ".git").exists()         and not declares_workspace(root_path)
    if single_repo:
        projects = [str(root_path)]
    else:
        projects = discover_projects(root, exclude=exclude, max_py_depth=depth)
    if not projects and root_path.is_dir() and _is_project(
            root_path, _merge_exclude(exclude), depth):
        projects = [str(root_path)]
    if include_self and root_path.is_dir():
        self_abs = os.path.abspath(root_path)
        if self_abs not in {os.path.abspath(p) for p in projects}:
            projects.insert(0, self_abs)

    skip = tuple(skip_ids)
    total = len(projects)

    if workers > 1 and len(projects) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_safe_check, p, exclude, skip, with_gates,
                                   only_gates, with_tests, with_techdebt)
                       for p in projects]
            results: list[dict] = []
            for index, (project, future) in enumerate(zip(projects, futures), 1):
                results.append(future.result())
                if progress:
                    progress(index, total, project)
            return results

    results = []
    for index, project in enumerate(projects, 1):
        results.append(_safe_check(project, exclude, skip, with_gates, only_gates,
                                   with_tests, with_techdebt))
        if progress:
            progress(index, total, project)
    return results


# ---------------------------------------------------------------------------
# 退出码判定
# ---------------------------------------------------------------------------

FAIL_ON_CHOICES = ("none", "any", "error", "warn", "score:N")


def evaluate_fail_on(results: list[dict], fail_on: str = "none") -> int:
    """按 ``--fail-on`` 语义判定退出码：触发返回 1，否则 0。

    取值
    ----
    ``none``      只要扫描跑完就返回 0（默认，保证向后兼容）
    ``any``       任一规则未通过
    ``error``     任一 error 级未通过
    ``warn``      任一 error 或 warn 级未通过
    ``score:N``   任一项目健康分低于 N
    """
    spec = (fail_on or "none").strip().lower()

    # 2026-11-10 深度审计 S-3（假绿修复）：规则内部异常此前**完全不参与判定**。
    # rulebase 把崩掉的规则记进 result.errors → scanner 汇总成 result["rule_errors"]
    # 后 `continue`，既不产生 Finding 也不进评分分母；evaluate_fail_on 只遍历 findings
    # ⇒ 任一规则崩溃都会让该规则静默失效，而 `--fail-on error` 仍返回 0。
    # 判据：**规则崩溃不是「扫描跑完」，是「检查没跑成」** —— 任何 fail_on 口径下
    # 都必须 fail-closed。返回 2（工具故障）以区别于「发现违规」的 1，
    # 让 CI 能一眼分辨「代码有问题」和「体检器自己坏了」。
    broken = [e for r in results for e in r.get("rule_errors", [])]
    if broken:
        print(
            f"repocheck: {len(broken)} 条规则内部异常，检查结果不完整，拒绝判绿："
            + "; ".join(f"#{e.get('id', '?')} {e.get('error', '')}" for e in broken[:3]),
            file=sys.stderr,
        )
        return 2

    if spec in ("", "none"):
        return 0

    if spec == "any":
        hit = any(not f["passed"] for r in results for f in r.get("findings", []))
    elif spec in ("error", "warn"):
        floor = RANK[spec]
        hit = any(
            not f["passed"] and RANK.get(f["severity"], 0) >= floor
            for r in results for f in r.get("findings", [])
        )
    elif spec.startswith("score:"):
        raw = spec.split(":", 1)[1]
        try:
            threshold = float(raw)
        except ValueError:
            raise ValueError(f"--fail-on 阈值不是数字：{raw!r}") from None
        hit = any(float(r.get("score", CAP_FULL)) < threshold for r in results)
    else:
        raise ValueError(
            f"--fail-on 取值非法：{fail_on!r}（可选 none / any / error / warn / score:N）")
    return 1 if hit else 0


# ---------------------------------------------------------------------------
# 装配自省
# ---------------------------------------------------------------------------

def dump_profile() -> dict:
    """返回自身规则清单与能力矩阵（``--dump-profile`` 的数据来源）。

    ``rules`` 里每条的前三个键固定为 ``id`` / ``label`` / ``criteria``，
    顺序不变 —— 已有 agent 依赖这个约定。
    """
    from _optional import CAPABILITIES

    return {
        "tool": "repocheck",
        "schema": SCHEMA_VERSION,
        "version": __version__,
        "rules": [
            {
                "id": rule.id,
                "label": rule.label,
                "criteria": rule.criteria,
                "key": rule.key,
                "severity": rule.severity.value,
                "requires_git": rule.requires_git,
                "requires": list(rule.requires),
                "status": "active",
            }
            for rule in RULES
        ],
        # 门禁族单独列，不并进 ``rules``：它默认不参与扫描（``--gates`` 才启用），
        # 并进去会让「运行时可得的规则集」与这份自省不一致 —— 自省存在的意义就是
        # 让人能对着它判断「这次到底能查什么」。
        "gate_rules": [
            {
                "id": rule.id,
                "label": rule.label,
                "criteria": rule.criteria,
                "key": rule.key,
                "severity": rule.severity.value,
                "status": "opt-in (--gates)",
            }
            for rule in RULES_GATE
        ],
        # 技术债规则族同样 opt-in（--techdebt）；不并进 rules 的理由与门禁族相同。
        "techdebt_rules": [
            {
                "id": rule.id,
                "label": rule.label,
                "criteria": rule.criteria,
                "key": rule.key,
                "severity": rule.severity.value,
                "status": "opt-in (--techdebt)",
            }
            for rule in RULES_TECHDEBT
        ],
        "exclude_dirs": sorted(DEFAULT_EXCLUDE),
        "project_markers": list(PROJECT_MARKER_FILES),
        "severities": ["error", "warn", "info"],
        "severity_weights": dict(WEIGHTS),
        "score_formula": "10*log1p(passed_w)/log1p(total_w)",
        "caps": {"no_git": CAP_NO_GIT, "partial": CAP_PARTIAL},
        "fail_on": list(FAIL_ON_CHOICES),
        "optional": dict(CAPABILITIES),
    }


# ---------------------------------------------------------------------------
# 可选的命令行入口（非 GUI 场景可用；完整 CLI 见 cli.py）
# ---------------------------------------------------------------------------

def _console_scan(root: str, *, fail_on: str = "none",
                  min_severity: str = "info") -> int:
    """极简命令行扫描：打印文本报告并返回退出码。"""
    results = scan(root)
    print(render_text(results, root=root, min_severity=min_severity))
    return evaluate_fail_on(results, fail_on)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="repocheck 仓库体检（命令行）")
    parser.add_argument("root", nargs="?", default=".", help="根目录，默认当前目录")
    parser.add_argument("--fail-on", default="none",
                        help="none / any / error / warn / score:N")
    parsed = parser.parse_args()
    raise SystemExit(_console_scan(parsed.root, fail_on=parsed.fail_on))
