#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给群消息加表情回应 —— SetReaction 0x9082_{1,2}。

subCmd 1 = 加回应，2 = 撤回回应。
请求 { 2 groupUin, 3 sequence, 4 code, 5 type }
code 是表情码：1-3 位数字 = QQ 表情（type=1），更长 = unicode（type=2）。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    code = str(取("code") or "1")
    # NRM 启发式：code.length > 3 → unicode (type=2)
    类型 = 2 if len(code) > 3 else 1
    return b"".join([
        消息构造._变长(2, int(取("group_id"))),
        消息构造._变长(3, int(取("message_seq") or 取("sequence"))),
        消息构造._字节(4, code.encode()),
        消息构造._变长(5, 类型),
    ])


def 反序列化(正文):
    return {}


加表情回应 = 服务("加表情回应", 0x9082, 1, 序列化=序列化, 反序列化=反序列化)
撤表情回应 = 服务("撤表情回应", 0x9082, 2, 序列化=序列化, 反序列化=反序列化)
