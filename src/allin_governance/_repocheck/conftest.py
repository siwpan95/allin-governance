"""让 `_repocheck` 的测试套件在包外也能按「裸脚本」跑通。

## 为什么需要它

`test_scanner.py` 是**老化的 vendored 套件**（从 repocheck 项目整目录迁入），
它用的是平铺导入：`import cli` / `import scanner` / `import report` / `from rulebase import ...`
——只有在 `_repocheck/` 位于 `sys.path` 时才对。

从仓根跑 `pytest src/allin_governance` 时，`sys.path` 上放的是 `src/allin_governance`，
于是 `import cli` 抓到的是**本包的 `cli.py`**，它一进门就执行 `from . import _stdio`
→ `ImportError: attempted relative import with no known parent package`。
表现是两条用例红，而**红的理由与被测行为毫无关系**——这比红本身更坏：
它会让人以为「preset 校验坏了」。

## 做法

把 `_repocheck/` **插到最前**，让这套平铺导入抓到自己那一份。不改测试文件本身：
它是 vendored 代码，改它等于让上游同步时多一处冲突。

## 为什么只在 conftest 模块级插一次不够（2026-12-01 实测）

`_repocheck/` 没有 `__init__.py`，pytest 的 prepend 导入模式会把它的**上一级**
`src/allin_governance` 插到 `sys.path[0]`（rootpath 规则），这件事发生在
**conftest 之后、收集测试模块时**。于是模块级的 `import report` / `import scanner`
能过（它们在收集前已可用），而函数体里的 `import cli` 会抓到
`allin_governance/cli.py` —— 一进门就 `from . import _stdio` 失败。

所以还要在**收集完成之后**（`pytest_collection_modifyitems`，此时 sys.path 已是终态）
再抢回一次位置；测试里的 `import cli` 都写在函数体内，时机赶得上。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)


def _front() -> None:
    if _HERE in sys.path:
        sys.path.remove(_HERE)
    sys.path.insert(0, _HERE)


_front()


def pytest_collection_modifyitems(session, config, items):  # noqa: ARG001
    """收集完再抢一次：pytest 会在收集期把上一级目录插到 sys.path[0]。"""
    _front()
