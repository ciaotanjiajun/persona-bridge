#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给自己看的那份群备注 —— SetGroupRemark 0xf16_1。

请求 { 1 inner{ 1 groupId, 3 remark }, 12 field12=0 }
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([消息构造._变长(1, int(参数["group_id"])),
                   消息构造._字节(3, str(参数.get("remark") or "").encode())])
    return 消息构造._字节(1, 内)


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("设群备注", 3862, 1, 序列化=序列化, 反序列化=反序列化)
