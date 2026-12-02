#!/bin/sh
# 打包.sh —— 只打「通用部分」，本机特有的东西一律不进包
#
# 两类内容：
#   通用/  平台无关，换任何机器都照用（帧协议、编解码框架、OneBot 服务骨架、
#          巡检/体检工具、构建与自测脚本、文档）
#   宿主层不进包：与目标程序版本、架构、系统绑死，
#          到目标机器按《环境自建.md》的契约自建，本包不含任何现成实现
#
# 打包格式：**一律 zip**（不用 tar.gz）。这是「多平台通用包」，任何系统上双击就能
# 解开，tar.gz 还得另外找工具。用 python3 的 zipfile 生成，
# 不依赖部署机装没装 zip 命令。
#
# 明确不进包（到部署机现场生成）：
#   本机绑定.json        每台机器一份，由 构建/现场生成.py 生成
#   载荷层/ 里的二进制（注入器 / 锚点探针 / 联调台 / native/*.so）本机编译产物
#   数据/  备份/         账号数据，跟部署无关
set -eu
ROOT=$(cd "$(dirname "$0")" && pwd)   # 宿主层/
TOP=$(cd "$ROOT/.." && pwd)            # QQ根
STAMP=$(date +%Y%m%d_%H%M)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
PKG="$TOP/载荷层/通用包_$STAMP.zip"    # 产物路径：成品直接在 载荷层/ 下

mkdir -p "$TMP/通用/编解码" "$TMP/通用/构建/include/node"
GEN="$TOP/协议层"      # 这个软件自己的协议知识（编解码/服务/接口/接口目录）
INJ="$TOP/宿主层"      # 构建/自测这些工具脚本（也是跨平台的，跟着包走）
ONEBOT="$(cd "$TOP/../.." && pwd)/机器人接口/OneBot"   # 对机器人那一侧，跨软件

# ---------------- OneBot 侧（帧/通道/HTTP/投递/层路径/日志） ----------------
for f in 层路径.py 日志控制.py 服务端.py; do
  cp "$ONEBOT/$f" "$TMP/通用/"
done

# ---------------- 协议层（这个软件自己的知识：编解码、服务、接口、接口目录） ----------------
for f in 协议端.py 接口目录.json 请求表.json 动作映射.json; do
  cp "$GEN/$f" "$TMP/通用/"
done
cp -R "$GEN/编解码/." "$TMP/通用/编解码/"
mkdir -p "$TMP/通用/服务" "$TMP/通用/接口"
cp -R "$GEN/服务/." "$TMP/通用/服务/"
cp -R "$GEN/接口/." "$TMP/通用/接口/"
# 面板不进包：面板配置里是本机账号列表，天然带机器痕迹

# ---------------- 宿主层的工具脚本（构建/自测/打包） ----------------
mkdir -p "$TMP/通用/构建/include/node"
for f in "$INJ"/构建/*.py "$INJ"/构建/*.mjs; do
  [ -e "$f" ] && cp "$f" "$TMP/通用/构建/"
done
for f in "$INJ"/构建/include/node/*.h; do [ -e "$f" ] && cp "$f" "$TMP/通用/构建/include/node/"; done
for f in 自测.sh 构建.sh 打包.sh 环境自建.md 跨平台.md 架构说明.md ABI契约.md 通用包.md; do
  [ -e "$INJ/$f" ] && cp "$INJ/$f" "$TMP/通用/"
  [ -e "$GEN/$f" ] && cp "$GEN/$f" "$TMP/通用/"
done
find "$TMP/通用" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true

# 平台实现（载荷/ 节点/）不进包：换机器要按 环境自建.md 重写，留着只是给自己看的

# ---------------- 通用性体检 ----------------
# 协议层里一旦出现真账号、家目录绝对路径，说明它其实不通用，直接拦下。
BAD=$(grep -RInI -e "100000001" -e "/home/" "$TMP/通用" 2>/dev/null \
        | grep -v "/打包.sh:" || true)   # 跳过本文件自己的检查模式
if [ -n "$BAD" ]; then
  echo "[打包] ✗ 协议层里有本机痕迹，先清掉再打包：" >&2
  echo "$BAD" >&2
  exit 4
fi
# /opt/apps 这种「常见安装路径候选」可以留，只提示
HINT=$(grep -RInI "/opt/apps" "$TMP/通用" 2>/dev/null | head -3 || true)
[ -n "$HINT" ] && echo "[打包] 提示：协议层有本机安装路径候选（作为探测默认值可接受）：
$HINT"

# ---------------- 使用说明 ----------------
cat > "$TMP/说明.txt" <<EOF
协议载荷层 · 通用包   $STAMP

这个包只装「换机器也照用」的部分，不含任何一台机器特有的东西。

通用/                    平台无关，直接可用
  协议端.py              OneBot 11 服务骨架：帧协议 / HTTP / 事件投递 / 状态类动作
                         纯状态动作内置；其余动作读 接口目录.json + 本机绑定.json
  接口目录.json          ★通用接口目录：动作走哪条通路、服务/方法/trpc 命令叫什么。
                         这些名字跨平台一致（同一份 C++ 源码），所以进包；
                         各接口的地址与可用性由 本机绑定.json（现场生成，不带）给
  编解码/                任意 protobuf ↔ 字段树（与平台无关）
  服务/                  一个 OIDB 服务一个文件（群管 / 群文件 / 闪传 / 媒体上传 / 网页凭据）
  接口/                  一个域一个动作文件（群管 / 群文件 / 媒体 / 好友 / 查询 / 账号…）
  构建/*.py              自测、对拍、降级测试、样本先验、现场生成
  构建.sh 自测.sh 打包.sh 构建脚本（构建.sh 带目标机拦截，非 Linux x86_64 会明确报错）
  *.md                   架构说明 / ABI 契约 / 通用包 / 环境自建

环境自建.md             宿主层要满足什么契约（六个导出 / 帧协议 / 收包 packet 布局）：
                         跟桌面能力.py 一样，说清「这层该提供什么」，实现按机器来。
                         注入、锚点、收包钩本包一概不带。

到新机器的顺序（详见 通用包.md 第三节）：
  1. python3 构建/样本先验.py <QQ目录>/resources/app/wrapper.node
  2. 看 通用包.md 第四节，补 8 个原语与格式解析（接口不许改）
  3. ./构建.sh && ./自测.sh      # 先按 环境自建.md 把宿主层建出来
  4. python3 构建/现场生成.py      # 生成本机专属的 本机绑定.json（逐条核对目录在本机在不在）
  5. 截活 session / 接编解码（这条路还没通，别假装通了）
EOF

# 打成 **zip**（不是 tar.gz）：任何系统双击就能解开，是"多平台通用包"该有的样子。
# 用 python3 的 zipfile 而不是 zip 命令 —— 部署机上不一定装了 zip，python3 是一定有的。
python3 - "$TMP" "$PKG" <<'PYZIP'
import os, sys, zipfile

根, 出 = sys.argv[1], sys.argv[2]
os.makedirs(os.path.dirname(出), exist_ok=True)
件数 = 0
with zipfile.ZipFile(出, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for 目录, _子, 文件们 in os.walk(根):
        for 名 in sorted(文件们):
            全 = os.path.join(目录, 名)
            相对 = os.path.relpath(全, 根).replace(os.sep, "/")
            z.write(全, 相对)
            件数 += 1
    # 顶层目录也留个条目，Windows 里解压出来结构更清爽
    for 顶 in ("通用",):
        顶层 = os.path.join(根, 顶)
        if os.path.isdir(顶层):
            z.writestr(顶 + "/", b"")
print("[打包] zip 里 %d 个文件" % 件数)
PYZIP

# ---------------- 解包自检：防「漏文件」 ----------------
# 漏文件是最难看的错：包里少一个 .py，部署机上连 import 都过不去，
# 而要等到那边有人解包跑了才发现。所以打完立刻解回临时目录，把包内所有 py 的
# 顶层 import 逐个核对一遍：本该在包里的（同目录 .py 或子目录）必须在，第三方不在不算错。
python3 - "$PKG" <<'PYCHK'
import ast, os, sys, tempfile, zipfile

包 = sys.argv[1]
临时 = tempfile.mkdtemp()
zipfile.ZipFile(包).extractall(临时)
根 = os.path.join(临时, "通用")
第三方 = {"PIL", "pilk", "requests", "cryptography", "ruamel", "yaml"}   # 部署机上装，不算漏
缺 = []
件数 = 0
for 目录, _子, 文件们 in os.walk(根):
    for 名 in sorted(文件们):
        if not 名.endswith(".py"):
            continue
        件数 += 1
        路 = os.path.join(目录, 名)
        try:
            树 = ast.parse(open(路, encoding="utf-8").read())
        except SyntaxError as e:
            缺.append((路, "语法错误 %s" % e))
            continue
        for n in 树.body:
            if isinstance(n, ast.Import):
                模块们 = [a.name.split(".")[0] for a in n.names]
            elif isinstance(n, ast.ImportFrom) and not n.level and n.module:
                模块们 = [n.module.split(".")[0]]
            else:
                continue
            for m in 模块们:
                if m in sys.stdlib_module_names or m in 第三方:
                    continue
                if not (os.path.exists(os.path.join(根, m + ".py"))
                        or os.path.isdir(os.path.join(根, m))):
                    缺.append((路, "包内缺模块 " + m))
if 缺:
    print("[打包] ✗ 解包自检没过 —— 包里少了东西：", file=sys.stderr)
    for 路, 因 in 缺[:12]:
        print("    %s ← %s" % (因, os.path.relpath(路, 根)), file=sys.stderr)
    sys.exit(5)
print("[打包] 解包自检通过：%d 个 .py，import 全部能落到包里" % 件数)
PYCHK
BADCHK=$?
[ "$BADCHK" != "0" ] && { echo "[打包] 已生成的包不可用，删掉：$PKG" >&2; rm -f "$PKG"; exit 5; }

echo "[打包] -> $PKG  ($(du -h "$PKG" | cut -f1))"
echo "[打包] 通用 $(find "$TMP/通用" -type f | wc -l) 个文件（宿主层不带，按 环境自建.md 现场建）"
echo "[打包] 未打入：本机绑定.json（现场生成）、载荷/ 节点/（环境自建）、本机编译产物、日志、数据/"
