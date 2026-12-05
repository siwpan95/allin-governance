"""单仓形态与 `.pem` 内容门的锁测（2026-11-29，R1/R2）。

`_repocheck` 是「可独立跑的工具」形态（内部用平铺 import），所以这里把它的目录
放进 `sys.path` 再导入——与 CLI 自己在安装态做的事一致。

两条判据的由来：
* **单仓形态**：主流工具（npm/yarn/pnpm/lerna/nx/rush/go.work/Cargo）一律以
  **清单声明**判定 workspace，没有声明就回落到单 scope 项目，从不靠目录长相猜。
  旧实现见目录就发现子项目，把 `agent/agent`、`agent/tests` 当独立项目判红。
* **`.pem` 内容门**：`.pem` 既装私钥也装公开证书；CA 根证书本来就该公开分发。
  判据看内容头（`BEGIN … PRIVATE KEY`），与 gitleaks/trufflehog 同口径。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPOCHECK = Path(__file__).resolve().parent.parent / "_repocheck"
if str(_REPOCHECK) not in sys.path:
    sys.path.insert(0, str(_REPOCHECK))

import rules_vcs  # noqa: E402
import scanner  # noqa: E402


def _fake_repo(tmp: Path, *, workspace: bool = False) -> Path:
    root = tmp / "repo"
    (root / ".git").mkdir(parents=True)
    (root / "README.md").write_text("# demo\n", encoding="utf-8")
    (root / "pkg").mkdir()
    (root / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    if workspace:
        (root / "pnpm-workspace.yaml").write_text("packages: [pkg]\n", encoding="utf-8")
    return root


def test_pem_without_private_key_is_not_sensitive():
    assert rules_vcs._is_sensitive("trust/ca/digicert-root-g4.pem") is False


def test_pem_private_key_is_detected():
    assert rules_vcs._PEM_PRIVATE.search("-----BEGIN CERTIFICATE-----\nMIIB\n") is None
    for header in ("RSA PRIVATE KEY", "EC PRIVATE KEY", "ENCRYPTED PRIVATE KEY", "PRIVATE KEY"):
        assert rules_vcs._PEM_PRIVATE.search(f"-----BEGIN {header}-----\n"), header


def test_key_suffix_still_sensitive():
    assert rules_vcs._is_sensitive("certs/server.key") is True


def test_single_repo_does_not_discover_subdirs(tmp_path):
    root = _fake_repo(tmp_path)
    results = scanner.scan(root)
    assert len(results) == 1
    assert Path(results[0]["path"]).resolve() == root.resolve()


def test_declared_workspace_still_discovers(tmp_path):
    root = _fake_repo(tmp_path, workspace=True)
    assert scanner.declares_workspace(root) is True
    results = scanner.scan(root)
    names = {Path(r["path"]).name for r in results}
    assert names == {"pkg", "tests"}


def test_monorepo_profile_keeps_discovery(tmp_path):
    root = _fake_repo(tmp_path, workspace=True)
    results = scanner.scan(root, single_repo=False)
    assert {Path(r["path"]).name for r in results} == {"pkg", "tests"}


# ---------------------------------------------------------------------------
# R9：行内豁免标记（2026-11-29）
# 依据：gitleaks `# gitleaks:allow`、detect-secrets `# pragma: allowlist secret`
# 都是「同行注释放行」。本套件既有标记 `gov-credentials: allow` 被
# `allin/scripts/scan-secrets.sh` 认可，repocheck 却不认 —— 同一行两条判据结论相反。
# ---------------------------------------------------------------------------
_SECRET_LINE = "TOKEN='ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'"  # gov-credentials: allow


class _StubGit:
    ls_files = ("scripts/x.sh",)


class _StubCtx:
    git = _StubGit()

    def __init__(self, text: str) -> None:
        self._text = text

    def text(self, _rel: str) -> str:
        return self._text


def _secret_result(text: str):
    return rules_vcs._check_secrets(_StubCtx(text))


def test_inline_allow_marker_excuses_same_line():
    for marker in ("gov-credentials: allow", "gitleaks:allow", "pragma: allowlist secret"):
        res = _secret_result(f"{_SECRET_LINE}  # {marker}\n")
        assert res.status == "pass", marker
        assert "放行" in res.detail, marker


def test_marker_on_other_line_does_not_excuse():
    res = _secret_result(f"# gov-credentials: allow\n{_SECRET_LINE}\n")
    assert res.status == "fail"


def test_unmarked_secret_still_fails():
    res = _secret_result(f"{_SECRET_LINE}\n")
    assert res.status == "fail" and "GitHub token" in res.detail
