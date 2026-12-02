#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""还能量几次 @全体 —— GetAtAllRemain 0x8a7_0。

请求 { 1 basic1=1, 2 basic2=2, 3 basic3=1, 4 自己uin, 5 群号, 12 type=0 }
回包 { 2 groupRemain, 3 uinRemain, 6 canAtAll, 4 提示文案 }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._变长(1, 1),
        消息构造._变长(2, 2),
        消息构造._变长(3, 1),
        消息构造._变长(4, int(参数["uin"])),
        消息构造._变长(5, int(参数["group_id"])),
        消息构造._变长(12, 0),
    ])
    return 内


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"remain_for_group": 取变长(根, 2), "remain_for_uin": 取变长(根, 3),
            "can_at_all": bool(取变长(根, 6)), "tip": 取字节(根, 4)}


规格 = 服务("艾特全体", 2215, 0, 序列化=序列化, 反序列化=反序列化)
