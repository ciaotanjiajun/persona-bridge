#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""改群名 —— RenameGroup 0x89a_15。

请求 { 1 群号, 2 body{ **3** targetName } }
旧实现把 targetName 写成 body 的 #1，参照物是 #3。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    return b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._字节(2, 消息构造._字节(3, str(参数["name"]).encode())),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("改群名称", 2202, 15, 序列化=序列化, 反序列化=反序列化)
