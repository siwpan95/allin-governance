"""虚拟环境体检 / 修复 / 重建（provider 侧通用能力）。

为什么在公共核：**每个仓都有 `.venv`，每个仓都会坏**，而修法不依赖任何业务语义。
这正是「通用能力下沉」的典型——allin 里那套 964 行的深度巡检（7 项检查）是它的
超集实现；本模块提供不依赖消费仓即可运行的最小闭环，并在消费仓有深度执行器时委派。

三个动作：
  check   —— 解释器可执行 / pyvenv.cfg 的 home 有效 / pip 可用（只读，退出码语义化）；
             --security 追加 CA/uv 安全基线（精确 G3 + 版本修复线，全机 uv 只查一次）
  repair  —— 只修「可安全原地修」的：pip 缺失走 ensurepip；不动解释器基准
  rebuild —— 改名旧 venv → 按原基准解释器重建 → 装 requirements（破坏性，需显式调用）

边界：repair 不猜、rebuild 不静默删除。旧 venv 一律改名保留时空证据。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

VENV_DIRS = (".venv", "venv", "env")
REQ_FILES = ("requirements-dev.txt", "requirements.txt")


def find_venv(root: Path) -> Path | None:
    for name in VENV_DIRS:
        cand = root / name
        if (cand / ("Scripts/python.exe" if os.name == "nt" else "bin/python")).is_file():
            return cand
    return None


def _python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _run(exe: Path, args: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run([str(exe), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:                              # noqa: BLE001
        return 127, str(exc)


def _home_version(home: str) -> str:
    """从 home 目录名/解释器推断版本（3.13.12 / python3.13 两种形态）。"""
    import re
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", home)
    return ".".join(x for x in m.groups() if x) if m else ""


def classify_home(home: str, interpreter: str) -> str | None:
    """纯函数：home 版本与解释器版本的关系。返回 None / drift-name-only / drift-abi。

    拆成纯函数是为了能被单测直接验证——否则只能靠造一个「坏得刚好」的 venv。
    """
    hv = _home_version(home)
    iv = interpreter.replace("Python ", "").strip()
    if not hv or not iv:
        return None
    if hv == iv:
        return None
    return "drift-abi" if hv.split(".")[0:2] != iv.split(".")[0:2] else "drift-name-only"


# --- CA/uv 安全基线下沉（GHSA-6q48-6c7w-9gw2 / GHSA-f8vq-jw3w-q789）----------
# 唯一正确判据是精确字符串 G3：2026.10.19 起 certifi 有意恢复未受影响的 emSign 根，
# 泛查 "emSign" 会对着已修好的 venv 误报。只读、离线、不依赖 import certifi 成功。
G3 = "emSign ECC Root CA - G3"
CERTIFI_FLOOR_RAW, PIP_FLOOR_RAW, UV_FLOOR_RAW = "2026.10.19", "26.2.2", "0.13.4"
CERTIFI_FLOOR, PIP_FLOOR, UV_FLOOR = (2026, 10, 19), (26, 2, 2), (0, 13, 4)


def parse_version(text: str) -> tuple[int, int, int] | None:
    """从任意版本文本取第一段 x.y.z（缺段补 0）；取不到返回 None。纯函数。"""
    import re
    m = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(text or ""))
    if not m:
        return None
    a, b, c = m.groups()
    return (int(a), int(b or 0), int(c or 0))


def scan_ca_surface(path: Path) -> dict:
    """只读扫一个 cacert.pem：精确 G3 命中数 + 首次命中的字节偏移/行号。"""
    p = Path(path)
    out = {"path": str(p), "exists": p.is_file(), "g3_present": False, "g3_count": 0,
           "emsign_count": 0, "byte_offset": -1, "line": -1, "error": ""}
    if not out["exists"]:
        return out
    try:
        data = p.read_bytes()                      # 二进制读，无文本编码歧义
    except OSError as exc:
        out["error"] = str(exc)
        return out
    needle = G3.encode("ascii")
    pos = data.find(needle)
    out["g3_count"] = data.count(needle)
    out["emsign_count"] = data.count(b"emSign")    # 仅参考，绝不作为判据
    if pos >= 0:
        out["g3_present"] = True
        out["byte_offset"] = pos
        out["line"] = data.count(b"\n", 0, pos) + 1
    return out


def _site_packages(venv: Path) -> Path:
    """Windows 用 Lib/site-packages；POSIX 用 lib/python*/site-packages。"""
    win = venv / "Lib" / "site-packages"
    if win.is_dir():
        return win
    matches = sorted((venv / "lib").glob("python*/site-packages"))
    if matches:
        return matches[0]
    return win if os.name == "nt" else (venv / "lib" / "site-packages")


def _dist_version(site_packages: Path, name: str) -> tuple[str, tuple[int, int, int] | None]:
    """从 dist-info 的 METADATA 读版本；不 import 包、不启动解释器、不联网。"""
    if not site_packages.is_dir():
        return "", None
    prefix = f"{name}-"
    for entry in sorted(site_packages.iterdir()):
        low = entry.name.lower()
        if not entry.is_dir() or not (low.startswith(prefix) and low.endswith(".dist-info")):
            continue
        raw = ""
        meta = entry / "METADATA"
        if meta.is_file():
            for line in meta.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith("version:"):
                    raw = line.split(":", 1)[1].strip()
                    break
        if not raw:
            raw = entry.name[len(prefix):-len(".dist-info")]
        return raw, parse_version(raw)
    return "", None


def _baseline_surface(scan: dict, raw: str, parsed: tuple[int, int, int] | None,
                      floor: tuple[int, int, int], floor_raw: str) -> dict:
    out = dict(scan)
    out.update({"version": raw, "floor": floor_raw,
                "version_below_floor": parsed is not None and parsed < floor})
    if scan["g3_present"]:
        out["status"] = "ISSUE"
        out["detail"] = (f"G3 x{scan['g3_count']} @ offset={scan['byte_offset']} "
                         f"line={scan['line']}")
    elif parsed is None:
        out["status"] = "unparseable" if (scan["exists"] or raw) else "not-found"
        out["detail"] = f"cannot parse version {raw!r}" if raw else "surface not present"
    elif parsed < floor:
        out["status"] = "ISSUE"
        out["detail"] = f"{raw or '-'} < {floor_raw}"
    else:
        out["status"] = "ok"
        out["detail"] = f"{raw or '-'} >= {floor_raw}; G3 absent"
    if not scan["exists"]:
        out["detail"] += "; PEM not found"
    if scan["error"]:
        out["detail"] += f" ({scan['error']})"
    return out


def standalone_uv_status() -> dict:
    """PATH 上的全局 uv（非 venv 内）：全机一次，返回唯一状态。"""
    exe = shutil.which("uv")
    base = {"path": exe or "", "version": "", "floor": UV_FLOOR_RAW, "checked": 1}
    if not exe:
        return {**base, "status": "not-found", "detail": "PATH 上没有 uv（基线跳过）"}
    rc, out = _run(Path(exe), ["--version"], 30)
    parsed = None
    for line in out.splitlines():
        parsed = parse_version(line)
        if parsed is not None:
            break
    if rc != 0 or parsed is None:
        return {**base, "status": "unparseable",
                "detail": (out.strip()[:200] or f"uv --version rc={rc}")}
    raw = ".".join(str(x) for x in parsed)
    if parsed < UV_FLOOR:
        return {**base, "version": raw, "status": "ISSUE",
                "detail": (f"uv {raw} < {UV_FLOOR_RAW}；全局工具需单独升级"
                           "（uv self update / pip install --upgrade uv）")}
    return {**base, "version": raw, "status": "ok",
            "detail": f"uv {raw} >= {UV_FLOOR_RAW}（0.13.5 另拒绝含泄露中间密钥的链）"}


def ca_baseline_status(venv: Path, *, uv_status: dict | None = None) -> dict:
    """两个 venv 面（独立 certifi / pip vendored）+ uv 面的只读基线判定。

    uv 由调用方（check）全机取一次后从 uv_status 传入；缺省时才自行取一次。
    G3 走 ca-emsign-g3，版本低于修复线走 certifi-baseline / pip-baseline；
    not-found / unparseable 只进 notes，不阻断。
    """
    venv = Path(venv)
    sp = _site_packages(venv)
    cert_scan = scan_ca_surface(sp / "certifi" / "cacert.pem")
    pip_scan = scan_ca_surface(sp / "pip" / "_vendor" / "certifi" / "cacert.pem")
    cert_raw, cert_parsed = _dist_version(sp, "certifi")
    pip_raw, pip_parsed = _dist_version(sp, "pip")
    cert = _baseline_surface(cert_scan, cert_raw, cert_parsed, CERTIFI_FLOOR, CERTIFI_FLOOR_RAW)
    pip = _baseline_surface(pip_scan, pip_raw, pip_parsed, PIP_FLOOR, PIP_FLOOR_RAW)
    uv = uv_status if uv_status is not None else standalone_uv_status()

    issues: list[dict] = []
    notes: list[dict] = []
    if cert["g3_present"] or pip["g3_present"]:
        where = ", ".join(s["path"] for s in (cert, pip) if s["g3_present"])
        issues.append({"code": "ca-emsign-g3", "detail": f"G3 精确命中: {where}",
                       "scope": "venv"})
    for code, surface in (("certifi-baseline", cert), ("pip-baseline", pip)):
        if surface["version_below_floor"]:
            issues.append({"code": code, "detail": f"{surface['path']}: {surface['detail']}",
                           "scope": "venv"})
        elif surface["status"] in ("not-found", "unparseable"):
            notes.append({"code": code, "detail": f"{surface['path']}: {surface['detail']}",
                          "scope": "venv"})
    return {"venv": str(venv), "site_packages": str(sp),
            "surfaces": {"certifi": cert, "pip_certifi": pip, "uv": uv},
            "uv_status": uv["status"], "issues": issues, "notes": notes}


def security_exit_code(state: dict) -> int:
    """0=干净；1=有 venv 级 issue；2=仅全局 uv ISSUE（not-found/unparseable 不阻断）。"""
    if any(i.get("scope") != "global" for i in state.get("issues", [])):
        return 1
    return 2 if state.get("uv_status") == "ISSUE" else 0


def _add_security(state: dict, venv: Path | None, uv: dict) -> None:
    """把安全面追加到 check 的结果；全局 uv 只记一条 scope=global 的 issue。"""
    if venv is None:
        ca = {"venv": None, "surfaces": {"uv": uv}, "uv_status": uv["status"],
              "issues": [], "notes": []}
        state["notes"].append({"code": "no-venv", "detail": "无 venv：CA 面跳过，仅报告全局 uv"})
    else:
        ca = ca_baseline_status(venv, uv_status=uv)
        state["issues"].extend(ca["issues"])
        state["notes"].extend(ca["notes"])
    if uv["status"] == "ISSUE":
        state["issues"].append({"code": "uv-baseline", "detail": uv["detail"], "scope": "global"})
    elif uv["status"] in ("not-found", "unparseable"):
        state["notes"].append({"code": "uv-baseline", "detail": uv["detail"], "scope": "global"})
    state["uv_status"] = uv["status"]
    state["ca"] = ca
    state["security"] = {
        "enabled": True, "uv_status": uv["status"],
        "venv_issues": sum(1 for i in state["issues"] if i.get("scope") != "global"),
        "global_issues": sum(1 for i in state["issues"] if i.get("scope") == "global"),
        "exit_code": security_exit_code(state),
    }


def check(root: Path, security: bool = False) -> dict:
    """只读体检。security=True 时追加 CA/uv 安全面；默认返回结构与旧版一致。"""
    uv = standalone_uv_status() if security else None   # 全机一次，绝不放进 venv 循环
    venv = find_venv(root)
    if venv is None:
        state = {"venv": None, "notes": [],
                 "issues": [{"code": "no-venv", "detail": f"{root} 下没有 .venv/venv/env"}]}
        if security:
            _add_security(state, None, uv)
        return state
    py = _python(venv)
    issues: list[dict] = []

    rc, out = _run(py, ["--version"], 30)
    if rc != 0:
        issues.append({"code": "interpreter-broken", "detail": out.strip()[:200]})
    version = out.strip() if rc == 0 else ""

    home = None
    cfg = venv / "pyvenv.cfg"
    if cfg.is_file():
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("home"):
                home = line.split("=", 1)[1].strip()
                break
        if home and not Path(home).exists():
            # 基准解释器没了：典型换机/卸载 Python 后的症状，原地修不了
            issues.append({"code": "home-missing", "detail": home})
    else:
        issues.append({"code": "pyvenv-missing", "detail": str(cfg)})

    # 冒烟导入：ssl/sqlite3/ctypes 任一不可用，venv 就是「活着但废了」——
    # 只查 Path(home).exists() 会把它判成健康（调研指出的判据不足）。
    rc_smoke, smoke = _run(py, ["-c", "import ssl, sqlite3, ctypes; print('ok')"], 60)
    if rc_smoke != 0:
        issues.append({"code": "import-smoke-failed", "detail": smoke.strip()[:200]})
    notes: list[dict] = []
    if home:
        drift = classify_home(home, version)
        if drift == "drift-abi":
            issues.append({"code": drift, "detail": f"home={home} interpreter={version or '-'}"})
        elif drift == "drift-name-only":
            # 同名小版本差（3.13.12 vs 3.13.14）不致命：只提示，不阻断
            # （调研：判据从「路径存在」升级为「版本一致」，但一致性分两档）
            notes.append({"code": drift, "detail": f"home={home} interpreter={version or '-'}"})

    rc, out = _run(py, ["-m", "pip", "--version"], 60)
    pip = out.strip().splitlines()[0] if rc == 0 and out.strip() else ""
    if rc != 0:
        issues.append({"code": "pip-broken", "detail": out.strip()[:200]})

    state = {"venv": str(venv), "interpreter": version, "pip": pip, "home": home,
             "issues": issues, "notes": notes}
    if security:
        _add_security(state, venv, uv)
    return state


def repair(root: Path) -> dict:
    """只做安全修复：pip 缺失/损坏 → ensurepip。返回处理结果。"""
    state = check(root)
    if state["venv"] is None:
        return {"repaired": False, "reason": "no-venv（用 rebuild）"}
    venv = Path(state["venv"])
    py = _python(venv)
    codes = {i["code"] for i in state["issues"]}
    if "interpreter-broken" in codes or "home-missing" in codes:
        return {"repaired": False,
                "reason": "解释器基准不可用——原地修复会失败且掩盖问题，请用 rebuild"}
    if "pip-broken" in codes:
        rc, out = _run(py, ["-m", "ensurepip", "--upgrade"], 180)
        after = check(root)
        return {"repaired": rc == 0 and not any(i["code"] == "pip-broken" for i in after["issues"]),
                "detail": out.strip()[-300:], "after": after}
    return {"repaired": False, "reason": "无问题"}


def rebuild(root: Path, *, dry_run: bool = False, base: str | None = None) -> dict:
    """重建：旧 venv 改名保留 → 以当前解释器重建 → 装 requirements。"""
    old = find_venv(root)
    base_py = base or sys.executable
    if old:
        cfg = old / "pyvenv.cfg"
        if cfg.is_file():
            hv = ""
            for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith("home"):
                    hv = _home_version(line.split("=", 1)[1])
                    break
            bv = ".".join(str(x) for x in sys.version_info[:2])
            if hv and hv.split(".")[:2] != bv.split("."):
                return {"rebuilt": False, "stage": "base-mismatch",
                        "detail": f"旧环境基准 {hv} 与当前解释器 {bv} 跨 minor；"
                                  "重建会换 ABI，需显式指定基准解释器（--base）后再执行"}
                  
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = (old.with_name(old.name + f".bak-{stamp}") if old else None)
    target = old or (root / ".venv")
    plan = {"old": str(old) if old else None, "backup": str(backup) if backup else None,
            "target": str(target), "base": base_py,
            "requirements": [str(root / f) for f in REQ_FILES if (root / f).is_file()]}
    if dry_run:
        return {"dry_run": True, **plan}

    if old and backup:
        old.rename(backup)
    rc, out = _run(Path(base_py), ["-m", "venv", str(target)], 300)
    if rc != 0:
        # 重建失败要把旧环境还回去，避免「越修越坏」
        if backup and backup.exists() and not target.exists():
            backup.rename(old)
        return {"rebuilt": False, "stage": "create", "detail": out.strip()[-400:]}

    new_py = _python(target)
    installed = []
    for req in plan["requirements"]:
        rc, out = _run(new_py, ["-m", "pip", "install", "-q", "-r", req], 1800)
        installed.append({"file": req, "ok": rc == 0, "detail": "" if rc == 0 else out.strip()[-300:]})
        if rc != 0:
            # 安装失败 = 重建失败：把旧环境还回去，绝不留下「半新半旧」还报成功
            shutil.rmtree(target, ignore_errors=True)
            if backup and backup.exists():
                backup.rename(old)
            return {"rebuilt": False, "stage": "pip", "installed": installed,
                    "detail": out.strip()[-300:], "rolled_back": True}
    state = check(root)
    return {"rebuilt": True, "backup": plan["backup"], "installed": installed, "after": state}


def upgrade_in_place(root: Path, *, base: str | None = None) -> dict:
    """基准解释器被**就地升级**后同步 venv（`python -m venv --upgrade`）。

    与 rebuild 的区别：不重建环境、不装依赖，只按新基准修链接与 stdlib。
    官方原文（venv 文档）是 "assuming Python has been upgraded in-place"——
    跨 minor 或基准搬家时不适用（那属于 rebuild）。
    """
    venv = find_venv(root)
    if venv is None:
        return {"upgraded": False, "reason": "no-venv（用 rebuild）"}
    base_py = base or sys.executable
    rc, out = _run(Path(base_py), ["-m", "venv", "--upgrade", str(venv)], 300)
    state = check(root)
    return {"upgraded": rc == 0, "base": base_py, "detail": "" if rc == 0 else out.strip()[-300:],
            "after_issues": state["issues"]}



def _requires_python(project: Path) -> str:
    pyproject = project / "pyproject.toml"
    if not pyproject.is_file():
        return ""
    try:
        import tomllib
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        return str(data.get("project", {}).get("requires-python", ""))
    except Exception:  # noqa: BLE001
        return ""


def _project_deps(project: Path) -> int:
    pyproject = project / "pyproject.toml"
    if pyproject.is_file():
        try:
            import tomllib
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            return len(data.get("project", {}).get("dependencies", []) or [])
        except Exception:  # noqa: BLE001
            return 0
    req = project / "requirements.txt"
    if req.is_file():
        return sum(1 for line in req.read_text(encoding="utf-8", errors="replace").splitlines()
                   if line.strip() and not line.strip().startswith("#"))
    return 0


def _major_minor(text: str) -> tuple[int, int] | None:
    import re
    m = re.search(r"(\d+)\.(\d+)", text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _env_version(env: Path) -> str:
    py = _python(env)
    rc, out = _run(py, ["--version"], 15)
    return out.strip().replace("Python ", "") if rc == 0 else ""


def plan_shared(root: Path, env: Path, only: set[str] | None = None) -> dict:
    """扫描 root 下一层源码仓，给出「并入共享环境」的计划；不执行安装。"""
    version = _env_version(env)
    env_mm = _major_minor(version)
    projects, eligible, blocked = [], [], []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if only and child.name not in only:
            continue
        if not ((child / "pyproject.toml").is_file() or (child / "requirements.txt").is_file()):
            continue
        req = _requires_python(child)
        req_mm = _major_minor(req)
        ok = not (req_mm and env_mm and req_mm > env_mm)
        row = {"name": child.name, "root": str(child), "requires_python": req or "-",
               "dependencies": _project_deps(child), "eligible": ok,
               "reason": "" if ok else f"requires-python {req} > env {version}"}
        projects.append(row)
        (eligible if ok else blocked).append(child.name)
    py = str(_python(env))
    install = [f'"{py}" -m pip install -e "{item["root"]}"' for item in projects if item["eligible"]]
    return {"env": str(env), "python": version or "unavailable",
            "projects": projects, "eligible": eligible, "blocked": blocked,
            "install": install,
            "note": "只出计划，不执行；由消费仓（allin）决定刷新时机"}


def main(argv: list[str] | None = None) -> int:

    import argparse
    ap = argparse.ArgumentParser(prog="venv", description="虚拟环境体检 / 修复 / 重建")
    ap.add_argument("action", choices=["check", "repair", "rebuild", "upgrade-in-place", "shared"])
    ap.add_argument("--root", default=".", help="仓根（默认当前目录）")
    ap.add_argument("--json", action="store_true", help="机读输出")
    ap.add_argument("--security", action="store_true",
                    help="check：追加 CA/uv 安全基线（精确 G3 + 版本修复线，只读）")
    ap.add_argument("--dry-run", action="store_true", help="rebuild 只打印计划")
    ap.add_argument("--base", default=None, help="基准解释器（默认当前解释器；跨仓重建时必须显式给出）")
    ap.add_argument("--env", default=None, help="shared：共享 venv 路径")
    ap.add_argument("--only", default="", help="shared：只纳入逗号分隔的仓名")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()

    if args.action == "shared":
        if not args.env:
            print("shared 需要 --env <共享 venv 路径>", file=sys.stderr)
            return 2
        only = {item.strip() for item in args.only.split(",") if item.strip()} or None
        result = plan_shared(root, Path(args.env).resolve(), only)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["python"] != "unavailable" else 1

    if args.action == "check":
        state = check(root, security=args.security)
        if args.json:
            print(json.dumps(state, ensure_ascii=False, indent=2))
        else:
            if state["venv"] is None:
                print(f"NO VENV: {root}")
            else:
                print(f"venv: {state['venv']}")
                print(f"  interpreter: {state['interpreter'] or '-'}")
                print(f"  pip: {state['pip'] or '-'}")
                print(f"  home: {state['home'] or '-'}")
                for i in state["issues"]:
                    print(f"  ISSUE [{i['code']}] {i['detail']}")
                for n in state.get("notes", []):
                    print(f"  NOTE  [{n['code']}] {n['detail']}")
            if args.security:
                print(f"  uv_status: {state['uv_status']}")
                print(f"  security: exit={state['security']['exit_code']} "
                      f"venv_issues={state['security']['venv_issues']} "
                      f"global_issues={state['security']['global_issues']}")
        return security_exit_code(state)

    if args.action == "upgrade-in-place":
        res = upgrade_in_place(root, base=args.base)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("upgraded") else 1

    if args.action == "repair":
        res = repair(root)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("repaired") else 1

    res = rebuild(root, dry_run=args.dry_run, base=args.base)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if (res.get("dry_run") or res.get("rebuilt")) else 1
