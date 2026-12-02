#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群文件上传 —— UploadGroupFile 0x6d6_0。

请求 body { 1: file { 1 群号, 2 appId=4, 3 busId=102, 4 entrance=6, 5 目标文件夹,
                      6 文件名, 7 **本地绝对路径**, 8 大小, 9 sha1, 10 20 字节, 11 md5, 15 1 } }

字段是照 QQ 自己那条 `0x6d6_0` 抄的（2026-11-21 17:43 `cap-000046.bin`）：
`appId=4`（不是群文件列表用的 7）、`#7` 填的是本地绝对路径（不是 "/名"）、
`#10` 是 20 字节（我们自己发的那版填了空，服务端照样回 retCode=0 但文件不落地）。
`#10` 不是文件的任何常见哈希（sha1/sha256 前 20/sha3/blake2b 都算过，对不上），
按随机 20 字节填 —— 跟私聊文件申请里那个 `#120` 一个路数。
回包 body { 1: upload { 1 retCode, 2 retMsg, 3 clientWording, 4 uploadIp, 5 serverDns,
                        6 busId, 7 fileId, 8 checkKey, 9 fileKey, 10 已存在, 14 uploadPort } }

这一层只做「申请」：拿 fileId / checkKey / fileKey / 上传主机。
**字节还是要走 highway（commandId 71）**，那部分在 `服务/媒体上传.py`（`发群文件`）。
参照物 `protocol/src/oidb-services/group-file/upload.ts` + `bridge/bridge-actions.ts`
里的 `uploadGroupFile`（它把字节那步也写在同一处，我们按域拆开了）。
"""

from 服务.规格.规格定义 import 服务, 取变长, 取文本, 取字节
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息

群文件appId = 4          # 上传用 4；列表/下载/删除那条族用的是 7
群文件busId = 102


def 序列化(参数):
    名 = str(参数["name"])
    内 = b"".join([
        消息构造._变长(1, int(参数["group_id"])),
        消息构造._变长(2, int(参数.get("app_id") or 群文件appId)),
        消息构造._变长(3, int(参数.get("bus_id") or 群文件busId)),
        消息构造._变长(4, int(参数.get("entrance") or 6)),
        消息构造._字节(5, str(参数.get("folder_id") or "/").encode()),
        消息构造._字节(6, 名.encode()),
        消息构造._字节(7, str(参数.get("path") or ("/" + 名)).encode()),
        消息构造._变长含零(8, int(参数["size"])),
        消息构造._字节(9, 参数["sha1"]),
        消息构造._字节(10, bytes(参数.get("sha3") or b"\0" * 20)),   # 20 字节，随机即可
        消息构造._字节(11, 参数["md5"]),
        消息构造._变长(15, 1),
    ])
    return 消息构造._字节(1, 内)


def 反序列化(正文):
    上 = 线消息.decode(取字节(线消息.decode(正文), 1))
    if 上 is None:
        raise ValueError("回包里没有上传信息")
    码 = 取变长(上, 1)
    if 码:
        raise ValueError("retCode=%s %s %s" % (码, 取文本(上, 2), 取文本(上, 3)))
    fileId = 取文本(上, 7)
    if not fileId:
        raise ValueError("回包里没有 fileId")
    return {
        "file_id": fileId,
        "check_key": 取字节(上, 8),
        "file_key": 取字节(上, 9),
        "已存在": bool(取变长(上, 10)),
        "主机": 取文本(上, 4) or 取文本(上, 5),
        "dns": 取文本(上, 5),
        "端口": 取变长(上, 14),
        "bus_id": 取变长(上, 6) or 群文件busId,
        "说明": 取文本(上, 3),
    }


规格 = 服务("上传文件", 1750, 0, 序列化=序列化, 反序列化=反序列化, 保留=1)
