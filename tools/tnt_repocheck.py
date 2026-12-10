#!/usr/bin/env python3
"""repocheck 判据入账：每行发现 -> tnt-recheck（subject=级别+文本，ok=非 error）。

用法：python tools/tnt_repocheck.py [dir]   （PYTHONPATH 需含 build/lib）
"""
import os, re, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(os.environ.get("TNT_LANG_HOME", ROOT.parent / "tnt-lang")) / "src"))
LEDGER = ROOT / "evidence" / "tnt-flow.jsonl"
sys.path.insert(0, str(ROOT / "build" / "lib"))
from tntlang.ledger import emit

env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "build" / "lib"), env.get("PYTHONPATH", "")])
env["PYTHONIOENCODING"] = "utf-8"
out = subprocess.run([sys.executable, "-m", "allin_governance", "repocheck", "."],
                     cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", env=env)
lines = (out.stdout or "").splitlines()
import hashlib
n = 0
for line in lines:
    m = re.match(r"\s*\[(error|warn|info)\]\s*(.+)", line)
    if not m:
        continue
    level, text = m.groups()
    emit("tnt-recheck", verifier="allin-governance:repocheck",
         digest="sha256:" + hashlib.sha256(f"{level}|{text}".encode()).hexdigest(),
         ok=level != "error", why=f"[{level}] {text[:120]}", subject="repocheck", ledger=LEDGER)
    n += 1
print(f"入账 {n} 条发现 -> {LEDGER.name}")
