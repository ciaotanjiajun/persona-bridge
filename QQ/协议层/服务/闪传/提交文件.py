#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：fileset 内文件元数据上报（commit）—— 0x93d0_1。

请求 f1=1 · f2=filesetUuid · f3=filesetUuid（上传 key）
     · f4=repeated[{1 fileset, 2 fileUuid, 3=0, 4 空, 5=1, 6 文件序号, 7 格式码,
                    8 文件名, 9 原名, 10=0, 11 大小, 12=0, 24 空}]
     · f5=1 · f6=1
回包 ack。

**`#3/#6/#7/#10/#12` 这几个 0 必须显式上 wire**（服务端严格校验字段存在，
省掉的话文件不计入 fileset）—— 所以这里全用 `_变长含零`。
参照物 `commit-file.ts`。
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def 序列化(参数):
    条们 = []
    for 条 in 参数.get("文件们") or []:
        条们.append(消息构造._字节(4, b"".join([
            消息构造._字节(1, str(参数["fileset"]).encode()),
            消息构造._字节(2, str(条["file_uuid"]).encode()),
            消息构造._变长含零(3, 0),
            消息构造._文本含空(4, b""),
            消息构造._变长(5, 1),
            消息构造._变长(6, int(条["序号"])),
            消息构造._变长(7, int(条["格式码"])),
            消息构造._字节(8, str(条["name"]).encode()),
            消息构造._字节(9, str(条.get("orig") or 条["name"]).encode()),
            消息构造._变长含零(10, 0),
            消息构造._变长(11, int(条["size"])),
            消息构造._变长含零(12, 0),
            消息构造._文本含空(24, b""),
        ])))
    return b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, str(参数["fileset"]).encode()),
        消息构造._字节(3, str(参数["fileset"]).encode()),
    ] + 条们 + [消息构造._变长(5, 1), 消息构造._变长(6, 1)])


def 反序列化(正文):
    根 = 线消息.decode(正文)
    return {"ack": True, "fileset": str(根 and "" or "") or None}


规格 = 服务("提交文件", 0x93D0, 1, 序列化=序列化, 反序列化=反序列化, 保留=0)
