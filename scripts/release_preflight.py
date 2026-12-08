#!/usr/bin/env python3
"""发版前置校验 —— 把 1.0.0 那次「wheel 好、sdist 坏」事故变成退出码。

本脚本随公共核提仓从消费仓 allin 迁入；判据执行地只此一份。
静态模式秒级；`--install` 才是那次事故的唯一鉴别实验（从 sdist 装、再跑子命令）。

    python scripts/release_preflight.py             # 静态检查
    python scripts/release_preflight.py --install   # 追加：clean venv 装 sdist + wheel 并跑子命令

退出码：0 通过 / 1 阻断 / 2 用法错 / 3 环境错。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import venv
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

EXIT_OK, EXIT_BLOCKING, EXIT_USAGE, EXIT_ENV = 0, 1, 2, 3

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
VERSION_FILE = ROOT / "VERSION"
INIT = ROOT / "src" / "allin_governance" / "__init__.py"
CHANGELOG = ROOT / "CHANGELOG.md"
README = ROOT / "README.md"
DIST = ROOT / "dist"


class Result:
    """三态必须分清：ok / fail / skip；skip 不算 ok。"""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def ok(self, name: str, detail: str = "") -> None:
        self.rows.append(("ok", name, detail))

    def fail(self, name: str, detail: str) -> None:
        self.rows.append(("fail", name, detail))

    def skip(self, name: str, detail: str) -> None:
        self.rows.append(("skip", name, detail))

    def report(self) -> int:
        width = max((len(name) for _, name, _ in self.rows), default=0)
        for status, name, detail in self.rows:
            mark = {"ok": "[ok]  ", "fail": "[FAIL]", "skip": "[skip]"}[status]
            print(f"{mark} {name.ljust(width)}  {detail}")
        failed = [r for r in self.rows if r[0] == "fail"]
        skipped = [r for r in self.rows if r[0] == "skip"]
        print()
        print(f"PREFLIGHT ok={len(self.rows) - len(failed) - len(skipped)} "
              f"fail={len(failed)} skip={len(skipped)}")
        if failed:
            print("RESULT: BLOCKED —— 未通过项见上；不要上传。")
            return EXIT_BLOCKING
        if skipped:
            print("RESULT: INCOMPLETE —— 有项未判（skip 不是 pass）；发版请用 --install 跑全。")
            return EXIT_ENV
        print("RESULT: CLEAN")
        return EXIT_OK


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def version_sources() -> dict[str, str]:
    """从真值源各读一份，不在脚本里手抄版本号。"""
    declared = tomllib.loads(_read(PYPROJECT))["project"]["version"]
    code = re.search(r'^__version__\s*=\s*"([^"]+)"', _read(INIT), re.M)
    change = re.search(r"^## (\S+)", _read(CHANGELOG), re.M)
    readme = re.search(r"当前版本 `([^`]+)`", _read(README))
    return {
        "pyproject": declared,
        "__init__": code.group(1) if code else "",
        "VERSION": VERSION_FILE.read_text(encoding="utf-8").strip(),
        "CHANGELOG首条": change.group(1) if change else "",
        "README当前版本": readme.group(1) if readme else "",
    }


def _vkey(text: str) -> tuple[int, ...]:
    """把 `2.5.27` 这类版本号变成可比的数字元组（不做完整 semver 语义）。"""
    parts = re.findall(r"\d+", text or "")
    return tuple(int(x) for x in parts[:3]) or (0,)


def _released_tags() -> list[str]:
    """已发布的 tag（新→旧）。拿不到就返回空表——由调用方在 detail 里如实写「无」。"""
    proc = run(["git", "tag", "--sort=-v:refname"])
    if proc.returncode != 0:
        return []
    return [t.strip() for t in (proc.stdout or "").splitlines() if t.strip()]


def check_version_single_source(result: Result) -> str:
    """版本的真值只有一处（三份镜像），不在脚本里手抄版本号。

    口径（2026-12-01 按全哥决定改为「承认现状，不回填」）：

    - **硬约束**：`pyproject` / `__init__.__version__` / `VERSION` 三处必须相等——
      它们是**发布物会读**的地方，不一致会做出版本号互相矛盾的包。
    - **CHANGELOG 不是版本源**：它是叙事，**允许落后**。唯一的错是「记了尚未发布的版本」
      （那是在记未来）。历史由 **tag** 承担，不靠 CHANGELOG 追平——
      逐版本回填要还原每次改了什么，那是史实，猜错就是造事实，性价比不如承认现状。
    - **README 的「当前版本」是展示值**：改一个 token 的事，不属于历史回填，仍要求同步。
    """
    sources = version_sources()
    declared = sources["pyproject"]
    bad = [f"{name}={sources[name] or '<缺失>'}（pyproject={declared or '<缺失>'}）"
           for name in ("__init__", "VERSION", "README当前版本")
           if sources[name] != declared]
    if bad:
        result.fail("版本单一来源", "；".join(bad))
    else:
        result.ok("版本单一来源",
                  f"{declared}（pyproject / __init__ / VERSION / README 四处一致）")

    tags = _released_tags()
    span = f"tag {len(tags)} 个" + (f"，最新 {tags[0]}" if tags else "（未取到）")
    first = sources["CHANGELOG首条"]
    if not first:
        result.ok("CHANGELOG 口径", f"无条目；历史查 {span}")
    elif _vkey(first) > _vkey(declared):
        result.fail("CHANGELOG 口径",
                    f"首条 {first} 超前于 VERSION {declared}——记录尚未发布的版本")
    elif _vkey(first) == _vkey(declared):
        result.ok("CHANGELOG 口径", f"首条 {first} 与 VERSION 一致（{span}）")
    else:
        behind = sum(1 for t in tags if _vkey(t.lstrip("vV")) > _vkey(first))
        result.ok("CHANGELOG 口径",
                  f"首条 {first} 落后 VERSION {declared} 共 {behind} 个版本；"
                  f"口径：不回填（历史查 {span}），但**今后每次发版须补一条**")
    return declared


def check_dist_freshness(result: Result, version: str) -> None:
    """`twine upload dist/*` 会连旧版本一起传，混版本必须拦。"""
    if not DIST.is_dir():
        result.fail("dist 目录", f"不存在：{DIST}（先跑 python -m build）")
        return
    stale = sorted(p.name for p in DIST.iterdir() if version not in p.name)
    if stale:
        result.fail("dist 目录干净", f"混入非 {version} 的产物：{', '.join(stale)}")
    else:
        result.ok("dist 目录干净", f"只含 {version} 的产物")


def check_artifacts(result: Result, version: str) -> tuple[Path | None, Path | None]:
    wheel = DIST / f"allin_governance-{version}-py3-none-any.whl"
    sdist = DIST / f"allin_governance-{version}.tar.gz"
    missing = [p.name for p in (wheel, sdist) if not p.is_file()]
    if missing:
        result.fail("发布物齐备", f"缺少：{', '.join(missing)}")
    else:
        result.ok("发布物齐备", f"{wheel.name} / {sdist.name}")
    return (wheel if wheel.is_file() else None, sdist if sdist.is_file() else None)


def check_sdist_self_contained(result: Result, version: str, sdist: Path | None) -> None:
    """独立仓已无跨目录 package-dir 映射；sdist 必须自带 src 真身。"""
    if sdist is None:
        result.skip("sdist 自包含", "没有 sdist 可查")
        return
    root = f"allin_governance-{version}"
    with tarfile.open(sdist, "r:gz") as tar:  # gov-python: allow —— 二进制归档
        names = tar.getnames()
        member = tar.extractfile(f"{root}/pyproject.toml")
        inner = tomllib.loads(member.read().decode("utf-8")) if member else {}
    mapping = inner.get("tool", {}).get("setuptools", {}).get("package-dir", {})
    escaping = {k: v for k, v in mapping.items() if str(v).startswith("..")}
    has_src = f"{root}/src/allin_governance/__init__.py" in names
    if escaping:
        result.fail("sdist 已物化", f"package-dir 仍指向项目外：{escaping}")
    elif not has_src:
        result.fail("sdist 自包含", f"缺 {root}/src/allin_governance/__init__.py")
    else:
        result.ok("sdist 自包含", "src 真身与 pyproject 均在包内，无外指 package-dir")


def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False, **kwargs,  # type: ignore[arg-type]
    )


def check_twine(result: Result, version: str) -> None:
    probe = run([sys.executable, "-m", "twine", "--version"])
    if probe.returncode != 0:
        result.skip("twine check", "本解释器没装 twine（pip install twine build）")
        return
    targets = [str(DIST / f"allin_governance-{version}-py3-none-any.whl"),
               str(DIST / f"allin_governance-{version}.tar.gz")]
    proc = run([sys.executable, "-m", "twine", "check", *targets])
    if proc.returncode != 0:
        result.fail("twine check", (proc.stdout + proc.stderr).strip()[:400])
    else:
        result.ok("twine check", "元数据与长描述通过")


def _venv_python(base: Path) -> Path:
    candidate = base / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not candidate.exists():
        raise SystemExit(f"ENV ERROR: venv 建好了但找不到解释器：{candidate}")
    return candidate


def _is_within(path: Path, base: Path) -> bool:
    """大小写不敏感的路径包含判断（Windows 盘符/目录大小写不能造成假绿）。"""
    p = tuple(part.casefold() for part in path.resolve().parts)
    b = tuple(part.casefold() for part in base.resolve().parts)
    return len(p) >= len(b) and p[:len(b)] == b


def installed_file_ok(file_path: str, root: Path) -> bool:
    """与 `publish verify` 同判据：`__file__` 必须在安装目录，不能在仓内源码树。"""
    if not file_path:
        return False
    p = Path(file_path).resolve()
    markers = {"site-packages", "dist-packages"}
    if not any(part.casefold() in markers for part in p.parts):
        return False
    return not _is_within(p, root)


def install_and_smoke(result: Result, artifact: Path, label: str) -> None:
    """与仓无关的 venv 里装这一个文件，再跑真实子命令。

    **必须剥掉 `PYTHONPATH`**（2026-12-01 实测的假红/假绿源头）：
    文档说「与仓无关」，但只要环境里带着 `PYTHONPATH=.../src`（或仓内留着
    `src/*.egg-info`），pip 会判定「requirement already satisfied」→ **rc=0 且什么都没装**，
    而 smoke 跑的是**源码树**而不是产物。于是这条判据既可能假红（找不到入口点），
    也可能假绿（子命令全过，但验的不是包）。
    """
    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    with tempfile.TemporaryDirectory(prefix="governance-preflight-") as tmp:
        env_dir = Path(tmp) / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
        python = _venv_python(env_dir)
        install = run([str(python), "-m", "pip", "install", "--quiet", str(artifact)],
                      env=clean_env)
        if install.returncode != 0:
            tail = (install.stdout + install.stderr).strip().splitlines()[-6:]
            result.fail(f"{label} 可安装", " | ".join(tail)[:500])
            return

        # 导入来源断言：即使剥了 PYTHONPATH，也要看 __file__ 是否真在
        # site-packages / dist-packages；cwd 放仓外，防 `python -c` 命中本地源码树。
        import_cwd = Path(tmp) / "import_cwd"
        import_cwd.mkdir()
        where = run([str(python), "-c",
                     "import allin_governance as a;print(a.__file__)"],
                    env=clean_env, cwd=import_cwd)
        loc = where.stdout.strip().splitlines()[-1] if where.stdout.strip() else ""
        if where.returncode != 0 or not installed_file_ok(loc, ROOT):
            tail = (where.stdout + where.stderr).strip().splitlines()[-4:]
            result.fail(f"{label} 导入来源",
                        f"__file__={loc or '（无）'} 不在 site-packages / dist-packages "
                        "或落在仓内源码树 | " + " | ".join(tail)[:300])
            return

        cli = env_dir / ("Scripts/allin-governance.exe" if sys.platform == "win32"
                         else "bin/allin-governance")
        if not cli.exists():
            result.fail(f"{label} 可安装", f"装完了却没有入口点：{cli}")
            return

        listing = run([str(python), "-c",
                       "from allin_governance.cli import SUBCOMMANDS;"
                       "print(' '.join(sorted(SUBCOMMANDS)))"], env=clean_env)
        names = listing.stdout.strip().split() if listing.returncode == 0 else []
        if not names:
            head = (listing.stdout + listing.stderr).strip().splitlines()[-4:]
            result.fail(f"{label} 子命令清单", "读不到 SUBCOMMANDS | " + " | ".join(head)[:300])
            return

        smoke: list[tuple[str, list[str]]] = [("--version", [str(cli), "--version"])]
        smoke.extend((name, [str(cli), name, "--help"]) for name in names)
        scaffold = Path(tmp) / "scaffold"
        scaffold.mkdir()
        smoke.append(("init 实跑", [str(cli), "init", "--dry-run", str(scaffold)]))
        for name, argv in smoke:
            # 同样剥 PYTHONPATH：入口点跑起来要导入**装好的包**，不是源码树
            proc = run(argv, env=clean_env)
            if proc.returncode != 0:
                tail = (proc.stdout + proc.stderr).strip().splitlines()[-4:]
                result.fail(f"{label} 子命令 {name}",
                            f"exit={proc.returncode} | " + " | ".join(tail)[:400])
                return
        result.ok(f"{label} 可安装",
                  f"{len(names)} 个子命令 + init --dry-run 全部 exit 0；导入自 {loc}")


def check_ml_sync(result: Result, ml_root: Path) -> None:
    """ML 权重是否与语料/规则同步（交接卷 §239.6 的结论落成判据）。

    §239.6 定的口径是：**平时允许「需重训」，发布前必须同步**——因为记录本身也是语料，
    「文档一提交就重训」是自指循环，永不收敛。所以这条判据属于发版前置，不属于日常门禁。

    为什么是 opt-in（`--ml`）：权重是 gitignored 的本机派生物（`allin/.ml/`），多数机器上没有。
    默认跑会得到一条「无 manifest」：写成 pass 就是「indeterminate 当 pass」（ADR-0014 明令禁止），
    写成 skip 又会让每次发版都 INCOMPLETE。所以由发版人显式声明「这台机上有权重」。
    """
    ml_dir = ml_root / ".ml"
    manifest = ml_dir / "current.json"
    if not manifest.is_file():
        result.skip("ML 权重同步", f"指定了 --ml 但 {manifest} 不存在（权重是 gitignored 派生物）")
        return
    proc = run([sys.executable, "-m", "allin_governance", "ml", "check", "--json",
                "--docs", str(ml_root), "--ml-dir", str(ml_dir)])
    # 吃规范值，不 parse 散文：`ml check` 的 `--json` 是给调用方用的接口，
    # 人读渲染留在它自己那边（DSH cookbook：「不要把散文当接口」）。
    try:
        data = json.loads((proc.stdout or "").strip() or "{}")
    except ValueError:
        tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
        result.fail("ML 权重同步", f"ml check --json 输出不可解析：{tail[-1][:120] if tail else '无输出'}")
        return
    if data.get("reason") == "no-manifest":
        result.skip("ML 权重同步", f"ml check 未找到 manifest（查过 {ml_dir}）")
    elif data.get("ok"):
        result.ok("ML 权重同步", f"{data.get('active')}（val_acc {data.get('val_acc')}）")
    else:
        stale = data.get("stale") or []
        result.fail("ML 权重同步", "需重训（发布前必须同步）：" + ("；".join(stale) or "见 ml check"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="release_preflight",
        description="allin-governance 发版前置校验：版本一致 / 产物干净 / sdist 自包含 / 可安装",
    )
    parser.add_argument("--install", action="store_true",
                        help="追加干净 venv 安装（sdist + wheel）并跑子命令；发版前必须带这个")
    parser.add_argument("--ml", action="store_true",
                        help="追加 ML 权重同步判据（在有 allin/.ml 权重的机器上必须带）")
    parser.add_argument("--ml-root", default=None,
                        help="权重所在仓（默认与本仓并排的 ../allin）")
    parser.add_argument("--json", action="store_true", help="输出机器可读结论")
    args = parser.parse_args(argv)

    missing = [p.name for p in (PYPROJECT, VERSION_FILE, INIT, CHANGELOG, README)
               if not p.is_file()]
    if missing:
        print(f"ENV ERROR: 缺少真值源：{', '.join(missing)}（cwd 不影响，请在本仓根执行）",
              file=sys.stderr)
        return EXIT_ENV

    result = Result()
    version = check_version_single_source(result)
    check_dist_freshness(result, version)
    wheel, sdist = check_artifacts(result, version)
    check_sdist_self_contained(result, version, sdist)
    check_twine(result, version)
    if args.ml:
        check_ml_sync(result, Path(args.ml_root) if args.ml_root else ROOT.parent / "allin")
    if args.install:
        if sdist is not None:
            install_and_smoke(result, sdist, "sdist")
        if wheel is not None:
            install_and_smoke(result, wheel, "wheel")
    else:
        result.skip("安装实测", "未带 --install —— 发版前必须跑 python scripts/release_preflight.py --install")

    code = result.report()
    if args.json:
        print(json.dumps({"version": version, "rows": result.rows, "exit": code},
                         ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
