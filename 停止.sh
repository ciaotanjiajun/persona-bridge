#!/usr/bin/env bash
# 停止协议端（persona-bridge）。
#
#   ./停止.sh                     # 停 QQ 协议端（喵呜 1508472365）—— 最常用
#   ./停止.sh qq 1508472365       # 停指定平台 + 账号
#   ./停止.sh bili 3747577092640393
#   ./停止.sh all                 # 停所有 persona-bridge 协议端
#
# 起：./启动.sh
set -euo pipefail

unit_prefix() {
  case "$1" in
    qq|QQ)                 echo "persona-bridge-qq" ;;
    bili|哔哩|哔哩哔哩)     echo "persona-bridge-bili" ;;
    dy|抖音)               echo "persona-bridge-dy" ;;
    *) echo "不认识的平台：$1（用 qq / bili / dy / all）" >&2; exit 2 ;;
  esac
}

cmd="${1:-}"

# ./停止.sh all —— 停所有跑着的 persona-bridge 协议端
if [ "$cmd" = "all" ]; then
  stopped=0
  for unit in $(systemctl --user list-units 'persona-bridge-*@*' --all --no-legend 2>/dev/null | awk '{print $1}'); do
    if systemctl --user is-active --quiet "$unit"; then
      echo "停 ${unit}…"
      systemctl --user stop "$unit"
      stopped=$((stopped+1))
    fi
  done
  # 无@固定单元也一起停
  if systemctl --user is-active --quiet persona-bridge-qq.service 2>/dev/null; then
    echo "停 persona-bridge-qq.service…"
    systemctl --user stop persona-bridge-qq.service
    stopped=$((stopped+1))
  fi
  echo "✅ 共停了 ${stopped} 个协议端"
  exit 0
fi

# 参数：./停止.sh [平台] [账号]，都不传 → QQ / 1508472365
if [ $# -eq 0 ]; then
  platform="qq"; account="1508472365"
elif [ $# -eq 1 ]; then
  platform="$1"; account="1508472365"
else
  platform="$1"; account="$2"
fi

prefix="$(unit_prefix "$platform")"

if [ "$platform" = "qq" ] && [ "$account" = "1508472365" ]; then
  unit="persona-bridge-qq.service"
else
  unit="${prefix}@${account}.service"
fi

echo "停止 ${unit}（平台=${platform} 账号=${account}）…"
if systemctl --user is-active --quiet "$unit"; then
  systemctl --user stop "$unit"
  echo "✅ ${unit} 已停止"
else
  echo "（${unit} 本来就没在跑）"
fi
