#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""改收藏表情备注 —— 0x902e_1 opType=3。

业务体（OIDB 信封 f4 内）:
  { 1:1, 2:osVersion, 3:3, 5:{ 1:{ 1:emojiId, 2:md5 }, 2:desc }, 12:1 }
emoji_id 格式 `<uin>_0_0_0_<MD5>_0_0`，md5 是 32 位大写 hex。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    entry = b"".join([
        消息构造._字节(1, 消息构造._字节(1, str(取("emoji_id")).encode()) +
                         消息构造._字节(2, str(取("md5")).encode())),
        消息构造._字节(2, str(取("desc") or "").encode()),
    ])
    return b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, b""),
        消息构造._变长(3, 3),
        消息构造._字节(5, entry),
        消息构造._变长(12, 1),
    ])


def 反序列化(正文):
    return {}


规格 = 服务("改收藏表情备注", 0x902e, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
