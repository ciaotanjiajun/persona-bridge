#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""管理员细分权限 —— SetAdminPermissions 0x9c1c_2（NRM 的 SetAdminPermissions）。

请求：{ 1: groupCode, 2: memberUin, 3: [{1: item, 2: value, 3: extra?}] }
item：
    1  kick_member      踢人
    2  recall_member_message  撤回群员消息
value：0=禁用 / 1=启用
kick_member 启用时**必填** extra（{1: maxKickPerDay}）——
    0（不限）/ 5 / 10 / 20 / 50 / 100 / 200（NRM 硬编码的允许值）
和 `设管理员`（0x1096_1）**不是一回事**：那条是"设/取消管理员"，
这条是"给某个管理员细调权限"。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


踢人每日上限 = (0, 5, 10, 20, 50, 100, 200)


# 2026-11-27 真机（78物业 群主 1508472365，成员 212764485）：
#   set_group_admin（0x1096_1）**真能用**（成功设了 212764485 为管理员）。
#   set_group_admin_permissions（0x9c1c_2）**业务码 319**：
#     「[oidb] rule type not match appid」—— 服务端侧规则不匹配，不是我们的
#   构造错（get 同一条 0x9c1c 通，说明 cmd/字段号对）。这条命令可能在当前
#   QQ 版本里没对群主开放（NRM 抓的可能是新版 QQ 或频道/企业场景）。
#   真实价值：拿到 319 而不是 0，证明我们构造的包被服务端收到了、是**它拒**。
#   不再继续调参 —— 见好就收，等需要时再深挖。


def _开关(开):
    """value：**1=启用 / 2=禁用**（不是 0/1）—— NRM 的 `p.x ? 1 : 2`。"""
    return 1 if 开 else 2


def 序列化(参数):
    群号 = int(参数["group_id"])
    uin = int(参数["user_id"])
    撤 = 参数.get("recall_member_message")
    踢 = 参数.get("kick_member")
    每日 = 参数.get("kick_member_per_day")
    项们 = []
    if 踢 is not None:
        项 = 消息构造._变长(1, 1) + 消息构造._变长(2, _开关(踢))
        if 踢:
            if 每日 is None or int(每日) not in 踢人每日上限:
                raise NotImplementedError(
                    "kick_member=true 时 kick_member_per_day 必须是 0/5/10/20/50/100/200 之一")
            项 += 消息构造._字节(3, 消息构造._变长(1, int(每日)))
        项们.append(项)
    if 撤 is not None:
        项们.append(消息构造._变长(1, 2)
                    + 消息构造._变长(2, _开关(撤)))
    if not 项们:
        raise NotImplementedError("至少给一个：kick_member / recall_member_message")
    体 = b"".join([
        消息构造._变长(1, 群号),
        消息构造._变长(2, uin),
    ])
    for 项 in 项们:
        体 += 消息构造._字节(3, 项)
    return 体


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ok": True, "tip": 取文本(根, 5)}


规格 = 服务("管理员权限", 39964, 2, 序列化=序列化, 反序列化=反序列化)
