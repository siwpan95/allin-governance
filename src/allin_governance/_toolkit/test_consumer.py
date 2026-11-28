"""单消费者边界的锁测：装错地方必须 exit 2，不许静默判错树。

背景（2026-11-29）：包被装到非 allin 环境时，旧实现从包位置向上找 `.git`，
会命中隔壁仓并「正常地」给出错误结论。这两组用例分别钉住：
  * `consumer.resolve_root` —— 解析顺序与拒绝语义；
  * `govlib.repo_root` —— 缺省起点是 cwd，找不到 `.git` 就抛错（不回落包位置）。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from allin_governance.consumer import PROBE, ConsumerRootError, resolve_root
from allin_governance._gatesuite.runtime import govlib


def _make_root(base: Path, *, git: bool = False) -> Path:
    root = base / "allin"
    for name in PROBE:
        (root / name).mkdir(parents=True, exist_ok=True)
    if git:
        (root / ".git").mkdir()
    return root


def test_explicit_root_wins(tmp_path):
    root = _make_root(tmp_path)
    assert resolve_root(str(root), cwd=tmp_path) == root.resolve()


def test_explicit_non_root_is_rejected(tmp_path):
    bogus = tmp_path / "not-allin"
    bogus.mkdir()
    with pytest.raises(ConsumerRootError) as exc:
        resolve_root(str(bogus))
    assert "不是 allin 仓根" in str(exc.value)


def test_explicit_missing_dir_is_rejected(tmp_path):
    with pytest.raises(ConsumerRootError):
        resolve_root(str(tmp_path / "nope"))


def test_cwd_walk_up_finds_root(tmp_path):
    root = _make_root(tmp_path)
    nested = root / "docs" / "deep"
    nested.mkdir(parents=True)
    assert resolve_root(cwd=nested) == root.resolve()


def test_env_var_is_honoured(tmp_path, monkeypatch):
    root = _make_root(tmp_path)
    monkeypatch.setenv("ALLIN_ROOT", str(root))
    assert resolve_root(cwd=tmp_path) == root.resolve()


def test_nowhere_is_an_error_not_a_guess(tmp_path, monkeypatch):
    monkeypatch.delenv("ALLIN_ROOT", raising=False)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ConsumerRootError) as exc:
        resolve_root(cwd=empty, prefix=empty)
    msg = str(exc.value)
    assert "只服务 allin" in msg
    assert "ALLIN_ROOT" in msg


def test_gate_repo_root_defaults_to_cwd(tmp_path, monkeypatch):
    judged = tmp_path / "judged"
    (judged / ".git").mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    with pytest.raises(govlib.GateError):          # 没有 .git 的 cwd：报错，不猜
        govlib.repo_root()
    monkeypatch.chdir(judged)
    assert govlib.repo_root() == judged.resolve()


def test_gate_repo_root_refuses_to_guess(tmp_path, monkeypatch):
    blank = tmp_path / "blank"
    blank.mkdir()
    monkeypatch.chdir(blank)
    with pytest.raises(govlib.GateError):
        govlib.repo_root()
