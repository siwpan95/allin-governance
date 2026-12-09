#!/usr/bin/env python3
"""Independent tnt/contract/v1 verifier for allin-governance.

This script deliberately imports neither tntlang nor agent. It reads a
content-addressed contract, recomputes its digest and source bytes, replays
decisions with a separate stdlib implementation, and appends the same
nine-field JSONL verification events used by the shared ledger.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Any

PINNED_INTERPRETER = {
    "id": "tntlang.contract",
    "version": "1.0.0",
    "digest": "sha256:13166584b3d0dd5667200ec94a2780e0f542337a8b40195debf9528ba130ef89",
}


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def emit(ledger: Path, event: str, verifier: str, digest: str, ok: bool,
         why: str, subject: str, trust_root: str = "") -> None:
    record = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "event": event,
        "verifier": verifier,
        "digest": digest,
        "ok": bool(ok),
        "why": why,
        "algorithm": "sha256",
        "trust_root": trust_root,
        "subject": subject,
    }
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def _authorize(tables: dict, command: str, args: list[str]) -> dict:
    row = next((r for r in tables.get("verdict_commands", [])
                if r.get("command") == command), None)
    if row is None:
        return {"error": f"unknown command {command!r} (not in verdict table)"}
    allowed_view = set(tables.get("readonly_whitelist", []))
    judged = str(row.get("judged", "no"))
    write = str(row.get("write_disk", "no"))
    external = str(row.get("external", "no"))
    arg_rows = (tables.get("arg_levels") or {}).get(command) or []
    matched = ""
    if args:
        matched = next((str(r.get("level")) for r in arg_rows
                        if str(r.get("arg", "")) == str(args[0])), "")
    elif arg_rows:
        matched = next((str(r.get("level")) for r in arg_rows
                        if str(r.get("arg", "")) == ""), "")
    if matched in ("L0", "L1", "L2"):
        level = matched
    elif "yes" in (write, external) or "conditional" in (write, external, judged):
        level = "L2"
    elif command in allowed_view or judged in ("yes", "only_check"):
        level = "L0"
    else:
        level = "L0"
    if command == "capabilities" and "--check" not in args:
        level = "L0"
    return {
        "command": command,
        "level": level,
        "judged": judged,
        "write_disk": write,
        "external": external,
        "readonly_whitelisted": command in allowed_view,
        "source": "expertise.yml:g3+g4",
    }


def _admit(tables: dict, name: str, args: list[str]) -> dict:
    names = sorted(set(tables.get("allowed_commands", [])))
    name = (name or "").strip()
    if not name:
        return {"admitted": False, "reason": "empty_command",
                "detail": "命令名为空", "allowed_commands": names,
                "source": "expertise.admit_command"}
    if name not in names:
        return {"admitted": False, "reason": "hallucinated_command",
                "detail": (f"命令 {name!r} 不在 capabilities.yml agent 组"
                           f"（模型可能幻觉出不存在的命令；拒绝执行）"),
                "command": name, "allowed_commands": names,
                "source": "expertise.admit_command"}
    auth = _authorize(tables, name, args)
    return {"admitted": True, "command": name,
            "authorization": auth["level"], "judged": auth["judged"],
            "allowed_commands": names, "source": "expertise.admit_command"}


def _route(tables: dict, text: str, persona: str | None) -> dict:
    keywords = tables.get("keywords", {})
    intents = tables.get("intents", [])
    scope = None
    primary: set[str] = set()
    if persona:
        found = next((p for p in tables.get("personas", [])
                      if p.get("id") == persona), None)
        if found is None:
            return {"error": f"unknown persona {persona!r}"}
        raw = found.get("scope", "all")
        if raw != "all":
            scope = set(raw if isinstance(raw, list) else [raw])
        primary = set(found.get("primary", []))
    scores: dict[str, int] = {}
    for row in intents:
        cmd = row.get("command")
        if scope is not None and cmd not in scope:
            continue
        hits = sum(1 for word in keywords.get(cmd, []) if word in text)
        if hits and cmd in primary:
            hits += 2
        scores[cmd] = hits
    top = max(scores.values()) if scores else 0
    winners = [cmd for cmd, value in scores.items() if value == top]
    questions = tables.get("routing_questions", {})
    if top == 0 or len(winners) > 1:
        return {"need_clarify": True,
                "question": questions.get("ambiguous", "我不替你猜。").format(
                    candidates=" / ".join(winners) if winners else ""),
                "candidates": winners}
    command = winners[0]
    gate = _admit(tables, command, [])
    if not gate["admitted"]:
        return {"need_clarify": True,
                "question": questions.get("fallthrough", "我不替你猜。"),
                "candidates": [], "blocked": gate}
    result = {
        "need_clarify": False,
        "command": command,
        "authorization": gate["authorization"],
        "reason": next((r.get("intent", "") for r in intents
                        if r.get("command") == command), ""),
        "source": "expertise.yml:g1",
    }
    row = next((r for r in tables.get("verdict_commands", [])
                if r.get("command") == command), None)
    if row and "conditional" in "".join(str(row.get(k, ""))
                                        for k in ("write_disk", "external", "judged")):
        result["needs_args"] = True
        result["arg_options"] = [r.get("arg") or "(无参数)"
                                 for r in ((tables.get("arg_levels") or {}).get(command) or [])]
    return result


def _verdict(tables: dict, command: str, code: int,
             args: list[str], source: str) -> dict:
    if source == "boot":
        mapping = tables.get("exit_codes", {}).get("boot", {})
        return {"state": "red", "attribution": f"boot:{code}",
                "meaning": mapping.get(str(code), "unknown"),
                "source": "expertise.yml:g3:boot"}
    row = next((r for r in tables.get("verdict_commands", [])
                if r.get("command") == command), None)
    if row is None:
        return {"error": f"unknown command {command!r}"}
    judged = str(row.get("judged", "no"))
    meaning = tables.get("exit_codes", {}).get("judged", {}).get(str(code), "unknown")
    if judged == "no":
        return {"state": "yellow", "attribution": f"agent:{code}",
                "meaning": "视图取到了，exit 0 不等于判据通过",
                "source": "expertise.yml:g3:trap2"}
    if judged == "only_check" and "--check" not in args:
        return {"state": "yellow", "attribution": f"agent:{code}",
                "meaning": "capabilities 裸跑判不了红，必须带 --check",
                "source": "expertise.yml:g3:trap1"}
    state = meaning if meaning in ("green", "red") else "yellow"
    return {"state": state, "attribution": f"agent:{code}",
            "meaning": meaning, "source": "expertise.yml:g3"}


def _guard(tables: dict, text: str) -> dict:
    matched_hits = []
    lower = text.lower()
    for cat in tables.get("highrisk_categories", []):
        keywords = list(cat.get("keywords") or [])
        phrases = [w for w in (cat.get("phrases") or []) if w not in keywords]
        words = keywords + phrases
        hit = next((w for w in words if str(w).lower() in lower), None)
        if hit:
            matched_hits.append({"id": cat.get("id"), "phrase": hit,
                                 "signal": cat.get("signal")})
    return {"hit": bool(matched_hits), "hits": matched_hits,
            "steps": tables.get("highrisk_steps", []),
            "never_auto_confirm": tables.get("never_auto_confirm", []),
            "source": "expertise.yml:g5"}


def replay_case(contract: dict, case: dict) -> dict:
    tables = contract.get("tables") or {}
    op = str(case.get("op", ""))
    args = case.get("args") or []
    if op == "route":
        return _route(tables, str(case.get("text", "")), case.get("persona"))
    if op == "admit":
        return _admit(tables, str(case.get("command", "")), args)
    if op == "authorize":
        return _authorize(tables, str(case.get("command", "")), args)
    if op == "verdict":
        return _verdict(tables, str(case.get("command", "")),
                        int(case.get("code", 0)), args,
                        str(case.get("source", "cli")))
    if op == "guard":
        return _guard(tables, str(case.get("text", "")))
    return {"error": f"unknown operation {op!r}"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--ledger", default=None)
    parser.add_argument("--verifier", default="allin-governance:contract-verifier")
    args = parser.parse_args(argv)

    ledger = Path(args.ledger).expanduser() if args.ledger else (
        Path(os.environ.get("TNT_FLOW_LEDGER", "~/.workbuddy/tnt-flow.jsonl")).expanduser())
    root = Path(args.root).expanduser().resolve()
    contract = json.loads(Path(args.contract).expanduser().read_text(encoding="utf-8"))
    cases = json.loads(Path(args.cases).expanduser().read_text(encoding="utf-8"))

    body = {k: v for k, v in contract.items() if k != "contract_digest"}
    recomputed = sha256(canonical(body))
    digest_ok = recomputed == contract.get("contract_digest")
    interpreter_ok = contract.get("interpreter") == PINNED_INTERPRETER

    sources: dict[str, dict] = {}
    sources_ok = True
    for name, token in (contract.get("sources") or {}).items():
        locator = token.get("path") or token.get("rel") or ""
        target = root / locator if locator else root / name
        try:
            raw = target.read_bytes()
            actual = sha256(raw)
            ok = actual == token.get("digest") and len(raw) == int(token.get("size", -1))
            why = "digest and size match" if ok else (
                f"digest mismatch: actual={actual}, size={len(raw)}")
        except Exception as exc:
            ok, why = False, f"resolve failed: {exc}"
        sources[name] = {"ok": ok, "why": why}
        sources_ok = sources_ok and ok
        emit(ledger, "tnt-recheck", args.verifier, str(token.get("digest")), ok, why,
             f"contract-source:{name}")

    rows = []
    for case in cases:
        actual = replay_case(contract, case)
        matched = canonical(actual) == canonical(case.get("expect"))
        rows.append({"id": case.get("id"), "op": case.get("op"),
                     "match": matched, "expect": case.get("expect"), "actual": actual})
    matched = sum(1 for row in rows if row["match"])
    ok = bool(digest_ok and interpreter_ok and sources_ok and matched == len(rows))
    why = ("contract digest, pinned interpreter, sources and decisions match"
           if ok else "external contract verification failed")
    emit(ledger, "contract-check", args.verifier, str(contract.get("contract_digest")),
         ok, why, "tnt-contract-external")

    print(json.dumps({
        "ok": ok, "verifier": args.verifier,
        "contract_digest": contract.get("contract_digest"),
        "digest_ok": digest_ok, "interpreter_ok": interpreter_ok,
        "sources": sources, "total": len(rows), "matched": matched,
        "mismatch_ids": [row["id"] for row in rows if not row["match"]],
    }, ensure_ascii=False, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
