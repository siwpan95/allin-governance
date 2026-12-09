import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "verify_tnt_contract.py"
PINNED = "sha256:ae853817555ade1aa2386b7434c70ab7de18c2ca5dac6851e43dccce920765e3"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _fixture(tmp_path):
    (tmp_path / "expertise.yml").write_text("version: 1\n", encoding="utf-8")
    (tmp_path / "capabilities.yml").write_text("version: 1\n", encoding="utf-8")
    exp_raw = (tmp_path / "expertise.yml").read_bytes()
    cap_raw = (tmp_path / "capabilities.yml").read_bytes()
    exp_digest = sha256(exp_raw)
    cap_digest = sha256(cap_raw)
    contract = {
        "schema": "tnt/contract/v1",
        "version": "1.0.0",
        "interpreter": {"id": "tntlang.contract", "version": "1.0.0", "digest": PINNED},
        "sources": {
            "expertise": {"path": "expertise.yml", "digest": exp_digest, "size": len(exp_raw)},
            "capabilities": {"path": "capabilities.yml", "digest": cap_digest, "size": len(cap_raw)},
        },
        "tables": {
            "keywords": {"check": ["判据"]},
            "intents": [{"command": "check", "intent": "四仓体检"}],
            "allowed_commands": ["check"],
            "verdict_commands": [{
                "command": "check", "write_disk": "no",
                "judged": "yes", "external": "no",
            }],
            "arg_levels": {},
            "exit_codes": {"judged": {"0": "green", "1": "red"}, "boot": {}},
            "readonly_whitelist": ["check"],
            "highrisk_categories": [],
            "highrisk_steps": [],
            "never_auto_confirm": [],
            "routing_questions": {"ambiguous": "{candidates}", "fallthrough": "不猜"},
            "personas": [],
        },
    }
    contract["contract_digest"] = sha256(canonical(contract))
    cases = [
        {"id": "route", "op": "route", "text": "查判据",
         "expect": {"need_clarify": False, "command": "check",
                    "authorization": "L0", "reason": "四仓体检",
                    "source": "expertise.yml:g1"}},
        {"id": "verdict", "op": "verdict", "command": "check", "code": 1,
         "expect": {"state": "red", "attribution": "agent:1", "meaning": "red",
                    "source": "expertise.yml:g3"}},
    ]
    contract_path = tmp_path / "contract.json"
    cases_path = tmp_path / "cases.json"
    contract_path.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
    cases_path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    return contract, contract_path, cases_path


def _run(contract_path, cases_path, root, ledger):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--contract", str(contract_path),
         "--cases", str(cases_path), "--root", str(root), "--ledger", str(ledger)],
        capture_output=True, text=True, encoding="utf-8",
    )


def test_independent_verifier_ok_writes_nine_field_events(tmp_path):
    _contract, contract_path, cases_path = _fixture(tmp_path)
    ledger = tmp_path / "ledger.jsonl"
    proc = _run(contract_path, cases_path, tmp_path, ledger)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
    assert [row["event"] for row in rows] == [
        "tnt-recheck", "tnt-recheck", "contract-check",
    ]
    assert all(row["verifier"] == "allin-governance:contract-verifier" for row in rows)
    assert set(rows[0]) == {"ts", "event", "verifier", "digest", "ok",
                            "why", "algorithm", "trust_root", "subject"}


def test_contract_digest_tamper_fails_closed(tmp_path):
    contract, contract_path, cases_path = _fixture(tmp_path)
    contract["contract_digest"] = "sha256:deadbeef"
    contract_path.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
    proc = _run(contract_path, cases_path, tmp_path, tmp_path / "ledger.jsonl")
    assert proc.returncode == 1
    assert '"digest_ok": false' in proc.stdout


def test_interpreter_pin_mismatch_fails_closed(tmp_path):
    contract, contract_path, cases_path = _fixture(tmp_path)
    contract["interpreter"]["digest"] = "sha256:deadbeef"
    contract["contract_digest"] = sha256(canonical(contract))
    contract_path.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
    proc = _run(contract_path, cases_path, tmp_path, tmp_path / "ledger.jsonl")
    assert proc.returncode == 1
