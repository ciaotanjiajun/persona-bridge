#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""改群名片 —— RenameMember 0x8fc_3。

请求 { 1 群号, **3** body{ 1 targetUid, **8** targetName } }

旧实现写的是 `body #2 / targetName #2`，两处都错位（对照参照物才看出来）。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._字节(1, str(参数["uid"]).encode()),
        消息构造._文本含空(8, 参数.get("card") or ""),   # 空串=清名片，必须显式发
    ])
    return b"".join([消息构造._变长(1, int(参数["group_id"])),
                     消息构造._字节(3, 内)])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("改群名片", 2300, 3, 序列化=序列化, 反序列化=反序列化)
