"""venv 体检/修复/重建的判据测试（只用临时目录，不碰真实环境）。"""

import os
from pathlib import Path

from .venv_doctor import check, find_venv, rebuild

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
    assert classify_home("C:/py/3.12.9", "Python 3.13.14") == "drift-abi"
    assert classify_home("C:/py/3.13.12", "Python 3.13.14") == "drift-name-only"
    assert classify_home("C:/py/3.13.0", "Python 3.13.0") is None


def test_rebuild_refuses_cross_minor(tmp_path):
    venv = _fake_venv(tmp_path)
    major = f"{__import__('sys').version_info[0]}.{__import__('sys').version_info[1] - 1}.99"
    (venv / "pyvenv.cfg").write_text(f"home = C:/py/{major}" + chr(10), encoding="utf-8")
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
