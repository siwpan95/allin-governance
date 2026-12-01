#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PyPI 发版链路：`check` / `build` / `verify` / `upload`。

**为什么有它**（2026-11-25 事故与全哥指令）：

1. 2.1.0 首发只传了 wheel —— 手打 `python -m build --wheel` 就上传，sdist 漏了。
   而 `.github/workflows/release.yml` 里写着「构建 sdist + wheel」「双产物各装一次」，
   **判据存在，但手动发版绕过了它**。判据写在 CI 里而人不在 CI 里，只保护了走 CI 那条路。
2. 建仓推送与发版原本散在「allin 的 gitee 工具 + 包内 github + 包仓 release.sh」三处。
   统一到 `allin-governance publish ...` 一个入口，纪律才有承载物。

四个子命令对应四道**可独立执行的判据**：

| 子命令 | 判什么 | 什么时候跑 |
| --- | --- | --- |
| `check` | 版本三处一致（pyproject / `__init__.py` / VERSION）+ 工作树无未提交的版本漂移 | 改完代码、还没构建 |
| `build` | 产出 **wheel + sdist 双产物**（不带 `--wheel`/`--sdist`） | 发版前 |
| `verify` | dist 里**每个产物各装一次**，装出来的版本必须等于发布版本 | 上传前（这一步抓 sdist 不自包含） |
| `upload` | twine check + 上传双产物 | 放行后 |

`release` = build → verify → upload 一条龙（仍需人在场放行）。

用法（注意：`--repo` 必须在子命令**前**，2026-12-01 实测纠正文档旧示例）：
    allin-governance publish --repo . check
    allin-governance publish --repo . build
    allin-governance publish --repo . verify
    allin-governance publish --repo . upload --upload --repository pypi
    allin-governance publish --repo . release            # 只 build+verify
    allin-governance publish --repo . release --upload   # 真的上传

模板化（2026-12-01）：本链路已泛化到任意仓（agent / govrule 实测通过）——
版本源判据泛化为「在场源 ≥2 处且全部一致」：母仓三源（pyproject/__init__/VERSION）
行为不变；双源仓（pyproject + __init__，字面量或 `from ._x import __version__`
再导出）同样受判；单源仓不放行。dynamic 版本（govrule 的
`version = {attr = ...}`）自动跟随到声明文件。
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_ENV = 0, 1, 2, 3


# --------------------------------------------------------------------- 基础
def find_repo_root(start: Path | None = None) -> Path | None:
    """向上找含 `pyproject.toml` 的目录。"""
    p = (start or Path.cwd()).resolve()
    for parent in (p, *p.parents):
        if (parent / "pyproject.toml").is_file():
            return parent
    return None


def read_versions(root: Path) -> dict[str, str | None]:
    """读版本声明源（2026-12-01 模板化，泛化到任意仓）：

    - pyproject：静态 `version = "..."`；若声明 dynamic，则按
      `[tool.setuptools.dynamic] attr` 找到模块文件读 `__version__`（govrule 形态）。
    - init：扫顶层包目录（src/*/ 与 */，排除 build/dist/.venv/tests 等）
      任一 `__init__.py` 里的 `__version__`（agent/母仓形态）。
    - VERSION：仓根 VERSION 文件（母仓形态），**文件不存在记 None 不算错**。

    check 判据泛化为「**在场的版本源 ≥2 处且全部一致**」——母仓三源行为不变，
    双源仓（pyproject + __init__）同样受判，单源仓不放行（发错版本无兜底）。
    """
    out: dict[str, str | None] = {"pyproject": None, "init": None, "VERSION": None}
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        if m:
            out["pyproject"] = m.group(1)
        else:
            # dynamic 版本：[tool.setuptools.dynamic] 节里 attr = "pkg._version.__version__"
            # （两种 TOML 形态都要认：attr = "..." 与 version = {attr = "..."}）
            dm = re.search(r'^\[tool\.setuptools\.dynamic\](.*?)(?=^\[|\Z)',
                           text, re.M | re.S)
            am = re.search(r'attr\s*=\s*"([\w.]+)"', dm.group(1)) if dm else None
            if am:
                parts = am.group(1).split(".")
                if parts[-1] == "__version__":
                    mod = "/".join(parts[:-1]) + ".py"
                    for cand in (root / mod, root / "src" / mod):
                        if cand.is_file():
                            mv = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']',
                                           cand.read_text(encoding="utf-8"), re.M)
                            if mv:
                                out["pyproject"] = mv.group(1)
                            break
    init = _find_init_version(root)
    out["init"] = init
    vf = root / "VERSION"
    if vf.is_file():
        out["VERSION"] = vf.read_text(encoding="utf-8").strip() or None
    return out


_IGNORE_PKG = {"build", "dist", "tests", "test", "docs", "scripts", "tools",
               "installer", "examples", "__pycache__", "baseline", "preset",
               "ledger", "bundle", "dist_wheel"}


def _top_packages(root: Path) -> list[str]:
    """顶层包目录名：src/*/ 与 */ 下含 __init__.py 的目录（排除非包目录）。"""
    names: list[str] = []
    for base in (root / "src", root):
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            if not d.is_dir() or d.name.startswith(".") or d.name in _IGNORE_PKG:
                continue
            if (d / "__init__.py").is_file():
                names.append(d.name)
    return names


def _find_init_version(root: Path) -> str | None:
    """读顶层包 __init__ 的 __version__。两种形态都认：

    1. 字面量赋值：`__version__ = "1.2.3"`（agent / 母仓）；
    2. 相对导入再导出：`from ._version import __version__`（govrule，
       「单一事实源」刻意设计）—— 跟随导入找到模块文件读字面量。
    """
    _VER = r'^__version__\s*=\s*["\']([^"\']+)["\']'
    for name in _top_packages(root):
        init = (root / "src" / name / "__init__.py" if (root / "src" / name).is_dir()
                else root / name / "__init__.py")
        text = init.read_text(encoding="utf-8")
        m = re.search(_VER, text, re.M)
        if m:
            return m.group(1)
        # 再导出：from ._mod import __version__（或 ... import __version__ as ...）
        m2 = re.search(r'^from\s+\.([\w.]+)\s+import\s+.*__version__', text, re.M)
        if m2:
            mod = m2.group(1).replace(".", "/") + ".py"
            mod_file = init.parent / mod
            if mod_file.is_file():
                mv = re.search(_VER, mod_file.read_text(encoding="utf-8"), re.M)
                if mv:
                    return mv.group(1)
    return None


def _package_name(root: Path) -> str | None:
    """verify 装包后 import 用的包名（第一个顶层包）。"""
    pkgs = _top_packages(root)
    return pkgs[0] if pkgs else None


def _py() -> str:
    """构建/校验用的解释器：当前解释器即可（build/twine 是它的依赖）。"""
    return sys.executable


def _have(module: str, python: str | None = None) -> bool:
    return subprocess.run([python or _py(), "-c", f"import {module}"],
                          capture_output=True).returncode == 0


def _twine_python() -> str:
    """twine 不一定装在建包解释器里（本机另有一份 Python 3.14）。单独探测。"""
    for cand in (_py(), os.environ.get("TWINE_PY", ""),
                 r"E:\Python314\python.exe",  # gov-paths: allow（历史发布机路径；TWINE_PY 优先）
                 "python3", "python"):
        if cand and _have("twine", cand):
            return cand
    return ""


def _dist_artifacts(root: Path) -> tuple[list[Path], list[Path]]:
    dist = root / "dist"
    wheels = sorted(dist.glob("*.whl")) if dist.is_dir() else []
    sdists = sorted(dist.glob("*.tar.gz")) if dist.is_dir() else []
    return wheels, sdists


# ----------------------------------------------------------------- 四道判据
def cmd_check(args) -> int:
    root = find_repo_root(Path(args.repo))
    if root is None:
        print("[ERR] 找不到 pyproject.toml（--repo 指向仓根）", file=sys.stderr)
        return EXIT_USAGE
    vers = read_versions(root)
    if not vers["pyproject"]:
        print("[ERR] pyproject 读不到版本（静态或 dynamic attr 均未命中）", file=sys.stderr)
        return EXIT_FAIL
    present = {k: v for k, v in vers.items() if v}
    if len(present) < 2:
        print(f"[ERR] 版本源不足两处（现仅 {'、'.join(present)}）——"
              "单源发错版本无兜底，补 `__init__.__version__` 或 VERSION", file=sys.stderr)
        return EXIT_FAIL
    uniq = set(present.values())
    if len(uniq) != 1:
        print("[ERR] 版本源不一致 —— " + " / ".join(f"{k}={v}" for k, v in present.items()),
              file=sys.stderr)
        print("      在场各源必须同时改，漏一处就会发出错版本号。", file=sys.stderr)
        return EXIT_FAIL
    ver = uniq.pop()
    wheels, sdists = _dist_artifacts(root)
    print(f"[OK] 版本源一致（{'、'.join(present)}）：{ver}")
    print(f"     dist：wheel {len(wheels)} 个 / sdist {len(sdists)} 个"
          f"{'（干净）' if not wheels and not sdists else '（构建后会被清空重建）'}")
    return EXIT_OK


def cmd_build(args) -> int:
    root = find_repo_root(Path(args.repo))
    if root is None:
        return EXIT_USAGE
    if not _have("build"):
        print("[ERR] 缺 build 模块 —— pip install build", file=sys.stderr)
        return EXIT_ENV
    # 清旧产物：留着上一版会让「双产物」判据拿到错版本的文件
    for d in ("dist", "build"):
        shutil.rmtree(root / d, ignore_errors=True)
    print("== 构建双产物（不带 --wheel/--sdist，让 build 两个都出）")
    r = subprocess.run([_py(), "-m", "build", "--outdir", "dist", "."],
                       cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if r.returncode != 0:
        print((r.stderr or r.stdout)[-1500:], file=sys.stderr)
        return EXIT_FAIL
    wheels, sdists = _dist_artifacts(root)
    if not wheels or not sdists:
        # 这就是 2.1.0 的坑：只有 wheel
        print(f"[ERR] 产物不全：wheel {len(wheels)} / sdist {len(sdists)}"
              "（2.1.0 就是这样只发了 wheel）", file=sys.stderr)
        return EXIT_FAIL
    warns = (r.stderr or "").count("Package would be ignored")
    if warns:
        print(f"[WARN] setuptools 报了 {warns} 条「Package would be ignored」——"
              "数据目录没登记进 packages，长期告警会淹没真告警", file=sys.stderr)
    for f in (*wheels, *sdists):
        print(f"     {f.name}  {f.stat().st_size:,} B")
    return EXIT_OK


def cmd_verify(args) -> int:
    """dist 里**每个产物各装一次** —— 抓 sdist 不自包含（缺文件/缺 package-data）。"""
    root = find_repo_root(Path(args.repo))
    if root is None:
        return EXIT_USAGE
    wheels, sdists = _dist_artifacts(root)
    if not wheels or not sdists:
        print(f"[ERR] 产物不全，先 `publish build`：wheel {len(wheels)} / sdist {len(sdists)}",
              file=sys.stderr)
        return EXIT_FAIL
    vers = read_versions(root)
    want = vers["pyproject"]
    pkg = _package_name(root)
    if not pkg:
        print("[ERR] 找不到顶层包目录（src/*/ 或 */ 下的 __init__.py）", file=sys.stderr)
        return EXIT_FAIL
    tmp = Path(tempfile.mkdtemp(prefix="publish_verify_"))
    try:
        for art in (*wheels, *sdists):
            vdir = tmp / f"v{abs(hash(art.name)) % 10**6}"
            subprocess.run([_py(), "-m", "venv", str(vdir)], check=False,
                           capture_output=True)
            py = vdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            ins = subprocess.run([str(py), "-m", "pip", "install", "-q", str(art)],
                                 capture_output=True, text=True, encoding="utf-8",
                                 errors="replace")
            if ins.returncode != 0:
                print(f"[ERR] {art.name} 装不上：{(ins.stderr or '')[-600:]}", file=sys.stderr)
                return EXIT_FAIL
            got = subprocess.run([str(py), "-c",
                                  f"import {pkg} as a;print(a.__version__)"],
                                 capture_output=True, text=True, encoding="utf-8")
            ver = (got.stdout or "").strip()
            if ver != want:
                print(f"[ERR] {art.name} 装出来是 {ver or '（导入失败）'}，应为 {want}",
                      file=sys.stderr)
                return EXIT_FAIL
            print(f"[OK] {art.name} 独立装成 {ver}")
            shutil.rmtree(vdir, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return EXIT_OK


def cmd_upload(args) -> int:
    root = find_repo_root(Path(args.repo))
    if root is None:
        return EXIT_USAGE
    wheels, sdists = _dist_artifacts(root)
    if not wheels or not sdists:
        print("[ERR] 产物不全（wheel 与 sdist 都要）—— 先 `publish build`", file=sys.stderr)
        return EXIT_FAIL
    tw = _twine_python()
    if not tw:
        print("[ERR] 找不到带 twine 的解释器（设 TWINE_PY=<python>）", file=sys.stderr)
        return EXIT_ENV
    arts = [str(f) for f in (*wheels, *sdists)]
    chk = subprocess.run([tw, "-m", "twine", "check", *arts], capture_output=True,
                         text=True, encoding="utf-8", errors="replace")
    if chk.returncode != 0:
        print((chk.stdout or "")[-1000:] + (chk.stderr or "")[-600:], file=sys.stderr)
        return EXIT_FAIL
    print("[OK] twine check 通过（双产物）")
    if not args.upload:
        print("     （未加 --upload，只校验不传）")
        return EXIT_OK
    up = subprocess.run([tw, "-m", "twine", "upload", "--non-interactive",
                         "--repository", args.repository, *arts],
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = ((up.stdout or "") + (up.stderr or "")).strip().splitlines()[-3:]
    print("\n".join(tail))
    return EXIT_OK if up.returncode == 0 else EXIT_FAIL


# --------------------------------------------------------------------- CLI
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="allin-governance publish",
        description="PyPI 发版链路（check / build / verify / upload / release）",
        epilog="判据与踩过的坑见包根 PUBLISHING.md。")
    ap.add_argument("--repo", default=".", help="仓根（含 pyproject.toml），默认 cwd")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="版本三处一致 + dist 状态").set_defaults(func=cmd_check)
    sub.add_parser("build", help="构建 wheel + sdist 双产物").set_defaults(func=cmd_build)
    sub.add_parser("verify", help="双产物各装一次（抓 sdist 不自包含）").set_defaults(func=cmd_verify)
    up = sub.add_parser("upload", help="twine check + 上传（需 --upload 才真传）")
    up.add_argument("--upload", action="store_true", help="真的上传（默认只校验）")
    up.add_argument("--repository", default="pypi")
    up.set_defaults(func=cmd_upload)
    rel = sub.add_parser("release", help="build → verify →（可选）upload 一条龙")
    rel.add_argument("--upload", action="store_true")
    rel.add_argument("--repository", default="pypi")
    rel.set_defaults(func=None)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "release":
        for step in (cmd_check, cmd_build, cmd_verify):
            code = step(args)
            if code != EXIT_OK:
                return code
        args.upload = getattr(args, "upload", False)
        return cmd_upload(args)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
