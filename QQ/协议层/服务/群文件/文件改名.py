#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群文件改名 —— RenameGroupFile 0x6d6_4（uinForm → 保留位 1）。

请求 { 5: rename { 1 群号, 3 busId, 4 fileId, 5 parentFolder, 6 newFileName } }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(3, int(参数.get("bus_id") or 102)),
        消息构造._字节(4, str(参数["file_id"]).encode()),
        消息构造._字节(5, str(参数.get("parent") or "/").encode()),
        消息构造._字节(6, str(参数["new_name"]).encode()),
    ])
    return 消息构造._字节(5, 内)


def 反序列化(正文):
    结果 = 线消息.decode(取字节(线消息.decode(正文), 5))
    if 结果 is None:
        raise ValueError("回包里没有 rename 结果")
    码 = 取变长(结果, 1)
    if 码:
        raise ValueError("retCode=%s %s" % (码, 取文本(结果, 2)))
    return {"renamed": True}


规格 = 服务("文件改名", 1750, 4, 序列化=序列化, 反序列化=反序列化, 保留=1)
