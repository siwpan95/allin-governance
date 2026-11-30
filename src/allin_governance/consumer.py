"""消费仓边界：**本包只服务 allin**（单消费者，不是通用库）。

为什么要有这个模块（2026-11-29）：

提仓之后，包一旦被装到别处（别的仓的 venv、共享工具环境、全局 site-packages），
`repo_root()` 会从包的位置向上找 `.git`，于是**静默判另一个仓**——门禁不报错、
不崩溃，只是给出一个看起来正常的错误结论。这是门禁最坏的失败模式。

用户定的边界很明确：`allin-governance` 只服务 `allin`，装到别处**本身就是错误用法**。
所以这里不做「可移植」适配（那是把错误用法合法化），而是把它变成**立刻可读的 exit 2**：

    合法用法三种：
      1) 在 allin 仓根（或其子目录）里跑——从 cwd 向上找到含 docs/preset/tools/facts 的仓；
      2) 设 ALLIN_ROOT=<allin 仓根>；
      3) 显式 --root <allin 仓根>。

一个都找不到，就说明当前环境不是这套体系的一部分，直接说不干。

零依赖、无副作用（只读目录结构）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# 消费仓的特征目录，缺一不可。
# 2026-12-01：**移除 preset**。治理大脑（含 preset/allin）已于 2026-11-30 迁往 agent 仓，
# allin 不再有 preset/ 目录。原 PROBE 四元组会把"新 clone 的 allin"判成非仓根
# （宿主只因 git rm 留下的空目录侥幸通过，`git clean -fdx` 后即坏）。
PROBE = ("docs", "tools", "facts")
# 目录三元组不足以唯一识别 allin：govrule / agent 同样有 docs+tools+facts。
# 加一个**只有 allin 才有**的文件标记，避免把另外两个仓误判成消费仓根。
PROBE_FILES = ("facts/facts.json", "PORTFOLIO.md")
ENV_VAR = "ALLIN_ROOT"

_HINT = (
    "本包只服务 allin（单消费者），当前目录/环境不是它的一部分。\n"
    "  合法用法：① cd 到 allin 仓根（或其子目录）再跑；"
    f"② 设 {ENV_VAR}=<allin 仓根>；③ 显式给 --root <allin 仓根>。\n"
    "  装到别的仓的 venv 或共享工具环境属于错误用法——判据会判错树，而不是报错。"
)


class ConsumerRootError(RuntimeError):
    """当前环境里找不到消费仓根（或给了一个不是仓根的路径）。"""

    def __init__(self, message: str, *, detail: str = "") -> None:
        super().__init__(message + (f"\n  {detail}" if detail else "") + "\n" + _HINT)


def is_consumer_root(path: Path) -> bool:
    dirs_ok = all((path / m).is_dir() for m in PROBE)
    files_ok = any((path / f).is_file() for f in PROBE_FILES)
    return dirs_ok and files_ok


def _walk_up(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if is_consumer_root(candidate):
            return candidate
    return None


def resolve_root(
    explicit: str | os.PathLike[str] | None = None,
    *,
    cwd: Path | None = None,
    prefix: Path | None = None,
) -> Path:
    """返回消费仓根；解析不出来就抛 ConsumerRootError（绝不回落猜测）。

    顺序：显式 --root → ALLIN_ROOT → cwd 上溯 → venv 前缀上溯。
    最后一条只对「包装在消费仓自己的 .venv 里」这一种合法形态成立；
    它排在最后，是为了让 cwd 永远优先于安装位置——cwd 是人的意图，安装位置是环境的事实。
    """
    for label, value in (("--root", explicit), (ENV_VAR, os.environ.get(ENV_VAR))):
        if value is None or str(value).strip() == "":
            continue
        path = Path(str(value)).expanduser()
        if not path.is_dir():
            raise ConsumerRootError(f"{label} 不是目录：{value}")
        path = path.resolve()
        if not is_consumer_root(path):
            raise ConsumerRootError(
                f"{label} 不是 allin 仓根：{path}",
                detail="该目录缺少 " + " / ".join(PROBE) + " 之一。",
            )
        return path

    found = _walk_up((cwd or Path.cwd()).resolve())
    if found:
        return found

    found = _walk_up((prefix or Path(sys.prefix)).resolve())
    if found:
        return found

    raise ConsumerRootError("找不到 allin 仓根")
