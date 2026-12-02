#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群邀请策略 —— 0x89a_0（set-member-invite-policy）。

settings 字段: 23 appPrivilegeFlag, 24 appPrivilegeMask, 29 allowMemberInvite
0=允许，1=需审核。三个值都可能是 0，必须显式写。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    settings = b""
    for 字段号, 名字 in [(23, "app_privilege_flag"), (24, "app_privilege_mask"), (29, "allow_member_invite")]:
        v = 取(名字)
        if v is not None:
            settings += 消息构造._变长(字段号, int(v))
    return b"".join([
        消息构造._变长(1, int(取("group_id"))),
        消息构造._字节(2, settings),
        消息构造._变长(12, 0),
    ])


def 反(正文):
    return {}


邀请策略 = 服务("邀请策略", 0x89a, 0, 序列化=序列化, 反序列化=反, 保留=1)
