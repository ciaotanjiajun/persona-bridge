#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""字段提取 —— 从参照物的 `__write_*` 里机械还原 protobuf 字段表（tag → 名字）。

为什么要有：`编解码/schema.json` 那份是早期版本，只认「一字节 tag」，
结果 10001/10002 这种三位数字段（tag 是三字节 varint `8a f1 04`）全被跳过，
真到用时只能靠人肉数 tag，错一次就是几小时的排查（repeated packed / 非 packed 就是这么踩的）。

这个版本：
  · 把连续的 `buf[offset++] = <数字>;` **合并成一条 varint**，再取 (号 = v>>>3, 类型 = v&7)；
  · 字段名按 `const _fN = obj["名字"]` 的出现顺序对齐；
  · 只在函数体里找（到下一个 `function ` 为止），不会串到别的结构去。

用法：
    ./构建/字段提取.py                          # 全量导出到 编解码/schema.json
    ./构建/字段提取.py OidbUserInfoRequest      # 只看某几个结构
    ./构建/字段提取.py --查 openid              # 按关键字搜结构名
"""

import json
import os
import re
import sys

# 目录分了三层：构建/ 在 宿主层/ 下，ROOT 统一指「QQ根」（老脚本的假定）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
参照物 = os.environ.get("QH_REF_JS") or ""   # 参照物的 index.mjs 路径 · 用 QH_REF_JS 指定

函数头 = re.compile(r"^function __write_([A-Za-z0-9_$]+)\(obj, buf, offset, sizes\) \{", re.M)
字段行 = re.compile(r'const _f(\d+) = obj\["([^"]+)"\];')
数字行 = re.compile(r"^\s*buf\[offset\+\+\] = (\d+);$")


def _合并varint(字节们):
    值 = 0
    for i, b in enumerate(字节们):
        值 |= (b & 0x7F) << (7 * i)
        if not b & 0x80:
            return 值
    return None


def 提取(文本):
    """{结构名: [{"号":n, "类型":t, "名":名}, ...]}"""
    结果 = {}
    起点们 = [(m.start(), m.end(), m.group(1)) for m in 函数头.finditer(文本)]
    任意函数 = re.compile(r"^function ", re.M)
    for _, 体起, 名 in 起点们:
        # 体到**下一个任意顶层函数**为止，不是下一个 __write_：
        # 中间夹着一堆 protobuf_decode_* / encode_*，按 __write_ 切会把别人的字段卷进来
        下个 = 任意函数.search(文本, 体起)
        体 = 文本[体起:下个.start() if 下个 else len(文本)]
        字段名 = [n for _, n in 字段行.findall(体)]
        if not 字段名:
            continue
        组 = []
        连续 = []
        for 行 in 体.split("\n"):
            m = 数字行.match(行)
            if m:
                连续.append(int(m.group(1)))
                continue
            if 连续:
                组.append(连续)
                连续 = []
        if 连续:
            组.append(连续)
        tags = []
        for 字节们 in 组:
            值 = _合并varint(字节们)
            if 值 is None:
                continue
            tags.append(值)
        if len(tags) != len(字段名):
            # 对不上就整条丢掉：宁可少一张表，也不要给错字段号
            continue
        表 = []
        for 名字, tag in zip(字段名, tags):
            号, 类型 = tag >> 3, tag & 0x07
            if 号 <= 0 or 类型 not in (0, 1, 2, 5):
                break
            表.append({"号": 号, "类型": 类型, "名": 名字})
        else:
            旧 = 结果.get(名)
            if 旧 is None or len(表) > len(旧):
                结果[名] = 表
    return 结果


def 打印(名, 表):
    print("■ %s" % 名)
    for f in 表:
        print("    #%-6d %-16s wire=%d" % (f["号"], f["名"], f["类型"]))


def main():
    if not os.path.exists(参照物):
        print("[字段] 找不到参照物：%s" % 参照物)
        return 1
    文本 = open(参照物, encoding="utf-8", errors="ignore").read()
    结构 = 提取(文本)
    参数 = [a for a in sys.argv[1:] if not a.startswith("--")]

    if any(a == "--查" for a in sys.argv):
        词 = 参数[0] if 参数 else ""
        命中 = [k for k in 结构 if 词.lower() in k.lower()]
        print("[字段] 命中 %d 个：%s" % (len(命中), "，".join(命中[:40])))
        return 0

    if 参数:
        缺 = []
        for 名 in 参数:
            表 = 结构.get(名)
            if 表:
                打印(名, 表)
            else:
                缺.append(名)
        if 缺:
            print("没提到（可能字段数与 tag 数对不上，或者名字不叫这个）：%s" % "，".join(缺))
        return 0

    出 = os.path.join(ROOT, "协议层", "编解码", "schema.json")
    with open(出, "w", encoding="utf-8") as f:
        json.dump({"说明": "从参照物 __write_* 机械还原的 protobuf 字段表；"
                           "tag 由连续赋值合并成 varint，支持三位数字段",
                   "结构数": len(结构), "结构": 结构}, f, ensure_ascii=False, indent=1)
    print("[字段] 提取到 %d 个结构 → %s" % (len(结构), 出))
    关注 = ("Elem", "TextElem", "RichText", "SendMessageRequest",
            "OidbUserInfoRequest", "OidbFriendListRequest")
    for 名 in 关注:
        if 名 in 结构:
            打印(名, 结构[名])
    return 0


if __name__ == "__main__":
    sys.exit(main())
