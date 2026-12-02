#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群里禁言 / 解禁某个人 —— MuteMember 0x1253_1。

请求 { 1 群号, 2 type=1, 3 body{ 1 targetUid, 2 duration（秒，0=解禁） } }
注意目标是 **uid**（u_xxx），不是 uin。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._字节(1, str(参数["uid"]).encode()),
        消息构造._变长(2, int(参数.get("duration") or 0)),
    ])
    return b"".join([消息构造._变长(1, int(参数["group_id"])),
                     消息构造._变长(2, 1),
                     消息构造._字节(3, 内)])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"muted": bool(根 is not None), "tip": 取文本(根, 5)}


规格 = 服务("单人禁言", 4691, 1, 序列化=序列化, 反序列化=反序列化)
