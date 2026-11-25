#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""schema 提取 —— 从参照物的编译产物里机械抽出所有 protobuf 结构定义。

为什么要有这个：别的协议端（NapCat / Lagrange / SnowLuma）解析消息靠的是**完整的
proto 定义**——字段号和类型号都是查表，不是看着字节流猜。我们手上没有 `.proto`，
于是每一个新包都得"看像什么就当什么"，补一个洞又漏一个洞
（戳一戳字段号错两位、@ 在 Text#12 而不是独立元素、发送者卡片块被当成 @……）。

参照物的 index.mjs 里每个结构都有 `__write_<名字>()`，里面按顺序写着
`const _f0 = obj["字段名"]` 和 `buf[offset++] = <tag>`。两者一一对应，
所以字段号可以**机械还原**，不需要再靠样例猜。

输出：编解码/schema.json
     { "Elem": [{"号":1,"名":"text","类型":2}, ...], ... }
     类型沿用 protobuf wire type：0=varint 1=fixed64 2=length-delimited 5=fixed32

用法：python3 构建/提取schema.py [参照物 index.mjs 路径]
"""

import json
import os
import re
import sys

# 目录分了三层：构建/ 在 宿主层/ 下，ROOT 统一指「QQ根」（老脚本的假定）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
默认参照 = os.environ.get("QH_REF_JS") or ""   # 参照物的 index.mjs 路径 · 用 QH_REF_JS 指定

函数头 = re.compile(r"^function __write_([A-Za-z0-9_]+)\(obj, buf, offset, sizes\) \{", re.M)
字段行 = re.compile(r'const _f(\d+) = obj\["([^"]+)"\]')
标签行 = re.compile(r"buf\[offset\+\+\] = (\d+);")


def 提取(文本):
    结果 = {}
    起点们 = [(m.start(), m.group(1)) for m in 函数头.finditer(文本)]
    for i, (起, 名) in enumerate(起点们):
        止 = 起点们[i + 1][0] if i + 1 < len(起点们) else len(文本)
        体 = 文本[起:止]
        字段 = [(int(n), 名) for n, 名 in 字段行.findall(体)]
        标签 = [int(t) for t in 标签行.findall(体)]
        if not 字段 or not 标签:
            continue
        if len(字段) != len(标签):
            # 对齐不上就跳过，宁缺勿错（宁可少一张表，也不要给错的字段号）
            continue
        表 = []
        for (序号, 字段名), tag in zip(字段, 标签):
            号 = tag >> 3
            类型 = tag & 0x07
            if 号 <= 0 or 类型 not in (0, 1, 2, 5):
                break
            表.append({"号": 号, "名": 字段名, "类型": 类型})
        else:
            # 同名的结构可能有好几版（不同包），保留字段最多的那份
            旧 = 结果.get(名)
            if 旧 is None or len(表) > len(旧):
                结果[名] = 表
    return 结果


def main():
    路径 = sys.argv[1] if len(sys.argv) > 1 else 默认参照
    if not os.path.exists(路径):
        print("[schema] 找不到参照物：%s" % 路径)
        return 1
    文本 = open(路径, encoding="utf-8", errors="ignore").read()
    结构 = 提取(文本)
    print("[schema] 提取到 %d 个结构" % len(结构))
    关注 = ("Elem", "TextElem", "RichText", "MessageBody", "ContentHead",
            "RoutingHead", "SendMessageRequest")
    有 = [k for k in 关注 if k in 结构]
    for k in 有:
        print("   %-18s %s" % (k, ", ".join("%s=%d" % (f["名"], f["号"]) for f in 结构[k][:8])))
    输出 = os.path.join(ROOT, "协议层", "编解码", "schema.json")
    with open(输出, "w", encoding="utf-8") as f:
        json.dump({"说明": "从参照物 __write_* 机械还原的 protobuf 字段表；"
                           "字段号来自写入时的 tag，不是猜的",
                   "结构数": len(结构), "结构": 结构}, f, ensure_ascii=False, indent=1)
    print("[schema] 写入 %s" % 输出)
    return 0


if __name__ == "__main__":
    sys.exit(main())
