#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：申请创建 fileset —— 0x93cf_1。

请求 f1=1 · f2=文件信息{2 文件名, 3 原名, 4 类型=1, 5 大小,
                          10 上传者{1 uin(字符串), 2 昵称, 3 uid, 4 空}, 16=1, 20=0, 21=0}
     · f3=类型码（zip=6 / 压缩包=2 / 其它=7）· f12=1
回包 f1=filesetUuid（=上传会话 key）· f3=分享链接 https://qfile.qq.com/q/<code>

参照物 `protocol/src/oidb-services/flash-transfer/apply-fileset.ts`（reserved=0）。
"""

from 服务.规格.规格定义 import 服务, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    上传者 = b"".join([
        消息构造._字节(1, str(参数.get("自己uin") or "").encode()),
        消息构造._字节(2, str(参数.get("昵称") or "").encode()),
        消息构造._字节(3, str(参数.get("自己uid") or "").encode()),
        消息构造._文本含空(4, b""),
    ])
    文件 = b"".join([
        消息构造._字节(2, str(参数["name"]).encode()),
        消息构造._字节(3, str(参数.get("orig") or 参数["name"]).encode()),
        消息构造._变长(4, 1),
        消息构造._变长含零(5, int(参数["size"])),
        消息构造._字节(10, 上传者),
        消息构造._变长(16, 1),
        消息构造._变长含零(20, 0),
        消息构造._变长含零(21, 0),
    ])
    return b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, 文件),
        消息构造._变长(3, int(参数.get("type_code") or 7)),
        消息构造._变长(12, 1),
    ])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    uuid = 取文本(根, 1)
    if not uuid:
        raise ValueError("回包里没有 filesetUuid")
    return {"fileset": uuid, "分享链接": 取文本(根, 3), "ttl": 取文本(根, 5)}


规格 = 服务("申请集合", 0x93CF, 1, 序列化=序列化, 反序列化=反序列化, 保留=0)
