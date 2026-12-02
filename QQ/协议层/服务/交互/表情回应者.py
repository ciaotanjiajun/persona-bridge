#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""看谁对消息加了表情回应 —— GetEmojiLikes 0x9083_1。

请求 { 2 groupId, 3 sequence, 4 emojiType, 5 emojiId, 6 cookie, 8 count }
回包 { 1 users[]{ 1 uin, 2 nick, 3 headUrl }, 2 cookie, 3 isLast, 4 isFirst }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def 序列化(参数):
    取 = 参数.get
    body = b"".join([
        消息构造._变长(2, int(取("group_id"))),
        消息构造._变长(3, int(取("message_seq") or 取("sequence"))),
        消息构造._变长(4, int(取("emoji_type", 1))),
        消息构造._字节(5, str(取("emoji_id") or "1").encode()),
    ])
    if 取("cookie"):
        body += 消息构造._字节(6, str(取("cookie")).encode())
    body += 消息构造._变长(8, int(取("count", 20)))
    return body


def 反序列化(正文):
    根 = 线消息.decode(正文)
    users = []
    for f in (根.全部字段 if 根 else []):
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited:
            continue
        u = 线消息.decode(f.字节 or b"")
        users.append({"user_id": 取变长(u, 1),
                      "nickname": (取字节(u, 2) or b"").decode("utf-8", "ignore"),
                      "avatar": (取字节(u, 3) or b"").decode("utf-8", "ignore")})
    return {"users": users,
            "cookie": (取字节(根, 2) or b"").decode() if 根 else "",
            "is_last": bool(取变长(根, 3)) if 根 else True}


规格 = 服务("表情回应者", 0x9083, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
