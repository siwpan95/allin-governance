#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据的**副作用面**：静态扫描得出，不靠手写（② 能力级 effect 标签）。

## 为什么需要它（2026-12-01）

`registry.json` 已经为每条判据声明了 `requires`（`python>=3.9` / `git` /
`network-optional`）与 `context`（如 `push`）。但**没有一处能回答**：

> 这条判据能不能放进 pre-commit？它会不会联网？它会不会改工作树？

「能不能」目前靠人记。人记的东西会漂：一条判据从只读改成顺手写个缓存文件，
没有任何检查会红，而 pre-commit 的时间与副作用预算就这么悄悄破了。

## 为什么是静态扫描，不是声明

DSH 插件市场的权限标签（读/写文件、联网、执行命令）就是**静态扫描**得出的。
手写标签的正解顺序是反的：先扫，再让人**复核**；而不是先写，再让扫去凑。
本模块只做「扫」，判断留给声明与判据（`check_gate_effects.py` 双向比对）。

## 判据（两条，宁少勿滥）

| 面 | 认什么 | 为什么只认这些 |
| --- | --- | --- |
| `net` | 导入 `urllib/http/socket/ssl/smtplib/ftplib/requests/httpx/aiohttp` | 联网必过这些入口；`network-optional` 这类声明是**元数据**，不是证据 |
| `write` | `Path.write_*/touch/mkdir/unlink/rmdir`、`open(...,"w"/"a"/"x"/"+")`、`shutil.copy*/move/rmtree`、`os.remove/unlink/rename/replace/makedirs` | 改工作树就这么几种写法 |

**为什么没有 `exec`**：实测 20 条判据里 18 条都会 spawn 子进程（`govlib.run_git`），
这个标签**不具区分度**，也不约束「能不能进 pre-commit」（git 是离线可用的）。
标签的价值在于「据此做决定」，加一个不改变任何决定的标签只是噪音。

**已知的保守误报**（实测踩到，2026-12-01）：`.replace()` 在字符串上是纯函数，
和 `Path.replace()` 同名。所以**不从方法名认 `replace/rename`**，只从 `os.*` 认；
`str.replace` 因此不会误报。反过来，判据的 `--selfcheck` 夹具里若真的建临时仓，
它会被如实标成 `write` —— 那是**保守正确**（代码路径存在），由声明里的 `note` 说明。

**不做的事**：不推断业务语义、不解析动态拼接的模块名、不扫描数据文件。
扫不到就报 `parse: false` 而不是猜「大概没有」——这与「SKIPPED 不算 pass」同源。
"""
from __future__ import annotations

import ast
from pathlib import Path

NET_MODULES = frozenset({
    "urllib.request", "urllib3", "http.client", "socket", "ssl", "ftplib",
    "smtplib", "requests", "httpx", "aiohttp", "websockets",
})
#: 看着像联网、其实是纯计算的模块（实测踩到）：`urllib.parse` 只做字符串解析，
#: `urllib.error` 只是异常类型。按根名 `urllib` 判会把凭据门禁 g03 误标成联网。
NET_LOOKALIKES = frozenset({"urllib.parse", "urllib.error", "http.client.responses"})


def _is_net_module(module: str) -> bool:
    """模块名是否**真的**意味着联网：要点分前缀，且排除同名不同事的纯计算模块。"""
    if not module:
        return False
    if any(module == x or module.startswith(x + ".") for x in NET_LOOKALIKES):
        return False
    return any(module == m or module.startswith(m + ".") for m in NET_MODULES)
WRITE_METHODS = frozenset({
    "write_text", "write_bytes", "touch", "mkdir", "unlink", "rmdir",
})
WRITE_SHUTIL = frozenset({"copy", "copy2", "copyfile", "copytree", "move", "rmtree"})
WRITE_OS = frozenset({"remove", "unlink", "rename", "replace", "makedirs", "mkdir", "rmdir"})


def _dotted(node: ast.AST) -> str:
    """`a.b.c` 形式的属性链 → "a.b.c"；其它返回空串。"""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


#: 这些函数名里出现写盘，算「自检夹具」而非「改工作树」。
#: 依据：本套件的自检约定是注入坏样本到临时沙箱（`--selfcheck`），
#: 它必须能写临时目录，否则自检没法造现场。
SANDBOX_MARKERS = ("selfcheck", "fixture", "case", "sandbox", "test_")


def _parent_map(tree: ast.AST) -> dict[int, ast.AST]:
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    return parents


def _enclosing_function(node: ast.AST, parents: dict[int, ast.AST]) -> str:
    cur = parents.get(id(node))
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur.name
        cur = parents.get(id(cur))
    return ""


def _func_node(node: ast.AST, parents: dict[int, ast.AST]) -> ast.AST | None:
    cur = parents.get(id(node))
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur
        cur = parents.get(id(cur))
    return None


def _uses_tempdir(func: ast.AST | None) -> bool:
    """函数体里建过临时目录 → 其中的写盘算沙箱（实测 g15 的 `alias_capable` 就是这种）。

    依据：往 `tempfile.mkdtemp()` 底下写，改不到被判仓的工作树。
    这比「按函数名猜」可靠：名字叫什么都行，证据是它自己建了临时目录。
    """
    if func is None:
        return False
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and _dotted(node.func).startswith("tempfile."):
            return True
    return False


def _open_mode_is_write(call: ast.Call) -> bool:
    """`open(p, "w")` / `open(p, mode="a")` —— 只看字面量，拼接的一律不算（不猜）。"""
    mode = ""
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
        mode = str(call.args[1].value)
    for kw in call.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            mode = str(kw.value.value)
    return any(ch in mode for ch in ("w", "a", "x", "+"))


def scan_source(text: str) -> dict:
    """扫一段源码，返回 `{net, write, write_in_selfcheck, hits[], parse}`。

    两个标志的区别是**要害**：

    * `write` 为真 = 有写盘，且至少一处**不在**自检/夹具函数里 → 可能改被判仓的工作树；
    * `write_in_selfcheck` 为真 = 写盘只发生在 `selfcheck / fixture / case / sandbox` 这类函数里
      → 它只是造临时现场，**不改被测对象**（这是判据自检的正常姿势）。

    实测（2026-12-01）：20 条判据里有 9 条命中写盘，而它们的写盘**全部**只在自检夹具中；
    把两者混成一个标志会让「判据有没有改工作树」这个问题永远答不了。

    `parse` 为 False 表示源码读不懂（语法错/版本差异）——这时两个旗标都是 False，
    但调用方要看 `parse` 才知道「没扫到」与「扫不了」的区别。
    """
    hits: list[str] = []
    flags = {"net": False, "write": False, "write_in_selfcheck": False}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {**flags, "hits": [], "parse": False}

    parents = _parent_map(tree)
    for node in ast.walk(tree):
        # 导入：联网入口要点分前缀判，`urllib.parse` 之类纯计算模块不算
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_net_module(alias.name):
                    flags["net"] = True
                    hits.append(f"net:import {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if _is_net_module(node.module):
                flags["net"] = True
                hits.append(f"net:from {node.module}")
        # 调用
        elif isinstance(node, ast.Call):
            name = _dotted(node.func)
            last = name.split(".")[-1]
            kind = ""
            if name == "open" and _open_mode_is_write(node):
                kind = "open(mode=w/a/x/+)"
            elif name.startswith("shutil.") and last in WRITE_SHUTIL:
                kind = name
            elif name.startswith("os.") and last in WRITE_OS:
                kind = name
            elif last in WRITE_METHODS:
                # 这些方法名没有纯函数语义（write_text/touch/mkdir/unlink/rmdir），
                # 所以按方法名认是安全的；`replace`/`rename` 故意排除——它们在字符串上
                # 是纯函数，按名认会 16/20 误报（2026-12-01 实测）。
                kind = f".{last}"
            if not kind:
                continue
            where = _enclosing_function(node, parents)
            sandbox = (any(mark in where for mark in SANDBOX_MARKERS)
                       or _uses_tempdir(_func_node(node, parents)))
            if sandbox:
                flags["write_in_selfcheck"] = True
                hits.append(f"write-selfcheck:{kind} @{where or '?'}")
            else:
                flags["write"] = True
                hits.append(f"write:{kind} @{where or '<module>'}")
    return {**flags, "hits": sorted(set(hits)), "parse": True}


def scan_dir(gates_dir: Path) -> dict[str, dict]:
    """扫一个 gates 目录，返回 `{模块名: 扫描结果}`（按文件名排序，结果稳定）。"""
    out: dict[str, dict] = {}
    for path in sorted(Path(gates_dir).glob("*.py")):
        if path.name.startswith("__"):
            continue
        out[path.stem] = scan_source(path.read_text(encoding="utf-8", errors="replace"))
    return out
