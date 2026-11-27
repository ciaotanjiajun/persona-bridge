#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""拉收藏表情备注 —— 0x902e_1 opType=2（supplement）。

业务体（OIDB 信封 f4 内）:
  { 1:1, 2:osVersion, 3:2, 4:[{ 1:{ 1:emojiId, 2:md5 } }] }
请求列出要查的 emojiId/md5，返回 f4 里带备注 desc（旧版 f2 / 新版 f3）。
"""

from 服务.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def 序列化(参数):
    取 = 参数.get
    列表 = 取("emoji_list") or []
    body = b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, b""),
        消息构造._变长(3, 2),
    ])
    for e in 列表:
        条 = b"".join([
            消息构造._字节(1, 消息构造._字节(1, str(e.get("emoji_id")).encode()) +
                             消息构造._字节(2, str(e.get("md5")).encode())),
        ])
        body += 消息构造._字节(4, 条)
    return body


def 反序列化(正文):
    根 = 线消息.decode(正文)
    条目 = []
    for f in (根.全部字段 if 根 else []):
        if f.字段号 != 4 or f.类型 != WireType_LengthDelimited:
            continue
        e = 线消息.decode(f.字节 or b"")
        emoji = 线消息.decode(取字节(e, 1))
        条目.append({
            "emoji_id": (取字节(emoji, 1) or b"").decode("utf-8", "ignore"),
            "md5": (取字节(emoji, 2) or b"").decode("utf-8", "ignore"),
            "desc": (取字节(e, 3) or b"").decode("utf-8", "ignore"),
        })
    return {"entries": 条目}


规格 = 服务("拉表情备注", 0x902e, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
