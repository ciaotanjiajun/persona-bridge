#!/usr/bin/env bash
# 连接控制台 · 快捷入口（Linux / macOS）
# 逻辑全在 源码/控制台/脚本库/控制台入口.py：起服务 → 等端口 → 开浏览器。
# 这里只负责「找到 python」和「把参数原样递过去」，别在这儿加业务。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  if command -v python3 >/dev/null 2>&1; then PY=python3
  elif command -v python >/dev/null 2>&1; then PY=python
  else
    echo "找不到 python3（需要 3.8+）：装一个，或用 PYTHON=/path/to/python3 ./连接控制台.sh 指定" >&2
    exit 127
  fi
fi

exec "$PY" "$HERE/源码/控制台/脚本库/控制台入口.py" 连接 "$@"
