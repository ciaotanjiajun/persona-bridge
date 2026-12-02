#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全员禁言开关 —— MuteAll 0x89a_0。

请求 { 1 群号, 2 muteState{ 17 state：开=0xFFFFFFFF / 关=0 } }
（state 在子消息的 **#17**，不是 #1 —— 这族里字段号跳着走，别按顺序猜）
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息

_开 = 4294967295


def 序列化(参数):
    状态 = _开 if 参数.get("enable") else 0
    return b"".join([消息构造._变长(1, int(参数["group_id"])),
                     消息构造._字节(2, 消息构造._变长含零(17, 状态))])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("全员禁言", 2202, 0, 序列化=序列化, 反序列化=反序列化)
