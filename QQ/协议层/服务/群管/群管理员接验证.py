#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群管理员接收验证（谁能看到/处理进群申请）—— SetAdminReceiveVerify 0x904_1。

请求 { 1 groupCode, 2 operation{ 1 adminUins[], 2 authority: 1=允许, 3 operate: 1=开 0=关 } }
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    取 = 参数.get
    操作 = b"".join([
        消息构造._变长(1, int(取("user_id"))),  # 只改一个
        消息构造._变长(2, 1),  # authority
        消息构造._变长(3, 1 if 取("enable", True) else 0),
    ])
    return b"".join([
        消息构造._变长(1, int(取("group_id"))),
        消息构造._字节(2, 操作),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    成功 = []
    for f in (根.全部字段 if 根 else []):
        if f.字段号 != 2:
            continue
        结果 = 线消息.decode(f.字节 or b"")
        for g in (结果.全部字段 if 结果 else []):
            if g.字段号 == 1:
                成功.append(g.整数)
    return {"successful_uins": 成功}


规格 = 服务("群管理员接验证", 0x904, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
