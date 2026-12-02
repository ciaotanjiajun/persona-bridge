#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""英翻中 —— TranslateEnToZh 0x990_2。

请求 { 2 translateReq{ 1 srcLang, 2 dstLang, 3 words[] }, 10 tag10=1, 12 tag12=1 }
回包 { 2 translateResp{ 1 errorCode, 2 errorMsg, 3 srcLang, 4 dstLang, 5 dstWords[] } }
"""

from 服务.规格.规格定义 import 服务, 取字节, 取变长
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def 序列化(参数):
    取 = 参数.get
    words = 取("words") or [取("text")]
    翻译体 = b"".join([
        消息构造._字节(1, b"en"),
        消息构造._字节(2, b"zh"),
        *[消息构造._字节(3, w.encode()) for w in words if w],
    ])
    return b"".join([
        消息构造._字节(2, 翻译体),
        消息构造._变长(10, 1),
        消息构造._变长(12, 1),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    响应 = None
    for f in (根.全部字段 if 根 else []):
        if f.字段号 == 2 and f.类型 == WireType_LengthDelimited:
            响应 = 线消息.decode(f.字节 or b"")
    if not 响应:
        return {"error_code": -1, "error_msg": "no response", "translated": []}
    翻译 = []
    for f in 响应.全部字段:
        if f.字段号 == 5 and f.类型 == WireType_LengthDelimited:
            翻译.append((f.字节 or b"").decode("utf-8", "ignore"))
    return {"error_code": 取变长(响应, 1),
            "error_msg": (取字节(响应, 2) or b"").decode("utf-8", "ignore"),
            "translated": 翻译}


规格 = 服务("英翻中", 0x990, 2, 序列化=序列化, 反序列化=反序列化)
