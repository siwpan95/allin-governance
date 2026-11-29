"""init 的两条政策：豁免表不被 `--force` 覆盖；升级前能看清内容差异。

两条都是外部仓实战带回来的（2026-11-29）：

* R21：`init --force` 把 `credential-exemptions.tsv` 换回空模板 —— 使用者逐条查过上游、
  写了理由与到期日的账，一次"升级套装"就没了，再跑门禁又红回来。
  它是**仓的政策**，不是套装快照，应与 baseline / annotation-allowlist 同等待遇。
* R22：`--dry-run` 只给文件名，升级骨架时签名前看不到内容 —— 等于盲签。
  升级是常态动作，得能先看 diff 再点头。
"""
from __future__ import annotations

from allin_governance import init


def test_exemption_table_survives_force(tmp_path):
    target = tmp_path / "repo"
    target.mkdir()
    table = target / "tools" / "gate" / "governance" / "credential-exemptions.tsv"
    table.parent.mkdir(parents=True)
    mine = "# path\treason\texpires\ntests/**\t上游测试证书\t2027-11-29\n"
    table.write_text(mine, encoding="utf-8")
    # 对照组：一个「本地旧版」的套装文件，证明 --force 确实在覆盖套装本体
    stale = target / "tools" / "gate" / "governance" / "gates" / "g00_meta.py"
    stale.parent.mkdir(parents=True)
    stale.write_text("# stale copy\n", encoding="utf-8")

    plan = init.build_plan(target, force=True, with_git=False, license_id=None)

    assert "tools/gate/governance/credential-exemptions.tsv" in plan.kept
    assert table.read_text(encoding="utf-8") == mine
    assert "tools/gate/governance/gates/g00_meta.py" in plan.overwritten


def test_diff_is_recorded_only_when_asked(tmp_path):
    target = tmp_path / "repo"
    target.mkdir()
    (target / "a.txt").write_text("old\n", encoding="utf-8")

    quiet = init.Plan(target=target, dry_run=True)
    quiet.write("a.txt", "new\n", force=True)
    assert quiet.diffs == []

    loud = init.Plan(target=target, dry_run=True, show_diff=True)
    loud.write("a.txt", "new\n", force=True)
    assert len(loud.diffs) == 1
    rel, body, added, removed = loud.diffs[0]
    assert rel == "a.txt"
    assert "-old" in body and "+new" in body
    assert (added, removed) == (1, 1)


def test_new_files_have_no_diff(tmp_path):
    plan = init.Plan(target=tmp_path, dry_run=True, show_diff=True)
    plan.write("fresh.txt", "hello\n", force=False)
    assert plan.created == ["fresh.txt"]
    assert plan.diffs == []

def test_reset_exemptions_is_the_only_way_to_revert(tmp_path):
    """不覆盖是默认；重置必须显式说出来。

    给出路而不是堵死：使用者误填了想重来，删文件也可以，但那是个隐式动作，
    没有任何输出告诉他「这一下把账清了」。开关的价值在于**它会说出来**。
    """
    target = tmp_path / "repo"
    target.mkdir()
    table = target / "tools" / "gate" / "governance" / "credential-exemptions.tsv"
    table.parent.mkdir(parents=True)
    table.write_text("# path" + chr(9) + "reason" + chr(9) + "expires" + chr(10)
                     + "tests/**" + chr(9) + "上游证书" + chr(9) + "2027-11-29" + chr(10), encoding="utf-8")

    plan = init.build_plan(target, force=True, with_git=False, license_id=None,
                           reset_exemptions=True)
    assert "tools/gate/governance/credential-exemptions.tsv" not in plan.kept
    assert "tests/**" not in table.read_text(encoding="utf-8")
    assert any("已重置凭据豁免表" in note for note in plan.notes)
