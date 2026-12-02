#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群的扩展开关（能不能拉机器人进来）—— 0xef0_1（uinForm → 保留位 1）。

请求 { 1 groupCodes[], 2 filter{ 1 inviteRobotMemberSwitch, 2 inviteRobotMemberExamine } }
回包 items[] { 1 群号, 2 resultCode, 3 ext{ 1 开关, 2 审核 } }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


def 序列化(参数):
    return b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._字节(2, 消息构造._变长(1, 1) + 消息构造._变长(2, 1)),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    条目 = []
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited:
            continue
        条 = 线消息.decode(f.字节 or b"")
        扩展 = 线消息.decode(取字节(条, 3))
        条目.append({"group_id": 取变长(条, 1), "result_code": 取变长(条, 2),
                     "robot_member_switch": 取变长(扩展, 1),
                     "robot_member_examine": 取变长(扩展, 2)})
    return 条目


规格 = 服务("群扩展信息", 3824, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
