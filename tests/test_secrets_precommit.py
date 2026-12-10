"""`allin-governance secrets-scan --profile pre-commit` 的端到端测试。

真 git 仓 + 真暂存区，全程离线；不调用 git add/reset 之外的写索引命令
（只有测试夹具自己 add），扫描器侧只读 `git diff --cached`。
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_scanner():
    path = ROOT / "src" / "allin_governance" / "_secret_scan" / "scanner.py"
    name = "scanner_precommit_under_test"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclass 在 exec_module 时要从 sys.modules 反查模块，先登记再执行。
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


scanner = _load_scanner()

# 形态符合 github-pat 规则的人造 token（非任何真实凭据）。
FAKE_TOKEN = "ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"  # gov-credentials: allow


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True,
        text=True, encoding="utf-8", errors="replace",
    )


def _new_repo(tmp_path: Path, name: str = "repo") -> Path:
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init", "-q")
    return repo


def _staged_paths(repo: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--cached", "--name-only"], cwd=repo, check=True,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.stdout.splitlines()


def _stage_token_and_pem(repo: Path) -> None:
    (repo / "app.py").write_text(f"token = '{FAKE_TOKEN}'\n", encoding="utf-8")
    (repo / "cert.pem").write_text("# benign fixture, not a key\n", encoding="utf-8")
    _git(repo, "add", "app.py", "cert.pem")


def test_precommit_reports_both_finding_classes_and_review_hints(tmp_path, capsys) -> None:
    repo = _new_repo(tmp_path)
    _stage_token_and_pem(repo)
    before = _staged_paths(repo)

    rc = scanner.main([str(repo), "--profile", "pre-commit"])
    out, err = capsys.readouterr()

    assert rc == 1, err
    assert "github-pat" in out  # 内容面：原样复用 _scan_text
    assert "sensitive-filename" in out  # 文件名面：grep -iE 等价
    assert "cert.pem:1" in out
    assert 'git diff --cached -G "password|secret|token' in out
    assert r'grep -iE "\.env|config\.json|\.pem' in out
    assert "轮换" in out
    assert _staged_paths(repo) == before  # 扫描不改索引


def test_precommit_json_payload_has_profile_and_both_findings(tmp_path, capsys) -> None:
    repo = _new_repo(tmp_path)
    _stage_token_and_pem(repo)

    rc = scanner.main([str(repo), "--profile", "pre-commit", "--format", "json"])
    out, err = capsys.readouterr()

    assert rc == 1, err
    payload = json.loads(out)
    assert payload["profile"] == "pre-commit"
    assert payload["ok"] is False
    assert payload["staged"] == 2
    rules = {f["rule"] for f in payload["findings"]}
    assert {"sensitive-filename", "github-pat"} <= rules
    name_hits = [f for f in payload["findings"] if f["rule"] == "sensitive-filename"]
    assert len(name_hits) == 1  # 同一文件只报一次敏感文件名
    assert name_hits[0]["path"] == "cert.pem"
    assert name_hits[0]["line"] == 1
    assert len(payload["manual_review"]) == 2


def test_precommit_clean_staged_exit_zero(tmp_path, capsys) -> None:
    repo = _new_repo(tmp_path)
    (repo / "README.md").write_text("just a benign note\n", encoding="utf-8")
    _git(repo, "add", "README.md")

    rc = scanner.main([str(repo), "--profile", "pre-commit"])
    out, err = capsys.readouterr()

    assert rc == 0, err
    assert "发现 0" in out
    assert "sensitive-filename" not in out


def test_precommit_no_staged_files_exit_zero(tmp_path, capsys) -> None:
    repo = _new_repo(tmp_path)

    rc = scanner.main([str(repo), "--profile", "pre-commit"])
    out, err = capsys.readouterr()

    assert rc == 0, err
    assert "暂存区为空" in out


def test_precommit_non_git_dir_exit_three(tmp_path, capsys) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()

    rc = scanner.main([str(plain), "--profile", "pre-commit"])
    out, err = capsys.readouterr()

    assert rc == 3
    assert "ENV ERROR" in err
    assert "暂存区" in err


def test_precommit_reuses_annotation_allowlist(tmp_path, capsys) -> None:
    repo = _new_repo(tmp_path)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "secret-scan-allowlist.txt").write_text(
        "fixtures/annotated.py\n", encoding="utf-8"
    )
    (repo / "fixtures").mkdir()
    (repo / "fixtures" / "annotated.py").write_text(
        f"token = '{FAKE_TOKEN}'  # gov-credentials: allow\n", encoding="utf-8"
    )
    _git(repo, "add", "scripts/secret-scan-allowlist.txt", "fixtures/annotated.py")

    rc = scanner.main([str(repo), "--profile", "pre-commit"])
    out, err = capsys.readouterr()

    assert rc == 0, err
    assert "github-pat" not in out
