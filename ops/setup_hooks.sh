#!/bin/sh
# 一键安装本仓的 git 钩子（core.hooksPath → .githooks）。
#
# 为什么需要这一步：`.git/hooks` **不入版本库**，写好也只在当前克隆里生效。
# 标准做法是把钩子放进仓内 `.githooks/`，再用 core.hooksPath 指过去。
# 代价是每个新克隆要跑一次——所以放在这里，README 里也写明。
#
# 用法：
#   sh ops/setup_hooks.sh          # 安装
#   sh ops/setup_hooks.sh --check  # 只看当前状态
#   sh ops/setup_hooks.sh --remove # 取消（回到 git 默认 .git/hooks）
#
# 幂等：重复跑没有副作用。

set -u

ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || {
  echo "setup_hooks: 不在 git 仓里" >&2
  exit 1
}
cd "$ROOT" || exit 1

DIR=".githooks"

case "${1:-}" in
  --check)
    cur=$(git config --get core.hooksPath || true)
    if [ "$cur" = "$DIR" ]; then
      echo "hooks 已安装：core.hooksPath = $DIR"
    elif [ -z "$cur" ]; then
      echo "hooks 未安装：core.hooksPath 未设置（用默认 .git/hooks）"
      echo "  安装：sh ops/setup_hooks.sh"
    else
      echo "hooks 指向别处：core.hooksPath = $cur（可能是 husky 之类的工具）"
    fi
    ;;
  --remove)
    git config --unset core.hooksPath 2>/dev/null || true
    echo "已取消：core.hooksPath 恢复默认"
    ;;
  "")
    [ -d "$DIR" ] || { echo "setup_hooks: 缺 $DIR 目录" >&2; exit 1; }
    # 可执行位：Windows 克隆常丢，git 会静默跳过没有执行位的 hook。
    chmod +x "$DIR"/* 2>/dev/null || true
    git config core.hooksPath "$DIR"
    echo "已安装：core.hooksPath = $DIR"
    echo "  生效的钩子：$(ls "$DIR" | tr '\n' ' ')"
    ;;
  *)
    echo "用法：sh ops/setup_hooks.sh [--check|--remove]" >&2
    exit 2
    ;;
esac
