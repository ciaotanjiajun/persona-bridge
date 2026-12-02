#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""处理进群申请 —— SetAddRequest 0x10c8_{1,2}。

subCmd 1 = 主收件箱，2 = 低优先级（filtered）收件箱。
accept: 1=同意，2=拒绝。
请求 { 1 accept, 2 body{ 1 sequence, 2 eventType, 3 groupUin, 4 message, 5 operateTransInfo? } }

sequence/eventType 来自 拉进群申请 0x10c0 的返回。
message 是拒绝理由（同意时传空格 ' '，服务端不接受空串）。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    同意 = bool(取("approve", True))
    拒绝理由 = (取("reason") or "").strip() or " "  # 空的话用空格
    body = b"".join([
        消息构造._变长(1, int(取("sequence") or 取("message_seq"))),
        消息构造._变长(2, int(取("event_type", 0))),
        消息构造._变长(3, int(取("group_id"))),
        消息构造._字节(4, 拒绝理由.encode("utf-8")),
    ])
    if 取("operate_trans_info"):
        body += 消息构造._字节(5, bytes.fromhex(取("operate_trans_info")))
    return 消息构造._变长(1, 1 if 同意 else 2) + 消息构造._字节(2, body)


def 反序列化(正文):
    return {}


规格 = 服务("处理进群申请", 0x10c8, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
