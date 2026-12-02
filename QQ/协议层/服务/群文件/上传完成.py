#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群文件「上传完成」通知 —— 0x6d9_4。

这是 QQ 传完字节后**必发的那一发收尾包**（2026-11-21 17:43 `cap-000047.bin`），
少了它文件只在服务端挂着、群文件列表里永远不出现：

    body #4 → #5 {
        1 群号
        2 appId(4)
        3 { 1 busId(102), 2 fileId, 3 32 位随机数, 4 "{}", 5 1 }
    }

`#3#3` 那条 32 位值（抓包里 832155762）看不出含义，按随机数发，服务端没挑。
"""

import random as _random

from 服务.规格.规格定义 import 服务, 取变长, 取文本
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    内文件 = b"".join([
        消息构造._变长(1, int(参数.get("bus_id") or 102)),
        消息构造._字节(2, str(参数["file_id"]).encode()),
        消息构造._变长含零(3, int(参数.get("随机") or _random.getrandbits(31))),
        消息构造._字节(4, b"{}"),
        消息构造._变长(5, 1),
    ])
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(2, int(参数.get("app_id") or 4)),
        消息构造._字节(3, 内文件),
    ])
    return 消息构造._字节(5, 内)


def 反序列化(正文):
    根 = 线消息.decode(正文)
    进 = None
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 == 2 and f.字段号 in (1, 5):
            进 = 线消息.decode(f.字节 or b"")
            break
    码 = 取变长(进, 1) if 进 is not None else 0
    文案 = 取文本(进, 2) if 进 is not None else ""
    if 码:
        raise ValueError("retCode=%s %s" % (码, 文案))
    return {"ok": True, "说明": 文案}


规格 = 服务("上传完成", 1753, 4, 序列化=序列化, 反序列化=反序列化, 保留=1)
