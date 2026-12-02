#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""移动群文件 —— MoveGroupFile 0x6d6_5（uinForm → 保留位 1）。

请求 { 6: move { 1 群号, 2 appId=7, 3 busId, 4 fileId, 5 parentDirectory, 6 targetDirectory } }
唯一带 appId 的写操作。
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(2, 7),
        消息构造._变长(3, int(参数.get("bus_id") or 102)),
        消息构造._字节(4, str(参数["file_id"]).encode()),
        消息构造._字节(5, str(参数.get("parent") or "/").encode()),
        消息构造._字节(6, str(参数["target"]).encode()),
    ])
    return 消息构造._字节(6, 内)


def 反序列化(正文):
    结果 = 线消息.decode(取字节(线消息.decode(正文), 6))
    if 结果 is None:
        raise ValueError("回包里没有 move 结果")
    码 = 取变长(结果, 1)
    if 码:
        raise ValueError("retCode=%s %s" % (码, 取文本(结果, 2)))
    return {"moved": True}


规格 = 服务("移动文件", 1750, 5, 序列化=序列化, 反序列化=反序列化, 保留=1)
