"""复现戳与权重目录的判据测试（2026-12-01，A 项「谁触发重训」的锁）。

锁的是两个**不会报红、只会静默降级**的错法：

1. **假触发**：拿整仓 HEAD 当规则指纹 → 删一个空文件也喊「需重训」。
   噪声久了，人就把这条判据当背景音，真需要重训那天一并忽略。
2. **找错位置**：训练写 `<docs>/.ml`、运行期读 `cwd/.ml`、检查读 `<docs>/../.ml`。
   三套口径只要有一处不对，模型训好了也从不被用，输出只说「底座未就绪」。

只用临时目录与临时 git 仓，不碰真实环境。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .stamps import CORPUS_PATHS, hub, stamps
from .textcnn import ml_dir_candidates, resolve_ml_dir


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, f"git {args} 失败：{r.stderr[-300:]}"
    return r.stdout.strip()


def _repo(tmp_path: Path) -> Path:
    """造一个带语料的最小 git 仓（本地身份，不依赖全局 git 配置）。"""
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.invalid")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "规范").mkdir()
    (tmp_path / "规范" / "a.md").write_text("门禁判据\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "corpus")
    return tmp_path


def test_hub_accepts_repo_root_and_hub_root(tmp_path):
    """传仓根或传 `docs/` 都认——传错一层会静默抽到 0 条，那是最难查的一种空。"""
    hub_root = tmp_path / "docs"
    (hub_root / "记录").mkdir(parents=True)
    assert hub(tmp_path) == hub_root.resolve()
    assert hub(hub_root) == hub_root.resolve()


def test_stamp_ignores_unrelated_commits(tmp_path):
    """**核心回归**：改与语料无关的文件，戳必须不动（假触发的根因就是这个）。"""
    repo = _repo(tmp_path)
    before = stamps(repo)["docs_commit"]
    assert before, "首次提交后应能取到戳"

    (repo / "tools").mkdir()
    (repo / "tools" / "x.py").write_text("# 无关改动\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "unrelated")
    assert stamps(repo)["docs_commit"] == before, "无关提交不该改变语料戳"


def test_stamp_follows_corpus_commits(tmp_path):
    """改语料，戳必须变——否则「该重训」这条判据就是死的。"""
    repo = _repo(tmp_path)
    before = stamps(repo)["docs_commit"]
    (repo / "规范" / "b.md").write_text("台账只增不改\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "corpus 2")
    assert stamps(repo)["docs_commit"] != before


def test_stamp_reports_its_pathspecs(tmp_path):
    """戳要自报口径：别人得能看出「它盯的是哪几个路径」。"""
    repo = _repo(tmp_path)
    probe = stamps(repo)["probe"]
    assert tuple(probe["docs_paths"]) == CORPUS_PATHS
    assert Path(probe["docs_hub"]) == repo.resolve()


def test_ml_dir_prefers_dir_that_actually_has_manifest(tmp_path):
    """候选里「真有 manifest」的那个优先——不猜，找到哪个报哪个。"""
    (tmp_path / ".ml").mkdir()
    (tmp_path / ".ml" / "current.json").write_text(
        json.dumps({"active": "textcnn-aaaaaaaa-bbbbbbbb.pt"}), encoding="utf-8")
    assert resolve_ml_dir(tmp_path) == tmp_path / ".ml"


def test_ml_dir_falls_back_to_first_candidate_when_none_exists(tmp_path):
    """都没有时返回首选（而不是 None）：报错要能指出「该建在哪」。"""
    got = resolve_ml_dir(tmp_path)
    assert got == ml_dir_candidates(tmp_path)[0]
    assert got == tmp_path / ".ml"
