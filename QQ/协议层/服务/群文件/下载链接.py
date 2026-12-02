#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群文件下载链接 —— GetGroupFileUrl 0x6d6_2（uinForm → 保留位 1）。

请求 { 3: download { 1 群号, 2 appId=7, 3 busId, 4 fileId [, 6 urlType] } }
回包 body { 3: download { 1 retCode, 2 retMsg, 4 downloadIp, 5 downloadDns, 6 downloadUrl } }

这一层只交 dns + 路径；**拼 URL 是动作层的事**（它才知道 file_id 怎么写进 fname）：

    https://{dns}/ftn_handler/{path_hex}/?fname={fileId}

**`#6 urlType` 别给 1**：给 1 回的是 32 字节废令牌，拼出来一律 HTTP 400；
不给 / 0 / 2 是 64 字节有效令牌（实测下载 74863 字节、sha1 对得上）。
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(2, 7),
        消息构造._变长(3, int(参数.get("bus_id") or 102)),
        消息构造._字节(4, str(参数["file_id"]).encode()),
        消息构造._变长(6, int(参数.get("url_type") or 0)),
    ])
    return 消息构造._字节(3, 内)


def 反序列化(正文):
    下载 = 线消息.decode(取字节(线消息.decode(正文), 3))
    if 下载 is None:
        raise ValueError("回包里没有下载信息")
    码 = 取变长(下载, 1)
    if 码:
        raise ValueError("retCode=%s %s" % (码, 取文本(下载, 2)))
    域名 = 取文本(下载, 5) or 取文本(下载, 4)
    路径 = 取字节(下载, 6)
    if not 域名 or not 路径:
        raise ValueError("缺域名或路径")
    return {"dns": 域名, "path_hex": 路径.hex().upper(),
            "path_len": len(路径), "ipv6": 取文本(下载, 15)}


规格 = 服务("下载链接", 1750, 2, 序列化=序列化, 反序列化=反序列化, 保留=1)
