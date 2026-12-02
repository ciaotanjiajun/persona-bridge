#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：设置 fileset 状态 —— 0x93d1_1。请求 f1=filesetUuid · f2=状态（默认 6）。"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    return b"".join([
        消息构造._字节(1, str(参数["fileset"]).encode()),
        消息构造._变长(2, int(参数.get("状态") or 6)),
    ])


def 反序列化(正文):
    return {"ack": True}


规格 = 服务("集合状态", 0x93D1, 1, 序列化=序列化, 反序列化=反序列化, 保留=0)
