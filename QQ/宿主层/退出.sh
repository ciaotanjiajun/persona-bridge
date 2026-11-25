#!/bin/sh
# 退出.sh | 把一个账号的 QQ 退干净 | 换号、重登、注入前清场都用它
#
# 为什么非要有这个脚本：QQ 是单实例 + 同一份配置根只能有一个号。
# 旧进程还在，哪怕是没载荷的野进程，新进程要么直接被它顶掉，
# 要么停在登录页反复提示 | 人看到的就是"旧的不退，新的怎么登同一个号"
# 所以顺序永远是：先退干净 → 再打开 | QQ 由人自己打开
# 但换号/重登之前必须先用这里退干净，否则新窗口登不上同一个号。
#
# 用法：
#   ./退出.sh 标签或uin           正常退 | SIGTERM，等它自己注销，超时才强杀
#   ./退出.sh 标签 --清登录        退之前先让 QQ 忘掉本机记住的密码和账号
#                                 下次是干净登录页 | 不会卡在灰掉的账号上
#   ./退出.sh 标签 --等 20         自定义等待秒数 | 默认 8
#   ./退出.sh --全部              所有账号全退
#
# 退出做四件事 | 缺一件就可能"看着退了其实没退"
#   1 找进程：按这个账号的 QQ 配置根认人 | XDG_CONFIG_HOME
#             不按名字认 | 同一个 /usr/bin/qq 可能同时跑着两个号
#   2 清登录：进程还活着时才有机会调 loginService.resetLoginInfo
#             死了就只能删文件 | 容易把聊天库弄坏 | 所以放在杀之前
#   3 发信号：SIGTERM 主进程 | QQ 会向服务端注销 | 只杀主进程，子进程跟着走
#             等不到才 SIGKILL。
#   4 复核：还活着就报错退出 1 | 别让上层以为退干净了
#
# 注意：/bin/sh 是 dash，函数名/变量名只能是 ASCII(中文名会报 Bad function name)，
# 所以这里一律 ASCII，中文只出现在回显和注释里。
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
ACCROOT="$(cd "$HERE/.." && pwd)/账号"

usage() {
  sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
}

# ---- 从 账号信息.yaml 读一个平铺键(不引 yaml 依赖，格式是我们自己定的)
rdkey() {  # rdkey <文件> <键>
  [ -f "$1" ] || return 1
  sed -n "s/^$2:[[:space:]]*//p" "$1" | head -1 | sed "s/^['\"]//; s/['\"]$//"
}

expand() {  # 展开 ~ 开头
  case "$1" in
    "~/"*) printf '%s\n' "$HOME/${1#\~/}" ;;
    *)     printf '%s\n' "$1" ;;
  esac
}

locate() {  # locate <标签|uin> -> 输出账号目录
  d=$(ls -d "$ACCROOT/$1" 2>/dev/null | head -1)
  if [ -n "$d" ] && [ -f "$d/账号信息.yaml" ]; then
    printf '%s\n' "$d"
    return 0
  fi
  for f in "$ACCROOT"/*/账号信息.yaml; do
    [ -f "$f" ] || continue
    [ "$(rdkey "$f" uin)" = "$1" ] && { dirname "$f"; return 0; }
  done
  return 1
}

# ---- 1. 找进程：所有 XDG_CONFIG_HOME 等于这个配置根的 QQ 主进程
findprocs() {  # findprocs <QQ配置根>
  root=$(readlink -f "$1" 2>/dev/null || printf '%s' "$1")
  for p in /proc/[0-9]*; do
    pid=${p#/proc/}
    [ "$pid" = "$$" ] && continue
    [ -r "$p/environ" ] || continue
    cmd=$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null) || continue
    case "$cmd" in *--type=*) continue ;; esac        # 子进程不要
    # 只认 QQ 本身：看 argv[0] 的文件名，别用(整条命令行里有 qq)这种松匹配
    # ——chrome_crashpad_handler 的路径带 qq.com，会被误伤。
    exe=${cmd%% *}
    case "${exe##*/}" in qq*) ;; *) continue ;; esac
    cfg=$(tr '\0' '\n' < "$p/environ" 2>/dev/null | sed -n 's/^XDG_CONFIG_HOME=//p' | head -1)
    [ -n "$cfg" ] || cfg="$HOME/.config"              # 没设就是默认
    cfg=$(readlink -f "$cfg" 2>/dev/null || printf '%s' "$cfg")
    [ "$cfg" = "$root" ] && printf '%s\n' "$pid"
  done
}

# ---- 2. 清登录：让还活着的 QQ 忘掉本机记住的账号
forget() {  # forget <运行时目录>
  rt=$1
  [ -d "$rt" ] || return 0
  [ -f "$HERE/构建/实验.py" ] || return 0
  echo "[退出] 让 QQ 忘掉本机记住的登录信息…"
  # resetLoginInfo 必须带**一个参数**(回调)，空参调用 QQ 内部断言 arg==1 直接抛：
  #   assertion (argc == 1) failed: NodeIKernelLoginService::resetLoginInfo needs 1 arguments
  python3 "$HERE/构建/实验.py" --目录 "$rt" --超时 6 -e '
    try {
      E.NodeIKernelLoginService.get().resetLoginInfo(function (r) { log("resetLoginInfo 回调 " + JSON.stringify(r)); });
      return "resetLoginInfo 已调用(清掉本机记住的账号/密码)";
    } catch (e) { return "resetLoginInfo 失败：" + e; }
  ' 2>/dev/null | tail -2
}

logout_one() {  # logout_one <账号目录> <是否清登录 0/1>
  d=$1; wantforget=$2
  f="$d/账号信息.yaml"
  tag=$(rdkey "$f" 标签); [ -n "$tag" ] || tag=$(basename "$d")
  cfg=$(expand "$(rdkey "$f" QQ配置)"); [ -n "$cfg" ] || cfg="$HOME/.config"
  rt=$(expand "$(rdkey "$f" 运行时)"); [ -n "$rt" ] || rt="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/qqprobe-$tag"

  echo "[退出] 账号 $tag  配置根 $cfg"
  pids=$(findprocs "$cfg")
  if [ -z "$pids" ]; then
    echo "[退出] 没有在跑的 QQ 属于这个配置根，已经是退干净的状态 ✅"
  else
    echo "[退出] 在跑的主进程：$(echo $pids)"
    [ "$wantforget" = "1" ] && forget "$rt"
    for pid in $pids; do kill -TERM "$pid" 2>/dev/null && echo "[退出]   SIGTERM $pid"; done
    n=0
    while [ "$n" -lt "$WAIT" ]; do
      sleep 1; n=$((n + 1))
      left=$(findprocs "$cfg")
      [ -z "$left" ] && break
    done
    if [ -n "$left" ]; then
      echo "[退出] $WAIT 秒还没走，强杀：$(echo $left)"
      for pid in $left; do kill -KILL "$pid" 2>/dev/null; done
      sleep 2
    fi
    left=$(findprocs "$cfg")
    if [ -n "$left" ]; then
      echo "[退出] ❌ 还有进程没退掉：$(echo $left)" >&2
      return 1
    fi
    echo "[退出] 已退出 ✅ | 本地锁随进程释放"
  fi
  if [ -d "$rt" ]; then
    dead=$(find "$rt" -maxdepth 1 -name 'mojo.*.sock' 2>/dev/null | wc -l)
    [ "$dead" -gt 0 ] && echo "[退出] 提示：$rt 里还留着 $dead 个旧 socket | 下次载荷起来会重建"
  fi
  return 0
}

# ---- 参数解析
TAG=""; WAIT=8; CLEAR=0; ALL=0
while [ $# -gt 0 ]; do
  case "$1" in
    --清登录) CLEAR=1; shift ;;
    --全部)   ALL=1; shift ;;
    --等)     WAIT=$2; shift 2 ;;
    -h|--help|"") usage ;;
    *)        TAG=$1; shift ;;
  esac
done

if [ "$ALL" = "1" ] && [ -z "$TAG" ]; then
  fail=0
  for d in "$ACCROOT"/*/; do
    [ -f "$d/账号信息.yaml" ] || continue
    logout_one "${d%/}" "$CLEAR" || fail=1
  done
  exit $fail
fi

[ -n "$TAG" ] || usage
DIR=$(locate "$TAG") || { echo "[退出] 找不到账号 | $TAG | 看 账号/账号索引.yaml" >&2; exit 2; }
logout_one "$DIR" "$CLEAR"
