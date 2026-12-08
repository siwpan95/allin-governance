"""端口体检（`allin-governance ports check`）。

**为什么在这里而不在浏览器/控制台**：管理治理的能力必须聚拢在治理层。
此前 cordis-browser 的 console 插件 `port-health.mjs` 自己读 `ports.yaml` 并探活，
判断逻辑散落在展示层——2026-12-09 按全哥口径上提到本仓，同时删掉那份副本。

口径（与 allin 仓的事实源纪律一致）：
* 登记源只读 `docs/事实源/ports.yaml`（**唯一被手改的端口源**）；
  `platform/registry/ports.yaml` 是派生镜像，本命令不读它。
* 「登记未起」= 登记 status=active 但 loopback 连不上（默认 300ms 超时）。
* 「起了未登记」= 系统监听端口里有、登记表里没有（只报 TCP LISTENING）。
  非 Windows 平台跳过该项并明说，不猜。

退出码：0 = 无异常；1 = 有「登记未起」；2 = 用法/文件错误。
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

AUTH_REL = Path("docs") / "事实源" / "ports.yaml"
MIRROR_REL = Path("platform") / "registry" / "ports.yaml"

#: 这些是系统/开发常见端口，不属于本项目登记义务；报出来只会淹没真正的漏登。
IGNORED_LISTEN = {135, 139, 445, 5040, 7680, 49664, 49665, 49666, 49667, 49668, 49669}


def parse_ports_yaml(text: str) -> list[dict]:
    """解析 `ports:` 下的 block list（`- port:` 起项，缩进键值续项）。

    该文件是受控子集（每项 port/service/owner/status 四个标量），无需 YAML 库。
    """
    rows: list[dict] = []
    cur: dict | None = None
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            cur = {}
            rows.append(cur)
            stripped = stripped[2:]
        if cur is None:
            continue
        key, sep, val = stripped.partition(":")
        if not sep:
            continue
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key == "port":
            try:
                cur["port"] = int(val)
            except ValueError:
                continue
        elif key in ("service", "owner", "status"):
            cur[key] = val
    return [r for r in rows if r.get("port")]


def probe(port: int, timeout: float = 0.3) -> bool:
    """loopback TCP 连通性。连上即视为在跑（不读应用响应）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        try:
            return sock.connect_ex(("127.0.0.1", int(port))) == 0
        except OSError:
            return False


def listening_ports() -> tuple[set[int], str]:
    """当前 TCP LISTENING 端口。返回 (端口集, 不可用原因)。

    只支持 Windows（`netstat -ano`）；其它平台返回空集 + 原因，调用方必须原样报出。
    """
    if sys.platform != "win32":
        return set(), f"当前平台 {sys.platform} 未实现监听端口枚举（仅 Windows）"
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=20).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        return set(), f"netstat 调用失败：{exc}"
    ports: set[int] = set()
    for line in out.splitlines():
        if "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        local = parts[1]
        m = re.search(r":(\d+)$", local)
        if m:
            ports.add(int(m.group(1)))
    return ports, ""


def check(root: Path, *, timeout: float = 0.3, as_json: bool = False,
          include_system: bool = False) -> int:
    auth = root / AUTH_REL
    if not auth.is_file():
        print(f"[ports] 找不到登记源：{auth}", file=sys.stderr)
        print("[ports] 登记源只认 docs/事实源/ports.yaml（platform/registry 是派生镜像）",
              file=sys.stderr)
        return 2
    rows = parse_ports_yaml(auth.read_text(encoding="utf-8", errors="replace"))
    if not rows:
        print(f"[ports] 登记源里没解析到任何端口项：{auth}", file=sys.stderr)
        return 2

    active = [r for r in rows if r.get("status", "active") == "active"]
    results = []
    down = []
    for r in active:
        alive = probe(r["port"], timeout)
        results.append({"port": r["port"], "service": r.get("service", ""),
                        "status": r.get("status", "active"), "listening": alive})
        if not alive:
            down.append(r)

    listen, listen_why = listening_ports()
    registered = {r["port"] for r in rows}
    unregistered = sorted(
        p for p in listen
        if p not in registered and p not in IGNORED_LISTEN and p > 1024
    ) if listen else []

    report = {
        "ok": not down,
        "source": str(auth),
        "summary": {
            "registered": len(rows),
            "active": len(active),
            "down": len(down),
            "listening_registered": sum(1 for r in results if r["listening"]),
            "listening_unregistered": len(unregistered),
            "listening_scan": "ok" if listen else listen_why,
        },
        "down": [{"port": r["port"], "service": r.get("service", "")} for r in down],
        "unregistered": unregistered,
        "rows": results,
    }
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        s = report["summary"]
        print(f"登记 {s['registered']} 项（active {s['active']}）｜"
              f"在跑 {s['listening_registered']}｜未起 {s['down']}｜"
              f"起了未登记 {s['listening_unregistered']}")
        for r in down:
            print(f"  [未起] {r['port']:<6} {r.get('service', '')}")
        if unregistered and include_system:
            print("  [未登记] " + ", ".join(str(p) for p in unregistered))
        if not listen:
            print(f"  注：{listen_why}")
    return 0 if not down else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="allin-governance ports",
                                 description="端口体检：登记项探活 + 起了未登记检出")
    sub = ap.add_subparsers(dest="cmd")
    ck = sub.add_parser("check", help="探活登记端口（默认动作）")
    ck.add_argument("--root", default=".", help="allin 仓根（含 docs/事实源/ports.yaml）")
    ck.add_argument("--json", action="store_true")
    ck.add_argument("--timeout", type=float, default=0.3, help="单端口连接超时（秒）")
    ck.add_argument("--include-system", action="store_true",
                    help="文本输出里也列出「起了未登记」端口")
    args = ap.parse_args(argv)
    if args.cmd in (None, "check"):
        return check(Path(getattr(args, "root", ".")), timeout=getattr(args, "timeout", 0.3),
                     as_json=getattr(args, "json", False),
                     include_system=getattr(args, "include_system", False))
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
