#!/usr/bin/env python3
"""21+ 道门禁逐条入账：每 gate 一次 tnt-recheck（exit 0 -> ok，其余 fail）。"""
import hashlib, os, re, subprocess, sys

WIN_PATH = re.compile(r"[A-Za-z]:[\/][^\s\"']*")
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(os.environ.get("TNT_LANG_HOME", ROOT.parent / "tnt-lang")) / "src"))
from tntlang.ledger import emit
env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "build" / "lib"), env.get("PYTHONPATH", "")])
env["PYTHONIOENCODING"] = "utf-8"
gates = sorted((ROOT / "src" / "allin_governance" / "_gatesuite" / "gates").glob("g[0-9][0-9]_*.py"))
ok = 0
for gate in gates:
    mod = f"allin_governance._gatesuite.gates.{gate.stem}"
    proc = subprocess.run([sys.executable, "-m", mod, "--root", "."],
                          cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", env=env)
    raw = ((proc.stdout or "").strip().splitlines() or ["(no output)"])[-1]
    tail = WIN_PATH.sub("<path>", raw)[:150]   # 证据不带本机盘符
    good = proc.returncode == 0
    ok += good
    emit("tnt-recheck", verifier=f"allin-governance:{gate.stem}",
         digest="sha256:" + hashlib.sha256(f"{gate.stem}|{good}|{tail}".encode()).hexdigest(),
         ok=good, why=tail, subject=gate.stem, ledger=ROOT / "evidence" / "tnt-flow.jsonl")
    print(f"{'PASS' if good else 'FAIL'} {gate.stem}: {tail}")
print(f"门禁入账：{ok}/{len(gates)} PASS")
