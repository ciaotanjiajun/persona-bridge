#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收藏表情 Faceroam 系列 —— Faceroam.OpReq (trpc ImgStore.Faceroam.OpReq)。

拉列表：  opType=1，field6=1
删除：    opType=2，body{ 1 emojiId }
"""

from 服务.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def _请求(参数, op_type):
    取 = 参数.get
    inner = b"".join([
        消息构造._变长(1, 1024),
        消息构造._字节(2, b""),
        消息构造._字节(3, b"9.9.20"),
    ])
    body = b""
    if 取("emoji_id"):
        body = 消息构造._字节(5, 消息构造._字节(1, str(取("emoji_id")).encode()))
    包 = b"".join([
        消息构造._字节(1, inner),
        消息构造._变长(2, int(取("user_id") or 0)),
        消息构造._变长(3, op_type),
    ]) + body
    if op_type == 1:
        包 += 消息构造._变长(6, 1)
    return 包


def 拉列表序列化(参数):
    return _请求(参数, 1)


def 删序列化(参数):
    return _请求(参数, 2)


def _反序列化(正文):
    根 = 线消息.decode(正文)
    ids = []
    总数 = 0
    for f in (根.全部字段 if 根 else []):
        if f.字段号 == 1 and f.类型 == WireType_LengthDelimited:
            item = 线消息.decode(f.字节 or b"")
            for g in item.全部字段:
                if g.字段号 == 1 and g.类型 == WireType_LengthDelimited:
                    ids.append((g.字节 or b"").decode("utf-8", "ignore"))
                if g.字段号 == 4:
                    总数 = g.变长
    return {"emoji_ids": ids, "total_count": 总数}


拉列表 = 服务("拉收藏表情列表", 0x6ff, 501, 序列化=拉列表序列化, 反序列化=_反序列化)
删表情   = 服务("删收藏表情",     0x6ff, 501, 序列化=删序列化, 反序列化=_反序列化)
