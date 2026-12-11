#!/bin/bash
# 构建.sh —— 编译 qq-protocol 并把产物放到源码层外面（源码/产物分离）
#
# 用法：
#   ./构建.sh          # 编 release + 拷到 ../qq-protocol
#   ./构建.sh --debug  # 编 debug + 拷到 ../qq-protocol（调试用）
#
# 产物最终位置：协议/qq-protocol（源码层外面，不套 debug/release 娃）
# cargo 缓存留在 .build/（可删，重新编就是）
set -eu
cd "$(dirname "$0")"          # 源码层/

# 用英文变量名 —— bash 中文变量名在此环境有解析问题（同 自动上传.sh 的教训）
MODE="release"
if [ "${1:-}" = "--debug" ]; then
  MODE="debug"
fi

echo "cargo build --${MODE} …"
if [ "$MODE" = "release" ]; then
  cargo build --release
  SRC=".build/release/qq-protocol"
else
  cargo build
  SRC=".build/debug/qq-protocol"
fi

# 产物拷到源码层外面（协议/qq-protocol）
DST="../qq-protocol"
cp -f "$SRC" "$DST"
chmod +x "$DST"
echo "OK 产物 -> $DST ($(stat -c%s "$DST") 字节)"
