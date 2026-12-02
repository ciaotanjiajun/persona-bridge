#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""点内联键盘按钮 —— ClickInlineKeyboardButton 0x112e_1。

用于点 bot 发的 markdown 消息里的按钮。
请求 { 3 botAppid, 4 msgSeq, 5 buttonId, 6 callbackData, 7 0, 8 groupId, 9 1 }
回包 { 3 result, 4 promptText, 5 errMsg }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    取 = 参数.get
    return b"".join([
        消息构造._变长(3, int(取("bot_appid"))),
        消息构造._变长(4, int(取("message_seq") or 取("msg_seq"))),
        消息构造._字节(5, str(取("button_id")).encode()),
        消息构造._字节(6, str(取("callback_data") or "").encode()),
        消息构造._变长(7, 0),
        消息构造._变长(8, int(取("group_id", 0))),
        消息构造._变长(9, 1),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"result": 取变长(根, 3),
            "prompt_text": (取字节(根, 4) or b"").decode("utf-8", "ignore"),
            "err_msg": (取字节(根, 5) or b"").decode("utf-8", "ignore")}


规格 = 服务("点内联按钮", 0x112e, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
