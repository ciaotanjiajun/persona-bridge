#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群待办 / 群顶置横幅 —— QueryGroupTopBanners 0x9474_0。

请求 { 1 groupId, 2 bannerFlag: 1=只看待办 } 
返回 banners[] { 1 bizType, 2 bannerType, 3 msgId(seq_random), 8 expireTime }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def 序列化(参数):
    return b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(2, int(参数.get("banner_flag", 1))),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    横幅 = []
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited:
            continue
        b = 线消息.decode(f.字节 or b"")
        消息_id = 取字节(b, 3).decode("utf-8", "ignore") if 取字节(b, 3) else ""
        seq_rand = 消息_id.split("_") if "_" in 消息_id else []
        横幅.append({
            "biz_type": 取变长(b, 1),
            "banner_type": 取变长(b, 2),
            "msg_id": 消息_id,
            "sequence": int(seq_rand[0]) if len(seq_rand) == 2 else 0,
            "random": int(seq_rand[1]) if len(seq_rand) == 2 else 0,
            "expire_time": 取变长(b, 8),
        })
    return {"banners": 横幅, "new_seq": 取变长(根, 3) if 根 else 0}


规格 = 服务("群待办", 0x9474, 0, 序列化=序列化, 反序列化=反序列化, 保留=1)
