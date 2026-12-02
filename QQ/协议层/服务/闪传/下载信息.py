#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：拉 fileset 的下载信息 —— 0x93d4_1。

请求 {1 filesetUuid, 2{1 "", 2=1, 3=18, 4 "", 5{1=0}, 6{1=0,2=0}}, 3=7, 4=1}
回包 f1 → f3 repeated 文件信息 {1 集合, 2 fileUuid, 5/6/7, 8 文件名, 9 原名, 11 大小,
                              13 缩略图下载, 14 主文件{1 fileId, 3=2}}

**这里拿到的 f14.fileId 才是主文件的**（0x93d3 里 f9 那个是缩略图的），
拿它去 0x12a9_200 换主文件直链。
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._文本含空(1, b""),
        消息构造._变长(2, 1),
        消息构造._变长(3, 18),
        消息构造._文本含空(4, b""),
        消息构造._字节(5, 消息构造._变长含零(1, 0)),
        消息构造._字节(6, b"".join([消息构造._变长含零(1, 0),
                                   消息构造._变长含零(2, 0)])),
    ])
    return b"".join([
        消息构造._字节(1, str(参数["fileset"]).encode()),
        消息构造._字节(2, 内),
        消息构造._变长(3, 7),
        消息构造._变长(4, 1),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    条们 = []
    入口 = None
    for f in (根.全部字段 or []) if 根 is not None else []:
        if f.字段号 == 1 and f.类型 == 2:
            入口 = 线消息.decode(f.字节 or b"")
    for f in (入口.全部字段 or []) if 入口 is not None else []:
        if f.字段号 != 3 or f.类型 != 2:
            continue
        条 = 线消息.decode(f.字节 or b"")
        主 = None
        for g in (条.全部字段 or []):
            if g.字段号 == 14 and g.类型 == 2:
                主 = 线消息.decode(g.字节 or b"")
        条们.append({
            "fileset": 取文本(条, 1),
            "file_uuid": 取文本(条, 2),
            "序号": 取变长(条, 6),
            "name": 取文本(条, 8),
            "size": 取变长(条, 11),
            "主文件id": 取文本(主, 1) if 主 is not None else "",
        })
    return {"文件们": 条们, "条数": len(条们)}


规格 = 服务("下载信息", 0x93D4, 1, 序列化=序列化, 反序列化=反序列化, 保留=0)
