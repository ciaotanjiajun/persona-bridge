#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""删除群文件 —— DeleteGroupFile 0x6d6_3（uinForm → 保留位 1）。

请求 { 4: delete { 1 群号, 3 busId, 5 fileId } }
注意：**没有 appId**，而且 fileId 在 **#5**（不是 #4，改名/移动才是 #4）。
以前我们自己加了个 appId #2，还按 #4 放 fileId —— 结构其实错位了。
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(3, int(参数.get("bus_id") or 102)),
        消息构造._字节(5, str(参数["file_id"]).encode()),
    ])
    return 消息构造._字节(4, 内)


def 反序列化(正文):
    结果 = 线消息.decode(取字节(线消息.decode(正文), 4))
    if 结果 is None:
        raise ValueError("回包里没有 delete 结果")
    码 = 取变长(结果, 1)
    if 码:
        raise ValueError("retCode=%s %s" % (码, 取文本(结果, 2)))
    return {"deleted": True}


规格 = 服务("删除文件", 1750, 3, 序列化=序列化, 反序列化=反序列化, 保留=1)
