#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群文件数量 —— GetGroupFileCount 0x6d8_2。

请求 { 3: { 1 群号, 2 appId=7, 3 busId } }
回包 body { 3: { 4 文件数, 6 上限, 7 ? } }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([消息构造._变长(1, int(参数["group_id"])),
                  消息构造._变长(2, 7),
                  消息构造._变长(3, int(参数.get("bus_id") or 102))])
    return 消息构造._字节(3, 内)


def 反序列化(正文):
    根 = 线消息.decode(取字节(线消息.decode(正文), 3))
    return {"count": 取变长(根, 4), "limit": 取变长(根, 6), "field7": 取变长(根, 7)}


规格 = 服务("文件数量", 1752, 2, 序列化=序列化, 反序列化=反序列化)
