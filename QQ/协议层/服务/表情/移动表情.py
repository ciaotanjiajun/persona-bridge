#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收藏表情移动（两步）—— 0x902f_1 + 0x902e_1 opType=2。

第1步 0x902f_1: 发移动指令 { 1:{1:1024, 2:osVersion, 3:"9.9.26"}, 2:emojiId, 3:position }
第2步 0x902e_1 opType=2: 上传新顺序列表 { 1:1, 2:osVersion, 3:2, 4:[{1:emojiId, 2:md5}] }
envelope f12=1（uinForm）。必须两步都发，单发不生效。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def _order(参数):
    取 = 参数.get
    环境 = b"".join([
        消息构造._变长(1, 1024),
        消息构造._字节(2, b""),
        消息构造._字节(3, b"9.9.26"),
    ])
    return b"".join([
        消息构造._字节(1, 环境),
        消息构造._字节(2, str(取("emoji_id")).encode()),
        消息构造._变长(3, int(取("position", 1))),
    ])


def _move(参数):
    取 = 参数.get
    列表 = 取("emoji_list") or []
    body = b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, b""),
        消息构造._变长(3, 2),
    ])
    for e in 列表:
        条 = b"".join([
            消息构造._字节(1, str(e.get("emoji_id")).encode()),
            消息构造._字节(2, str(e.get("md5")).encode()),
        ])
        body += 消息构造._字节(4, 条)
    return body


def 反(正文):
    return {}


表情移动指令 = 服务("表情移动指令", 0x902f, 1, 序列化=_order, 反序列化=反, 保留=1)
表情移动上传 = 服务("表情移动上传", 0x902e, 1, 序列化=_move, 反序列化=反, 保留=1)
