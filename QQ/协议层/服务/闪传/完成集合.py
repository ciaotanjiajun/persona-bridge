#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：fileset 完成 —— 0x93db_1。请求 f1=filesetUuid · f2=""，成功只看外层 errorCode。"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    return b"".join([
        消息构造._字节(1, str(参数["fileset"]).encode()),
        消息构造._文本含空(2, b""),
    ])


def 反序列化(正文):
    return {"ack": True}


规格 = 服务("完成集合", 0x93DB, 1, 序列化=序列化, 反序列化=反序列化, 保留=0)
