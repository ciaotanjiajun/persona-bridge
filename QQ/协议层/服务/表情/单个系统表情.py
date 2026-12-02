#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单个系统表情 —— FetchSysFace 0x9155_1。

请求 { 1: qSid }  qSid 是数字或 emoji 字符串。
回包 { 1: emoji{...}, 2: bool }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    return 消息构造._字节(1, str(参数.get("face_id") or 参数.get("qsid")).encode())


def 反序列化(正文):
    根 = 线消息.decode(正文)
    体 = None
    for f in (根.全部字段 if 根 else []):
        if f.字段号 == 1:
            体 = 线消息.decode(f.字节 or b"")
    if not 体:
        return None
    return {
        "qsid": (取字节(体, 1) or b"").decode("utf-8", "ignore"),
        "qdes": (取字节(体, 2) or b"").decode("utf-8", "ignore"),
        "emcode": (取字节(体, 3) or b"").decode("utf-8", "ignore"),
        "qcid": 取变长(体, 4),
    }


规格 = 服务("单个系统表情", 0x9155, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
