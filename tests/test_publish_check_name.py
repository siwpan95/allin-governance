from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_module(name: str, relative: str):
    path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pypi = _load_module("pypi_under_test", "src/allin_governance/_publish/pypi.py")
preflight = _load_module("preflight_under_test", "scripts/release_preflight.py")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Foo.Bar__BAZ--qux", "foo-bar-baz-qux"),
        ("allin...governance", "allin-governance"),
        ("A_B-C.D", "a-b-c-d"),
    ],
)
def test_canonicalize_name_is_pep503(name: str, expected: str) -> None:
    assert pypi.canonicalize_name(name) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("foo.bar", "f00bar"),
        ("FOO-BAR", "f00bar"),
        ("f00_bar", "f00bar"),
        ("L.I.i-O_o", "11100"),
    ],
)
def test_ultranormalize_name_is_warehouse(name: str, expected: str) -> None:
    assert pypi.ultranormalize_name(name) == expected


def test_check_name_collision_exits_one_with_400_warning(capsys) -> None:
    args = SimpleNamespace(name="foo.bar", existing=["f00_bar"], json=False)
    rc = pypi.cmd_check_name(args)
    out, err = capsys.readouterr()
    assert rc == 1
    assert "PEP 503=foo-bar" in out
    assert "Warehouse ultra=f00bar" in out
    assert "COLLIDE f00_bar" in out
    assert "400 ProjectNameUnavailableSimilarError" in err


def test_check_name_without_existing_is_local_only_via_main(capsys) -> None:
    # 走 main() 才能证明新子命令没被 release 特殊分支吃掉。
    rc = pypi.main(["check-name", "Allin.Governance"])
    out, err = capsys.readouterr()
    assert rc == 0
    assert "PEP 503=allin-governance" in out
    assert "必须另查生产索引" in out
    assert err == ""


def test_check_name_json_clean_existing(capsys) -> None:
    rc = pypi.main(["check-name", "foo.bar", "--existing", "baz", "--json"])
    data = json.loads(capsys.readouterr().out.strip())
    assert rc == 0
    assert data["canonical"] == "foo-bar"
    assert data["ultranormalized"] == "f00bar"
    assert data["collisions"] == []
    assert data["ok"] is True
    assert "必须另查生产索引" in data["hint"]


@pytest.mark.parametrize("bad", ["", "-bad-", "bad name", "a" * 215])
def test_check_name_invalid_exits_one(capsys, bad: str) -> None:
    rc = pypi.main(["check-name", bad])
    err = capsys.readouterr().err
    assert rc == 1
    assert "非法项目名" in err


def test_installed_import_ok_rejects_source_tree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside" / "Lib" / "site-packages" / "demo" / "__init__.py"
    dist = tmp_path / "outside" / "lib" / "dist-packages" / "demo" / "__init__.py"
    assert pypi.installed_import_ok(str(outside), repo)
    assert pypi.installed_import_ok(str(dist), repo)
    assert not pypi.installed_import_ok(str(repo / "src" / "demo" / "__init__.py"), repo)
    venv_inside = repo / ".venv" / "Lib" / "site-packages" / "demo" / "__init__.py"
    assert not pypi.installed_import_ok(str(venv_inside), repo)
    assert not pypi.installed_import_ok("", repo)


def test_release_preflight_uses_same_file_rule(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside" / "Lib" / "site-packages" / "allin_governance" / "__init__.py"
    assert preflight.installed_file_ok(str(outside), repo)
    assert not preflight.installed_file_ok(str(repo / "src" / "allin_governance" / "__init__.py"), repo)


def _make_repo(root: Path, version: str = "9.9.9") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "demo"\nversion = "{version}"\n', encoding="utf-8")
    package = root / "src" / "demo"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        f'__version__ = "{version}"\n', encoding="utf-8")
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    dist = root / "dist"
    dist.mkdir()
    (dist / f"demo-{version}-py3-none-any.whl").write_bytes(b"wheel")
    (dist / f"demo-{version}.tar.gz").write_bytes(b"sdist")
    return root


def _fake_subprocess(monkeypatch, module, version: str, file_path: str) -> list:
    calls: list[tuple[list[str], dict]] = []

    def fake(argv: list[str], **kwargs) -> SimpleNamespace:
        calls.append((argv, kwargs))
        if argv[1:3] in (["-m", "venv"], ["-m", "pip"]):
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if argv[1:2] == ["-c"]:
            return SimpleNamespace(returncode=0, stdout=f"{version}\n{file_path}\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "subprocess", SimpleNamespace(run=fake))
    return calls


def test_cmd_verify_checks_file_location_and_outside_cwd(monkeypatch, tmp_path: Path, capsys) -> None:
    repo = _make_repo(tmp_path / "repo")
    installed = tmp_path / "outside" / "venv" / "Lib" / "site-packages" / "demo" / "__init__.py"
    calls = _fake_subprocess(monkeypatch, pypi, "9.9.9", str(installed))

    rc = pypi.cmd_verify(SimpleNamespace(repo=str(repo)))
    out, err = capsys.readouterr()
    assert rc == 0
    assert err == ""
    assert "[OK]" in out and f"__file__={installed}" in out

    probes = [(argv, kw) for argv, kw in calls if argv[1:2] == ["-c"]]
    assert len(probes) == 2  # wheel 与 sdist 各一次
    for argv, kw in probes:
        assert "a.__file__" in argv[2]
        assert not pypi._is_within(Path(kw["cwd"]), repo)


def test_cmd_verify_rejects_source_tree_import(monkeypatch, tmp_path: Path, capsys) -> None:
    repo = _make_repo(tmp_path / "repo")
    source = repo / "src" / "demo" / "__init__.py"
    _fake_subprocess(monkeypatch, pypi, "9.9.9", str(source))

    rc = pypi.cmd_verify(SimpleNamespace(repo=str(repo)))
    _, err = capsys.readouterr()
    assert rc == 1
    assert "site-packages / dist-packages" in err
    assert "假绿" in err
