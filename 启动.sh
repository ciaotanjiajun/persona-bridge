#!/usr/bin/env bash
# 启动协议端（persona-bridge）。
#
#   ./启动.sh                    # 起 QQ 协议端（:3000）—— 最常用
#   ./启动.sh status             # 看现在跑没跑
#   ./启动.sh qq <uin>           # 起指定平台 + 账号
#   ./启动.sh bili <uid>
#   ./启动.sh dy  <uid>
#
# 平台：qq / bili（哔哩哔哩） / dy（抖音）
# 账号：QQ 号 / 平台 uid。不传就取 数据/账号/QQ/ 下第一个目录名。
#
# 用 systemctl --user 管（和现有 service 一致，开机自启也走 systemd）。
# 停：./停止.sh
set -euo pipefail

# 平台名 → systemd 单元前缀
unit_prefix() {
  case "$1" in
    qq|QQ)                 echo "persona-bridge-qq" ;;
    bili|哔哩|哔哩哔哩)     echo "persona-bridge-bili" ;;
    dy|抖音)               echo "persona-bridge-dy" ;;
    *) echo "不认识的平台：$1（用 qq / bili / dy）" >&2; exit 2 ;;
  esac
}

cmd="${1:-}"
if [ "$cmd" = "status" ]; then
  echo "===== persona-bridge 协议端状态 ====="
  systemctl --user list-units 'persona-bridge-*@*' --all --no-pager 2>/dev/null | grep -E "persona-bridge|UNIT" || true
  echo
  systemctl --user status persona-bridge-qq.service --no-pager 2>&1 | head -6 || true
  exit 0
fi

# 参数：./启动.sh [平台] [账号]，账号不传 → 数据/账号/QQ/ 下第一个目录
first_qq() {
  for d in "$HERE/数据/账号/QQ"/*/; do
    [ -d "$d" ] && basename "$d" && return 0
  done
  return 1
}
if [ $# -eq 0 ]; then
  platform="qq"; account="$(first_qq)" || { echo "数据/账号/QQ/ 下没有目录，没法起" >&2; exit 1; }
elif [ $# -eq 1 ]; then
  platform="$1"; account="$(first_qq)" || { echo "数据/账号/QQ/ 下没有目录，没法起" >&2; exit 1; }
else
  platform="$1"; account="$2"
fi

prefix="$(unit_prefix "$platform")"

# 都用 @模板单元（单元文件里只有一个 %i，不绑死任何号）
unit="${prefix}@${account}.service"

echo "启动 ${unit}（平台=${platform} 账号=${account}）…"
systemctl --user start "$unit"

# 等它起来（systemd 层面）
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if systemctl --user is-active --quiet "$unit"; then
    break
  fi
  sleep 0.5
done

if ! systemctl --user is-active --quiet "$unit"; then
  echo "⚠ ${unit} 没起来，看日志：" >&2
  systemctl --user status "$unit" --no-pager 2>&1 | head -15 >&2
  journalctl --user -u "$unit" -n 15 --no-pager >&2 || true
  exit 1
fi

echo "✅ ${unit} 已启动（systemd 层面）"
systemctl --user status "$unit" --no-pager 2>&1 | head -5

# 探测动作接口 :3000 —— 协议端要先等到「QQ 主进程被注入」才开 :3000，
# 所以 :3000 不通不代表脚本失败，只说明还在等 QQ。给用户说清楚。
# （QQ 协议端固定用 :3000，见 账号信息.yaml 的「端口: 3000」。）
port=3000
ready=0
for _ in 1 2 3 4 5 6; do
  if curl -s -m 2 -o /dev/null "http://127.0.0.1:${port}/" 2>/dev/null; then
    ready=1; break
  fi
  sleep 1
done

if [ "$ready" = "1" ]; then
  echo "✅ 动作接口 :${port} 已就绪，可以直接调了"
else
  echo "ℹ 动作接口 :${port} 还没开 —— 协议端在等「QQ 主进程被注入」。"
  echo "  （QQ 没跑起来/没注入载荷时它会一直等，连上才开 :${port}。"
  echo "   跑 QQ 并注入后，它会自己开好，不用再 start。）"
fi
exit 0
