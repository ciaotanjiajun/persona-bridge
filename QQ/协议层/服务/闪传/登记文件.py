#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：登记 fileId —— 0x12a9_103（uinForm=true，payload 在 **f12**）。

跟 100 的结构只差几处：config.f103 一样、wrapper.f2 是 fileId 字符串（100 那里是 0）、
filesetWrap 挪到 **f10**、FileInfo 带 md5(hex)。
fileId 是客户端自己拼的 protobuf（base64url），见 `分片上传.组文件id`。
参照物 `apply-upload.ts`。
"""

import time as _t

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造
from . import 准备上传 as _共


def 序列化(参数):
    缩略 = 参数.get("缩略")
    负载 = b"".join([
        消息构造._字节(1, b"".join([
            消息构造._字节(1, _共.组文件信息(参数, 带md5=True, 缩略=缩略)),
            消息构造._字节(2, str(参数["file_id"]).encode()),
            消息构造._变长(3, 1),
            消息构造._变长(4, int(_t.time())),
            消息构造._变长(5, 1209600),
            消息构造._变长含零(6, 0),
        ])),
        消息构造._字节(2, 消息构造._变长(1, 2)),
        消息构造._字节(3, b"".join([
            消息构造._变长含零(1, 0),
            消息构造._变长含零(2, 0),
            消息构造._变长含零(3, 0),
            消息构造._文本含空(4, b""),
        ])),
        消息构造._字节(10, _共.组集合包装(参数)),
    ])
    return b"".join([
        消息构造._字节(1, _共._头(103, 24 if 缩略 == "jpg" else (23 if 缩略 else 22))),
        消息构造._字节(12, 负载),
    ])


def 反序列化(正文):
    return {"ack": True}


规格 = 服务("登记文件", 0x12A9, 103, 序列化=序列化, 反序列化=反序列化, 保留=1)
