#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：把 fileset 发给群 / 人 —— 0x93d7_1。

群聊：f1={f1=2, f3={f1=群号}} · f2=filesetUuid
私聊：f1={f1=1, f2={f1=对方uid}} · f2=filesetUuid
回包只回显目标，没有 message_id（这是"分享 fileset"，不是传统消息）。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    群号 = int(参数.get("group_id") or 0)
    if 群号:
        目标 = 消息构造._字节(1, b"".join([
            消息构造._变长(1, 2),
            消息构造._字节(3, 消息构造._变长(1, 群号)),
        ]))
    else:
        目标 = 消息构造._字节(1, b"".join([
            消息构造._变长(1, 1),
            消息构造._字节(2, 消息构造._字节(1, str(参数["uid"]).encode())),
        ]))
    return b"".join([
        目标,
        消息构造._字节(2, str(参数["fileset"]).encode()),
    ])


def 反序列化(正文):
    return {"ack": True}


规格 = 服务("发送闪传", 0x93D7, 1, 序列化=序列化, 反序列化=反序列化, 保留=0)
