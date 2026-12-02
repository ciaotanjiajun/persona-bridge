#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群签到 —— SignIn 0xeb7_1。

请求 { 2 signInInfo{ 1 uin, 2 groupId, 3 version } }
uin 用字符串（腾讯定义），version 填 "1"。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    签到 = b"".join([
        消息构造._字节(1, str(取("user_id")).encode()),
        消息构造._字节(2, str(取("group_id")).encode()),
        消息构造._字节(3, b"1"),
    ])
    return 消息构造._字节(2, 签到)


def 反序列化(正文):
    return {}


规格 = 服务("群签到", 0xeb7, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
