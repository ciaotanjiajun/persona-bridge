#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""解密钥匙 —— RequestDbKey 0xcde_2。

用于解 NT 的 SQLCipher 数据库（QQ 自己用）。
请求 { 2 info{ 1 db_salt }, 10 sessionData? }
回包 { 2 info{ 1 dbKey } }
"""

from 服务.规格.规格定义 import 服务, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    取 = 参数.get
    info = 消息构造._字节(1, str(取("db_salt") or "").encode())
    包 = 消息构造._字节(2, info)
    if 取("session_data"):
        包 += 消息构造._字节(10, bytes.fromhex(取("session_data")))
    return 包


def 反序列化(正文):
    根 = 线消息.decode(正文)
    info = None
    for f in (根.全部字段 if 根 else []):
        if f.字段号 == 2:
            info = 线消息.decode(f.字节 or b"")
    return {"db_key": (取字节(info, 1) or b"").decode() if info else ""}


规格 = 服务("解密钥匙", 0xcde, 2, 序列化=序列化, 反序列化=反序列化, 保留=1)
