"""allin-governance —— 治理中枢的命令行入口。

**单一入口 + 子命令**，不是每个能力发一个包。理由见 REC-AU-21 D1.2：
`repocheck` 的 PyPI 名字已被无关第三方占用（Dario Giovannetti 的
github.com/kynikos/repocheck），而它本来是本仓零依赖、30 条规则、自带 CLI 的完整件 ——
与其改名重发一个新包、多维护一个发布面，不如把它收成一个子命令。

    allin-governance repocheck <目录>      # 仓库体检（30 条规则）
    allin-governance repocheck --help
    allin-governance init [目录]           # 生成可跑的最小治理骨架（14 道门禁）
    allin-governance verify [目录]         # 复核快照是否仍与生成清单一致
    allin-governance --version

设计约束（都是本仓纪律的直接落地）：
* **零第三方运行时依赖** —— 治理工具要在「什么都没装的机器」上跑得起来，
  否则「可复制」是空话。
* **源码只有一份** —— repocheck 的真身在仓内 `tools/repocheck/`，
  打包时由 pyproject 的 package-dir 映射进本包，**不复制**。
  两份代码必然漂移，这是本仓吃过亏的（「派生副本手抄必漂」）。
* **退出码原样透传** —— 门禁与体检的价值全在退出码上，任何包装层都不得改写它。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import _stdio, __version__

# `__version__` 从包根取，**不在这里再定义一次**：两处各写一个版本号
# 迟早对不上，而「包说 a1、CLI 说 a0」这种漂移没人会在发布前发现。
__all__ = ["main", "SUBCOMMANDS"]


def _exit_code_from_systemexit(exc: SystemExit) -> int:
    """把 `SystemExit(code)` 折成进程退出码，**字符串原因必须打印**。

    历史 bug：包入口统一 `except SystemExit` 后只做 `int(code) if isinstance(code, int) else 1`，
    于是 `raise SystemExit("[ERR] 没给令牌...")` 被调用方吞成静默 exit 1 ——
    「失败」能被看见，但「为什么失败」消失，这是最坏的一种失败。
    argparse 的 `--help`（code=0）与参数错误（code=2）照原样透传，不重复打印。
    """
    code = exc.code
    if isinstance(code, int):
        return code
    if code is None:
        return 0
    text = str(code)
    if text:
        print(text, file=sys.stderr)
    return 1


def _repocheck_dir() -> Path:
    """repocheck 源码目录，两种运行形态各有一个落点。

    为什么要两个候选（2026-10-31 实测踩到）：
      repocheck 的源码真身在仓内 `tools/repocheck/`，打包时由 pyproject 的
      `package-dir` **映射**成包内的 `_repocheck/` —— 注意是**映射不是复制**，
      所以只有装成 wheel 之后包内才会出现 `_repocheck/`。
      而从源码树直接跑（`python -m allin_governance`、跑 pytest、`pip install -e`）
      时包内那个目录**根本不存在**，于是「找不到源码目录」—— 开发者与 CI 都无法测试。

      这不是用两个副本糊过去：两个候选指向**同一份文件**（映射关系），
      只是「源码树形态」与「安装形态」的路径不同。取第一个存在的即可。

    顺序：包内优先（安装形态，最终用户实际走的路径），源码树兜底（开发/测试）。
    """
    packaged = Path(__file__).resolve().parent / "_repocheck"
    if packaged.is_dir():
        return packaged
    # 源码树形态：packages/allin-governance/src/allin_governance/cli.py
    #   parents[0]=allin_governance  [1]=src  [2]=allin-governance  [3]=packages  [4]=仓根
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "tools" / "repocheck"
        if candidate.is_dir() and (candidate / "cli.py").is_file():
            return candidate
    return packaged  # 都不在：交回包内路径，让调用方报出那个「应该在哪」的位置


def _run_repocheck(argv: list[str]) -> int:
    """把参数原样交给 repocheck 并透传退出码。

    为什么要把目录塞进 `sys.path`，而不是改成相对导入：
      repocheck 的 13 个模块之间是**平铺导入**（`import scanner`、`from rulebase import RANK`、
      `from _optional import ...`）。改成相对导入要动全部 13 个文件，
      而它同时还要在仓内以 `python tools/repocheck/main.py` 的**脚本**形态运行
      （`scripts/run_all_gates.sh` 就是这么调的）—— 脚本形态下没有父包，相对导入直接失败。
      一次改动同时要满足「包内导入」与「脚本直跑」两种形态，最稳的做法是保持平铺、
      在包这一侧把目录补进 sys.path。这样仓内那份源码一个字都不用改。
    """
    here = _repocheck_dir()
    if not here.is_dir():
        print(
            f"ENV ERROR: 找不到 repocheck 源码目录：{here}\n"
            "  这通常意味着安装包没被打全。请重装，或从源码目录运行。",
            file=sys.stderr,
        )
        return 3

    entry = str(here)
    added = entry not in sys.path
    if added:
        sys.path.insert(0, entry)
    try:
        # 延迟导入：先补 path 再 import，否则平铺导入（import scanner 等）会失败。
        # 注意导入名是 `cli` 而不是 `allin_governance._repocheck.cli` ——
        # 因为 repocheck 的模块彼此按**顶层名**互相导入（`from rulebase import RANK`），
        # 走包路径导入会让那些平铺导入找不到模块。
        import cli as repocheck_cli  # type: ignore[import-not-found]

        return int(repocheck_cli.main(argv))
    except SystemExit as exc:  # argparse 的 --help / 参数错误走 SystemExit，需透传
        return _exit_code_from_systemexit(exc)
    finally:
        # 不留污染：本次调用结束后把这一个条目摘掉
        if added:
            try:
                sys.path.remove(entry)
            except ValueError:
                pass


def _root_to_positional(argv: list[str]) -> list[str]:
    """把 `--root X` 归一成位置参数 X —— 统一子命令契约（SPEC-206 §3 A7）。

    背景：`scan` / `deps` 原生用 `--root`，`repocheck` / `verify` 原生用位置参数。
    同一套 CLI 里两种写法会让下游「按记忆猜」，2026-11-25 的换机 E2E 实测正是
    照 plan 写 `scan <repos>` / `repocheck <repos>` 双双 exit 2。
    这里让**两者都接受**：`--root` 只是位置参数的别名，不改变底层工具。
    """
    out: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--root" and i + 1 < len(argv):
            out.append(argv[i + 1])
            i += 2
            continue
        if a.startswith("--root="):
            out.append(a.split("=", 1)[1])
            i += 1
            continue
        out.append(a)
        i += 1
    return out


def _cmd_repocheck(argv: list[str]) -> int:
    return _run_repocheck(_root_to_positional(argv))


def _cmd_verify(argv: list[str]) -> int:
    """复核 `init` 生成的快照是否仍与 GENERATED.json 一致。"""
    from . import init as init_module

    return init_module.verify_main(_root_to_positional(argv))


def _cmd_init(argv: list[str]) -> int:
    """生成治理骨架。

    延迟导入 `init`：它要 import 一套模板常量，而 `--version` / `--help`
    这些高频短路径不该为此付启动成本（也避免与 `_package_version()` 形成环）。
    """
    from . import init as init_module

    return init_module.main(argv)


def _shared_dir() -> Path:
    """`tools/_shared` 的源码树落点（安装态下走包内 `_toolkit`，不会用到这里）。"""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "tools" / "_shared"
        if candidate.is_dir() and (candidate / "scan_repos.py").is_file():
            return candidate
    return Path(__file__).resolve().parent / "_toolkit"


def _toolkit_modules():
    """取 `scan_repos` / `deps_doctor`，安装态与源码树态各一条路。

    与 `_github_modules()` 同源问题：`_toolkit` 由 `package-dir` 映射进 wheel，
    源码树里不存在。此前的实现无条件 `from ._toolkit import ...`，因此
    `allin-governance scan --help` 只在**装完之后**可用 —— 开发态与测试里必炸。
    存量缺口自 a8（工具随包分发）起就在，2026-11-24 的「每个子命令都要跑一次」
    测试才把它照出来。
    """
    try:
        from ._toolkit import deps_doctor, scan_repos  # type: ignore[import-not-found]
        return scan_repos, deps_doctor
    except (ImportError, ValueError):
        pass

    entry = str(_shared_dir())
    added = entry not in sys.path
    if added:
        sys.path.insert(0, entry)
    try:
        import deps_doctor as flat_deps  # type: ignore[import-not-found]
        import scan_repos as flat_scan  # type: ignore[import-not-found]
        return flat_scan, flat_deps
    finally:
        if added:
            try:
                sys.path.remove(entry)
            except ValueError:
                pass


def _cmd_scan(argv: list[str]) -> int:
    """发布区扫盘：项目指纹、重复检出、迁移残留（Python 版）。"""
    scan_repos, _deps = _toolkit_modules()
    return scan_repos.main(argv)


def _cmd_ports(argv: list[str]) -> int:
    """端口体检：登记项探活 + 起了未登记（2026-12-09 从 console 插件上提）。"""
    from .ports import main as ports_main  # noqa: PLC0415
    return ports_main(argv)


def _cmd_materials(argv: list[str]) -> int:
    """materials build|list —— 文档即物料：只建可判真字段。"""
    from ._toolkit import materials  # noqa: PLC0415
    return materials.main(argv)


def _cmd_ledger(argv: list[str]) -> int:
    """ledger draft —— 从各机日报聚合月账草稿（只出草稿，不改事实源）。"""
    from ._ledger import draft, ledger_dates  # noqa: PLC0415
    from . import __version__  # noqa: PLC0415

    ap = argparse.ArgumentParser(prog="allin-governance ledger")
    sub = ap.add_subparsers(dest="action", required=True)
    d = sub.add_parser("draft")
    d.add_argument("--month", required=True)
    d.add_argument("--source", action="append", default=None,
                   help="host=path；只允许一个（月账按机器归属，不跨机合并）")
    d.add_argument("--tz", default="unknown")
    d.add_argument("--clock-source", default="unknown")
    d.add_argument("--ledger", type=Path, default=None)
    d.add_argument("--out", type=Path, required=True)
    d.add_argument("--json", action="store_true")
    d.add_argument("--with-days", action="store_true",
                   help="JSON 里带上逐日明细（给 agent 的 ledger tick 用；默认只出汇总）")
    args = ap.parse_args(argv)

    if args.source and len(args.source) > 1:
        # 月账按机器归属：合并三机 = 抹掉归属，违反 allin 铁律 6
        print("拒绝：一次只能生成一台机器的月账（--source 只接受一个）。"
              "各机月账写自己那份，不做跨机合并。", file=sys.stderr)
        return 2
    item = (args.source or ["=".join([os.environ.get("COMPUTERNAME", "local"),
                                      str(Path.home() / "WorkBuddy")])])[0]
    if "=" in item:
        host, path = item.split("=", 1)
    else:
        host, path = os.environ.get("COMPUTERNAME", "local"), item
    data = draft(args.month, host, Path(path), args.out, tz=args.tz,
                 clock_source=args.clock_source, ledger=args.ledger,
                 version=__version__)
    if args.json:
        import json as _json
        drop = () if args.with_days else ("days",)
        print(_json.dumps({k: v for k, v in data.items() if k not in drop},
                          ensure_ascii=False, indent=2, default=str))
    else:
        print(f"ledger -> {args.out}")
        print(f"  {data['host']}：{data['day_count']} 天"
              f" / {data['entry_count']} 节 / 补记 {data['late_entries']}"
              f" / 时钟可疑 {data['clock_suspects']}")
        if data.get("ledger"):
            print(f"  已入账 {len(data.get('covered', []))} 天，"
                  f"未入账 {len(data.get('unbooked', []))} 天")
    return 0


def _cmd_venv(argv: list[str]) -> int:
    """venv check|repair|rebuild —— 通用能力，不依赖任何消费仓的业务语义。"""
    from ._toolkit import venv_doctor  # noqa: PLC0415
    return venv_doctor.main(argv)


def _cmd_deps(argv: list[str]) -> int:
    """依赖体检：requirements 声明 · 解释器实装 · 仓内 import 三者对账。"""
    _scan, deps_doctor = _toolkit_modules()
    return deps_doctor.main(argv)


def _secret_scan():
    """取 `secret_scan` 模块（安装态走包内 `_secret_scan`，源码树走仓内路径）。

    与 `_github_modules()` 同一纪律：映射目录只在 wheel 里存在，
    源码树形态必须能跑 —— 否则 `pytest packages/allin-governance` 直接炸。
    """
    try:
        from ._secret_scan import scanner  # type: ignore[import-not-found]
        return scanner
    except (ImportError, ValueError):
        pass

    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "tools" / "secret_scan"
        if candidate.is_dir() and (candidate / "scanner.py").is_file():
            entry = str(parent / "tools")
            added = entry not in sys.path
            if added:
                sys.path.insert(0, entry)
            try:
                from secret_scan import scanner as flat  # type: ignore[import-not-found]
                return flat
            finally:
                if added:
                    try:
                        sys.path.remove(entry)
                    except ValueError:
                        pass
    raise ImportError("找不到 secret_scan/scanner.py（安装态与源码态都不在）")


def _facts_modules():
    """取 `measure` / `verify_facts` 两个模块，安装态与源码树态各一条路。

    与 `_github_modules()` 同一纪律：`_facts/` 是打包时由 `package-dir` 从
    `tools/facts/` 映射出来的，源码树里**不存在** `allin_governance._facts`。
    两个模块都已改为「相对导入优先、平铺导入兜底」，故两条路都能跑。

    为什么这两个进公共核：换机第 0 步是「说清这台机器有什么」——
    盘、运行时、PATH 实际解析。`measure` 找不到仓根时走**无仓模式**
    （只采集本机事实，仓与远端两段显式标注「未采集 ≠ 0」），所以新机器
    装完包、还没 clone 仓也能用。
    """
    try:
        from ._facts import measure, verify_facts  # type: ignore[import-not-found]

        return measure, verify_facts
    except (ImportError, ValueError):
        pass

    for parent in Path(__file__).resolve().parents:
        candidate = parent / "tools" / "facts"
        if candidate.is_dir() and (candidate / "measure.py").is_file():
            entry = str(candidate)
            added = entry not in sys.path
            if added:
                sys.path.insert(0, entry)
            try:
                from measure import main as measure_main  # type: ignore[import-not-found]
                from verify_facts import main as verify_main  # type: ignore[import-not-found]
            finally:
                if added:
                    try:
                        sys.path.remove(entry)
                    except ValueError:
                        pass
            return measure_main, verify_main
    raise ImportError("找不到 tools/facts（安装态与源码态都不在）")


def _cmd_facts(argv: list[str]) -> int:
    """机器事实：`measure` 采集本机、`verify` 校验分区文件的断言。

    分工与仓内脚本完全一致（判据只有一份）：`facts measure` → `tools/facts/measure.py`，
    `facts verify` → `tools/facts/verify_facts.py`（后者复用 g20 的判据实现，
    安装态从包内 `_gatesuite.gates.g20_facts` 取，不另写一套）。
    """
    if not argv or argv[0] in {"-h", "--help"}:
        print(
            "用法: allin-governance facts <measure|verify> [选项]\n"
            "  measure [--root <仓根>] [--out <文件>]   采集本机事实（无仓根时只采本机，仓段标注未采集）\n"
            "  verify  [--root <仓根>] [--file <文件>] [--all] [--json] [--selftest]\n"
            "         校验机器事实源里可机检的断言（PATH-EXISTS / COUNT）",
            file=sys.stderr,
        )
        return 2 if not argv else 0

    sub, rest = argv[0], argv[1:]
    measure_mod, verify_mod = _facts_modules()
    if sub == "measure":
        return measure_mod(rest) if callable(measure_mod) else measure_mod.main(rest)
    if sub == "verify":
        return verify_mod(rest) if callable(verify_mod) else verify_mod.main(rest)
    print(f"未知子命令: facts {sub}（可选 measure / verify）", file=sys.stderr)
    return 2


def _cmd_secrets_scan(argv: list[str]) -> int:
    """离线凭据扫描：21 条高精度规则 + 熵闸 + 仓库自有注解豁免。

    与 `scripts/scan-secrets.sh` 的分工：那个负责「本次变更新增行」（CI 门禁），
    这个负责「任意目录/历史快照的一次性体检」，不需要 gitleaks 二进制。
    """
    return _secret_scan().main(argv)


def _github_dir() -> Path:
    """`tools/github` 的源码树落点（安装态下应走包内 `_github`，不会用到这里）。"""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "tools" / "github"
        if candidate.is_dir() and (candidate / "github_release.py").is_file():
            return candidate
    return Path(__file__).resolve().parent / "_github"


def _github_modules():
    """取 `github_release` / `sync_repos` 两个模块，安装态与源码树态各一条路。

    与 `_repocheck_dir()` 同一纪律（2026-11-24 事故补）：`_github/` 是打包时由
    `package-dir` 映射出来的，**源码树里根本不存在** —— 原实现无条件
    `from ._github import ...`，于是 `pytest packages/allin-governance` 与
    开发态直接 `ModuleNotFoundError`。安装态另有一个更严重的缺陷：两个工具的
    `main()` 当时不接受参数，而这里传了 argv ⇒ `allin-governance github <cmd>`
    每次 TypeError（1.0.1 已发布版本实测，见 docs/记录/事故/）。
    """
    try:
        from ._github import github_release, sync_repos  # type: ignore[import-not-found]
        return github_release, sync_repos
    except (ImportError, ValueError):
        pass

    entry = str(_github_dir())
    added = entry not in sys.path
    if added:
        sys.path.insert(0, entry)
    try:
        import github_release as flat_release  # type: ignore[import-not-found]
        import sync_repos as flat_sync  # type: ignore[import-not-found]
        return flat_release, flat_sync
    finally:
        if added:
            try:
                sys.path.remove(entry)
            except ValueError:
                pass


def _cmd_github(argv: list[str]) -> int:
    """GitHub 建仓/推送/三端巡检（gitee 为权威，单向 gitee → 本地 → GitHub）。

    子命令：whoami|list|create|public|remote|push|verify|sync（github_release.py）
    三端巡检：传 github-sync <list|pull|drift|sync> 走 sync_repos.py。
    令牌走 GITHUB_TOKEN 环境变量或 Windows GCM；工具本身不打印、不入库。
    """
    github_release, sync_repos = _github_modules()
    try:
        if argv and argv[0] == 'github-sync':
            return sync_repos.main(argv[1:])
        return github_release.main(argv)
    except SystemExit as exc:  # 两个工具都用 argparse：--help / 参数错误走 SystemExit
        return _exit_code_from_systemexit(exc)




def _gitee_module():
    """Gitee 发布工具（2.2.0 从 allin 仓迁入包内 `_gitee/release.py`）。"""
    from allin_governance._gitee import release as gitee_release
    return gitee_release


def _cmd_gitee(argv: list[str]) -> int:
    """Gitee 建仓/转公开/发布发行版（gitee 是本体系**权威**端）。

    子命令：whoami|create|remote|public|release|attach|upload|status|selfcheck
    令牌走 GITEE_TOKEN 或 --token-file；工具本身不打印、不入库。
    与 `github` 子命令配对：gitee 权威 → 本地 → GitHub 镜像。
    """
    gitee_release = _gitee_module()
    try:
        return gitee_release.main(argv)
    except SystemExit as exc:  # argparse 的 --help / 参数错误
        return _exit_code_from_systemexit(exc)


def _cmd_publish(argv: list[str]) -> int:
    """PyPI 发版链路：check / build / verify / upload / release。

    为什么存在：2.1.0 手打 `build --wheel` 漏了 sdist，而 CI 里的「双产物」判据
    因为人没走 CI 而形同虚设。收拢成一个入口 + 四道可独立执行的判据。
    流程与坑：包根 `PUBLISHING.md`。
    """
    from allin_governance._publish import pypi
    try:
        return pypi.main(argv)
    except SystemExit as exc:
        return _exit_code_from_systemexit(exc)




def _cmd_ml(argv: list[str]) -> int:
    """文本分类骨架：TextCNN 打底、规则降级（只服务软判断）。

    子命令：train（从记忆/月账语料训 TextCNN）/ eval（模型 vs 规则）/ route（对给定文本路由）
    硬判据（D1–D19）不走这里 —— 见 `_ml/__init__.py` 的硬边界说明。
    torch 不在 dependencies，走 `pip install 'allin-governance[ml]'`。
    """
    import argparse as _ap

    from allin_governance._ml import TORCH_AVAILABLE
    from allin_governance._ml import dataset as _ds
    from allin_governance._ml import router as _rt
    from allin_governance._ml import train as _tr

    ap = _ap.ArgumentParser(prog="allin-governance ml", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    t1 = sub.add_parser("train", help="训练 TextCNN（需 torch）")
    t1.add_argument("--docs", default=".", help="文档枢纽根（含 记录/记忆/）")
    t1.add_argument("--out", default=None,
                    help="权重输出路径（默认 <docs>/.ml/textcnn.pt；按 content-addressed 自动改名）")
    t1.add_argument("--epochs", type=int, default=8)
    t1.add_argument("--include-weak", action="store_true",
                    help="并入规则弱监督语料（文档段落打标；实测 266→5,913 条）")

    t2 = sub.add_parser("eval", help="模型 vs 规则：准确率与一致率")
    t2.add_argument("--model", required=True)
    t2.add_argument("--docs", default=".")
    t2.add_argument("--include-weak", action="store_true",
                    help="与训练同口径：并入规则弱监督语料后再评估")

    t3 = sub.add_parser("route", help="对给定文本做路由（拿不准就走规则）")
    t3.add_argument("text", nargs="+")
    t3.add_argument("--model", default=None)
    t3.add_argument("--min-score", type=float, default=0.55)

    t4 = sub.add_parser("corpus", help="只看语料统计（不训练）")
    t4.add_argument("--docs", default=".")

    # 2026-12-01（R1-A）：重训触发判据 —— 权重的来源 commit 与当前是否一致
    t5 = sub.add_parser("check", help="权重是否与语料/规则同步（重训触发判据）")
    t5.add_argument("--docs", default=".")
    t5.add_argument("--ml-dir", default=None, help="权重与 current.json 所在目录（默认 <docs>/.ml）")
    t5.add_argument("--json", action="store_true",
                    help="机读：{ok, active, val_acc, stale[], retrain}（调用方不必解析散文）")

    args = ap.parse_args(argv)
    if not TORCH_AVAILABLE and args.cmd in ("train", "eval"):
        print("torch 未安装：pip install 'allin-governance[ml]'", flush=True)
        print("（骨架仍可用：ml route / ml corpus 走规则降级，不需要 torch）")
        return 3

    if args.cmd == "train":
        # 默认落到 `<docs>/.ml/`：与运行期（manifest 解析）和 `ml check` 同一口径。
        # 以前默认 `./model.pt`，于是「训出来的权重」和「运行期去找的权重」是两个位置，
        # 表现是静默降级——模型训好了却从没被用过，而输出只说「底座未就绪」。
        from pathlib import Path as _Path

        from allin_governance._ml.textcnn import resolve_ml_dir as _resolve_ml_dir
        _out = args.out or str(_resolve_ml_dir(_Path(args.docs).resolve()) / "textcnn.pt")
        r = _tr.train(args.docs, _out, epochs=args.epochs,
                      include_weak=getattr(args, "include_weak", False))
        return 0 if r.get("ok") else 1
    if args.cmd == "eval":
        r = _tr.evaluate(args.model, args.docs,
                         include_weak=getattr(args, "include_weak", False))
        return 0 if r.get("ok") else 1
    if args.cmd == "check":
        # 判据（调研给的触发条件三条）：
        #   1. docs_commit 变了（语料更新）—— 按 pathspec 截，不按整仓 HEAD
        #   2. rules_commit 变了（LABELS / _TEXT_RULES 变了）—— 同上
        #   3. labels 与当前 LABELS 不一致（口径漂移 —— 必须重训，否则模型与规则对不上）
        import json as _j
        from pathlib import Path as _P

        from allin_governance._ml.fallback import LABELS as _L

        docs = _P(args.docs).resolve()
        from allin_governance._ml.textcnn import ml_dir_candidates as _ml_cands
        from allin_governance._ml.textcnn import resolve_ml_dir as _resolve_ml_dir
        ml_dir = _P(args.ml_dir) if args.ml_dir else _resolve_ml_dir(docs)
        cur = ml_dir / "current.json"
        if not cur.is_file():
            if getattr(args, "json", False):
                # 规范值：调用方拿字段，不解析散文（DSH cookbook 的同一条规矩）
                print(_j.dumps({"ok": False, "reason": "no-manifest", "ml_dir": str(ml_dir),
                                "searched": [str(x) for x in _ml_cands(docs)],
                                "note": "权重尚未训练/未登记 -> 全程规则降级（合法状态）"},
                               ensure_ascii=False))
                return 0
            print(f"[ml check] 无 manifest：{cur}")
            print("  已找过：" + " / ".join(str(x) for x in _ml_cands(docs)))
            print("  权重尚未训练/未登记 -> 全程规则降级（这是合法状态，不是错）")
            return 0
        m = _j.loads(cur.read_text(encoding="utf-8"))
        # 与 train 同一把尺子（stamps）：只问「影响语料/规则的路径最后一次何时动的」。
        # 以前这里用整仓 HEAD，于是删一个误建的空文件也会被判「需重训」——假触发。
        from allin_governance._ml.stamps import stamps as _stamps
        _now = _stamps(docs)
        now_docs, now_rules = _now["docs_commit"], _now["rules_commit"]
        stale = []
        if m.get("docs_commit") and now_docs and m["docs_commit"] != now_docs:
            stale.append(f"docs：训练时 {m['docs_commit'][:8]} -> 现在 {now_docs[:8]}")
        if m.get("rules_commit") and now_rules and m["rules_commit"] != now_rules:
            stale.append(f"rules：训练时 {m['rules_commit'][:8]} -> 现在 {now_rules[:8]}")
        if list(m.get("labels") or []) != list(_L):
            stale.append(f"labels 漂移：权重 {m.get('labels')} vs 当前 {list(_L)}")
        if getattr(args, "json", False):
            print(_j.dumps({
                "ok": not stale,
                "active": m.get("active"),
                "val_acc": (m.get("metrics") or {}).get("val_acc"),
                "baseline": (m.get("metrics") or {}).get("baseline"),
                "ml_dir": str(ml_dir),
                "stale": stale,
                "labels": list(_L),
                "retrain": (None if not stale else
                            f"python -m allin_governance ml train --docs {docs} "
                            f"--out {ml_dir / 'textcnn.pt'} --include-weak"),
            }, ensure_ascii=False))
            return 0 if not stale else 1
        print(f"[ml check] active={m.get('active')}  val_acc={m.get('metrics', {}).get('val_acc')}")
        if not stale:
            print("  ✅ 与当前语料/规则同步")
            return 0
        print("  ⚠ 需重训：")
        for x in stale:
            print(f"    - {x}")
        print(f"  重训：python -m allin_governance ml train --docs {docs} --out {ml_dir / 'textcnn.pt'} --include-weak")
        return 1

    if args.cmd == "corpus":
        s = _ds.load_memory(args.docs)
        tr, va = _ds.split([x for x in s if x.date])
        print(f"抽到 {len(s)} 条（可训 {len([x for x in s if x.date])}）")
        print(f"  train {len(tr)} {_ds.stats(tr)}")
        print(f"  val   {len(va)} {_ds.stats(va)}")
        return 0
    # route
    r = _rt.Router(model_path=args.model, min_score=args.min_score)
    print(r.describe())
    for i, res in enumerate(r.predict(args.text)):
        d = res.as_dict()
        tag = "← 分歧" if d["disagreement"] else ""
        print(f"  {args.text[i][:34]:36} → {d['final']['label']:11} "
              f"[{d['final']['source']}] {tag}")
    print("  ", r.stats.summary())
    return 0


def _cmd_pack(argv: list[str]) -> int:
    """PyInstaller 批量打包（能力由 `pyinstaller-tool` 仓并入，2026-11-26）。

    子命令：info（环境探测）/ build（单脚本）/ build-all（批量）/ selfcheck（无依赖自检）
    PyInstaller 为**可选依赖**：不装也能跑 info 与 selfcheck，build 时才报缺依赖。
    GUI 自动检测只看 import 行（原 bat 全文 findstr 会把注释里提到 tkinter 的脚本误判成 GUI）。
    """
    import argparse as _ap

    from allin_governance._pack import PYINSTALLER_AVAILABLE, UPX_AVAILABLE
    from allin_governance._pack import builder as _b

    ap = _ap.ArgumentParser(prog="allin-governance pack", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="探测构建环境（python / pyinstaller / upx）")
    sub.add_parser("selfcheck", help="无依赖自检：GUI 检测与命令拼装正反例")

    p1 = sub.add_parser("build", help="打包单个 .py")
    p1.add_argument("script")
    p1.add_argument("--out", default="dist_all", help="产物目录（默认 dist_all）")
    p1.add_argument("--onedir", action="store_true", help="目录式产物（默认单文件 -F）")
    g = p1.add_mutually_exclusive_group()
    g.add_argument("--windowed", action="store_true", help="强制窗口程序（-w）")
    g.add_argument("--console", action="store_true", help="强制控制台（-c）")
    p1.add_argument("--icon", default=None)
    p1.add_argument("--add-data", action="append", default=[], help="附加数据，可多次")
    p1.add_argument("--upx", action="store_true", help="UPX 压缩（需 upx 在 PATH）")
    p1.add_argument("--name", default=None)
    p1.add_argument("--dry-run", action="store_true", help="只回命令不执行")

    p2 = sub.add_parser("build-all", help="批量打包目录下所有 .py")
    p2.add_argument("--root", default=".", help="脚本目录（默认当前）")
    p2.add_argument("--out", default="dist_all")
    p2.add_argument("--onedir", action="store_true")
    p2.add_argument("--upx", action="store_true")
    p2.add_argument("--dry-run", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "info":
        import json as _json
        print(_json.dumps(_b.probe_environment(), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "selfcheck":
        # 正例：import tkinter 必须判 GUI；反例：注释里提到 tkinter 必须判控制台。
        import tempfile
        from pathlib import Path as _P
        cases = [
            ("import tkinter\n", "tkinter", "正例 import tkinter"),
            ("# 说明：本脚本不用 tkinter\nprint(1)\n", "", "反例 注释提及 tkinter"),
            ("from PySide6.QtWidgets import QApplication\n", "PySide6", "正例 PySide6"),
            ("import os\nprint(1)\n", "", "反例 纯控制台"),
        ]
        fails = 0
        with tempfile.TemporaryDirectory() as td:
            for src, want, label in cases:
                f = _P(td) / "probe.py"
                f.write_text(src, encoding="utf-8")
                got = _b.detect_gui_kind(f)
                ok = got == want
                fails += 0 if ok else 1
                print(f"  {'ok  ' if ok else 'FAIL'} {label}: got={got!r} want={want!r}")
        # 命令拼装：-w / -c 必须随 windowed 走
        with tempfile.TemporaryDirectory() as td:
            f = _P(td) / "x.py"
            f.write_text("print(1)\n", encoding="utf-8")
            cmd_w = _b._build_command(f, onefile=True, windowed=True, icon=None,
                                      add_data=[], upx=False, name=None, clean=True)
            cmd_c = _b._build_command(f, onefile=True, windowed=False, icon=None,
                                      add_data=[], upx=False, name=None, clean=True)
            ok = ("-w" in cmd_w and "-w" not in cmd_c and "-c" in cmd_c)
            fails += 0 if ok else 1
            print(f"  {'ok  ' if ok else 'FAIL'} 命令拼装 -w/-c 随参数")
        print(f"pack selfcheck: {'PASS' if not fails else f'{fails} FAILED'}"
              f"（pyinstaller={PYINSTALLER_AVAILABLE} upx={UPX_AVAILABLE}）")
        return 0 if not fails else 1

    if args.cmd == "build":
        # dry-run 只回命令、不执行 ⇒ 不需要 PyInstaller 在场（否则「先看要做什么」这个用途废掉）
        if not PYINSTALLER_AVAILABLE and not args.dry_run:
            print("PyInstaller 未安装：pip install pyinstaller", flush=True)
            return 3
        r = _b.build(
            args.script, args.out,
            onefile=not args.onedir,
            windowed=True if args.windowed else (False if args.console else None),
            icon=args.icon, add_data=args.add_data, upx=args.upx,
            name=args.name, dry_run=args.dry_run,
        )
        print(f"script : {r['script']}")
        print(f"gui    : {r.get('gui_kind') or '(控制台)'}")
        print(f"cmd    : {' '.join(r['command'])}")
        if r.get("artifact"):
            print(f"产物   : {r['artifact']}")
        if not r["ok"]:
            print(f"失败   : {r.get('error', '')[:800]}")
        return 0 if r["ok"] else 1

    # build-all
    if not PYINSTALLER_AVAILABLE and not args.dry_run:
        print("PyInstaller 未安装：pip install pyinstaller", flush=True)
        return 3
    results = _b.build_all(args.root, args.out, onefile=not args.onedir,
                           windowed=None, upx=args.upx, dry_run=args.dry_run)
    ok = sum(1 for r in results if r["ok"])
    print(f"批量：{len(results)} 个脚本，成功 {ok}，失败 {len(results) - ok}")
    for r in results:
        mark = "ok  " if r["ok"] else "FAIL"
        print(f"  {mark} {r['script']}"
              f"{' → ' + r['artifact'] if r.get('artifact') else ''}")
    return 0 if ok == len(results) else 1


#: 子命令表。新增能力只需在这里加一行，**不要**新开一个顶层入口点。
SUBCOMMANDS: dict[str, tuple[str, object]] = {
    "repocheck": ("离线仓库体检：30 条规则，给出 0-10 健康分与 error/warn/info 三级问题", _cmd_repocheck),
    "init": ("生成可跑的最小治理骨架：14 道门禁 + 文档四分类 + registry + 基线", _cmd_init),
    "verify": ("复核 init 生成的套装快照是否仍与 GENERATED.json 记载的一致", _cmd_verify),
    "scan": ("发布区扫盘：项目指纹 / 重复检出 / 迁移残留（只报告不处置）", _cmd_scan),
    "deps": ("依赖体检：requirements 声明 · 解释器实装 · 仓内 import 三者对账", _cmd_deps),
    "ports": ("端口体检：登记项探活 + 起了未登记检出（只读 docs/事实源/ports.yaml）", _cmd_ports),
    "venv": ("虚拟环境体检 / 修复 / 重建（check|repair|rebuild）", _cmd_venv),
    "materials": ("知识库物料主数据：docs → id/digest/status（build|list）", _cmd_materials),
    "ledger": ("月账草稿：从各机 WorkBuddy 日报聚合（draft；只出草稿）", _cmd_ledger),
    "github": ("GitHub 建仓/推送/三端巡检（gitee 为权威）；github-sync 子命令走巡检器", _cmd_github),
    "gitee": ("Gitee 建仓/转公开/发发行版（权威端）；与 github 子命令配对成双核", _cmd_gitee),
    "publish": ("PyPI 发版链路：check/build/verify/upload/release —— 双产物是硬判据", _cmd_publish),
    "ml": ("文本分类骨架：TextCNN 打底 + 规则降级（只服务软判断；torch 为可选依赖）", _cmd_ml),
    "secrets-scan": ("离线凭据扫描：21 条高精度规则 + 按字符集分档的熵闸（不需要 gitleaks 二进制）",
                     _cmd_secrets_scan),
    "facts": ("机器事实：采集本机（盘/运行时/工具链）＋ 校验分区文件断言（measure / verify）",
              _cmd_facts),
    "pack": ("PyInstaller 批量打包：GUI 自动检测 / 图标 / 附加数据 / UPX（pyinstaller 为可选依赖）",
             _cmd_pack),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="allin-governance",
        description="工作区治理中枢：可执行门禁 + 文档枢纽契约 + 仓库体检",
        epilog="子命令详细用法：allin-governance <子命令> --help",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"allin-governance {__version__}")
    # 子命令用 REMAINDER 接收，避免二次解析吃掉 repocheck 自己的参数
    parser.add_argument("subcommand", nargs="?", choices=sorted(SUBCOMMANDS), help="要执行的子命令")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="透传给子命令的参数")
    return parser


def main(argv: list[str] | None = None) -> int:
    # 第一件事：把控制台编码钉成 UTF-8。
    # 起因见 `_stdio` 的模块注释 —— Windows 上 cp1252 控制台遇到中文会
    # 在**打印阶段**抛 UnicodeEncodeError，于是「文件已经写好了」却以 exit 1 收场。
    # 放在这里而不是各子命令里：`--help` 与所有子命令共用同一条出口。
    _stdio.configure()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not argv:
        parser.print_help()
        return 0
    try:
        parsed = parser.parse_args(argv)
    except SystemExit as exc:  # --version / --help / 非法子命令
        return _exit_code_from_systemexit(exc)

    if parsed.subcommand is None:
        parser.print_help()
        return 0

    _description, handler = SUBCOMMANDS[parsed.subcommand]
    # 子命令一律走 argparse（`--help` / 参数错误抛 SystemExit）。`main()` 的契约是
    # **返回 int**，所以在这里统一收口 —— 此前只有 repocheck 自己兜了，其余四个
    # （init/verify/scan/deps）会把 SystemExit 抛给调用方：命令行看不出问题，
    # 但任何以函数方式调用 `main()` 的地方（测试、嵌入方）行为与文档不一致。
    try:
        return int(handler(parsed.args))  # type: ignore[operator]
    except SystemExit as exc:
        return _exit_code_from_systemexit(exc)


if __name__ == "__main__":
    raise SystemExit(main())
