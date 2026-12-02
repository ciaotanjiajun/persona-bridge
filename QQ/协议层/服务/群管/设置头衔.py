#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设群头衔 —— SpecialTitle 0x8fc_2。

请求 { 1 群号, 3 body{ 1 targetUid, 5 specialTitle, 6 expireTime(-1=永久), 7 uinName } }
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    头衔 = str(参数.get("title") or "")
    内 = b"".join([
        消息构造._字节(1, str(参数["uid"]).encode()),
        消息构造._文本含空(5, 头衔),
        消息构造._变长(6, -1 if 参数.get("permanent", True) else int(参数.get("expire") or 0)),
        消息构造._文本含空(7, 头衔),
    ])
    return b"".join([消息构造._变长(1, int(参数["group_id"])),
                     消息构造._字节(3, 内)])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("设置头衔", 2300, 2, 序列化=序列化, 反序列化=反序列化)
