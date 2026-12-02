#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""某人在群里的管理权限位 —— GetAdminPermissions 0x9164_2（uinForm → 保留位 1）。

请求 { 1 群号, 2 memberUins[], 4 filter{ 52 permissions = bytes[1] } }
（权限位是 bytes，参照物给的是 `new Uint8Array([1])`）
回包结构还没对出字段名，先把整棵树交出去 —— 比编一个"看起来像"的映射诚实。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造, 消息解析


def 序列化(参数):
    成员 = 参数.get("uins") or ([int(参数["uin"])] if 参数.get("uin") else [])
    体 = 消息构造._变长(1, int(参数["group_id"]))
    for u in 成员:
        体 += 消息构造._变长(2, int(u))
    体 += 消息构造._字节(4, 消息构造._字节(52, b"\x01"))
    return 体


def 反序列化(正文):
    return 消息解析.转字典(正文) or {}


规格 = 服务("管理权限", 37220, 2, 序列化=序列化, 反序列化=反序列化, 保留=1)
