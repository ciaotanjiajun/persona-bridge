#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""消息的表情回应汇总 —— GetRecentUseEmojiList 0x9084_1。

返回这条消息上所有被加过的表情回应（哪个表情、多少人加、最后一次时间）。
请求 { 2 groupId, 3 sequence, 4 emojiId, 5 emojiType, 6 cookie, 8 count }
回包 { 1 field1, 2 entries[]{ 1 lastReactionTime, 2 count, 3 emojiType, 4 emojiId } }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def 序列化(参数):
    取 = 参数.get
    return b"".join([
        消息构造._变长(2, int(取("group_id"))),
        消息构造._变长(3, int(取("message_seq") or 取("sequence"))),
        消息构造._字节(4, str(取("emoji_id") or "").encode()),
        消息构造._变长(5, int(取("emoji_type", 0))),
        消息构造._变长(8, int(取("count", 20))),
        消息构造._变长(12, 12),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    条目 = []
    for f in (根.全部字段 if 根 else []):
        if f.字段号 != 2 or f.类型 != WireType_LengthDelimited:
            continue
        e = 线消息.decode(f.字节 or b"")
        条目.append({
            "emoji_id": (取字节(e, 4) or b"").decode("utf-8", "ignore"),
            "emoji_type": 取变长(e, 3),
            "count": 取变长(e, 2),
            "last_reaction_time": 取变长(e, 1),
        })
    return {"entries": 条目}


规格 = 服务("表情回应汇总", 0x9084, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
