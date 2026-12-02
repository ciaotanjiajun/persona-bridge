#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设 QQ 资料 —— SetProfile 0x112a_2。

请求 { 1 uin, 2 stringProfiles[]{ 1 fieldId, 2 value }, 3 intProfiles[]{ 1 fieldId, 2 value } }

常用 fieldId:
  20002 nickname
  102   personalNote (个人说明)
  31000 sex (int)
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def 序列化(参数):
    取 = 参数.get
    串表 = b""
    for 号, 名 in [(20002, "nickname"), (102, "personal_note")]:
        if 取(名) is not None:
            条 = 消息构造._变长(1, 号) + 消息构造._字节(2, str(取(名)).encode())
            串表 += 消息构造._字节(2, 条)
    整表 = b""
    if 取("sex") is not None:
        条 = 消息构造._变长(1, 31000) + 消息构造._变长(2, int(取("sex")))
        整表 += 消息构造._字节(3, 条)
    return b"".join([
        消息构造._变长(1, int(取("user_id") or 0)),
    ]) + 串表 + 整表


def 反(正文):
    return {}


设QQ资料 = 服务("设QQ资料", 0x112a, 2, 序列化=序列化, 反序列化=反, 保留=1)
