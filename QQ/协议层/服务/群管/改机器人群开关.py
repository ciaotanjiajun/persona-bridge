#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机器人群开关（改）—— modifyGroupExtInfoV2 0xf00_3。

请求 { 1 groupCode, 2 GroupExtInfo{ 1 groupCode, 2 EXTInfo{ 29 inviteRobotMemberSwitch, 30 inviteRobotMemberExamine } } }
跟 群扩展信息 0xef0_1（读）配对。
NT 的 GroupExtFilter 只对 client 侧生效 —— 服务端只看提供什么字段。
只写 caller 提供的字段，不写就不传。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    取 = 参数.get
    群 = int(取("group_id"))
    ext = b""
    if 取("robot_member_switch") is not None:
        ext += 消息构造._变长(29, int(取("robot_member_switch")))
    if 取("robot_member_examine") is not None:
        ext += 消息构造._变长(30, int(取("robot_member_examine")))
    if not ext:
        return b""
    内 = 消息构造._变长(1, 群) + 消息构造._字节(2, ext)
    return 消息构造._变长(1, 群) + 消息构造._字节(2, 内)


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"result": 取变长(根, 1) if 根 else 0}


def 取变长(根, 号):
    for f in (根.全部字段 if 根 else []):
        if f.字段号 == 号 and f.类型 == 0:
            return f.整数
    return 0


规格 = 服务("改机器人群开关", 0xf00, 3, 序列化=序列化, 反序列化=反序列化, 保留=1)
