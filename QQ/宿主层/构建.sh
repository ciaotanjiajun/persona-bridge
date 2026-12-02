#!/bin/sh
# 构建自研协议载荷层
#   ./构建.sh           全部（.node + .so + 探针）
#   ./构建.sh 节点      只构建 .node 宿主
#   ./构建.sh 载荷      只构建 .so 载荷
#   ./构建.sh 注入器    只构建注入器（往已在运行的进程挂 .so）
#   ./构建.sh 探针      只构建锚点探针（体检工具）
set -eu

# 三层之后：本脚本在 宿主层/，载荷与产物在 载荷层/，QQ根在上一级
ROOT=$(cd "$(dirname "$0")" && pwd)          # 宿主层/
TOP=$(cd "$ROOT/.." && pwd)                    # QQ根
SRC="$TOP/载荷层"      # 载荷源码直接放 载荷层/ 下（不嵌「载荷/」）
OUTDIR="$TOP/载荷层"      # 成品直接放 载荷层/ 下（没有「产物/」这一层）
CC=${CC:-cc}
OUT="$OUTDIR/native"
INC="$ROOT/构建/include/node"
WHAT=${1:-all}

# ---- 目标机校验 ----------------------------------------------------------
# 编译成功 ≠ 能用。载荷层与目标程序的版本、架构、系统三者绑死，在没自举过的
# 机器上构建出来的二进制，看起来成功、实际用不了 —— 那比报错危险得多，拦一道。
# 判据不看这台机器是什么系统，只看它有没有自举过：本机绑定.json 由
# 构建/现场生成.py 生成，它在，说明原语与格式解析都已按本机验过。
# 确认已补齐、只想先试编一次：QH_SKIP_TARGET_CHECK=1 ./构建.sh
OS=$(uname -s 2>/dev/null || echo unknown)
ARCH=$(uname -m 2>/dev/null || echo unknown)
if [ "${QH_SKIP_TARGET_CHECK:-0}" != "1" ] && [ ! -f "$ROOT/本机绑定.json" ]; then
    cat >&2 <<EOF
[构建] 这台机器 $OS/$ARCH 还没自举过（缺 本机绑定.json），先别编。

  照 通用包.md 第三节的顺序走：
    1. python3 构建/样本先验.py <QQ目录>/resources/app/wrapper.node
       看 11 条锚点活了几个、注册函数在哪一侧；读不出来就先停下重估
    2. 按 通用包.md 第四节补齐缺的原语与格式解析（函数签名一个都不许改）
    3. python3 构建/现场生成.py    生成本机绑定.json，过了这步本检查就放行
    4. ./构建.sh && ./自测.sh

  只想先试编一次：QH_SKIP_TARGET_CHECK=1 ./构建.sh
EOF
    exit 3
fi

CFLAGS="-D_GNU_SOURCE -std=c11 -O2 -fPIC -fvisibility=hidden -Wall -Wextra -Wno-unused-parameter -I$INC"

# 宿主层（载荷/ 节点/）是「环境自建」的，通用包里不带 —— 先提示，别让人对着报错猜
if [ "$WHAT" != "探针" ] && [ ! -f "$SRC/入口.c" ]; then
  echo "[构建] 还没有宿主层源码（载荷/ 节点/）。" >&2
  echo "        这部分跟机器和 QQ 版本绑死，不进通用包，按 环境自建.md 现场建。" >&2
  echo "        现在能先做的：python3 构建/样本先验.py <QQ目录>/resources/app/wrapper.node" >&2
  exit 5
fi

mkdir -p "$OUT"

build_node() {
  echo "[构建] qqhook-linux-x64.node"
  # shellcheck disable=SC2086
  $CC $CFLAGS -shared -Wl,-z,now -o "$OUT/qqhook-linux-x64.node" "$ROOT/节点/addon.c"
  echo "  -> $(stat -c%s "$OUT/qqhook-linux-x64.node") 字节"
}

build_payload() {
  echo "[构建] libqqhook.so"
  # shellcheck disable=SC2086
  $CC $CFLAGS -shared -Wl,--no-undefined -Wl,-z,now -o "$OUT/libqqhook.so" \
      "$SRC/入口.c" "$SRC/管道.c" "$SRC/平台.c" "$SRC/锚点.c" \
      "$SRC/内核.c" "$SRC/挂钩.c" "$SRC/嗅探.c" "$SRC/桥接.c" \
      -ldl -lpthread
  echo "  -> $(stat -c%s "$OUT/libqqhook.so") 字节"
}

build_injector() {
  echo "[构建] 注入器（往已在运行的进程挂 .so）"
  # shellcheck disable=SC2086
  $CC $CFLAGS -o "$OUTDIR/注入器" "$ROOT/构建/注入器.c" -ldl
  echo "  -> $(stat -c%s "$OUTDIR/注入器") 字节"
}

build_probe() {
  echo "[构建] 锚点探针"
  # shellcheck disable=SC2086
  $CC $CFLAGS -DQH_ANCHOR_PROBE -I"$ROOT/载荷层" -o "$OUTDIR/锚点探针" "$SRC/锚点.c"
  echo "  -> $(stat -c%s "$OUTDIR/锚点探针") 字节"
}

build_bench() {
  echo "[构建] 联调台（自测 A 组用它连真载荷）"
  # shellcheck disable=SC2086
  $CC $CFLAGS -o "$OUTDIR/联调台" "$ROOT/构建/联调台.c" -ldl -lpthread
  echo "  -> $(stat -c%s "$OUTDIR/联调台") 字节"
}

case "$WHAT" in
  all)  build_node; build_payload; build_injector; build_probe; build_bench ;;
  节点) build_node ;;
  载荷) build_payload ;;
  探针) build_probe ;;
  注入器) build_injector ;;
  联调台) build_bench ;;
  *) echo "未知目标：$WHAT（可选：all / 节点 / 载荷 / 探针 / 注入器 / 联调台）" >&2; exit 2 ;;
esac

echo "[完成]"
