#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""删除群文件目录 —— DeleteGroupFolder 0x6d7_1（uinForm → 保留位 1）。

请求 { 2: delete { 1 群号, 3 folderId } }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([消息构造._变长(1, int(参数["group_id"])),
                  消息构造._字节(3, str(参数["folder_id"]).encode())])
    return 消息构造._字节(2, 内)


def 反序列化(正文):
    结果 = 线消息.decode(取字节(线消息.decode(正文), 2))
    if 结果 is None:
        raise ValueError("回包里没有 delete 结果")
    码 = 取变长(结果, 1)
    if 码:
        raise ValueError("retcode=%s %s" % (码, 取文本(结果, 2)))
    return {"deleted": True}


规格 = 服务("删除目录", 1751, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
