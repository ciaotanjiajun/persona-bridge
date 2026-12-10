#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""宽解析 —— 腾讯回包里那种"不是标准 JSON 的 JS 字面量"的宽松解析。

【重建说明】原文件在重构中被覆盖、源码无备份；本文件按 `协议端.py` 的实际用法
重建：只有一个入口 `解析内嵌(文)`，把一段 JS 字面量/JSON5 风格文本解析成
Python 对象（dict / list / 标量），解不出来返回 None。

能吃下标准 json.loads 认不了的常见差异：
    · 未加引号的键名      {a: 1, b_c: 2}
    · 单引号字符串        {'a': 'x'}
    · 尾随逗号            [1, 2, ]  /  {a:1,}
    · JS 注释            // ...   /* ... */
    · undefined/NaN/Infinity  →  None / float('nan') / float('inf')
先按标准 JSON 试（最快），失败再走手写递归下降。
"""

import json
import math

_TRUE = ("true", "false", "null", "undefined", "nan", "infinity")


def _剥注释(文):
    """去掉 // 行注释与 /* */ 块注释（字符串里的不动）。"""
    出 = []
    i = 0
    n = len(文)
    在串 = None
    while i < n:
        c = 文[i]
        if 在串:
            出.append(c)
            if c == "\\" and i + 1 < n:
                出.append(文[i + 1])
                i += 2
                continue
            if c == 在串:
                在串 = None
            i += 1
            continue
        if c in "\"'":
            在串 = c
            出.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and 文[i + 1] == "/":
            while i < n and 文[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and 文[i + 1] == "*":
            i += 2
            while i + 1 < n and not (文[i] == "*" and 文[i + 1] == "/"):
                i += 1
            i += 2
            continue
        出.append(c)
        i += 1
    return "".join(出)


class _解析器:
    def __init__(self, 文):
        self.s = 文
        self.i = 0

    def 空白(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def 取值(self):
        self.空白()
        if self.i >= len(self.s):
            raise ValueError("空")
        c = self.s[self.i]
        if c == "{":
            return self.取对象()
        if c == "[":
            return self.取数组()
        if c in "\"'":
            return self.取串()
        return self.取原子()

    def 取对象(self):
        self.i += 1  # {
        出 = {}
        self.空白()
        if self.i < len(self.s) and self.s[self.i] == "}":
            self.i += 1
            return 出
        while True:
            self.空白()
            if self.i < len(self.s) and self.s[self.i] == "}":
                self.i += 1
                return 出
            if self.s[self.i] in "\"'":
                键 = self.取串()
            else:
                键 = self.取键名()
            self.空白()
            if self.i >= len(self.s) or self.s[self.i] != ":":
                raise ValueError("缺 :")
            self.i += 1
            出[键] = self.取值()
            self.空白()
            if self.i < len(self.s) and self.s[self.i] == ",":
                self.i += 1
                continue
            if self.i < len(self.s) and self.s[self.i] == "}":
                self.i += 1
                return 出
            raise ValueError("对象尾部异常")

    def 取数组(self):
        self.i += 1  # [
        出 = []
        self.空白()
        if self.i < len(self.s) and self.s[self.i] == "]":
            self.i += 1
            return 出
        while True:
            self.空白()
            if self.i < len(self.s) and self.s[self.i] == "]":
                self.i += 1
                return 出
            出.append(self.取值())
            self.空白()
            if self.i < len(self.s) and self.s[self.i] == ",":
                self.i += 1
                continue
            if self.i < len(self.s) and self.s[self.i] == "]":
                self.i += 1
                return 出
            raise ValueError("数组尾部异常")

    def 取键名(self):
        起 = self.i
        while self.i < len(self.s) and (self.s[self.i].isalnum() or self.s[self.i] in "_$"):
            self.i += 1
        if self.i == 起:
            raise ValueError("非法键名")
        return self.s[起:self.i]

    def 取串(self):
        引 = self.s[self.i]
        self.i += 1
        出 = []
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == "\\":
                self.i += 1
                if self.i >= len(self.s):
                    break
                e = self.s[self.i]
                映 = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
                      "\\": "\\", "/": "/", "'": "'", '"': '"'}
                if e in 映:
                    出.append(映[e])
                    self.i += 1
                elif e == "u":
                    hx = self.s[self.i + 1:self.i + 5]
                    出.append(chr(int(hx, 16)))
                    self.i += 5
                else:
                    出.append(e)
                    self.i += 1
                continue
            if c == 引:
                self.i += 1
                return "".join(出)
            出.append(c)
            self.i += 1
        raise ValueError("字符串未闭合")

    def 取原子(self):
        起 = self.i
        while self.i < len(self.s) and self.s[self.i] not in ",]}: \t\r\n":
            self.i += 1
        词 = self.s[起:self.i]
        低 = 词.lower()
        if 低 == "true":
            return True
        if 低 == "false":
            return False
        if 低 in ("null", "undefined"):
            return None
        if 低 == "nan":
            return float("nan")
        if 低 == "infinity":
            return float("inf")
        if 词 == "":
            raise ValueError("空原子")
        # 数字
        try:
            if any(ch in 词 for ch in ".eE") or 词[:1] in "+-":
                return float(词)
            return int(词, 10)
        except ValueError:
            # 不是数字也不是字面量 → 退回当成裸字符串
            return 词


def 解析内嵌(文):
    """把一段 JS 字面量/JSON5 文本解析成 Python 对象；失败返回 None。"""
    if 文 is None:
        return None
    if isinstance(文, (dict, list, int, float, bool)):
        return 文
    文 = str(文).strip()
    if not 文:
        return None
    # 先走标准 JSON
    try:
        return json.loads(文)
    except (ValueError, TypeError):
        pass
    # 宽松解析
    try:
        return _解析器(_剥注释(文)).取值()
    except (ValueError, KeyError, IndexError, OverflowError):
        return None


__all__ = ["解析内嵌"]
