#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群成员权限 —— 0x89a_0 的另一种 settings 形状（NRM 的 SetMemberPermission）。

请求：{ 1: groupUin, 2: settings{ 23: appPrivilegeFlag, 24: appPrivilegeMask }, 12: 1 }
（**同一个 0x89a_0** 做多件事：settings #17 是全员禁言、#23/#24 是成员权限。）

权限位（NRM 的 GROUP_MEMBER_PERMISSION_MASKS）：
    upload_album       0x1
    create_group       0x8000
    temporary_session  0x10000
语义是**deny 位**：设了就是"禁止"，清掉就是"允许"。
每条命令只能改一个权限位（appPrivilegeMask 选哪一位），
改多个要**依次调**（不是 0x89a 族的限制，是 QQ 服务端只看一位）。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


权限位 = {
    "upload_album": 0x1,
    "create_group": 0x8000,
    "temporary_session": 0x10000,
}


def 序列化(参数):
    群号 = int(参数["group_id"])
    位 = 参数.get("permission") or ""
    if 位 not in 权限位:
        raise NotImplementedError(
            "permission 要是 upload_album / create_group / temporary_session 之一")
    掩 = 权限位[位]
    当前 = int(参数.get("current_privilege_flag") or 0)
    允许 = bool(参数.get("allow", True))
    # deny 位语义：允许=清零、禁止=置 1
    新 = (当前 & ~掩) if 允许 else (当前 | 掩)
    设置 = 消息构造._变长含零(23, 新) + 消息构造._变长含零(24, 掩)
    # NRM 的 SetMemberPermission **不带 #12**（field12 是 optional）。
    # 之前带 #12=1 时一直业务码 319，去掉之后才认（2026-11-27 对照 NRM 改的）。
    体 = b"".join([
        消息构造._变长(1, 群号),
        消息构造._字节(2, 设置),
    ])
    return 体


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("成员权限", 2202, 0, 序列化=序列化, 反序列化=反序列化)
