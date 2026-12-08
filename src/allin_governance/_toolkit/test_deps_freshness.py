"""pnpm workspace 新鲜度体检判据测试（全部在 tempfile 临时目录内进行）。"""

import json
import os
import tempfile
from pathlib import Path

from . import deps_doctor
from .deps_doctor import audit_freshness, main, parse_importers

BASE_TS = 1_700_000_000.0


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _lock_text(importers: dict[str, dict[str, str]]) -> str:
    """最小 pnpm lock：2/4/6 空格三级，末尾用顶层 packages: 验证段落终止。"""
    lines = ["lockfileVersion: '9.0'", "", "importers:"]
    for name, deps in importers.items():
        lines.append(f"  {name}:")
        lines.append("    dependencies:")
        for dep, spec in deps.items():
            key = f"'{dep}'" if dep.startswith("@") else dep
            lines.append(f"      {key}: {spec}")
        lines.append("    devDependencies:")
        lines.append("      typescript: 5.0.0")
    lines.extend(["", "packages:", ""])
    return "\n".join(lines)


def _workspace(root: Path) -> dict[str, dict[str, str]]:
    """两个 importer（. 与 packages/demo）、一个 workspace 包，四个判据都干净。"""
    importers = {
        ".": {"left-pad": "1.0.0"},
        "packages/demo": {"@scope/core": "2.0.0"},
    }
    _write(root / "pnpm-lock.yaml", _lock_text(importers))
    _write(root / "node_modules" / ".pnpm" / "lock.yaml", _lock_text(importers))

    pkg = root / "packages" / "demo"
    _write(pkg / "package.json", json.dumps({
        "name": "demo",
        "dependencies": {"left-pad": "1.0.0"},
        "optionalDependencies": {"@scope/core": "2.0.0"},
    }, ensure_ascii=False) + "\n")
    (pkg / "node_modules" / "left-pad").mkdir(parents=True)
    (pkg / "node_modules" / "@scope" / "core").mkdir(parents=True)

    sources = [
        _write(pkg / "src" / "index.ts", "export const x = 1;\n"),
        _write(pkg / "src" / "client" / "index.ts", "export const y = 2;\n"),
    ]
    artifacts = [
        _write(pkg / "lib" / "index.js", "exports.x = 1;\n"),
        _write(pkg / "lib" / "client.js", "exports.y = 2;\n"),
    ]
    for path in sources:
        os.utime(path, (BASE_TS, BASE_TS))
    for path in artifacts:
        os.utime(path, (BASE_TS + 100, BASE_TS + 100))
    return importers


def test_parse_importers_three_levels():
    with tempfile.TemporaryDirectory() as td:
        lock = Path(td) / "pnpm-lock.yaml"
        importers = {
            ".": {"left-pad": "1.0.0"},
            "packages/demo": {"@scope/core": "2.0.0"},
        }
        _write(lock, _lock_text(importers))
        assert parse_importers(lock) == {
            ".": {"left-pad": "1.0.0", "typescript": "5.0.0"},
            "packages/demo": {"@scope/core": "2.0.0", "typescript": "5.0.0"},
        }
        assert parse_importers(Path(td) / "missing.yaml") == {}


def test_clean_workspace_is_zero(capsys):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _workspace(root)
        data = audit_freshness(root)
        assert data["valid"] is True
        assert data["error"] is None
        assert set(data["findings"]) == {"A", "B", "C", "D"}
        assert data["counts"] == {"A": 0, "B": 0, "C": 0, "D": 0, "total": 0}
        assert main(["freshness", "--root", str(root)]) == 0
        capsys.readouterr()  # 口头输出与 JSON 分开判读
        assert main(["--json", "freshness", "--root", str(root)]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["counts"]["total"] == 0


def test_importer_drift_detected(capsys):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        committed = _workspace(root)
        installed = dict(committed)
        committed["packages/new"] = {"fresh": "1.0.0"}
        installed["packages/gone"] = {"ghost": "1.0.0"}
        installed["."] = {"old-pad": "1.0.0"}
        _write(root / "pnpm-lock.yaml", _lock_text(committed))
        _write(root / "node_modules" / ".pnpm" / "lock.yaml", _lock_text(installed))

        data = audit_freshness(root)
        a = data["findings"]["A"]
        assert data["counts"]["A"] == 3
        assert a["never_installed"] == ["packages/new"]
        assert a["installed_only"] == ["packages/gone"]
        assert a["dep_drift"][0]["importer"] == "."
        assert a["dep_drift"][0]["committed_only"] == ["left-pad"]
        assert a["dep_drift"][0]["installed_only"] == ["old-pad"]
        assert main(["freshness", "--root", str(root)]) == 1
        capsys.readouterr()


def test_unlinked_declared_dep_detected():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _workspace(root)
        (root / "packages" / "demo" / "node_modules" / "left-pad").rmdir()
        data = audit_freshness(root)
        assert data["counts"]["B"] == 1
        item = data["findings"]["B"]["packages"][0]
        assert item["package"] == "packages/demo"
        assert "left-pad@1.0.0" in item["missing"]
        assert main(["freshness", "--root", str(root)]) == 1


def test_missing_artifacts_detected():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _workspace(root)
        pkg = root / "packages" / "demo"
        (pkg / "lib" / "index.js").unlink()
        (pkg / "lib" / "client.js").unlink()
        data = audit_freshness(root)
        c = data["findings"]["C"]
        assert data["counts"]["C"] == 2
        assert c["no_index"] == ["packages/demo"]
        assert c["no_client"] == ["packages/demo"]
        assert main(["freshness", "--root", str(root)]) == 1


def test_stale_mtime_detected():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _workspace(root)
        src = root / "packages" / "demo" / "src" / "index.ts"
        os.utime(src, (BASE_TS + 3600, BASE_TS + 3600))
        data = audit_freshness(root)
        d = data["findings"]["D"]
        assert data["counts"]["D"] == 1
        assert d["stale"] is True
        assert d["newest_src"]["path"] == "packages/demo/src/index.ts"
        assert main(["freshness", "--root", str(root)]) == 1


def test_no_lock_returns_exit_three(capsys):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        data = audit_freshness(root)
        assert data["valid"] is False
        assert "不是 pnpm workspace" in data["error"]
        assert main(["freshness", "--root", str(root)]) == 3
        assert "不是 pnpm workspace" in capsys.readouterr().err
        assert main(["--json", "freshness", "--root", str(root)]) == 3
        payload = json.loads(capsys.readouterr().out)
        assert payload["valid"] is False


def test_default_action_still_check(monkeypatch, capsys):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _write(root / "requirements-dev.txt", "pytest\n")
        monkeypatch.setattr(deps_doctor, "installed_dists", lambda py: {"pytest": "8.0"})
        monkeypatch.setattr(deps_doctor, "scan_imports", lambda root, local: {})
        assert main(["--root", str(root), "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["declared"] == ["pytest"]
