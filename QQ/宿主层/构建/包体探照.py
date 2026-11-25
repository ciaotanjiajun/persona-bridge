#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""包体探照.py —— 把一段 QQ 包体（protobuf）摊开成人能看的样子

不需要 .proto：线格式层能解任意 protobuf，这里负责「猜哪一层是嵌套、哪一层是字符串」
并递归展开。新命令第一次见时，先用它照一遍，再决定字段怎么映射。

用法：
    python3 构建/包体探照.py 实验/包样本/xxx.bin
    python3 构建/包体探照.py --深度 6 --十六进制 64 xxx.bin
"""

import argparse
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))   # 构建/ 在 宿主层/ 下，ROOT=QQ根
sys.path.insert(0, ROOT)

from 编解码 import 线格式层 as 线  # noqa: E402


def 像文本(b):
    if not b or len(b) > 300:
        return False
    try:
        s = b.decode("utf-8")
    except UnicodeDecodeError:
        return False
    可打印 = sum(1 for ch in s if ch.isprintable() or ch in "\r\n\t")
    return 可打印 >= len(s) * 0.9


def 展开(数据, 深度, 上限, 缩进=""):
    消息 = 线.线消息.decode(数据)
    if 消息 is None:
        return ["%s<解不出 protobuf> %d 字节 %s" % (缩进, len(数据), 数据[:上限].hex())]
    行 = []
    for f in 消息.全部字段:
        标签 = "%s#%d" % (缩进, f.字段号)
        if f.类型 == 线.WireType_Varint:
            行.append("%s = varint %d" % (标签, f.整数))
        elif f.类型 == 线.WireType_Fixed64:
            行.append("%s = fixed64 %d (hex %016x)" % (标签, f.整数, f.整数))
        elif f.类型 == 线.WireType_Fixed32:
            行.append("%s = fixed32 %d (hex %08x)" % (标签, f.整数, f.整数))
        else:
            b = f.字节 or b""
            if 像文本(b):
                行.append("%s = str(%d) %r" % (标签, len(b), b.decode("utf-8", "replace")))
                continue
            子 = None
            if 深度 > 0 and len(b) > 1:
                子 = 线.线消息.decode(b)
            if 子 is not None and 子.全部字段:
                行.append("%s = msg(%d 字节) {" % (标签, len(b)))
                行 += 展开(b, 深度 - 1, 上限, 缩进 + "  ")
                行.append("%s}" % 缩进)
            else:
                行.append("%s = bytes(%d) %s" % (标签, len(b), b[:上限].hex()))
    return 行


def main():
    ap = argparse.ArgumentParser(description="摊开一段 protobuf 包体")
    ap.add_argument("文件")
    ap.add_argument("--深度", type=int, default=5)
    ap.add_argument("--十六进制", type=int, default=48, help="bytes 字段最多打多少字节 hex")
    ap.add_argument("--原文", action="store_true", help="同时把整个包体当字符串找可读片段")
    a = ap.parse_args()

    with open(a.文件, "rb") as f:
        数据 = f.read()
    print("文件 %s · %d 字节" % (os.path.basename(a.文件), len(数据)))
    print("=" * 70)
    for 行 in 展开(数据, a.深度, a.十六进制):
        print(行)

    if a.原文:
        import re
        print("-" * 70)
        print("可读片段：")
        for m in re.finditer(rb"[\x20-\x7e]{4,}", 数据):
            print("  @0x%04x %r" % (m.start(), m.group().decode("latin1")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
