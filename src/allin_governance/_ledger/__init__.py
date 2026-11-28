"""月账草稿：把各机日报聚合成月账草稿（零第三方依赖）。

来源：`<WorkBuddy>/<会话>/.workbuddy/memory/YYYY-MM-DD.md`。
规则按 REC-077：
- 日期归属优先级：章节标题里的 YYYY-MM-DD > 文件名 > mtime（仅交叉校验，不归属）；
- 跨月补记：文件名月份 ≠ 归属月份 → 仍归入该月，标 `late_entry`；
- 时钟可疑：|mtime 本地日 − 归属日| > 1 → 标 `clock_suspect`；
- 分组键 `(date, host)`：同日多机并列，**不跨机去重**；同机同章节才归并；
- `day_count` 与 `host_day_count` 分开报，避免「跨机后工作量翻倍」。

只出草稿，不改任何事实源。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import re
from pathlib import Path

MEMORY_GLOB = "**/.workbuddy/memory/*.md"
DATE_IN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})")
DATE_IN_TITLE = re.compile(r"(\d{4}-\d{2}-\d{2})")
LEDGER_DATE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})", re.M)
REPO_PAT = re.compile(r"[A-Za-z]:[\\/]repos[\\/]([A-Za-z0-9_.-]+)")
COMMIT_PAT = re.compile(r"`([0-9a-f]{7,40})`")


def _sections(text: str, fallback_date: str) -> list[dict]:
    out: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            title = line[3:].strip()
            m = DATE_IN_TITLE.search(title[:12])
            cur = {"title": title, "points": [], "date": m.group(1) if m else fallback_date}
            out.append(cur)
        elif cur is not None and line.strip().startswith(("- ", "* ")):
            cur["points"].append(line.strip()[2:].strip())
    return out


def scan(source: Path, month: str, host: str, tz: str, clock_source: str) -> dict:
    files = [f for f in sorted(Path(source).glob(MEMORY_GLOB)) if f.name != "MEMORY.md"]
    groups: dict[tuple[str, str], list[dict]] = {}
    for f in files:
        name_month = DATE_IN_NAME.search(f.name)
        if not name_month:
            continue
        fallback = name_month.group(1)
        text = f.read_text(encoding="utf-8", errors="replace")
        mtime_day = _dt.date.fromtimestamp(f.stat().st_mtime).isoformat()
        for sec in _sections(text, fallback):
            occurred = sec["date"]
            if not occurred.startswith(month):
                continue                                   # 按归属日期归月，补记不漏
            point = (sec["points"] or [""])[0]
            entry = {
                "date": occurred, "host": host, "title": sec["title"], "point": point,
                "late_entry": fallback[:7] != occurred[:7],
                "cross_day": occurred != fallback,
                "clock_suspect": abs((_dt.date.fromisoformat(mtime_day)
                                      - _dt.date.fromisoformat(occurred)).days) > 1,
                "file": str(f), "digest": hashlib.sha1(
                    (sec["title"] + point).encode("utf-8")).hexdigest()[:12],
            }
            groups.setdefault((occurred, host), []).append(entry)

    days: list[dict] = []
    for (date, host), entries in sorted(groups.items()):
        # 同机合并按 (title, 首点) 归并，记 occurrences；不跨机
        merged: dict[tuple, dict] = {}
        for e in entries:
            key = (e["title"], e["point"][:80])
            if key in merged:
                merged[key]["occurrences"] += 1
                merged[key]["files"].append(e["file"])
                continue
            merged[key] = {"title": e["title"], "point": e["point"],
                           "occurrences": 1, "files": [e["file"]],
                           "late_entry": e["late_entry"], "cross_day": e["cross_day"],
                           "clock_suspect": e["clock_suspect"]}
        blob = "\n".join(s["point"] for s in merged.values())
        days.append({
            "date": date, "host": host, "sections": list(merged.values()),
            "repos": sorted(set(REPO_PAT.findall(blob))),
            "commits": sorted(h for h in COMMIT_PAT.findall(blob)
                              if any(c.isdigit() for c in h) and any(c.isalpha() for c in h)),
            "late_entries": sum(1 for s in merged.values() if s["late_entry"]),
            "clock_suspects": sum(1 for s in merged.values() if s["clock_suspect"]),
        })
    return {"month": month, "host": host, "tz": tz, "clock_source": clock_source,
            "source": str(source), "days": days}


def ledger_dates(ledger: Path) -> set[str]:
    if not ledger or not Path(ledger).is_file():
        return set()
    return set(LEDGER_DATE.findall(Path(ledger).read_text(encoding="utf-8", errors="replace")))


def render(data: dict, version: str = "") -> str:
    head = [
        "---",
        f"period: {data['month']}",
        f"generated_at: {_dt.datetime.now(_dt.timezone.utc).isoformat(timespec='seconds')}",
        f"tool: allin-governance {version}".rstrip(),
        f"tz: {data.get('tz', 'unknown')}",
        f"clock_source: {data.get('clock_source', 'unknown')}",
        f"host: {data.get('host', data.get('legacy_sources', {}).keys())}",
        f"day_count: {data.get('day_count', 0)}",
        f"entry_count: {data.get('entry_count', 0)}  # 章节数，不是工作日",
        "---",
        "",
        f"# 月账草稿 · {data['month']}",
        "",
    ]
    if data.get("legacy_sources"):
        head.append("> 来源：" + "；".join(f"`{h}`=`{p}`"
                                            for h, p in data["legacy_sources"].items()))
        head.append(f"> 覆盖 {data['day_count']} 天 · 单机月账（不做跨机合并）")
        head.append("")
    if data.get("ledger"):
        covered = data.get("covered", [])
        unbooked = data.get("unbooked", [])
        head += ["## 与现有月账的差", "", f"> 对照：`{data['ledger']}`",
                 f"> 已入账 {len(covered)} 天；有日报但未入账 **{len(unbooked)}** 天", ""]
        if unbooked:
            head += ["- 未入账日期：" + "、".join(unbooked), ""]
    head += ["## 逐日", ""]
    for d in data["days"]:
        hosts = d.get("hosts") or [d.get("host", "")]
        label = f"### {d['date']}" + (f"（{', '.join(hosts)}）" if len(hosts) > 1 else "")
        flags = []
        if d.get("late_entries"):
            flags.append(f"跨月补记 {d['late_entries']}")
        if d.get("clock_suspects"):
            flags.append(f"时钟可疑 {d['clock_suspects']}")
        if flags:
            label += " · " + "；".join(flags)
        head.append(label)
        for s in d["sections"]:
            prefix = f"[{s['host']}] " if s.get("host") and len(hosts) > 1 else ""
            head.append(f"- {prefix}**{s['title']}**：{s['point'][:160]}")
        if d.get("repos"):
            head.append("- 仓库：" + "、".join(f"`{r}`" for r in d["repos"]))
        if d.get("commits"):
            shown = "、".join(f"`{c}`" for c in d["commits"][:6])
            more = f" 等 {len(d['commits'])} 个" if len(d["commits"]) > 6 else ""
            head.append(f"- 提交：{shown}{more}")
        head.append("")
    head += ["## 待补（草稿不代替判断）", "",
             "- [ ] 阻塞与决策（日报通常只有结果，没有取舍）",
             "- [ ] 跨日任务归并（同一任务连续多天出现）",
             "- [ ] 与上月对比：完成 / 未完成 / 延期", ""]
    return "\n".join(head)


def draft(month: str, host: str, source: Path, out: Path, *, tz: str = "unknown",
          clock_source: str = "unknown", ledger: Path | None = None,
          version: str = "") -> dict:
    """单机月账草稿。**不接受多源**：月账按机器归属（allin 铁律 6）。"""
    data = scan(source, month, host, tz, clock_source)
    data["day_count"] = len({d["date"] for d in data["days"]})
    data["entry_count"] = sum(len(d["sections"]) for d in data["days"])
    data["late_entries"] = sum(d["late_entries"] for d in data["days"])
    data["clock_suspects"] = sum(d["clock_suspects"] for d in data["days"])
    data["commits"] = len({c for d in data["days"] for c in d["commits"]})
    data["repos"] = sorted({r for d in data["days"] for r in d["repos"]})
    data["legacy_sources"] = {host: str(source)}
    if ledger:
        covered = ledger_dates(ledger)
        data["ledger"] = str(ledger)
        data["covered"] = sorted(d for d in covered if d.startswith(month))
        data["unbooked"] = [d["date"] for d in data["days"] if d["date"] not in covered]
        # merge() 产出的是 hosts[]，scan() 是 host；统一成 hosts 供 render 用
        fixed = []
        for d in data["days"]:
            if "hosts" in d:
                fixed.append(d)
            else:
                fixed.append({"hosts": [d.get("host", "")],
                              **{k: v for k, v in d.items() if k != "host"}})
        data["days"] = fixed
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data, version) + "\n", encoding="utf-8")
    return data
