#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""拉媒体下载链（NTV2 富媒体）—— 0x126D/E_200 / 0x11E9/A_200。

四个走同一套 NTV2RichMediaReq，只是 scene + command 不同：
    0x126D_200  get_private_ptt_url   私聊语音
    0x126E_200  get_group_ptt_url     群语音
    0x11E9_200  get_private_video_url 私聊视频
    0x11EA_200  get_group_video_url   群视频

请求 NTV2RichMediaReq { 1 reqHead, 2 download }
  reqHead { 1 common{ 1 requestId, 2 command },
            2 scene{ 101 requestType=2, 102 businessType, 200 sceneType,
                     201 c2c{ 1 accountType=2, 2 targetUid }, 202 group{ 1 groupUin } },
            3 client{ 1 agentType=2 } }
  download { 1 node{ 1 info{ 1 fileSize, 2 fileHash, 3 fileSha1, 4 fileName,
                             5 type{ 1 type, 2 picFormat, 3 videoFormat, 4 pttFormat },
                             7 imageWidth, 8 imageHeight, 9 time },
                      2 fileUuid, 3 storeId, 4 uploadTime, 5 ttl, 6 subType },
             2 download{ 3 ptt{ 1 busiType, 2 sceneType } 4 video{ 1 busiType, 2 sceneType } } }

回包 NTV2RichMediaResp { 2 download { 1 info { 1 domain, 2 urlPath }, 3 rKeyParam } }
    URL = https://<domain><urlPath><rKeyParam>
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造
from 编解码.线格式层 import 线消息, WireType_LengthDelimited


# ── 通用 scene：群 / 私聊 ────────────────────────────────────────────
def _构造场景(群号, 对方uid):
    if 群号:
        return b"".join([
            消息构造._变长(200, 2),                                       # sceneType=2 群
            消息构造._字节(202, 消息构造._变长(1, int(群号))),
        ])
    return b"".join([
        消息构造._变长(200, 1),                                          # sceneType=1 私聊
        消息构造._字节(201, b"".join([
            消息构造._变长(1, 2),                                        # accountType=2
            消息构造._字节(2, str(对方uid).encode("utf-8")),              # targetUid
        ])),
    ])


def _构造请求(命令, 命令子, 群号, 对方uid, 节点, business_type, download_key):
    """命令子 = 200，business_type: 2 视频 / 3 语音。download_key: 3 ptt / 4 video"""
    info = b"".join([
        消息构造._变长(1, int(节点.get("file_size") or 0)),
        消息构造._字节(2, bytes.fromhex(节点.get("file_hash") or "00" * 16)),
        消息构造._字节(3, bytes.fromhex(节点.get("file_sha1") or "00" * 20)),
        消息构造._字节(4, (节点.get("file_name") or "").encode("utf-8")),
        消息构造._字节(5, 消息构造._变长(1, int(节点.get("format_type") or 0))),
        消息构造._变长(7, int(节点.get("width") or 0)),
        消息构造._变长(8, int(节点.get("height") or 0)),
        消息构造._变长(9, int(节点.get("time") or 0)),
    ])
    节 = b"".join([
        消息构造._字节(1, info),
        消息构造._字节(2, (节点.get("file_uuid") or "").encode("utf-8")),
        消息构造._变长(3, int(节点.get("store_id") or 102)),
        消息构造._变长(4, int(节点.get("upload_time") or 0)),
        消息构造._变长(5, int(节点.get("ttl") or 0)),
        消息构造._变长(6, int(节点.get("sub_type") or 0)),
    ])
    头 = b"".join([
        消息构造._字节(1, 消息构造._变长(1, 1) + 消息构造._变长(2, 命令子)),
        消息构造._字节(2, b"".join([
            消息构造._变长(101, 2),                                     # requestType=2
            消息构造._变长(102, business_type),                          # 2 video / 3 ptt
            _构造场景(群号, 对方uid),
        ])),
        消息构造._字节(3, 消息构造._变长(1, 2)),                        # agentType=2
    ])
    下载块 = 消息构造._字节(download_key, 消息构造._变长(1, 0) + 消息构造._变长(2, 0))
    下载 = 消息构造._字节(1, 节) + 消息构造._字节(2, 下载块)
    return 消息构造._字节(1, 头) + 消息构造._字节(2, 下载)


# ── 反序列化（4 个共用） ──────────────────────────────────────────
def _解析URL(正文):
    根 = 线消息.decode(正文)
    头 = 线消息.decode(_取字节(根, 1))
    码 = _取变长(头, 1)
    if 码 and 码 != 0:
        return {"error": "业务码=%s" % 码, "message": _取字节(头, 2).decode("utf-8", "ignore")}
    下载 = 线消息.decode(_取字节(根, 2))
    信息 = 线消息.decode(_取字节(下载, 1))
    域 = _取字节(信息, 1).decode("utf-8", "ignore")
    路径 = _取字节(信息, 2).decode("utf-8", "ignore")
    rkey = _取字节(下载, 3).decode("utf-8", "ignore")
    if not (域 and 路径):
        return {"error": "回包缺 domain/urlPath"}
    return {"url": "https://%s%s%s" % (域, 路径, rkey),
            "domain": 域, "url_path": 路径, "rkey_param": rkey}


def _取字节(根, 号):
    if not 根:
        return b""
    for f in 根.全部字段:
        if f.字段号 == 号 and f.类型 == WireType_LengthDelimited:
            return f.字节
    return b""


def _取变长(根, 号):
    if not 根:
        return 0
    for f in 根.全部字段:
        if f.字段号 == 号 and f.类型 != WireType_LengthDelimited:
            return f.整数
    return 0


# ── 4 个服务 ────────────────────────────────────────────────────────
def _私聊语音(参数):
    节 = 参数.get("node") or 参数
    return _构造请求(0x126D, 200, 0, 参数.get("self_user_id") or 参数.get("self_uid"),
                     节, 3, 3)


def _群语音(参数):
    节 = 参数.get("node") or 参数
    return _构造请求(0x126E, 200, 参数.get("group_id"), 0, 节, 3, 3)


def _私聊视频(参数):
    节 = 参数.get("node") or 参数
    return _构造请求(0x11E9, 200, 0, 参数.get("self_user_id") or 参数.get("self_uid"),
                     节, 2, 4)


def _群视频(参数):
    节 = 参数.get("node") or 参数
    return _构造请求(0x11EA, 200, 参数.get("group_id"), 0, 节, 2, 4)


私聊语音 = 服务("拉私聊语音链接", 0x126D, 200, 序列化=_私聊语音, 反序列化=_解析URL, 保留=1)
群语音   = 服务("拉群语音链接",   0x126E, 200, 序列化=_群语音,   反序列化=_解析URL, 保留=1)
私聊视频 = 服务("拉私聊视频链接", 0x11E9, 200, 序列化=_私聊视频, 反序列化=_解析URL, 保留=1)
群视频   = 服务("拉群视频链接",   0x11EA, 200, 序列化=_群视频,   反序列化=_解析URL, 保留=1)
