#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把某人踢出群 —— KickMember 0x8a0_1。

请求 { 1 群号, 3 targetUid, 4 rejectAddRequest, 5 reason }
目标是 **uid**；`rejectAddRequest` 真时顺带拒绝他再加群。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    return b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._字节(3, str(参数["uid"]).encode()),
        消息构造._变长(4, 1 if 参数.get("reject_add") else 0),
        消息构造._字节(5, str(参数.get("reason") or "").encode()),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"kicked": True, "tip": 取文本(根, 5)}


规格 = 服务("踢出成员", 2208, 1, 序列化=序列化, 反序列化=反序列化)
