#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""线格式层 —— protobuf 线格式（wire format）的最小编解码。

【重建说明】原文件在重构中被 Rust 骨架二进制覆盖、源码无备份；本文件按
`消息构造.py` / `消息解析.py` / 各接口对它的**实际调用面**忠实重建，实现的是
标准 protobuf 线格式算法（varint / length-delimited），只保留被用到的符号：

    WireType_Varint, WireType_LengthDelimited   线类型常量
    编字段键(号, 类型, 出)                       写字段键（tag）到 bytearray
    编变长整数(值, 出)                           写无符号 varint 到 bytearray
    线消息                                       解码后的消息：.全部字段 + 字段号/类型/字节/整数

编码方向（写）由 `消息构造` 直接用 `编字段键`/`编变长整数` 拼字节；
解码方向（读）统一走 `线消息.decode(字节串)`。零值字段语义由上层决定，这里不吞。
"""

# ---- 线类型（protobuf wire type）----
WireType_Varint = 0
WireType_Fixed64 = 1
WireType_LengthDelimited = 2
WireType_StartGroup = 3
WireType_EndGroup = 4
WireType_Fixed32 = 5


def 编变长整数(值, 出):
    """把无符号 varint 追加写入 bytearray `出`。"""
    v = int(值) & 0xFFFFFFFFFFFFFFFF
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            出.append(b | 0x80)
        else:
            出.append(b)
            return


def 编字段键(号, 类型, 出):
    """把字段键 tag = (字段号 << 3) | 线类型 追加写入 bytearray `出`。"""
    编变长整数((int(号) << 3) | (int(类型) & 0x07), 出)


def _读varint(数据, 位):
    """从 `数据[位:]` 读一个无符号 varint，返回 (值, 新位)。越界抛 ValueError。"""
    结果 = 0
    移 = 0
    while True:
        if 位 >= len(数据):
            raise ValueError("varint 截断")
        b = 数据[位]
        位 += 1
        结果 |= (b & 0x7F) << 移
        if not (b & 0x80):
            return 结果, 位
        移 += 7
        if 移 > 63:
            raise ValueError("varint 过长")


class 字段:
    """一条解码后的字段。LD 字段值放 `.字节`，varint 字段值放 `.整数`。"""
    __slots__ = ("字段号", "类型", "字节", "整数")

    def __init__(self, 字段号, 类型, 字节=b"", 整数=0):
        self.字段号 = 字段号
        self.类型 = 类型
        self.字节 = 字节 if 字节 is not None else b""
        self.整数 = 整数

    def __repr__(self):
        if self.类型 == WireType_LengthDelimited:
            return "<字段 #%d LD len=%d>" % (self.字段号, len(self.字节 or b""))
        return "<字段 #%d varint=%d>" % (self.字段号, self.整数)


class 线消息:
    """解码后的消息：一条**有序**字段表（repeated 会出现多条同号）。"""

    __slots__ = ("全部字段",)

    def __init__(self, 全部字段=None):
        self.全部字段 = list(全部字段) if 全部字段 else []

    @staticmethod
    def decode(数据):
        """把字节串解成 线消息。空/非法输入返回 None（截断的尾巴直接忽略）。

        只处理 varint(0) 与 length-delimited(2)；fixed32/64、group 遇到就按
        标准宽度跳过，不在这条自研协议的用武之地。
        """
        if 数据 is None:
            return None
        if isinstance(数据, str):
            数据 = 数据.encode("latin-1", "ignore")
        数据 = bytes(数据)
        if not 数据:
            return 线消息([])

        出 = []
        位 = 0
        n = len(数据)
        while 位 < n:
            try:
                键, 位 = _读varint(数据, 位)
            except ValueError:
                break
            号 = 键 >> 3
            类型 = 键 & 0x07
            if 类型 == WireType_Varint:
                try:
                    值, 位 = _读varint(数据, 位)
                except ValueError:
                    break
                出.append(字段(号, 类型, b"", 值))
            elif 类型 == WireType_LengthDelimited:
                try:
                    长, 位 = _读varint(数据, 位)
                except ValueError:
                    break
                if 位 + 长 > n:
                    break
                出.append(字段(号, 类型, 数据[位:位 + 长], 0))
                位 += 长
            elif 类型 == WireType_Fixed64:
                if 位 + 8 > n:
                    break
                位 += 8
            elif 类型 == WireType_Fixed32:
                if 位 + 4 > n:
                    break
                位 += 4
            else:
                # group / 未知：无法确定宽度，安全起见停在这里
                break
        return 线消息(出)


__all__ = [
    "WireType_Varint", "WireType_Fixed64", "WireType_LengthDelimited",
    "WireType_StartGroup", "WireType_EndGroup", "WireType_Fixed32",
    "编变长整数", "编字段键", "字段", "线消息",
]
