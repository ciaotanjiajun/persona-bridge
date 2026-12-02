#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系统表情面板 —— FetchSysFaces 0x9154_1。

一次拿回 QQ 三个表情包（经典 / 特大 / 魔法），每个包里是表情列表。
请求 { 1:1, 2:1, 3:1, 4:{ 1:"" } }
回包 { 2: commonFace{ 1: emojiList[]{ 1: packName, 2: emojiDetail[]{...} } },
       3: specialBigFace, 4: specialMagicFace }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def 序列化(参数):
    return b"".join([
        消息构造._变长(1, 1),
        消息构造._变长(2, 1),
        消息构造._变长(3, 1),
        消息构造._字节(4, 消息构造._字节(1, b"")),
    ])


def _解表情(体):
    return {
        "qsid": (取字节(体, 1) or b"").decode("utf-8", "ignore"),
        "qdes": (取字节(体, 2) or b"").decode("utf-8", "ignore"),
        "emcode": (取字节(体, 3) or b"").decode("utf-8", "ignore"),
        "qcid": 取变长(体, 4),
        "ani_sticker_type": 取变长(体, 5),
        "ani_sticker_pack_id": 取变长(体, 6),
        "ani_sticker_id": 取变长(体, 7),
    }


def _解内容(内容):
    包列表 = []
    for f in 内容.全部字段:
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited:
            continue
        包 = 线消息.decode(f.字节 or b"")
        包名 = (取字节(包, 1) or b"").decode("utf-8", "ignore")
        表情 = []
        for g in 包.全部字段:
            if g.字段号 == 2 and g.类型 == WireType_LengthDelimited:
                表情.append(_解表情(线消息.decode(g.字节 or b"")))
        包列表.append({"pack_name": 包名, "emojis": 表情})
    return 包列表


def 反序列化(正文):
    根 = 线消息.decode(正文)
    结 = {}
    for f in (根.全部字段 if 根 else []):
        if f.字段号 == 2:
            结["common"] = _解内容(线消息.decode(f.字节 or b""))
        if f.字段号 == 3:
            结["special_big"] = _解内容(线消息.decode(f.字节 or b""))
        if f.字段号 == 4:
            结["special_magic"] = _解内容(线消息.decode(f.字节 or b""))
    return 结


规格 = 服务("系统表情面板", 0x9154, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
