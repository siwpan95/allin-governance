"""venv 体检/修复/重建的判据测试（只用临时目录，不碰真实环境）。"""

import os
from pathlib import Path

from . import venv_doctor
from .venv_doctor import (ca_baseline_status, check, find_venv, parse_version,
                          rebuild, scan_ca_surface, security_exit_code,
                          standalone_uv_status)

# 夹具必须跟产品代码同一平台分支（venv_doctor.find_venv 按 os.name 找
# Scripts/python.exe 或 bin/python）。此前硬编码 Windows 布局，
# 容器层（Linux）跑 4 条全红——2026-12-03 KQABATS 首跑实测定性：夹具缺陷。


def _fake_venv(root: Path, *, broken_home: bool = False) -> Path:
    venv = root / ".venv"
    py_rel = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    (venv / Path(py_rel).parent).mkdir(parents=True)
    (venv / py_rel).write_bytes(b"")
    home = str(root / "missing-python") if broken_home else str(root)
    (venv / "pyvenv.cfg").write_text(f"home = {home}\nversion = 3.13.0\n", encoding="utf-8")
    return venv


def test_find_venv(tmp_path):
    _fake_venv(tmp_path)
    assert find_venv(tmp_path) == tmp_path / ".venv"


def test_no_venv(tmp_path):
    state = check(tmp_path)
    assert state["venv"] is None
    assert state["issues"][0]["code"] == "no-venv"


def test_broken_home_detected(tmp_path):
    _fake_venv(tmp_path, broken_home=True)
    codes = {i["code"] for i in check(tmp_path)["issues"]}
    assert "home-missing" in codes
    assert "interpreter-broken" in codes


def test_rebuild_dry_run_keeps_old(tmp_path):
    venv = _fake_venv(tmp_path)
    res = rebuild(tmp_path, dry_run=True)
    assert res["old"] == str(venv)
    assert venv.exists(), "dry-run 不得改动现有环境"


def test_minor_drift_is_abi_risk():
    """home 与解释器跨 minor 是 ABI 风险；同名小版本差只是命名漂移。"""
    from .venv_doctor import classify_home
    assert classify_home(r"C:/py/3.12.9", "Python 3.13.14") == "drift-abi"
    assert classify_home(r"C:/py/3.13.12", "Python 3.13.14") == "drift-name-only"
    assert classify_home(r"C:/py/3.13.0", "Python 3.13.0") is None


def test_rebuild_refuses_cross_minor(tmp_path):
    venv = _fake_venv(tmp_path)
    major = f"{__import__('sys').version_info[0]}.{__import__('sys').version_info[1] - 1}.99"
    (venv / "pyvenv.cfg").write_text(rf"home = C:/py/{major}" + chr(10), encoding="utf-8")
    res = rebuild(tmp_path)
    assert res["rebuilt"] is False and res["stage"] == "base-mismatch"
    assert venv.exists(), "拒绝重建时不得动旧环境"


def test_plan_shared_discovers_pyprojects(tmp_path):
    from .venv_doctor import plan_shared
    repo = tmp_path / "repo-a"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\nname="repo-a"\nrequires-python=">=3.11"\ndependencies=["pyyaml"]\n',
        encoding="utf-8")
    other = tmp_path / "repo-b"
    other.mkdir()
    (other / "requirements.txt").write_text("numpy\n", encoding="utf-8")
    (tmp_path / "not-a-repo").mkdir()
    result = plan_shared(tmp_path, tmp_path / "missing-env")
    names = {p["name"] for p in result["projects"]}
    assert names == {"repo-a", "repo-b"}
    assert result["python"] == "unavailable"
    assert all(p["dependencies"] >= 1 for p in result["projects"])


# --- CA/uv 安全基线（GHSA-6q48-6c7w-9gw2）------------------------------------

G3 = "emSign ECC Root CA - G3"


def _pem(*, g3: bool = False, other_emsign: bool = False) -> str:
    """最小 CA 文本：other_emsign 是 2026.10.19 起合法保留的未受影响根。"""
    lines = ["# test bundle\n"]
    if other_emsign:
        lines += ["emSign Root CA - G1\n", "emSign ECC Root CA - G2\n",
                  "emSign ECC Root CA - G4\n"]
    if g3:
        lines.append(G3 + "\n")
    lines.append("-----END CERTIFICATE-----\n")
    return "".join(lines)


def _uv(status: str, version: str = "0.13.4") -> dict:
    detail = {"ok": f"uv {version} >= 0.13.4", "ISSUE": f"uv {version} < 0.13.4",
              "not-found": "PATH 上没有 uv（基线跳过）",
              "unparseable": "cannot parse uv version"}[status]
    return {"status": status, "version": version, "floor": "0.13.4", "path": "uv",
            "checked": 1, "detail": detail}


def _security_venv(root: Path) -> Path:
    """不启动解释器的健康夹具（具体版本由 monkeypatch 的 _run 提供）。"""
    venv = root / ".venv"
    py_rel = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    (venv / Path(py_rel).parent).mkdir(parents=True, exist_ok=True)
    (venv / py_rel).write_bytes(b"")
    home = root / "py3.13.0"
    home.mkdir(exist_ok=True)
    (venv / "pyvenv.cfg").write_text(f"home = {home}\nversion = 3.13.0\n", encoding="utf-8")
    return venv


def _dist_info(sp: Path, name: str, version: str) -> None:
    d = sp / f"{name}-{version}.dist-info"
    d.mkdir(parents=True, exist_ok=True)
    (d / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n", encoding="utf-8")


def _healthy_run(exe, args, timeout=60):
    if args and args[0] == "-c":
        return 0, "ok"
    if args[:2] == ["-m", "pip"]:
        return 0, r"pip 26.2.2 from C:/py/Lib/site-packages"
    return 0, "Python 3.13.0"


def test_parse_version_thresholds():
    assert parse_version("certifi 2026.10.19") == (2026, 10, 19)
    assert parse_version(r"pip 26.2.2 from C:/py/Lib/site-packages") == (26, 2, 2)
    assert parse_version("uv 0.13.5 (abc 2026-10-20)") == (0, 13, 5)
    assert parse_version("26.2") == (26, 2, 0)
    assert parse_version("no version here") is None
    assert parse_version("26.2.1") < (26, 2, 2)
    assert parse_version("2026.10.18") < (2026, 10, 19)
    assert parse_version("0.13.4") >= (0, 13, 4)


def test_scan_ca_surface_exact_g3_offset_and_line(tmp_path):
    text = "# 注释（非 ASCII：字节偏移不等于字符下标）\n\n" + _pem(g3=True, other_emsign=True)
    p = tmp_path / "cacert.pem"
    p.write_bytes(text.encode("utf-8"))  # 绕开 Windows 的 \n -> \r\n 翻译，偏移可精确断言
    r = scan_ca_surface(p)
    assert r["exists"] and r["g3_present"] and r["g3_count"] == 1
    assert r["byte_offset"] == text.encode("utf-8").index(G3.encode("ascii"))
    assert r["line"] == text[:text.index(G3)].count("\n") + 1
    assert r["emsign_count"] == 4  # 仅参考，不作判据
    missing = scan_ca_surface(tmp_path / "absent.pem")
    assert missing["exists"] is False and missing["g3_present"] is False


def test_scan_ca_surface_other_emsign_roots_are_clean(tmp_path):
    """反向用例：有其它 emSign 根但无 G3 = 干净，泛查 emSign 会误报。"""
    p = tmp_path / "cacert.pem"
    p.write_text(_pem(other_emsign=True), encoding="utf-8")
    r = scan_ca_surface(p)
    assert r["emsign_count"] == 3
    assert r["g3_present"] is False and r["g3_count"] == 0


def test_ca_baseline_status_clean_other_emsign_roots(tmp_path, monkeypatch):
    venv = _security_venv(tmp_path)
    sp = venv_doctor._site_packages(venv)
    (sp / "certifi").mkdir(parents=True, exist_ok=True)
    (sp / "certifi" / "cacert.pem").write_text(_pem(other_emsign=True), encoding="utf-8")
    pipcert = sp / "pip" / "_vendor" / "certifi"
    pipcert.mkdir(parents=True, exist_ok=True)
    (pipcert / "cacert.pem").write_text(_pem(other_emsign=True), encoding="utf-8")
    _dist_info(sp, "certifi", "2026.10.19")
    _dist_info(sp, "pip", "26.2.2")
    ca = ca_baseline_status(venv, uv_status=_uv("ok"))
    assert ca["issues"] == []
    assert ca["surfaces"]["certifi"]["status"] == "ok"
    assert ca["surfaces"]["pip_certifi"]["status"] == "ok"


def test_ca_baseline_status_g3_and_version_floors(tmp_path, monkeypatch):
    venv = _security_venv(tmp_path)
    sp = venv_doctor._site_packages(venv)
    (sp / "certifi").mkdir(parents=True, exist_ok=True)
    (sp / "certifi" / "cacert.pem").write_text(_pem(g3=True), encoding="utf-8")
    pipcert = sp / "pip" / "_vendor" / "certifi"
    pipcert.mkdir(parents=True, exist_ok=True)
    (pipcert / "cacert.pem").write_text(_pem(other_emsign=True), encoding="utf-8")
    _dist_info(sp, "pip", "26.2.1")   # 低于修复线，即使无 G3 也要报

    def forbidden():
        raise AssertionError("uv 必须由调用方传入，不得按 venv 重复探测")

    monkeypatch.setattr(venv_doctor, "standalone_uv_status", forbidden)
    ca = ca_baseline_status(venv, uv_status=_uv("ok"))
    codes = {i["code"] for i in ca["issues"]}
    assert {"ca-emsign-g3", "pip-baseline"} <= codes
    assert "uv-baseline" not in codes
    assert ca["surfaces"]["certifi"]["g3_present"] is True
    assert ca["surfaces"]["pip_certifi"]["g3_present"] is False
    assert ca["surfaces"]["pip_certifi"]["version_below_floor"] is True
    assert ca["uv_status"] == "ok"


def test_standalone_uv_status_counts_once_and_baselines(monkeypatch):
    calls = {"which": 0, "run": 0}
    uv_exe = r"C:/bin/uv" if os.name == "nt" else "/usr/bin/uv"

    def fake_which(name):
        calls["which"] += 1
        return uv_exe

    def fake_run(exe, args, timeout=60):
        calls["run"] += 1
        return 0, "uv 0.13.4 (abc)"

    monkeypatch.setattr(venv_doctor.shutil, "which", fake_which)
    monkeypatch.setattr(venv_doctor, "_run", fake_run)
    r = standalone_uv_status()
    assert r["status"] == "ok" and r["checked"] == 1
    assert calls == {"which": 1, "run": 1}

    monkeypatch.setattr(venv_doctor, "_run", lambda *a, **k: (0, "uv 0.13.3"))
    assert standalone_uv_status()["status"] == "ISSUE"
    monkeypatch.setattr(venv_doctor.shutil, "which", lambda name: None)
    assert standalone_uv_status()["status"] == "not-found"
    monkeypatch.setattr(venv_doctor.shutil, "which", fake_which)
    monkeypatch.setattr(venv_doctor, "_run", lambda *a, **k: (0, "uv ???"))
    assert standalone_uv_status()["status"] == "unparseable"


def test_security_exit_code_2_when_only_global_uv_issue(tmp_path, monkeypatch, capsys):
    _security_venv(tmp_path)
    monkeypatch.setattr(venv_doctor, "_run", _healthy_run)
    counter = {"n": 0}

    def fake_uv():
        counter["n"] += 1
        return _uv("ISSUE", "0.13.3")

    monkeypatch.setattr(venv_doctor, "standalone_uv_status", fake_uv)
    state = check(tmp_path, security=True)
    assert state["uv_status"] == "ISSUE"
    assert [i["code"] for i in state["issues"] if i.get("scope") != "global"] == []
    uv_issues = [i for i in state["issues"] if i["code"] == "uv-baseline"]
    assert len(uv_issues) == 1 and uv_issues[0]["scope"] == "global"
    assert security_exit_code(state) == 2
    assert counter["n"] == 1

    counter["n"] = 0
    rc = venv_doctor.main(["check", "--root", str(tmp_path), "--security", "--json"])
    assert rc == 2 and counter["n"] == 1
    capsys.readouterr()

    plain = check(tmp_path)
    assert "uv_status" not in plain and "security" not in plain and "ca" not in plain


def test_security_exit_code_precedence_and_not_found(tmp_path, monkeypatch):
    monkeypatch.setattr(venv_doctor, "standalone_uv_status", lambda: _uv("ISSUE", "0.13.3"))
    _fake_venv(tmp_path, broken_home=True)
    assert security_exit_code(check(tmp_path, security=True)) == 1  # venv 级 issue 优先

    other = tmp_path / "other"
    other.mkdir()
    _security_venv(other)
    monkeypatch.setattr(venv_doctor, "_run", _healthy_run)
    monkeypatch.setattr(venv_doctor, "standalone_uv_status", lambda: _uv("not-found"))
    state = check(other, security=True)
    assert security_exit_code(state) == 0
    assert any(n["code"] == "uv-baseline" for n in state["notes"])
