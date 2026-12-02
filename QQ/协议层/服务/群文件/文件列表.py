#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列群文件 —— ListGroupFilesPage 0x6d8_1（uinForm → 保留位 1）。

请求 { 2: list { 1 群号, 2 appId=7, 3 targetDirectory, 5 每页, 9 sortBy=1,
                  13 startIndex, 17 field17=2 } }
回包 body { 2: list { 1 retCode, 2 retMsg, 3 clientWording, 4 isEnd,
                      5 items[], 7 totalCount, 13 nextStartIndex } }

坑（都是自己写错，不是权限）：
  · 根目录必须传 "/"，不传或传空串只回总数、entries 空
  · 翻页用回包 #13，别自己 += 本页
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造

_APPID = 7


def 序列化(参数):
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(2, _APPID),
        消息构造._字节(3, str(参数.get("folder") or "/").encode()),
        消息构造._变长(5, int(参数.get("count") or 20)),
        消息构造._变长(9, 1),
        消息构造._变长(13, int(参数.get("start") or 0)),
        消息构造._变长(17, 2),
    ])
    return 消息构造._字节(2, 内)


def _一条(字节):
    """items[] 一条：外层 #1 类型，文件字段在 #3，目录字段在 #2。

    2026-11-22 实测（group 764364674）：文件条目 外{1:1, 3:{...}}；
    目录条目 外{1:2, 2:{1:"%/uuid", 2:"/", 3:名字, 7:创建人, 10:创建人名}}。
    以前一律取 #3，目录条目就退化成「整段裸 protobuf 当名字」。
    """
    from 编解码.线格式层 import 线消息
    外 = 线消息.decode(字节)
    类 = 取变长(外, 1)
    内 = 线消息.decode(取字节(外, 3))
    if 内 is None:
        内 = 线消息.decode(取字节(外, 2)) or 外
    if 类 != 1:
        # 目录条目：字段号与文件不同，别按文件那套硬解
        名 = 取文本(内, 3) or 取文本(内, 2)
        路径 = 取文本(内, 2)
        人 = 取文本(内, 10) or 取文本(内, 7)
        return {
            "type": 类,
            "file_id": 取文本(内, 1),
            "name": 名,
            "size": 0,
            "bus_id": 0,
            "upload_time": 取变长(内, 4),
            "expire_time": 0,
            "modify_time": 取变长(内, 5),
            "download_times": 0,
            "sha1": "",
            "md5": "",
            "uploader_name": 人,
            "uploader": 取变长(内, 6),
            "parent": 路径,
        }
    return {
        "type": 类,                      # 1=文件，其它=目录之类
        "file_id": 取文本(内, 1),
        "name": 取文本(内, 2),
        "size": 取变长(内, 3),
        "bus_id": 取变长(内, 4),
        "upload_time": 取变长(内, 6),
        "expire_time": 取变长(内, 7),
        "modify_time": 取变长(内, 8),
        "download_times": 取变长(内, 9),
        "sha1": 取字节(内, 10).hex(),                # 20 字节
        "md5": 取字节(内, 12).hex(),                 # 16 字节
        "uploader_name": 取文本(内, 14),
        "uploader": 取变长(内, 15),
        "parent": 取文本(内, 16),
    }


def 反序列化(正文):
    from 编解码.线格式层 import 线消息
    列表 = 线消息.decode(取字节(线消息.decode(正文), 2))
    if 列表 is None:
        return {"items": [], "is_end": True, "total": 0, "next_start": 0}
    码 = 取变长(列表, 1)
    if 码:
        raise ValueError("retCode=%s %s" % (码, 取文本(列表, 2)))
    from 编解码.线格式层 import WireType_LengthDelimited
    条目 = [_一条(f.字节 or b"") for f in 列表.全部字段
            if f.字段号 == 5 and f.类型 == WireType_LengthDelimited]
    return {"items": 条目, "is_end": bool(取变长(列表, 4)),
            "total": 取变长(列表, 7), "next_start": 取变长(列表, 13)}


规格 = 服务("文件列表", 1752, 1, 序列化=序列化, 反序列化=反序列化, 保留=1)
