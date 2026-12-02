#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群搜索开关 —— 0x89a_0 的 settings #35/#36（NRM 的 SetSearch）。

请求：{ 1: groupUin, 2: settings{ 35: noFingerOpen, 36: noCodeFingerOpen }, 12: 0 }

两个开关（都被服务端标 "被搜索方式"）：
    noFingerOpen       关键词/群指纹搜索
    noCodeFingerOpen   群号搜索
取值是 0/1（NRM 注释："settings 里 at least one flag 才会真改"——
空 settings 是 no-op）。

和 `全员禁言` / `成员权限` / `入群方式` / `新成员历史` 都是 **同一个 0x89a_0**，
靠 body 形状区分。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    群号 = int(参数["group_id"])
    设置 = b""
    if 参数.get("no_finger_open") is not None:
        设置 += 消息构造._变长含零(35, int(参数["no_finger_open"]))
    if 参数.get("no_code_finger_open") is not None:
        设置 += 消息构造._变长含零(36, int(参数["no_code_finger_open"]))
    if not 设置:
        raise NotImplementedError(
            "至少给一个：no_finger_open / no_code_finger_open（空 settings 是 no-op）")
    体 = b"".join([
        消息构造._变长(1, 群号),
        消息构造._字节(2, 设置),
        消息构造._变长(12, 0),
    ])
    return 体


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("搜索开关", 2202, 0, 序列化=序列化, 反序列化=反序列化)
