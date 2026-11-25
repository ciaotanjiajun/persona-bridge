#!/bin/sh
# 协议原生 全量自测：不需要 QQ 登录态，不碰现役服务
set -u
cd "$(dirname "$0")" || exit 1
TOP=$(cd .. && pwd)
FAIL=0

echo "========== 1/4 构建 =========="
./构建.sh || FAIL=1

echo
echo "========== 2/4 锚点发现（真 wrapper.node）=========="
"$TOP/载荷层/产物/锚点探针" || FAIL=1

echo
echo "========== 3/4 版本漂移（模拟改名 + 打坏）=========="
python3 构建/降级测试.py || FAIL=1

echo
echo "========== 4/4 编解码对拍 + 协议端接口 =========="
python3 构建/编解码对拍.py || FAIL=1
python3 构建/协议端自测.py || FAIL=1

echo
if [ "$FAIL" = 0 ]; then echo "全部通过"; else echo "有失败项"; fi
exit $FAIL
