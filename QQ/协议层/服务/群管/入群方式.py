#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""入群方式 —— SetAddOption 0x89a_0（NRM 的 SetAddOption）。

请求：{ 1: groupUin, 2: settings{ 16: addType, 30: question, 31: answer }, 12: 0 }

addType 取值（NRM 的 isQuestionAddType / wireAddType）：
    0  允许任何人
    1  需要发送验证问题
    2  需要正确回答问题
    3  不允许任何人（群主审批）
    4  答对问题（**带 answer**）
    5  只发问题（**answer 清空**）
    55 = 5 的别名（wireAddType 翻译成 5）

注意：question / answer 是 **optional**，"空串"是真写（清空另一模式），不是跳过。
和 `全员禁言` / `改群名` 是**同一个 0x89a_0**，靠 body 形状区分（settings 里
#17 是全员禁言、#23/#24 是成员权限、#16 是入群方式）。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


带问题的类型 = (4, 5, 55)


def _wire(addType):
    return 5 if addType == 55 else addType


def 序列化(参数):
    群号 = int(参数["group_id"])
    类型 = int(参数["add_type"] or 0)
    题 = 参数.get("group_question") or ""
    答 = 参数.get("group_answer") or ""
    设置 = 消息构造._变长含零(16, _wire(类型))
    if 类型 in 带问题的类型:
        设置 += 消息构造._字节(30, 题.encode("utf-8"))
        # type=4 留 answer；type=5/55 是"只发问题"，answer 清空
        设置 += 消息构造._字节(31, (答 if _wire(类型) == 4 else "").encode("utf-8"))
    体 = b"".join([
        消息构造._变长(1, 群号),
        消息构造._字节(2, 设置),
        消息构造._变长(12, 0),
    ])
    return 体


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("入群方式", 2202, 0, 序列化=序列化, 反序列化=反序列化)
