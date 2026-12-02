#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群文件空间 —— GetGroupFileSpace 0x6d8_3。

请求 { 4: { 1 群号, 2 appId=7 } }
回包 body { 4: { 4 总空间, 5 已用, 6 ? } }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    return 消息构造._字节(4, 消息构造._变长(1, int(参数["group_id"]))
                        + 消息构造._变长(2, 7))


def 反序列化(正文):
    根 = 线消息.decode(取字节(线消息.decode(正文), 4))
    return {"total": 取变长(根, 4), "used": 取变长(根, 5), "field6": 取变长(根, 6)}


规格 = 服务("文件空间", 1752, 3, 序列化=序列化, 反序列化=反序列化)
