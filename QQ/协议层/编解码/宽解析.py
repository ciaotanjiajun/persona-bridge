#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""宽解析 —— 啃腾讯那种「JS 对象字面量」响应。

qzone 的接口返回长这样（外层是 JSON，data 里不是）：

    {"code":0,"subcode":0,"data":
      {main:{attach:'',searchtype :'',hasMoreFeeds:true,daylist:'',uinlist:'',…}}}

键没有引号、字符串用单引号、还有 undefined / 尾逗号 —— `json.loads` 直接罢工。
参照物也是自己写了个 `parseJsLiteral` 来啃，这里照着同样的规则实现一个。

支持：{…}、[…]、'…'、"…"、数字、true/false/null/undefined、裸标识符当键、尾逗号。
不认识的字符就停下返回已解析的部分，绝不抛异常炸掉整个响应。
"""

_空白 = " \t\r\n"


class _读:
    def __init__(self, 文本):
        self.s = 文本
        self.i = 0

    def 看(self):
        return self.s[self.i] if self.i < len(self.s) else ""

    def 跳空白(self):
        while self.i < len(self.s) and self.s[self.i] in _空白:
            self.i += 1

    def 读字符串(self):
        引号 = self.s[self.i]
        self.i += 1
        出 = []
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == "\\" and self.i + 1 < len(self.s):
                下 = self.s[self.i + 1]
                出.append({"n": "\n", "t": "\t", "r": "\r", "b": "\b",
                           "f": "\f"}.get(下, 下))
                self.i += 2
                continue
            if c == 引号:
                self.i += 1
                return "".join(出)
            出.append(c)
            self.i += 1
        return "".join(出)

    def 读裸词(self):
        起 = self.i
        while self.i < len(self.s) and (self.s[self.i].isalnum()
                                        or self.s[self.i] in "_$.-+"):
            self.i += 1
        return self.s[起:self.i]

    def 读值(self):
        self.跳空白()
        c = self.看()
        if c == "{":
            return self.读对象()
        if c == "[":
            return self.读数组()
        if c in "'\"":
            return self.读字符串()
        if not c:
            return None
        词 = self.读裸词()
        if 词 in ("true", "True"):
            return True
        if 词 in ("false", "False"):
            return False
        if 词 in ("null", "undefined", "None", ""):
            return None
        try:
            return int(词)
        except ValueError:
            pass
        try:
            return float(词)
        except ValueError:
            return 词

    def 读对象(self):
        self.i += 1                     # 吃掉 {
        出 = {}
        while True:
            self.跳空白()
            c = self.看()
            if not c:
                return 出
            if c == "}":
                self.i += 1
                return 出
            if c in "'\"":
                键 = self.读字符串()
            else:
                键 = self.读裸词()
            self.跳空白()
            if self.看() == ":":
                self.i += 1
            出[键] = self.读值()
            self.跳空白()
            if self.看() == ",":
                self.i += 1

    def 读数组(self):
        self.i += 1                     # 吃掉 [
        出 = []
        while True:
            self.跳空白()
            c = self.看()
            if not c:
                return 出
            if c == "]":
                self.i += 1
                return 出
            出.append(self.读值())
            self.跳空白()
            if self.看() == ",":
                self.i += 1


def 解析(文本):
    """宽松解析一段 JS 字面量 / JSON。认不出就返回已解析的部分（可能是 None）。"""
    if not 文本:
        return None
    器 = _读(str(文本))
    器.跳空白()
    return 器.读值()


def 解析内嵌(文本):
    """从一段文本里找第一个 { 或 [ 开始解析 —— qzone 的 JSONP 壳就是这么剥的。"""
    if not 文本:
        return None
    for i, c in enumerate(文本):
        if c in "{[":
            return 解析(文本[i:])
    return None
