#!/bin/sh
# 启动.sh · 用「启动时就挂载荷」的方式打开 QQ（昨天一整天都稳的那条路）
# 事后注入（ptrace）在扫描发包入口时会撞到 2 个候选，挑错一个就是野指针，一发就崩。
# 启动时挂载荷，扫描发生在 QQ 初始化阶段，候选唯一 —— 这是昨天不崩的原因。
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)   # 宿主层/
TOP=$(cd "$HERE/.." && pwd)
SO="$TOP/载荷层/产物/native/libqqhook.so"
# 下面这个 uin 段只是示例：改成你自己那个号的 uin（注入器给每个号建的运行时目录就是 qqprobe-<uin>）
RT="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/qqprobe-${QQHOOK_UIN:-100000001}"
[ -f "$SO" ] || { echo "载荷不存在：$SO" >&2; exit 3; }
mkdir -p "$RT"
echo "[启动] 载荷 $SO"
echo "[启动] 运行时 $RT"
exec env LD_PRELOAD="$SO" QQHOOK_RUNTIME_DIR="$RT" DISPLAY="${DISPLAY:-:0}" /usr/bin/qq "$@"
