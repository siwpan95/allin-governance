"""g03 裸 hex 判据补一维：**同文件重复 = 标识符**（2026-11-29 清洁室实测）。

清洁室用第三方仓 `ni1o1/pygeo-tutorial`（Gitee，MIT）做接入验证时，
`广东疫情地图.html` 里 echarts 容器 id `1801377264ed4b38ac0ee0dd08a53e9b`
被 hex-secret 规则整片判红（10 条）。它出现 10 次——凭据只会出现一次，
重复引用是 DOM id / 变量名的结构特征。

判据：同一文件内同一 30+ hex 出现 ≥3 次 ⇒ 放行；唯一出现仍按原判据
（熵 + 长度带 + 是否处于凭据语境）决定。
"""
from __future__ import annotations

from allin_governance._gatesuite.gates import g03_credentials as g03

_ID = "1801377264ed4b38ac0ee0dd08a53e9b"


def test_repeated_hex_is_identifier_not_secret():
    assert g03.looks_like_secret_hex(_ID, "", None, frozenset({_ID})) is False


def test_single_high_entropy_hex_still_blocks():
    # 32 位、高熵、无重复 ⇒ 仍按凭据处理
    assert g03.looks_like_secret_hex(_ID, "", None) is True


def test_digest_lengths_stay_quiet_without_context():
    sha1 = "0123456789abcdef" * 2 + "01234567"
    sha256 = "0123456789abcdef" * 4
    assert g03.looks_like_secret_hex(sha1, "", None) is False
    assert g03.looks_like_secret_hex(sha256, "", None) is False
    # 处于凭据语境时 40/64 位仍报红（Gitee PAT 与摘要字符串层面不可区分）
    assert g03.looks_like_secret_hex(sha1, "token=" + sha1, None) is True
