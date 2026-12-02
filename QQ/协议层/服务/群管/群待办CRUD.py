#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群待办 CRUD —— 0xf90_{1,2,3}。

subCmd 1 = 设置待办，2 = 完成，3 = 取消。
请求 { 1 groupUin, 2 msgSeq }
msgSeq 是消息的 sequence。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    return b"".join([
        消息构造._变长(1, int(取("group_id"))),
        消息构造._变长(2, int(取("message_seq") or 取("sequence"))),
    ])


def 反(正文):
    return {}


设待办   = 服务("设待办",   0xf90, 1, 序列化=序列化, 反序列化=反)
完成待办 = 服务("完成待办", 0xf90, 2, 序列化=序列化, 反序列化=反)
取消待办 = 服务("取消待办", 0xf90, 3, 序列化=序列化, 反序列化=反)
