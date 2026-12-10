#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PKM 同款路径：allin-governance 契约文本 → v0 token → registry + tnt-recheck 入账。

对象（逐代码找出的判据面）：agent.contract.yml（control/contract）、
VERSION（release/datum）、P0-report.md 与 CHANGELOG.md（docs/evidence）。
"""
from __future__ import annotations

import hashlib
import os
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOV = Path(os.environ.get("ALLIN_GOV_ROOT", ROOT))
AGENT_REG = Path(os.environ.get("AGENT_REGISTRY", ROI := (ROOT.parent / "agent" / "tnt-registry.yml")))
LEDGER = GOV / "evidence" / "tnt-flow.jsonl"
sys.path.insert(0, str(Path(os.environ.get("TNT_LANG_HOME", ROOT.parent / "tnt-lang")) / "src"))
from tntlang import tokenspec  # noqa: E402
from tntlang.ledger import emit  # noqa: E402

TARGETS = [
    ("agent.contract.yml", "contract", "control"),
    ("VERSION", "datum", "release"),
    ("P0-report.md", "evidence", "docs"),
    ("CHANGELOG.md", "datum", "docs"),
]


def main() -> int:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    existing = {e["id"] for e in tokenspec.parse_registry(AGENT_REG.read_text(encoding="utf-8"))}
    tokens = []
    for rel, kind, domain in TARGETS:
        if not (GOV / rel).is_file():
            print(f"skip {rel}")
            continue
        token = tokenspec.compute(GOV, rel, repo="allin-governance", domain=domain, kind=kind)
        code, why = tokenspec.verify(token, GOV)
        emit("tnt-recheck", verifier="allin-governance:contract", digest=token["digest"],
             ok=code == tokenspec.EXIT_OK, why=f"{rel}: {why}",
             subject=rel, ledger=LEDGER)
        tokens.append(token)
        print(f"{'NEW ' if token['id'] not in existing else 'DUP '}{token['id']}")
    fresh = [t for t in tokens if t["id"] not in existing]
    if fresh:
        original = AGENT_REG.read_text(encoding="utf-8")
        block = ["", "# ── 2026-12-10 追加（allin-governance 契约文本 token 化，PKM 同款路径）──"]
        for t in fresh:
            block.extend([
                f'  - id: "{t["id"]}"', f'    digest: "{t["digest"]}"',
                f'    size: {t["size"]}', f'    kind: {t["kind"]}',
                f'    domain: {t["domain"]}', f'    source: "{t["source"]}"',
                "    status: active"])
        merged = original.rstrip("\n") + "\n" + "\n".join(block) + "\n"
        AGENT_REG.write_text(merged, encoding="utf-8", newline="\n")
        ids = {e["id"] for e in tokenspec.parse_registry(merged)}
        assert existing <= ids, "append-only 被破坏"
        print(f"registry：{len(existing)} -> {len(ids)} 条（+{len(fresh)}）")
    summary = json.loads(json.dumps({"tokens": len(tokens), "ledger": str(LEDGER.name)}))
    print("入账：", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
