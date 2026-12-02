#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置 / 取消群管理员 —— SetAdmin 0x1096_1。

请求 { 1 群号, 2 uid, 3 isAdmin }
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    return b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._字节(2, str(参数["uid"]).encode()),
        消息构造._变长(3, 1 if 参数.get("enable") else 0),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("设管理员", 4246, 1, 序列化=序列化, 反序列化=反序列化)
