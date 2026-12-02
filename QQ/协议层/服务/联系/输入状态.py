#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""输入状态（打字 / 录音 / 表情包）—— 0xcd4_1。

单聊才会显示。对方会看到「对方正在输入…」之类的提示。
请求 { 1 reqBody{ 1 uid, 2 eventType, 3 chatType: 0=好友 } }
eventType 是腾讯定义的状态码：1=打字 2=拍照 3=录像 4=录音 5=发文件 6=发位置 7=正在输入...
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    uid = 取("target_user_id") or 取("user_id")
    内 = b"".join([
        消息构造._字节(1, str(uid).encode()),
        消息构造._变长(2, int(取("event_type", 1))),
        消息构造._变长(3, 0),  # chatType: 0=好友
    ])
    return 消息构造._字节(1, 内)


def 反序列化(正文):
    return {}


规格 = 服务("输入状态", 0xcd4, 1, 序列化=序列化, 反序列化=反序列化)
