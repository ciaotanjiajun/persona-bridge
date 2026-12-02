#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新成员可看历史 —— 0x89a_0 的 settings #42/#43（NRM 的 SetNewMemberHistoryVisibility）。

请求：{ 1: groupUin, 2: settings{ 42: groupFlagExt4, 43: groupFlagExt4Mask }, 12: 1 }

掩码 GROUP_HISTORY_VISIBILITY_MASK = 0x4（第 2 位）。
写入用位掩码（`当前 | 0x4` 允许 / `当前 & ~0x4` 禁止）；
读出来是 **0/1 开关**（不是位掩码），注意区别。

和 `全员禁言` / `成员权限` / `入群方式` 是**同一个 0x89a_0**，靠 body 形状区分。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


掩码 = 0x4


def 序列化(参数):
    群号 = int(参数["group_id"])
    当前 = int(参数.get("current_group_flag_ext4") or 0)
    允许 = bool(参数.get("visible", True))
    新 = (当前 | 掩码) if 允许 else (当前 & ~掩码)
    设置 = (消息构造._变长含零(42, 新) + 消息构造._变长含零(43, 掩码))
    体 = b"".join([
        消息构造._变长(1, 群号),
        消息构造._字节(2, 设置),
        消息构造._变长(12, 1),
    ])
    return 体


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("新成员历史", 2202, 0, 序列化=序列化, 反序列化=反序列化)
