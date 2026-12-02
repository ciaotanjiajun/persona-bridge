#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群搜索方式 —— 0x89a_0（同 set-search）。

settings 字段: 35 noFingerOpen, 36 noCodeFingerOpen
0 = 允许，1 = 禁止（proto3 忽略零值，必须 pb_optional 显式）
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    settings = b""
    if 取("no_finger_open") is not None:
        settings += 消息构造._变长(35, int(取("no_finger_open")))
    if 取("no_code_finger_open") is not None:
        settings += 消息构造._变长(36, int(取("no_code_finger_open")))
    return b"".join([
        消息构造._变长(1, int(取("group_id"))),
        消息构造._字节(2, settings),
        消息构造._变长(12, 0),
    ])


def 反(正文):
    return {}


搜索方式 = 服务("搜索方式", 0x89a, 0, 序列化=序列化, 反序列化=反, 保留=1)
