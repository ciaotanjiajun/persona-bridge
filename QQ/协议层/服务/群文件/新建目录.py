#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新建群文件目录 —— CreateGroupFolder 0x6d7_0（uinForm → 保留位 1）。

请求 { 1: create { 1 群号, 3 rootDirectory, 4 folderName } }（无 appId）
回包 create { retcode, retMsg, folderInfo{ folderId, folderName, folderPath } }
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._字节(3, str(参数.get("parent") or "/").encode()),
        消息构造._字节(4, str(参数["name"]).encode()),
    ])
    return 消息构造._字节(1, 内)


def 反序列化(正文):
    结果 = 线消息.decode(取字节(线消息.decode(正文), 1))
    if 结果 is None:
        raise ValueError("回包里没有 create 结果")
    码 = 取变长(结果, 1)
    if 码:
        raise ValueError("retcode=%s %s" % (码, 取文本(结果, 2)))
    信息 = 线消息.decode(取字节(结果, 4)) or 线消息.decode(取字节(结果, 3))
    if 信息 is None:
        return {"folder_id": "", "folder_name": "", "folder_path": ""}
    # 实测（2026-11-22）回包是 #4 folderInfo{1 目录 id, 2 父路径, 3 名字(常空),
    # 4/5 时间, 6/9 uin}；以前按 #3 取，所以永远拿到空 id。
    return {"folder_id": 取文本(信息, 1), "folder_name": 取文本(信息, 3),
            "folder_path": 取文本(信息, 2)}


规格 = 服务("新建目录", 1751, 0, 序列化=序列化, 反序列化=反序列化, 保留=1)
