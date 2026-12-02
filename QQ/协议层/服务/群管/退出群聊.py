#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""退群 —— LeaveGroup 0x1097_1。请求只有 { 1 群号 }。"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    return 消息构造._变长(1, int(参数["group_id"]))


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"left": True, "tip": 取文本(根, 5)}


规格 = 服务("退出群聊", 4247, 1, 序列化=序列化, 反序列化=反序列化)
