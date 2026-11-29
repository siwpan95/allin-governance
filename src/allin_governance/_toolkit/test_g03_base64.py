"""g03 的 base64 面：能看见、但不拦（与 govrule `g03b` 的 warn 对等）。

两条都要钉住：
1. base64 包着的提供商令牌 → **warning**（`findings` 为空、退出码 0）；
2. base64 包的普通文本 → 连 warning 都没有（解码放大会制造假阳，判据只认前缀）。
"""
from __future__ import annotations

import base64
import subprocess

from allin_governance._gatesuite.gates import g03_credentials as g03


def _repo(tmp_path, files: dict[str, str]):
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    return tmp_path


def test_base64_wrapped_token_is_warned_not_blocked(tmp_path):
    token = "ghp_" + "A" * 36
    blob = base64.b64encode(token.encode()).decode()
    root = _repo(tmp_path, {"src/d.py": f'BLOB = "{blob}"\n'})

    report = g03.scan(root, machine_roots=[])

    assert report.findings == [], "warn 级判据不得变成阻断"
    assert [f.kind for f in report.warnings] == ["base64-credential"]
    assert report.exit_code() == 0


def test_base64_of_plain_text_stays_quiet(tmp_path):
    blob = base64.b64encode(b"hello world, this is not a secret at all").decode()
    root = _repo(tmp_path, {"src/d.py": f'BLOB = "{blob}"\n'})

    report = g03.scan(root, machine_roots=[])

    assert report.findings == []
    assert report.warnings == []
