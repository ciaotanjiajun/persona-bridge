#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传文件 删 / 改名 —— 0x9407_1 / 0x9427_0。

删除 0x9407_1: { 1: filesetUuid, 2: "", 3: 7 }
改名 0x9427_0: { 1: filesetUuid, 2: { 1: newName, 2: displayName }, 3: { 1: 0 } }
注意：0x9427 envelope subCommand=0（不是 1）+ uinForm=true。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 删(参数):
    取 = 参数.get
    return b"".join([
        消息构造._字节(1, str(取("fileset_uuid")).encode()),
        消息构造._字节(2, b""),
        消息构造._变长(3, 7),
    ])


def 改名(参数):
    取 = 参数.get
    名 = str(取("new_name") or 取("newName"))
    name = 消息构造._字节(1, 名.encode()) + 消息构造._字节(2, 名.encode())
    return b"".join([
        消息构造._字节(1, str(取("fileset_uuid")).encode()),
        消息构造._字节(2, name),
        消息构造._字节(3, 消息构造._变长(1, 0)),
    ])


def 反(正文):
    return {}


删闪传文件 = 服务("删闪传文件", 0x9407, 1, 序列化=删, 反序列化=反)
改闪传文件 = 服务("改闪传文件", 0x9427, 0, 序列化=改名, 反序列化=反, 保留=1)
