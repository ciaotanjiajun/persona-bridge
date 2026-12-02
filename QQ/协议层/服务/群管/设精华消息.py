#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群精华消息 —— SetEssence 0xeac_{1,2}。

subCmd 1 = 标为精华，2 = 取消精华。
请求 { 1 群号, 2 sequence, 3 random }
random 是消息的 wire-level random 字段（发送时返回的，服务端用它定位唯一消息）。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    return b"".join([
        消息构造._变长(1, int(取("group_id"))),
        消息构造._变长(2, int(取("message_seq") or 取("sequence"))),
        消息构造._变长(3, int(取("message_random") or 取("random"))),
    ])


def 反序列化(正文):
    return {}


规格 = 服务("设精华消息", 0xeac, 1, 序列化=序列化, 反序列化=反序列化)
