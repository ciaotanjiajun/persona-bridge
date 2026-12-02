#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：拉 fileset 详情 —— 0x93d3_1。请求 f1=filesetUuid · f2=7。

回包 f1 = repeated 文件条目 {1 filesetUuid, 2 文件名, 3 原名, 4 类型, 5 大小,
                            8{1 分享链接}, 9{1 fileId, 2{1 类型, 2 下载URL}}}
用来确认「文件真的在服务端、大小对不对」。
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    return b"".join([
        消息构造._字节(1, str(参数["fileset"]).encode()),
        消息构造._变长(2, int(参数.get("参数2") or 7)),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    文件们 = []
    for f in (根.全部字段 or []) if 根 is not None else []:
        if f.字段号 != 1 or f.类型 != 2:
            continue
        条 = 线消息.decode(f.字节 or b"")
        下载 = None
        分享 = None
        for g in (条.全部字段 or []):
            if g.字段号 == 8 and g.类型 == 2:
                分享 = 取文本(线消息.decode(g.字节 or b""), 1)
            if g.字段号 == 9 and g.类型 == 2:
                包 = 线消息.decode(g.字节 or b"")
                下载 = {"fileId": 取文本(包, 1)}
                子 = None
                for h in (包.全部字段 or []):
                    if h.字段号 == 2 and h.类型 == 2:
                        子 = 线消息.decode(h.字节 or b"")
                if 子 is not None:
                    下载["下载URL"] = 取文本(子, 2)
        文件们.append({
            "fileset": 取文本(条, 1),
            "name": 取文本(条, 2),
            "orig": 取文本(条, 3),
            "类型": 取变长(条, 4),
            "size": 取变长(条, 5),
            "分享链接": 分享,
            "下载": 下载,
        })
    return {"文件们": 文件们, "条数": len(文件们)}


规格 = 服务("集合详情", 0x93D3, 1, 序列化=序列化, 反序列化=反序列化, 保留=0)
