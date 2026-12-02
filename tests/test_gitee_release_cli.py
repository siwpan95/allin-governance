from __future__ import annotations

import subprocess

import pytest

from allin_governance import cli
from allin_governance._gitee import release as gr


class _Args:
    def __init__(self, cmd: str, repo: str, owner: str = "", name: str = ""):
        self.cmd = cmd
        self.repo = repo
        self.owner = owner
        self.name = name


def test_gitee_missing_token_is_loud(monkeypatch, capsys):
    monkeypatch.delenv("GITEE_TOKEN", raising=False)
    rc = cli._cmd_gitee(["whoami"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "没给令牌" in err
    assert "GITEE_TOKEN" in err


def test_derive_identity_explicit_owner_name_without_origin(tmp_path):
    repo = tmp_path / "no-origin"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)

    args = _Args("release", str(repo), owner="acme", name="gadget")
    gr.derive_identity(args)  # 不应抛 SystemExit
    assert (args.owner, args.name) == ("acme", "gadget")


def test_derive_identity_without_origin_and_explicit_is_required(tmp_path, capsys):
    repo = tmp_path / "no-origin-2"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)

    args = _Args("release", str(repo))
    with pytest.raises(SystemExit) as ei:
        gr.derive_identity(args)
    assert ei.value.code == 2
    out = capsys.readouterr().out
    assert "--owner" in out and "--name" in out
