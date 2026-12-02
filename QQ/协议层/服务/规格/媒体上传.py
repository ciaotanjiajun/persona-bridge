#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""媒体上传 · NTV2 请求上传这一段

要发图/发语音/发文件，QQ 的流程是三段：

    1 请求上传   oidb 0x11c4_100 群 / 0x11c5_100 私聊     ← 本文件做这一段
                 拿来 uKey、上传主机 IP、以及后面 sendMsg 要带的 msgInfo
    2 传字节     按 uKey 往 highway 主机 PUT              ← 下一步做
    3 发消息     commonElem 里带 EncodableMediaMsgInfo     ← 下一步做

字段全部来自 编解码/schema.json 的 NTV2 结构，不是猜的：

    OidbBase            {1 command, 2 subCommand, 4 body}
    NTV2UploadRichMediaReq {1 reqHead, 2 upload}
    NTV2UploadReqHead   {1 common, 2 scene, 3 client}
      common {1 requestId, 2 command}
      scene  {101 requestType, 102 businessType, 200 sceneType, 201 c2c, 202 group}
        group {1 groupUin} · c2c {1 accountType, 2 targetUid}
      client {1 agentType}
    NTV2UploadReq       {1 uploadInfo, 4 clientRandomId, 5 compatQmsgSceneType, 6 extBizInfo}
      uploadInfo {1 fileInfo, 2 subFileType}
      fileInfo   {1 fileSize, 2 fileHash(md5), 3 fileSha1, 4 fileName, 5 type, 6 width, 7 height, 9 original}
        type {1 type, 2 picFormat, 3 videoFormat, 4 voiceFormat}
    NTV2ExtBizInfo      {1 pic, 2 video, 3 ptt, 10 busiType}
"""

import hashlib
import os
import random as _random
import sys


from 编解码 import 消息构造
from 编解码.线格式层 import 线消息
from 服务.规格 import 规格定义

群图上传号 = 4548      # 0x11c4
私聊图上传号 = 4549    # 0x11c5
群语音上传号 = 4718    # 0x126e
私聊语音上传号 = 4717  # 0x126d
群语音命令号 = 1008    # highway 的 commandId
私聊语音命令号 = 1007


def _pic_format(后缀):
    """QQ 的图片格式号：1000 png / 1001 jpg / 1002 gif / 1003 bmp。"""
    return {"png": 1000, "jpg": 1001, "jpeg": 1001, "gif": 1002, "bmp": 1003}.get(
        后缀.lower(), 1000)


def 看图(路径):
    数据 = open(路径, "rb").read()
    宽, 高 = _量尺寸(数据)
    return {
        "path": os.path.abspath(路径),
        "size": len(数据),
        "md5": hashlib.md5(数据).digest(),
        "sha1": hashlib.sha1(数据).digest(),
        "name": os.path.basename(路径),
        "width": 宽,
        "height": 高,
        "pic_format": _pic_format(os.path.splitext(路径)[1].lstrip(".")),
    }


def _量尺寸(数据):
    """量宽高。jpg/webp/bmp 这些没有便宜的头部读法，交给 Pillow。

    以前只认 png/gif，jpeg 一律报 0 —— 服务端对 0 宽高是直接回业务码 155 的
    （实测 group 700000001 · jpEg · 10439 字节 → 155），所以必须量准。
    """
    if 数据[:8] == b"\x89PNG\r\n\x1a\n" and len(数据) > 24:
        return int.from_bytes(数据[16:20], "big"), int.from_bytes(数据[20:24], "big")
    if 数据[:6] in (b"GIF87a", b"GIF89a") and len(数据) > 10:
        return int.from_bytes(数据[6:8], "little"), int.from_bytes(数据[8:10], "little")
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(数据)) as 图:
            return int(图.width), int(图.height)
    except Exception:
        return 0, 0


def _发送附信息(上传, 群号=0):
    """**发送**用的 NTV2ExtBizInfo —— 和申请上传时那个不是一回事。

    申请时的 pic 只是告诉服务端"我要传图片"，发送时的 pic 还得让客户端**显示**出来。
    对照组是 QQ 自己收到的图片消息，它的 extBizInfo 长这样：

        pic { 1 bizType, 2 textSummary, 12 extData{ 1, 9 textSummary,
                                                    30 "&rkey=…", 31 "MD5 大写" },
              1001 2, 1002 2, 1003 … }
        video { 3: 空 }   ptt { 11: 空, 12: 空 }

    `extData#30` 那个 rkey 是关键：**没有它客户端不渲染图片**，
    而它不在 msgInfoBody 里，在回包 upload#8#34#30。
    """
    # **upload#1 就是现成的 pic**：它的字段号 {1, 2, 12, 1001, 1002, 1003}
    # 和 QQ 自己那条图片消息的 extBizInfo.pic 一模一样。
    # 之前拿 upload#8 的 rkey 自己拼，拼出来的 pic 没有 1001/1002/1003，
    # 也没有 extData 里那串 rkey，客户端当然不渲染。
    图 = None
    for f in (上传.全部字段 or []):
        if f.字段号 == 1 and f.类型 == 2:
            图 = f.字节 or b""
            break
    if not 图:
        # 兜底：拿 upload#8（NTV2 PicInfo）的 rkey/md5 自己拼一个 pic。
        # 实测这样客户端不渲染图，但请求合法，至少不会把整条消息搞失败。
        元素 = None
        for f in (上传.全部字段 or []):
            if f.字段号 == 8 and f.类型 == 2:
                元素 = 线消息.decode(f.字节 or b"")
                break
        rkey = md5大写 = b""
        if 元素 is not None:
            扩展 = _取子(元素, 34)
            if 扩展 is not None:
                rkey = _取字节(扩展, 30) or b""
            md5 = _取字节(元素, 13)
            if md5:
                md5大写 = md5.hex().upper().encode()
        摘要 = "图片".encode("utf-8")
        内扩展 = 消息构造._变长(1, 1) + 消息构造._字节(9, 摘要)
        if rkey:
            内扩展 += 消息构造._字节(30, rkey)
        if md5大写:
            内扩展 += 消息构造._字节(31, md5大写)
        图 = b"".join([
            消息构造._变长(1, 1),
            消息构造._字节(2, 摘要),
            消息构造._字节(12, 内扩展),
            消息构造._变长(1001, 2),
            消息构造._变长(1002, 2),
        ])
    视频 = 消息构造._字节(3, b"")
    语音 = 消息构造._字节(11, b"") + 消息构造._字节(12, b"")
    return b"".join([
        消息构造._字节(1, 图),
        消息构造._字节(2, 视频),
        消息构造._字节(3, 语音),
    ])


def _附加业务信息(群号=0, 语音=False):
    """NTV2ExtBizInfo：1 pic · 2 video · 3 ptt · 10 busiType。

    这一段以前是个空壳 `pic = {}`，服务端认不出消息类型。
    照参照物 PicExtBizInfo 的字段号补全：
        1 bizType · 2 textSummary · 11 bytesPbReserveC2c · 12 extData
        extData = PicExtData{1 subType, 9 textSummary}
    群聊走 extData，私聊走 bytesPbReserveC2c —— 这是参照物里唯一的场景差异。
    """
    if 语音:
        # PttExtBizInfo{5 waveform, 11 bytesReserve, 12 bytesPbReserve, 13 bytesGeneralFlags}
        # 照 SnowLuma 的 uploadPtt：11 = 08 00 38 00，13 只在群聊带。
        语音块 = 消息构造._字节(11, b"\x08\x00\x38\x00")
        if 群号:
            语音块 += 消息构造._字节(13, b"\x9a\x01\x07\xaa\x03\x04\x08\x08\x12\x00")
        return b"".join([
            消息构造._字节(1, 消息构造._字节(2, "语音".encode("utf-8"))),   # pic.textSummary
            消息构造._字节(2, 消息构造._字节(1, b"")),                    # video 空壳
            消息构造._字节(3, 语音块),                                    # ptt
        ])
    子类型 = 0
    摘要 = "图片"
    图 = b"".join([
        消息构造._变长(1, 子类型),                                  # bizType
        消息构造._字节(2, 摘要.encode("utf-8")),                     # textSummary
    ])
    扩展 = b"".join([
        消息构造._变长(1, 子类型),                                  # subType
        消息构造._字节(9, 摘要.encode("utf-8")),                     # textSummary
    ])
    if 群号:
        图 += 消息构造._字节(12, 扩展)                              # extData
    else:
        图 += 消息构造._字节(11, b"")                               # bytesPbReserveC2c
    视频 = b"".join([消息构造._字节(1, b"")])                        # video.bytesPbReserve
    语音 = b"".join([                                           # ptt 三个保留字节段
        消息构造._字节(1, b""),
        消息构造._字节(2, b""),
        消息构造._字节(3, b""),
    ])
    return b"".join([
        消息构造._字节(1, 图),
        消息构造._字节(2, 视频),
        消息构造._字节(3, 语音),
    ])


def 构造请求(信息, 群号=0, 对方uid="", request_id=1, 秒传=True, 种类="图片"):
    """拼 NTV2UploadRichMediaReq 的正文。种类：图片 / 语音。

    语音（PTT）和图片同一套：只是 type=3、voiceFormat=1、time=时长(秒)、
    original=0、businessType=3，扩信息走 ptt 那段。
    """
    语音 = 种类 == "语音"
    文件类型 = b"".join([
        消息构造._变长(1, 3 if 语音 else 1),         # type：3 语音 / 1 图片
        消息构造._变长(2, 0 if 语音 else 信息["pic_format"]),
        消息构造._变长(3, 0),                      # videoFormat
        消息构造._变长(4, 1 if 语音 else 0),        # voiceFormat：语音填 1
    ])
    # 两个哈希在这一版服务端是 **string**（要做 UTF-8 校验），必须传小写十六进制；
    # 传原始 16/20 字节会被 codec 直接顶回来：
    #   [oidb] … err: service codec Unmarshal: string field contains invalid UTF-8
    文件信息 = b"".join([
        消息构造._变长(1, 信息["size"]),
        消息构造._字节(2, 信息["md5"].hex().encode("ascii")),
        消息构造._字节(3, 信息["sha1"].hex().encode("ascii")),
        消息构造._字节(4, 信息["name"].encode("utf-8")),
        消息构造._字节(5, 文件类型),
        消息构造._变长(6, 0 if 语音 else 信息["width"]),
        消息构造._变长(7, 0 if 语音 else 信息["height"]),
        消息构造._变长(8, int(信息.get("时长") or 0) if 语音 else 0),   # time = 秒
        消息构造._变长(9, 0 if 语音 else 1),        # original：语音不标原图
    ])
    上传项 = 消息构造._字节(1, 文件信息) + 消息构造._变长(2, 0)   # subFileType

    # scene：群走 #202，私聊走 #201
    # 取值照参照物 Ntv2UploadRequest.serialize：
    #   requestType=2（不是 1）· sceneType 群 2 / 私聊 1 · c2c.accountType=2
    场景 = b"".join([
        消息构造._变长(101, 2),                    # requestType
        消息构造._变长(102, 3 if 语音 else 1),     # businessType：3 语音 / 1 图片
        消息构造._变长(200, 2 if 群号 else 1),      # sceneType
    ])
    if 群号:
        场景 += 消息构造._字节(202, 消息构造._变长(1, int(群号)))
    else:
        场景 += 消息构造._字节(201, b"".join([
            消息构造._变长(1, 2),                                    # accountType
            消息构造._字节(2, str(对方uid).encode("utf-8")),          # targetUid
        ]))

    头 = b"".join([
        # common.command 是 **subCommand 100**，不是 1（参照物 reqHead.common.command = 100）。
        # 写成 1 的话服务端认不出这是上传请求，直接回 170019002。
        消息构造._字节(1, 消息构造._变长(1, request_id) + 消息构造._变长(2, 100)),
        消息构造._字节(2, 场景),
        消息构造._字节(3, 消息构造._变长(1, 2)),    # agentType
    ])

    # 参照物 makeClientRandomId()：randomBytes(8).readBigUInt64BE() & 0x7FFF…
    # 也就是**一个 varint 数字**。以前当 16 字节字符串发，wire type 就不对。
    客户端随机 = int.from_bytes(os.urandom(8), "big") & 0x7FFFFFFFFFFFFFFF

    上传 = b"".join([
        消息构造._字节(1, 上传项),                                  # uploadInfo
        # tryFastUploadCompleted = 1：先问一句"服务端有没有同一份 md5/sha1"。
        #   有 → 回包里直接带整条图片元素（upload#8 带 rkey），一个字节都不用传；
        #   没有 → 回包里给 uKey + 上传主机，那就得真传（highway PUT，见 传字节）。
        # 以前写死 0，等于永远不问"有没有"，于是每张都被当成新图，然后又不传字节 ——
        # 发出去的元素指向一个不存在的文件，客户端就显示"图片已过期"。
        消息构造._变长(2, 1 if 秒传 else 0),                         # tryFastUploadCompleted
        消息构造._变长(3, 0),                                       # srvSendMsg
        消息构造._变长(4, 客户端随机),                              # clientRandomId (varint)
        消息构造._变长(5, 2 if 群号 else 1),                        # compatQmsgSceneType
        消息构造._字节(6, _附加业务信息(群号, 语音=语音)),          # extBizInfo
        消息构造._变长(7, int(信息.get("clientSeq") or 0)),         # clientSeq
        消息构造._变长(8, int(信息.get("noNeedCompat") or 0)),      # noNeedCompatMsg
    ])

    return 消息构造._字节(1, 头) + 消息构造._字节(2, 上传)


def 请求上传(端, 信息, 群号=0, 对方uid="", 超时=10.0, 秒传=True, 种类="图片",
             request_id=1):
    """发 0x11c4_100 / 0x11c5_100，回 (业务码, 字段树, 原始字节)。"""
    import time as _t
    if 种类 == "语音":
        命令号 = 群语音上传号 if 群号 else 私聊语音上传号
    else:
        命令号 = 群图上传号 if 群号 else 私聊图上传号
    # 保留位=1 就是参照物里的 uinForm: true —— 不带它，这一族服务端不理你
    命令, 外壳 = 消息构造.构造Oidb(
        命令号, 100, 构造请求(信息, 群号, 对方uid, 秒传=秒传, 种类=种类), 保留=1)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""
    if not 裸:
        return None, None, b""
    码, 正文, _ = 规格定义.剥壳(裸)
    return 码, (线消息.decode(正文) if 正文 else None), 正文 or b""


def _取子(树, 号, 第几个=0):
    """取第 第几个 个「长度分隔」的 #号 字段，解码成树。"""
    找 = [f for f in (树.全部字段 or [])
          if f.字段号 == 号 and f.类型 == 2] if 树 is not None else []
    if len(找) <= 第几个:
        return None
    return 线消息.decode(找[第几个].字节 or b"")


def _取字节(树, 号):
    for f in (树.全部字段 or []) if 树 is not None else []:
        if f.字段号 == 号 and f.类型 == 2:
            return f.字节 or b""
    return None


def _取数(树, 号, 默认=0):
    for f in (树.全部字段 or []) if 树 is not None else []:
        if f.字段号 == 号 and f.类型 != 2:
            return f.整数
    return 默认


def 解析上传回包(正文):
    """把 0x11c4/0x11c5 的回包拆成能直接用的东西。

    实测回包（OidbBase#4 → NTV2UploadRichMediaResp）长这样：

        #1 respHead
        #2 upload {
             #2        uKey 有效期，秒
             #3 × N    上传主机 {1 ip, 2 port, 3 ip, 4 port, 5 子文件序号}
             #4 × N    子文件   {1 fileUuid 16 字节, 3 hashSum, 5 子文件序号}
             #6        msgInfo  —— 下载描述（fileUuid / 下载路径 / rkey / 域名）
             #7        {2, {1, 4}}
             #8        **现成的图片元素**：文件名、md5、宽高、大小、rkey
             #11       下载域名 multimedia.nt.qq.com.cn
        }

    这里最容易看走眼的是 **#8**：`tryFastUploadCompleted=1` 且服务端已有同一个
    md5/sha1 的文件时（表情包库的图基本都是，它们本来就是从 QQ 收到的），
    它会直接回一个带 rkey 的完整图片元素 —— 也就是说**秒传命中时根本不用 highway PUT**。
    以前只盯着 uKey，看不到 uKey 就当失败，把这条快路整个漏掉了。
    """
    if not 正文:
        return None
    根 = 线消息.decode(正文)
    if 根 is None:
        return None
    上 = _取子(根, 2)
    if 上 is None:
        return None

    主机 = []
    for f in (上.全部字段 or []):
        if f.字段号 != 3 or f.类型 != 2:
            continue
        条 = 线消息.decode(f.字节 or b"")
        a, pa = _取数(条, 1), _取数(条, 2)
        b, pb = _取数(条, 3), _取数(条, 4)
        for ip, 口 in ((a, pa), (b, pb)):
            if ip and 口:
                # **先把整数原样留着，别急着点成点分十进制**：
                # 照这个字节序点出来不是公网地址（实测 178.58.43.56 这种），
                # 说明这一层的字段语义还没定死。等真要走 highway PUT 再对。
                主机.append({"原始": ip, "port": 口, "子文件序号": _取数(条, 5)})

    子文件 = []
    for f in (上.全部字段 or []):
        if f.字段号 != 4 or f.类型 != 2:
            continue
        条 = 线消息.decode(f.字节 or b"")
        uuid = _取字节(条, 1)
        子文件.append({
            "fileUuid": uuid.hex() if uuid else "",
            "hashSum": (_取字节(条, 3) or b"").hex(),
            "子文件序号": _取数(条, 5),
        })

    元素 = _取子(上, 8)
    图 = None
    if 元素 is not None:
        r = _取子(元素, 34)
        图 = {
            "文件名": (_取字节(元素, 2) or b"").decode("utf-8", "replace"),
            "md5": (_取字节(元素, 13) or b"").hex(),
            "宽": _取数(元素, 22),
            "高": _取数(元素, 23),
            "大小": _取数(元素, 25),
            "图片格式": _取数(元素, 10),
            "摘要": (_取字节(r, 9) or b"").decode("utf-8", "replace") if r else "",
            "rkey": (_取字节(r, 30) or b"").decode("utf-8", "replace") if r else "",
        }

    下载 = _取子(上, 6)
    路 = 域 = None
    散列 = None
    if 下载 is not None:
        路 = _取字节(_取子(下载, 2), 1)
        域 = _取字节(_取子(下载, 2), 3)
        散列 = _取字节(_取子(下载, 6), 2)

    # **uKey 是 upload#1 的几百字节**，类型是 bytes。以前用 _取数（只认整数）去摸它，
    # 永远摸到 0，于是"没有 uKey"恒成立 —— 秒传命中被误判成 True，
    # highway PUT 因此从来没被触发过。这次把字节原样带出来。
    uKey = _取字节(上, 1) or b""
    return {
        "uKey": uKey,
        "uKey长度": len(uKey),
        "uKey有效期": _取数(上, 2),
        "上传主机": 主机,
        "子文件": 子文件,
        "图片元素": 图,
        # upload#6 就是 msgInfo 容器（#1 = msgInfoBody×N、#2 = extBizInfo）。
        # 这 N 条原件要原样塞进 highway 的扩展里，一个字都别自己拼。
        "msgInfo体们": [f.字节 or b"" for f in ((下载.全部字段 or []) if 下载 is not None else [])
                        if f.字段号 == 1 and f.类型 == 2],
        "下载路径": (路 or b"").decode("utf-8", "replace"),
        "下载域名": (域 or b"").decode("utf-8", "replace"),
        "hashSum": (散列 or b"").hex(),
        "秒传命中": bool(子文件) and not (_取字节(上, 1) or b""),
    }


def 组图片元素(正文, 群号=0, 种类="图片"):
    """把申请上传的回包变成 **一条 Elem**（就是 richText.elems 里的一项）。

    照参照物 makeImageElem 的写法：

        commonElem = { serviceType: 48, pbElem: <EncodableMediaMsgInfo>, businessType: 20/10 }

    而 Elem 里 commonElem 是 **#15**（text 是 #1）。
    EncodableMediaMsgInfo = { 1: msgInfoBody(repeated), 2: extBizInfo }。

    msgInfoBody 直接沿用服务端回的那块（回包 upload#6）—— 那是它自己给的描述，
    我们再拼一遍只会拼错。
    """
    if not 正文:
        raise ValueError("上传回包为空")
    根 = 线消息.decode(正文)
    上 = _取子(根, 2)
    if 上 is None:
        raise ValueError("上传回包没有 upload 段")
    # upload#6 就是 **msgInfoBody[0]**（{1 index, 2 picture, 5 fileExist, 6 hashSum}）。
    # 这条是对着 QQ 自己收到的图片消息逐层比出来的 ——
    # 真实消息里 EncodableMediaMsgInfo#1 的内容和 upload#6 一模一样，不多不少一层。
    # 2026-11-20 08:43 抓到 QQ 自己发图时的 0x11c5_100 应答，结构定死了：
    #   upload#6 = { 1: msgInfoBody[0], 2: extBizInfo }
    # 两块都从它里面取，一个字段都别自己拼 —— 自己拼的那版 extBizInfo 里
    # 没有 extData#30 的 rkey，客户端就是不渲染。
    容器 = None
    for f in (上.全部字段 or []):
        if f.字段号 == 6 and f.类型 == 2:
            容器 = f.字节 or b""
            break
    if not 容器:
        raise ValueError("上传回包没有 msgInfo（upload#6），没法组元素")
    信息块 = 附信息 = None
    for f in (线消息.decode(容器).全部字段 or []):
        if f.字段号 == 1 and f.类型 == 2:
            信息块 = f.字节 or b""
        elif f.字段号 == 2 and f.类型 == 2:
            附信息 = f.字节 or b""
    if not 信息块:
        raise ValueError("msgInfo 里没有 msgInfoBody（#1）")
    # upload#6#2 是 extBizInfo 的骨架，但它里面的 pic 又套在它的 #1 里。
    # 服务端给的 pic（#6#2#1）已经带齐 {2 textSummary, 12 extData(含 rkey),
    # 1001, 1002, 1003} —— 这正是客户端渲染要的东西，一个字都别改。
    # 外面那层 extBizInfo 还缺 video(#2)/ptt(#3)，按真实消息补齐空壳。
    真图 = None
    if 附信息:
        骨 = 线消息.decode(附信息)
        for f in (骨.全部字段 or []) if 骨 is not None else []:
            if f.字段号 == 1 and f.类型 == 2:
                真图 = f.字节 or b""
                break
    if 种类 == "语音":
        # 语音的 extBizInfo 服务端已经给全了（ptt 那段带 bytesReserve），原样用。
        pass
    elif 真图 and not 群号:
        # **私聊和群聊的 pic 不是同一个字段**（参照物 makeImageElem）：
        #   群   → extData(#12)
        #   私聊 → bytesPbReserveC2c(#11)
        # 我们一直拿服务端给的那份（带 #12）去发私聊，服务端存得下、
        # 客户端就是不渲染。对照 SnowLuma 抓到的私聊 pic 是 {2, 11, 1001, 1002} 才明白。
        摘要 = "图片".encode("utf-8")
        # rkey 一定要带上：接收侧的解析器是从 pic#11#30 取它的，
        # 缺了 rkey 自己发的图在自己这边会被解析成空消息。
        保留 = b""
        骨 = 线消息.decode(真图)
        for f in (骨.全部字段 or []) if 骨 is not None else []:
            if f.字段号 == 12 and f.类型 == 2:
                扩 = 线消息.decode(f.字节 or b"")
                for g in (扩.全部字段 or []) if 扩 is not None else []:
                    if g.字段号 == 30 and g.类型 == 2:
                        保留 = 消息构造._字节(30, g.字节 or b"")
                        break
                break
        if not 保留:
            for f in (骨.全部字段 or []) if 骨 is not None else []:
                if f.字段号 == 11 and f.类型 == 2:
                    扩 = 线消息.decode(f.字节 or b"")
                    for g in (扩.全部字段 or []) if 扩 is not None else []:
                        if g.字段号 == 30 and g.类型 == 2:
                            保留 = 消息构造._字节(30, g.字节 or b"")
                            break
                    break
        if not 保留:
            保留 = 消息构造._变长(1, 0)
        真图 = b"".join([
            消息构造._字节(2, 摘要),                 # textSummary
            消息构造._字节(11, 保留),                # bytesPbReserveC2c（私聊专用，内含 rkey）
            消息构造._变长(1001, 1),
            消息构造._变长(1002, 1),
        ])
    elif 真图:
        if not any(f.字段号 == 1 for f in (线消息.decode(真图).全部字段 or [])):
            真图 = 消息构造._变长(1, 1) + 真图
        附信息 = b"".join([
            消息构造._字节(1, 真图),
            消息构造._字节(2, 消息构造._字节(3, b"")),
            消息构造._字节(3, 消息构造._字节(11, b"") + 消息构造._字节(12, b"")),
            消息构造._字节(4, 消息构造._字节(1, b"")),
        ])
    else:
        附信息 = _发送附信息(上, 群号)

    # msgInfoBody 要重新排一遍：**#5 fileExist=1 必须补上**。
    # 对照 QQ 自己那条图片消息：{1 index, 2 picture, 5 fileExist=1, 6 hashSum}。
    # 服务端回的块里有时候没有 #5 —— 少了它客户端不去取图，
    # 表现还是「retcode 0、图不显示」，和之前几次一模一样。
    体树 = 线消息.decode(信息块)
    序 = {}
    for f in (体树.全部字段 or []) if 体树 is not None else []:
        序[f.字段号] = f
    段 = []
    if 1 in 序:
        段.append(消息构造._字节(1, 序[1].字节 or b""))
    if 2 in 序:
        段.append(消息构造._字节(2, 序[2].字节 or b""))
    段.append(消息构造._变长(5, 1))            # fileExist
    if 6 in 序:
        段.append(消息构造._字节(6, 序[6].字节 or b""))
    信息块 = b"".join(段)
    pb = 消息构造._字节(1, 信息块) + 消息构造._字节(2, 附信息)
    公共 = b"".join([
        消息构造._变长(1, 48),                       # serviceType
        消息构造._字节(2, pb),                       # pbElem
        消息构造._变长(3, ((22 if 群号 else 12) if 种类 == "语音"
                          else (20 if 群号 else 10))),   # businessType：图 20/10 · 语音 22/12
    ])
    # **Elem.commonElem 是字段 53，不是 15**。
    # tag 是两个字节 170,3 = 0x1AA → (53<<3)|2。按 15 写的话 QQ 当成未知字段丢掉，
    # 消息照发（retcode 0）、文本照显，图一声不响地没了 —— 2026-11-20 实测。
    return _大字段(53, 公共)


def _大字段(号, 内容):
    """字段号 >= 16 时 tag 要两个字节。消息构造._字节 走的是通用 varint，
    这里留个名字只是为了下次找得到「为什么图片元素要单独写一行」。"""
    return 消息构造._字节(号, 内容)


def 摊平(根, 深=0, 上限=6):
    """把字段树摊成 [(层, 字段号, 值)] —— 探路阶段先看清服务端回了什么。"""
    出 = []
    if 根 is None or 深 > 上限:
        return 出
    for f in (根.全部字段 or []):
        if f.类型 == 2:
            子 = 线消息.decode(f.字节 or b"")
            子们 = 摊平(子, 深 + 1, 上限) if 子 is not None else []
            出.append(("  " * 深 + "#%d" % f.字段号, len(f.字节 or b""), 子们))
        else:
            出.append(("  " * 深 + "#%d" % f.字段号, getattr(f, "值", 0), None))
    return 出


# ============================================================================
# 第二步：按 uKey 把字节传到上传主机（hashway PUT）
#
# 全部字段照 SnowLuma 的 highway 实现抄的（它里面是编出来的 TS，字段号可读）：
#
#   会话      HttpConn.0x6ff_501 → 外层 #1281 → {1 sigSession, 2 sessionKey,
#             3 serverInfos[{1 serviceType, 2 serverAddrs[{1 ip, 3 port}]}]}
#             只认 serviceType=1，ip 是**小端** uint32
#   扩展      NTV2RichMediaHighwayExt {1 fileUuid, 2 uKey, 5 network, 6 msgInfoBody×N,
#             10 blockSize, 11 hash{1 fileSha1}}
#             network = {1 ipv4s[{1 domain{1 isEnable, 2 ip}, 2 port}]}
#   头        ReqDataHighwayHead {1 msgBaseHead, 2 msgSegHead, 3 bytesReqExtendInfo,
#                                 4 timestamp, 5 msgLoginSigHead}
#             msgBaseHead = {1 version=1, 2 uin, 3 "PicUp.DataUp", 4 seq, 5 retryTimes,
#                            6 appId=1600001604, 7 dataFlag=16, 8 commandId}
#             msgSegHead  = {1 serviceId, 2 filesize, 3 dataOffset, 4 dataLength,
#                            5 retCode, 6 serviceTicket(sigSession), 7 flag,
#                            8 md5(块), 9 fileMd5, 10 cacheAddr, 13 cachePort}
#             msgLoginSigHead = {1 loginSigType=8, 3 appId}
#   帧        '(' + u32be(头长) + u32be(体长) + 头 + 体 + ')'
#   发法      POST http://<ip>:<port>/cgi-bin/httpconn?htcmd=0x6FF0087&uin=<uin>
#             Host/Connection: keep-alive/Accept-Encoding: identity/User-Agent/Content-Length
#   判定      回帧的头：errorCode(#3)==0 且 msgSegHead.retCode(#2#5)==0
# ============================================================================

高速App号 = 1600001604
高速块大小 = 1024 * 1024
群图命令号 = 1004
私聊图命令号 = 1003
高速命令名 = "HttpConn.0x6ff_501"


def 小端点分(值):
    """上传主机的 ip 字段是**小端** uint32（大端点出来是 162.23.x 那种不通的地址）。"""
    值 = int(值) & 0xFFFFFFFF
    return "%d.%d.%d.%d" % (值 & 255, 值 >> 8 & 255, 值 >> 16 & 255, 值 >> 24 & 255)


def 组会话请求(服务种类=None):
    """HttpConn.0x6ff_501 的请求体，外层是 #1281。"""
    种类 = 服务种类 or (1, 5, 10, 21)
    连 = b"".join([
        消息构造._变长(3, 16),
        消息构造._变长(4, 1),
        消息构造._变长(6, 3),
    ] + [消息构造._变长(7, x) for x in 种类] + [
        消息构造._变长(9, 2),
        消息构造._变长(10, 9),
        消息构造._变长(11, 8),
        消息构造._字节(15, b"1.0.1"),                      # ver
    ])
    return 消息构造._字节(1281, 连)


def 取高速会话(端, 超时=10.0, 全服务=False, 服务种类=None):
    """问一次 HttpConn，拿 sigSession + 上传服务器列表。"""
    import time as _t
    命令, 外壳 = 高速命令名, 组会话请求(服务种类)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""
    if not 裸:
        return None
    内 = _取子(线消息.decode(裸), 1281)
    if 内 is None:
        return None
    sig = _取字节(内, 1) or b""
    指纹 = _取字节(内, 2) or b""
    if not sig:
        return None
    服务器 = []
    for f in (内.全部字段 or []):
        if f.字段号 != 3 or f.类型 != 2:
            continue
        种 = 线消息.decode(f.字节 or b"")
        if not 全服务 and _取数(种, 1) != 1:        # 默认只认 PicUp（serviceType=1）
            continue
        for g in (种.全部字段 or []):
            if g.字段号 != 2 or g.类型 != 2:
                continue
            址 = 线消息.decode(g.字节 or b"")
            # ServerAddr：**ip 在 #2（fixed32）**，#1 是个开关（恒为 1），
            # 拿 #1 当 ip 会得到 1.0.0.0 —— 照 SnowLuma 的字段表点出来就是这个坑。
            口 = _取数(址, 3)
            ip = _取数(址, 2) or _取数(址, 1)
            if ip and 0 < 口 <= 65535:
                if 全服务:
                    服务器.append((小端点分(ip), 口, _取数(种, 1)))
                else:
                    服务器.append((小端点分(ip), 口))
    if not 服务器:
        return None
    return {"sigSession": sig, "sessionKey": 指纹, "服务器": 服务器}


def _索引uuid(一条):
    """从一条 msgInfoBody 里摸出 **index.fileUuid** —— 扩展 #1 要的就是它。

    msgInfoBody 的真实形状（私聊、群聊一模一样，实测 0x11c5 / 0x11c4 两边都对过）：
        #1 index   { #1 fileInfo{size,md5,sha1,name,type,w,h,original},
                     #2 **fileUuid**（99~100 字节 "EhRbljwq…" 那种字符串）,
                     #3 fileExist, #4 time, #5 有效期, #7 appid }
        #2 picture { #1 下载路径, #2 各种 spec 尺寸, #3 下载域名 }
        #6 hashSum { #2 sha1 }

    这里以前取的是 body#2 —— 那是 **picture 那一块**（下载路径/域名），
    不是 fileUuid。私聊那边服务端不拿它查文件，所以照样回 0，看不出错；
    到了群里它真去查，就一路 372。绕了两小时的就是这个。
    """
    if 一条 is None:
        return b""
    索引 = _取子(一条, 1)
    if 索引 is not None:
        uuid = _取字节(索引, 2) or b""
        if uuid:
            return uuid
    # 兜底：极少数回包可能没套 index，直接平铺在 body#2
    return _取字节(一条, 2) or b""


def _组扩展(解析, 子文件序号=100, 变体=""):
    体们 = 解析.get("msgInfo体们") or []
    if not 体们:
        raise ValueError("上传回包没有 msgInfoBody，没法组 highway 扩展")
    uKey = 解析.get("uKey") or b""
    # 扩展 #1 = fileUuid，取自 msgInfoBody[0].index.fileUuid —— 见 _索引uuid 的说明。
    # （中间踩过的两次错位：先取了 body#1 整块 fileInfo，又取了 body#2 那块下载描述，
    #   私聊都不报错，只有群聊会 372。）
    一条 = 线消息.decode(体们[0])
    文件uuid = _索引uuid(一条)
    if 变体 == "用子文件":
        候选 = [x for x in (解析.get("子文件") or []) if x.get("子文件序号") == 子文件序号]
        文件uuid = (候选[0]["fileUuid"] if 候选 else "") or 文件uuid
    网 = []
    for h in 解析.get("上传主机") or []:
        if 子文件序号 and 变体 != "全部主机" and h.get("子文件序号") not in (0, 子文件序号):
            continue
        域 = 消息构造._变长(1, 1) + 消息构造._字节(2, 小端点分(h["原始"]).encode())
        网.append(消息构造._字节(1, 消息构造._字节(1, 域)
                                + 消息构造._变长(2, h["port"])))
    return b"".join([
        消息构造._字节(1, 文件uuid),
        消息构造._字节(2, uKey if isinstance(uKey, bytes) else str(uKey).encode()),
        消息构造._字节(5, b"".join(网)) if (网 and 变体 != "无网") else b"",
    ] + [消息构造._字节(6, x) for x in 体们] + [
        消息构造._变长(10, 0 if 变体 == "块0" else 高速块大小),
        消息构造._字节(11, 消息构造._字节(1, bytes(解析.get("fileSha1") or b"")))
        if 变体 != "无sha1" else b"",
    ])


def _组头(uin, 命令号, 总长, 偏移, 块长, 块md5, 文件md5, sig, 扩展, 序号=0, 变体=""):
    基 = b"".join([
        消息构造._变长(1, 1),                              # version
        消息构造._字节(2, str(uin).encode()),               # uin（字符串）
        消息构造._字节(3, b"PicUp.DataUp"),                 # command
        消息构造._变长(4, 序号),                            # seq（0 就不写）
        消息构造._变长(5, 0),                              # retryTimes
        消息构造._变长(6, 0 if 变体 == "appId0" else 高速App号),
        消息构造._变长(7, 0 if 变体 == "dataFlag0" else 16),  # dataFlag
        消息构造._变长(8, 命令号),                          # commandId
    ])
    段 = b"".join([
        消息构造._变长(1, 0),                              # serviceId
        消息构造._变长含零(2, 总长),                        # filesize
        消息构造._变长含零(3, 偏移),                        # dataOffset
        消息构造._变长(4, 块长),
        消息构造._变长(5, 0),                              # retCode
        b"" if 变体 == "无票" else 消息构造._字节(6, sig),   # serviceTicket = sigSession
        消息构造._变长(7, 0),                              # flag
        消息构造._字节(8, 块md5),                          # 这一块的 md5
        消息构造._字节(9, 文件md5),                        # 整个文件的 md5
        消息构造._变长(10, 0),                             # cacheAddr
        消息构造._变长(13, 0),                             # cachePort
    ])
    登录 = 消息构造._变长(1, 8) + 消息构造._变长(3, 高速App号)
    return b"".join([
        消息构造._字节(1, 基),
        消息构造._字节(2, 段),
        消息构造._字节(3, 扩展),
    ] + ([] if 变体 == "无登录头" else [消息构造._字节(5, 登录)]))


def _打包帧(头, 体):
    import struct as _s
    return b"(" + _s.pack(">I", len(头)) + _s.pack(">I", len(体)) + 头 + 体 + b")"


def _开上传套(址, 口, 超时=30.0):
    """连一台上传主机。文件是分块传的，**必须一根套接字传到底**（块之间是续传语义）。"""
    import socket as _s
    套 = _s.create_connection((址, int(口)), timeout=超时)
    套.settimeout(超时)
    return 套


def _一帧往返(套, ip, uin, 帧):
    """在一根已经连好的套接字上 POST 一帧 highway，回 (状态, 头段, 体段)。"""
    头文 = ("POST /cgi-bin/httpconn?htcmd=0x6FF0087&uin=%s HTTP/1.1\r\n"
            "Host: %s\r\n"
            "Connection: keep-alive\r\n"
            "Accept-Encoding: identity\r\n"
            "User-Agent: Mozilla/5.0 (compatible; MSIE 10.0; Windows NT 6.2)\r\n"
            "Content-Type: application/octet-stream\r\n"
            "Content-Length: %d\r\n\r\n" % (uin, ip, len(帧))).encode()
    套.sendall(头文 + 帧)
    收 = b""
    while b"\r\n\r\n" not in 收:
        块 = 套.recv(65536)
        if not 块:
            break
        收 += 块
    头段, _, 体段 = 收.partition(b"\r\n\r\n")
    状态 = 头段.split(b"\r\n")[0] if 头段 else b""
    长短 = 0
    for 行 in 头段.split(b"\r\n"):
        if 行.lower().startswith(b"content-length:"):
            长短 = int(行.split(b":")[1].strip() or 0)
    while len(体段) < 长短:
        块 = 套.recv(65536)
        if not 块:
            break
        体段 += 块
    return 状态.decode("latin1", "replace"), 头段, 体段


def _发一帧(ip, 口, uin, 帧, 超时=15.0):
    """往上传主机 POST 一帧，回 (状态, 头段字节, 体段字节)。一次一连接，探针用。"""
    套 = _开上传套(ip, 口, 超时)
    try:
        return _一帧往返(套, ip, uin, 帧)
    finally:
        try:
            套.close()
        except OSError:
            pass


def _解帧(数据):
    """'(' + u32(头长) + u32(体长) + 头 + 体 + ')' → (头, 体)"""
    if len(数据) < 10 or 数据[:1] != b"(":
        return None, None
    头长 = int.from_bytes(数据[1:5], "big")
    体长 = int.from_bytes(数据[5:9], "big")
    头 = 数据[9:9 + 头长]
    体 = 数据[9 + 头长:9 + 头长 + 体长]
    return 头, 体


def 传字节(端, 信息, 解析, 群号=0, 超时=20.0, 种类="图片"):
    """把图片字节按 uKey 传到上传主机。秒传命中时什么都不用做。

    回一个能直接看的说明字符串，失败就抛异常（别静默留一条空壳消息）。
    """
    import hashlib as _h
    uKey = 解析.get("uKey") or b""
    if not uKey:
        return "秒传命中，不用传字节"
    数据 = open(信息["path"], "rb").read()
    总长 = len(数据)
    文件md5 = _h.md5(数据).digest()
    解析 = dict(解析)
    解析["fileSha1"] = 信息.get("sha1") or b""
    会话 = 取高速会话(端, 超时=min(超时, 12.0))
    if not 会话:
        raise RuntimeError("取 highway 会话失败（HttpConn.0x6ff_501 没给 sigSession 或服务器）")
    扩展 = _组扩展(解析)
    命令号 = (群语音命令号 if 群号 else 私聊语音命令号) if 种类 == "语音" \
        else (群图命令号 if 群号 else 私聊图命令号)
    uin = 端.账号
    服务器 = 会话["服务器"]
    序号 = 0
    传了 = 0
    for 起点 in range(0, 总长, 高速块大小):
        块 = 数据[起点:起点 + 高速块大小]
        块md5 = _h.md5(块).digest()
        最后错 = None
        错们 = []
        for 址, 口 in 服务器:
            头 = _组头(uin, 命令号, 总长, 起点, len(块), 块md5, 文件md5,
                      会话["sigSession"], 扩展, 序号)
            帧 = _打包帧(头, 块)
            try:
                状态, _头段, 体段 = _发一帧(址, 口, uin, 帧, 超时=超时)
            except OSError as e:
                最后错 = "%s:%d %s: %s" % (址, 口, type(e).__name__, e)
                错们.append(最后错)
                continue
            回头, _回体 = _解帧(体段)
            if 回头 is None:
                最后错 = "%s:%d 回包不是 highway 帧（%s）%r" % (址, 口, 状态, 体段[:60])
                错们.append(最后错)
                continue
            根 = 线消息.decode(回头)
            错误码 = _取数(根, 3)
            段回 = _取子(根, 2)
            段码 = _取数(段回, 5) if 段回 is not None else 0
            if 错误码 == 0 and 段码 == 0:
                最后错 = None
                传了 += len(块)
                break
            最后错 = "%s:%d errorCode=%s segRetCode=%s" % (址, 口, 错误码, 段码)
            错们.append(最后错)
        if 最后错 is not None:
            raise RuntimeError("传字节失败 offset=%d/%d：%s"
                               % (起点, 总长, " | ".join(错们)))
        序号 += 1
    return "传了 %d 字节（%d 块 · %d 台服务器）" % (传了, 序号, len(服务器))


def 看语音(路径):
    """把一段音频弄成 QQ 认的 silk，顺手量出时长（秒）。

    QQ 只认腾讯版 silk（头一个字节 0x02）。输入是 wav 就现场转：
    wav → 裸 pcm（16 位单声道）→ pilk.encode(tencent=True)；已经是 silk 就直接用。
    时长用 pilk.get_duration（毫秒）—— 那个值是接收端语音进度条的依据。
    """
    import hashlib as _h
    import tempfile
    import wave

    _依赖 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "依赖")
    if _依赖 not in sys.path:
        sys.path.insert(0, _依赖)
    import pilk

    后缀 = os.path.splitext(路径)[1].lower()
    要删 = []
    if 后缀 == ".silk":
        丝路 = os.path.abspath(路径)
    elif 后缀 == ".wav":
        with wave.open(路径, "rb") as w:
            声道, 位宽, 采样率 = w.getnchannels(), w.getsampwidth(), w.getframerate()
            原 = w.readframes(w.getnframes())
        if 位宽 != 2:
            raise ValueError("wav 要 16 位（这条是 %d 位）" % 位宽)
        if 声道 > 1:                      # QQ 只放单声道：按帧取第一声道
            帧 = 位宽 * 声道
            原 = b"".join(原[i:i + 位宽] for i in range(0, len(原) - 帧 + 1, 帧))
        pcm = tempfile.NamedTemporaryFile(suffix=".pcm", delete=False)
        pcm.write(原)
        pcm.close()
        要删.append(pcm.name)
        丝 = tempfile.NamedTemporaryFile(suffix=".silk", delete=False)
        丝.close()          # 这条**不能**进 要删：后面还要读它的字节
        pilk.encode(pcm.name, 丝.name, pcm_rate=采样率, tencent=True)
        丝路 = 丝.name
    else:
        # mp3 / m4a / ogg / amr 这些先让 ffmpeg 转成 16 位单声道 wav ——
        # 机器人的 TTS 出的是 mp3，而 QQ 只吃 silk，这一步接不上她永远发不出语音。
        import subprocess
        wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        wav.close()
        要删.append(wav.name)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", 路径,
                        "-ac", "1", "-ar", "24000", "-sample_fmt", "s16", wav.name],
                       check=True, timeout=60)
        with wave.open(wav.name, "rb") as w:
            采样率 = w.getframerate()
            原 = w.readframes(w.getnframes())
        pcm = tempfile.NamedTemporaryFile(suffix=".pcm", delete=False)
        pcm.write(原)
        pcm.close()
        要删.append(pcm.name)
        丝 = tempfile.NamedTemporaryFile(suffix=".silk", delete=False)
        丝.close()
        pilk.encode(pcm.name, 丝.name, pcm_rate=采样率, tencent=True)
        丝路 = 丝.name

    数据 = open(丝路, "rb").read()
    if not 数据:
        for 名 in 要删:
            try:
                os.unlink(名)
            except OSError:
                pass
        raise ValueError("转出来的 silk 是空的")
    毫秒 = pilk.get_duration(丝路)
    for 名 in 要删:                      # 转出来的中间文件用完就删
        try:
            os.unlink(名)
        except OSError:
            pass
    md5 = _h.md5(数据)
    return {
        "path": 丝路,                     # 临时 silk 留着给后面读字节
        "size": len(数据),
        "md5": md5.digest(),
        "sha1": _h.sha1(数据).digest(),
        "name": md5.hexdigest() + ".amr",
        "时长": max(1, int(round(毫秒 / 1000.0))),
        "临时": 丝路 if 后缀 != ".silk" else "",
    }


# ============================================================================
# 私聊发文件：0xe37_1700 申请 → highway(commandId 95) 传字节 → FileExtra 元素
#
# 字段全部照 SnowLuma 的写入器抄（`__write_OidbPrivateFileUploadReq*`、
# `__write_FileUpload*`、`buildPrivateFileUploadExt`），元素形状是照
# 2026-11-21 抓到的真文件消息对的（见 逆向笔记）。
# ============================================================================
私聊文件申请号 = 3639      # 0xe37
私聊文件申请子号 = 1700
文件上传命令号 = 95


def 组文件申请(自己uid, 对方uid, 信息, 序号=0, 尾巴=None):
    """OidbPrivateFileUploadReq —— 字段全按 **QQ 自己发的那条** 逐字节对齐。

    参照物：2026-11-21 16:39 抓到 QQ 自己私聊发文件的两条请求
    （`cap-000052.bin` = 0xe37_1700 申请、`cap-000053.bin` = 0xe37_800 收尾），
    解出来的 upload 段就是下面这一串。以前少写了 110/120/140、多写了 80，
    服务端照样回 errorCode=0，但 `#4#19` 是空的（=申请没成，看着像权限问题）。

        #10  senderUid       u_xxx
        #20  receiverUid     u_xxx
        #30  fileSize
        #40  fileName        UTF-8
        #50  md510MCheckSum  **原始 16 字节 md5**（不是 hex 串）
        #60  sha1CheckSum    **原始 20 字节 sha1**
        #70  localPath       QQ 填的是本地绝对路径，不是 "/"
        #110 md5CheckSum     整文件 md5（<=10M 时跟 #50 一样）
        #120 20 字节           QQ 自己那条也不是文件哈希（算过各种组合都对不上），
                             大概率是随机 nonce；这里默认随机 20 字节，探针可覆盖
        #140 1
    """
    尾 = 尾巴 if 尾巴 is not None else os.urandom(20)
    体 = b"".join([
        消息构造._字节(10, str(自己uid).encode()),          # senderUid
        消息构造._字节(20, str(对方uid).encode()),          # receiverUid
        消息构造._变长(30, int(信息["size"])),               # fileSize
        消息构造._字节(40, str(信息["name"]).encode()),      # fileName
        消息构造._字节(50, 信息["md5"]),                    # md510MCheckSum（原始字节）
        消息构造._字节(60, 信息["sha1"]),                    # sha1CheckSum
        消息构造._字节(70, str(信息.get("path") or 信息["name"]).encode()),  # localPath
        消息构造._字节(110, 信息["md5"]),                   # md5CheckSum
        消息构造._字节(120, 尾),                            # 20 字节 nonce
        消息构造._变长(140, 1),
    ])
    return b"".join([
        消息构造._变长(1, 1700),          # command：**是 1700，不是 1**
        消息构造._变长(2, int(序号)),      # seq（QQ 发的是 0）
        消息构造._字节(19, 体),           # upload
        # **这三个字段号算错过一次**：参照物写的是 tag 字节 (168,6)/(176,6)/(192,12)，
        # 展开成 varint 是 808/816/1600，除以 8 得 101/102/200 —— 不是 97/98/152。
        # 号不对时服务端 errorCode 照样回 0，但 upload 段是空的（"申请没成"）。
        消息构造._变长(101, 3),           # businessId = 3
        消息构造._变长(102, 1),           # clientType = 1
        消息构造._变长(200, 1),           # flagSupportMediaPlatform = 1
    ])


def _整数转ip(值):
    """IPv4 在回包里是 uint32 **小端**（实测：0xe978329d → 120.233.50.157，四个候选里三个能连上；
    按大端解出来的 157.50.233.120 一个都连不通）。"""
    值 = int(值) & 0xFFFFFFFF
    return "%d.%d.%d.%d" % (值 & 0xFF, (值 >> 8) & 0xFF, (值 >> 16) & 0xFF, (值 >> 24) & 0xFF)


def 解析文件申请(正文):
    """OidbPrivateFileUploadRespBody：回传上传主机 / 端口 / uploadKey / fileId。

    实测回包（2026-11-21 16:44，QQ 抓包对出来的）：
        ～根～ #1=3639 #2=1700 #3=0 #4={ #1=1710 #2=seq #19=upload #50=1 }
        upload：
            #10  返回码（0）
            #30  = 0x80000000（实测恒是这个，用途不明，先记着不解释）
            #40  = 27578
            #90  fileId   "2d76e959…_8b58b494-e587-11f1-…"
            #110 已存在（1 = 云端已有同一份文件，可以直接发元素）
            #200 uploadKey "D6EAUBQj…"（base64 串，87~89 字节）
            #210 上传主机（可重复）：{1: ip, 2: 端口, 3: ip, 4: 端口, 5: 100|200}
                 小端 uint32 → IPv4；实测每个 #210 的 #1 那台才连得上，#3 那台连不通
            #220 附加信息（uploadKey+fileId+sha1+uin+大小），组元素用不上
    """
    根 = 线消息.decode(正文)
    if 根 is None:
        return None
    # 以前以为 upload 段直接挂在根上，其实外面还包了一层 #4
    层 = _取子(根, 4) or 根
    上 = _取子(层, 19)
    if 上 is None:
        return None
    出 = {}
    for f in (上.全部字段 or []):
        if f.类型 == 2:
            出.setdefault(f.字段号, (f.字节 or b""))
    主机们 = []
    for f in (上.全部字段 or []):
        if f.字段号 != 210 or f.类型 != 2:
            continue
        子 = 线消息.decode(f.字节 or b"")
        if 子 is None:
            continue
        ip = _取数(子, 1)
        口 = _取数(子, 2)
        if ip and 口:
            主机们.append((_整数转ip(ip), int(口)))
    fileId = (出.get(90) or b"").decode("utf-8", "replace")
    return {
        "返回码": _取数(上, 10),
        "说明": (出.get(20) or b"").decode("utf-8", "replace"),
        "fileId": fileId,
        # #200 是「fileAddon」（ASCII，base64 样子的串）；#220 是 mediaPlatformUploadKey 那整段
        "uploadKey": (出.get(200) or b"").decode("utf-8", "replace"),
        "fileAddon": (出.get(200) or b"").decode("utf-8", "replace"),
        "平台键": 出.get(220) or b"",
        "已存在": bool(_取数(上, 110)),
        "主机们": 主机们,
        # 这两个是给老调用点留的：拿第一个能用的主机
        "主机": 主机们[0][0] if 主机们 else "",
        "端口": 主机们[0][1] if 主机们 else 0,
    }


def 组文件扩展(信息, 申请, 自己uin, 键=None):
    """highway 的 bytesReqExtendInfo：FileUploadExt{1:100, 2:1, 100 entry, 200:1}。

    结构照 SnowLuma `buildPrivateFileUploadExt`（FileUploadExtSchema）：

        #1  = 100
        #2  = 1
        #100 = entry
            #100 busiBuff   {1 busId=102, 100 senderUin, 200 receiverUin=0, 400 groupCode=0}
            #200 fileEntry  {100 fileSize, 200 md5, 300 checkKey=sha1, 400 md5S2=md5,
                             600 fileId, 700 uploadKey}
            #300 clientInfo {100 clientType=3, 200 appId="100", 300 terminalType=3,
                             400 clientVer="1.1.1", 600 4}
            #400 fileNameInfo {100 fileName}
            #500 host       {200 hosts[{1 url{1 1, 2 host}, 2 port}]}
        #3   = 0
        #200 = 1

    键（uploadKey）有三种候选，回包里能拿到两种，先留着都能试：
        "220原文"  #220 那整段（SnowLuma 的 mediaPlatformUploadKey，默认）
        "200原文"  #200 的 ASCII 原文
        "200解码"  #200 先按 base64 解成字节
    以前这里没照这个结构（busiBuff 把 uin 又包了一层 #1、少了 #3），
    实测四台上传主机全回 `HTTP/1.1 400 Bad Request`。
    """
    键字节 = 键 if 键 is not None else (申请.get("平台键") or b"")
    业务 = b"".join([
        消息构造._变长(1, 102),                        # busId（私聊文件是 102）
        消息构造._变长(100, int(自己uin)),             # senderUin
        消息构造._变长(200, 0),                        # receiverUin（私聊填 0）
        消息构造._变长(400, 0),                        # groupCode
    ])
    文件项 = b"".join([
        消息构造._变长(100, int(信息["size"])),
        消息构造._字节(200, 信息["md5"]),
        消息构造._字节(300, 信息["sha1"]),             # checkKey
        消息构造._字节(400, 信息["md5"]),              # md5S2
        消息构造._字节(600, (申请.get("fileId") or "").encode()),
        消息构造._字节(700, 键字节),
    ])
    客户端 = b"".join([
        消息构造._变长(100, 3),
        消息构造._字节(200, b"100"),
        消息构造._变长(300, 3),
        消息构造._字节(400, b"1.1.1"),
        消息构造._变长(600, 4),
    ])
    名 = 消息构造._字节(100, str(信息["name"]).encode())
    # host = {200 hosts[{1 url{1 1, 2 host}, 2 port}]}
    主机 = 消息构造._字节(200, 消息构造._字节(1, b"".join([
        消息构造._变长(1, 1) + 消息构造._字节(2, str(申请["主机"]).encode()),
        消息构造._变长(2, int(申请["端口"])),
    ])))
    项 = b"".join([
        消息构造._字节(100, 业务),
        消息构造._字节(200, 文件项),
        消息构造._字节(300, 客户端),
        消息构造._字节(400, 名),
        消息构造._字节(500, 主机),
    ])
    return b"".join([
        消息构造._变长(1, 100),
        消息构造._变长(2, 1),
        消息构造._字节(100, 项),
        消息构造._变长(3, 0),
        消息构造._变长(200, 1),
    ])


群文件上传命令号 = 71


def 组群文件扩展(信息, 申请, 自己uin, 群号, bus_id=102, **覆盖):
    """群文件的 bytesReqExtendInfo —— 结构跟私聊那份一样，只有三处按群改：

        #100 busiBuff {1 busId=102, 100 senderUin, 200 receiverUin=群号, 400 groupCode=群号}
        200 fileEntry 的 uploadKey 用回包 **fileKey**（不是私聊的 fileAddon）
        #200 = 0（私聊那份是 1），也没有 #3

    照参照物 `buildGroupFileUploadExt`。
    """
    键字节 = 覆盖.get("uploadKey") or 申请.get("file_key") or b""
    业务 = b"".join([
        消息构造._变长(1, int(bus_id)),
        消息构造._变长(100, int(自己uin)),
        消息构造._变长(200, int(群号)),
        消息构造._变长(400, int(群号)),
    ])
    文件项 = b"".join([
        消息构造._变长(100, int(信息["size"])),
        消息构造._字节(200, 信息["md5"]),
        消息构造._字节(300, 覆盖.get("checkKey") or 申请.get("check_key") or b""),
        消息构造._字节(400, 信息["md5"]),
        消息构造._字节(600, (申请.get("file_id") or "").encode()),
        消息构造._字节(700, 键字节),
    ])
    客户端 = b"".join([
        消息构造._变长(100, 3),
        消息构造._字节(200, b"100"),
        消息构造._变长(300, 3),
        消息构造._字节(400, b"1.1.1"),
        消息构造._变长(600, 4),
    ])
    名 = 消息构造._字节(100, str(信息["name"]).encode())
    主机 = 消息构造._字节(200, 消息构造._字节(1, b"".join([
        消息构造._变长(1, 1) + 消息构造._字节(2, str(申请["主机"]).encode()),
        消息构造._变长(2, int(申请["端口"])),
    ])))
    项 = b"".join([
        消息构造._字节(100, 业务),
        消息构造._字节(200, 文件项),
        消息构造._字节(300, 客户端),
        消息构造._字节(400, 名),
        消息构造._字节(500, 主机),
    ])
    return b"".join([
        消息构造._变长(1, int(覆盖.get("unknown1", 100))),
        消息构造._变长(2, 1),
        消息构造._字节(100, 项),
        消息构造._变长含零(3, int(覆盖.get("unknown3", -1))) if "unknown3" in 覆盖 else b"",
        消息构造._变长(200, int(覆盖.get("unknown200", 0))),
    ])


def 发群文件(端, 群号, 路径, 文件夹="/", 名字=None):
    """把本地文件传进群文件。回 file_id（不发聊天消息）。

    三步：0x6d6_0 申请 → highway commandId 71 传字节 → 回 fileId。
    字节那步跟私聊一样：**连接用 HttpConn 会话主机**，申请回包给的主机只往扩展里填。
    """
    import hashlib as _h
    import 服务 as _服务

    数据 = open(路径, "rb").read()
    if not 数据:
        raise ValueError("文件是空的")
    信息 = 看图(路径)
    if 名字:
        信息["name"] = str(名字)
    if not _服务.表:
        _服务.载入()
    规格 = _服务.拿("上传文件")
    if 规格 is None:
        raise NotImplementedError("服务层里没有「上传文件」")
    参 = {
        "group_id": int(群号), "folder_id": str(文件夹 or "/"), "name": 信息["name"],
        "size": 信息["size"], "sha1": 信息["sha1"], "md5": 信息["md5"],
        "path": os.path.abspath(路径),                 # QQ 的 #7 填本地绝对路径
        "sha3": bytes(_random.getrandbits(8) for _ in range(20)),   # 20 字节，随机即可
    }
    结果 = 规格定义.执行(端, 规格, 参, 超时=15.0)
    if not 结果.get("ok"):
        raise RuntimeError("群文件申请失败：%s" % (结果.get("错误") or 结果))
    申请 = 结果["数据"]
    if not 申请.get("已存在"):
        会话 = 取高速会话(端)
        if not 会话:
            raise RuntimeError("取 highway 会话失败")
        扩展 = 组群文件扩展(信息, 申请, 端.账号, 群号, bus_id=申请.get("bus_id") or 102)
        总长 = len(数据)
        最后错 = None
        for 址, 口 in 会话["服务器"]:
            套 = None
            try:
                套 = _开上传套(址, 口, 超时=40.0)
                起点 = 0
                while 起点 < 总长:
                    块 = 数据[起点:起点 + 高速块大小]
                    头 = _组头(端.账号, 群文件上传命令号, 总长, 起点, len(块),
                              _h.md5(块).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
                    状态, _头段, 体段 = _一帧往返(套, 址, 端.账号, _打包帧(头, 块))
                    回头, _ = _解帧(体段)
                    if 回头 is None:
                        raise RuntimeError("回包不是帧（%s）%r" % (状态, 体段[:80]))
                    根 = 线消息.decode(回头)
                    错 = _取数(根, 3)
                    段错 = _取数(_取子(根, 2), 5)
                    if 错 or 段错:
                        raise RuntimeError("offset=%d/%d errorCode=%s seg=%s"
                                           % (起点, 总长, 错, 段错))
                    起点 += len(块)
                最后错 = None
                break
            except (OSError, RuntimeError) as e:
                最后错 = "%s:%d %s" % (址, 口, e)
            finally:
                if 套 is not None:
                    try:
                        套.close()
                    except OSError:
                        pass
        if 最后错 is not None:
            raise RuntimeError("传群文件字节失败：%s" % 最后错)
        # 传完必须再发一发 0x6d9_4「上传完成」，不然群文件列表里永远看不到这份文件
        # （QQ 自己那条也是 1700 申请 → 传字节 → 0x6d9_4 这么走的）
        收尾 = _服务.拿("上传完成")
        if 收尾 is None:
            raise NotImplementedError("服务层里没有「上传完成」")
        完成 = 规格定义.执行(端, 收尾, {"group_id": int(群号),
                                       "file_id": 申请["file_id"],
                                       "app_id": 参.get("app_id") or 4,
                                       "bus_id": 申请.get("bus_id") or 102}, 超时=15.0)
        if not 完成.get("ok"):
            raise RuntimeError("群文件收尾失败：%s" % (完成.get("错误") or 完成))
    return 申请["file_id"]


def 组文件元素(信息, 申请, 时长过期=None):
    """FileExtra —— 字段照 QQ 自己那条文件消息（`cap-000054.bin` 的 #3#2#1）抄：

        #1  0             fileType
        #3  fileUuid      申请回包的 #90
        #4  fileMd5       原始 16 字节
        #5  fileName
        #6  fileSize
        #9  1             subcmd
        #50 0             dangerEvel
        #55 expireTime    秒；QQ 发的是 现在+14 天
        #56 {#6 md5, #7 1}   ← 以前漏了这个，QQ 那边就显示「该消息类型暂不支持查看」
        #57 fileHash      申请回包的 #200（fileAddon，base64 样子的串）
    """
    import time as _t
    过期 = int(时长过期 or (_t.time() + 14 * 24 * 3600))
    内 = b"".join([
        消息构造._变长含零(1, 0),        # QQ 明确写了这个 0，别让它被省略
        消息构造._字节(3, (申请.get("fileId") or "").encode()),
        消息构造._字节(4, 信息["md5"]),
        消息构造._字节(5, str(信息["name"]).encode()),
        消息构造._变长(6, int(信息["size"])),
        消息构造._变长(9, 1),
        消息构造._变长含零(50, 0),
        消息构造._变长(55, 过期),
        消息构造._字节(56, 消息构造._字节(6, 信息["md5"]) + 消息构造._变长(7, 1)),
        消息构造._字节(57, (申请.get("uploadKey") or "").encode()),
    ])
    return 内   # 只要 FileExtra 本体；外面那层 #1 由 构造文件请求 包


def 发私聊文件(端, 用户号, 对方uid, 路径):
    """把本地文件发到私聊。回元素字节（调用方塞进 PbSendMsg 的 msgContent）。

    三步：0xe37_1700 申请 → （没命中已有）highway commandId=95 传字节 → 组 FileExtra。
    """
    import hashlib as _h
    数据 = open(路径, "rb").read()
    if not 数据:
        raise ValueError("文件是空的")
    信息 = {
        "path": os.path.abspath(路径),
        "size": len(数据),
        "md5": _h.md5(数据).digest(),
        "sha1": _h.sha1(数据).digest(),
        "name": os.path.basename(路径),
    }
    自己uid = 端.编解码.取uid(int(端.账号)) if str(端.账号).isdigit() else ""
    if not 自己uid:
        raise NotImplementedError("还不知道自己的 uid（等一个带 uid 的包）")
    命令, 外壳 = 消息构造.构造Oidb(私聊文件申请号, 私聊文件申请子号,
                                  组文件申请(自己uid, 对方uid, 信息))
    import time as _t
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 15.0, 起=起)
    if not 应答:
        raise RuntimeError("0xe37_1700 没等到应答")
    码, 正文, _ = 规格定义.剥壳((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    if 码:
        raise RuntimeError("私聊文件申请被拒（业务码 %s）" % 码)
    申请 = 解析文件申请(正文)
    if not 申请 or not 申请.get("fileId"):
        raise RuntimeError("私聊文件申请回包解析不出 fileId：%r" % (申请,))
    if not 申请.get("已存在"):
        if not 申请.get("fileId"):
            raise RuntimeError("申请回包没给 fileId：%r" % (申请,))
        # 真正传字节走的是 HttpConn 那条高速会话的主机，**不是**申请回包里的那些地址。
        # 2026-11-21 实测：申请回包 #210 那四台 hosts 对 commandId=95 一律
        # `HTTP/1.1 400 Bad Request`；HttpConn.0x6ff_501 给的会话主机同一条帧回
        # `200 OK errorCode=0`（uploadKey 换成空的就回 100318，说明扩展本身是对的）。
        # SnowLuma 也是这么干的：申请回包的 host 只往扩展里填，连接用会话主机。
        会话 = 取高速会话(端)
        if not 会话:
            raise RuntimeError("取 highway 会话失败")
        扩展 = 组文件扩展(信息, 申请, 端.账号)
        总长 = len(数据)
        最后错 = None
        for 址, 口 in 会话["服务器"]:
            套 = None
            try:
                套 = _开上传套(址, 口, 超时=40.0)
                起点 = 0
                while 起点 < 总长:
                    块 = 数据[起点:起点 + 高速块大小]
                    头 = _组头(端.账号, 文件上传命令号, 总长, 起点, len(块),
                              _h.md5(块).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
                    状态, _头段, 体段 = _一帧往返(套, 址, 端.账号, _打包帧(头, 块))
                    回头, _ = _解帧(体段)
                    if 回头 is None:
                        raise RuntimeError("回包不是帧（%s）%r" % (状态, 体段[:80]))
                    根 = 线消息.decode(回头)
                    错 = _取数(根, 3)
                    段错 = _取数(_取子(根, 2), 5)
                    if 错 or 段错:
                        raise RuntimeError("offset=%d/%d errorCode=%s seg=%s"
                                           % (起点, 总长, 错, 段错))
                    起点 += len(块)
                最后错 = None
                break
            except (OSError, RuntimeError) as e:
                最后错 = "%s:%d %s" % (址, 口, e)
            finally:
                if 套 is not None:
                    try:
                        套.close()
                    except OSError:
                        pass
        if 最后错 is not None:
            raise RuntimeError("传文件字节失败：%s" % 最后错)
        try:
            import 日志控制 as _日志
            _日志.打("常规", "传文件 %s %d 字节 · %s:%d"
                     % (信息["name"], 总长, 会话["服务器"][0][0], 会话["服务器"][0][1]))
        except Exception:   # noqa: BLE001  日志打不出去不能影响发文件
            pass
    return 组文件元素(信息, 申请)


# ---------------------------------------------------------------- 群头像
# 参照物 core/src/bridge/apis/profile.ts 的 setGroupAvatar：**纯 highway 上传**，
# 命令号 3000，扩展是 GroupAvatarExtra{1:101, 2:群号, 3:{1:1}, 5:3, 6:1}，
# 传完就生效，没有后续 OIDB 提交（和发图/发文件不一样）。
群头像命令号 = 3000


def 改群头像(端, 群号, 路径, 超时=40.0):
    """把本地图片传成群头像。回一句能看的说明，失败抛异常。"""
    import hashlib as _h
    with open(路径, "rb") as f:
        数据 = f.read()
    if not 数据:
        raise ValueError("图片是空的：%s" % 路径)
    总长 = len(数据)
    文件md5 = _h.md5(数据).digest()
    会话 = 取高速会话(端, 超时=min(超时, 12.0))
    if not 会话:
        raise RuntimeError("取 highway 会话失败（HttpConn.0x6ff_501 没给 sigSession）")
    扩展 = b"".join([
        消息构造._变长(1, 101),                       # type = 群头像
        消息构造._变长(2, int(群号)),
        消息构造._字节(3, 消息构造._变长(1, 1)),
        消息构造._变长(5, 3),
        消息构造._变长(6, 1),
    ])
    uin = 端.账号
    序号 = 0
    for 起点 in range(0, 总长, 高速块大小):
        块 = 数据[起点:起点 + 高速块大小]
        块md5 = _h.md5(块).digest()
        错们 = []
        for 址, 口 in 会话["服务器"]:
            头 = _组头(uin, 群头像命令号, 总长, 起点, len(块), 块md5, 文件md5,
                      会话["sigSession"], 扩展, 序号)
            try:
                状态, _头段, 体段 = _发一帧(址, 口, uin, _打包帧(头, 块), 超时=超时)
            except OSError as e:
                错们.append("%s:%d %s: %s" % (址, 口, type(e).__name__, e))
                continue
            回头, _ = _解帧(体段)
            if 回头 is None:
                错们.append("%s:%d 回包不是 highway 帧（%s）" % (址, 口, 状态))
                continue
            根 = 线消息.decode(回头)
            错误码 = _取数(根, 3)
            段回 = _取子(根, 2)
            段码 = _取数(段回, 5) if 段回 is not None else 0
            if 错误码 == 0 and 段码 == 0:
                错们 = []
                break
            错们.append("%s:%d errorCode=%s segRetCode=%s" % (址, 口, 错误码, 段码))
        if 错们:
            raise RuntimeError("群头像第 %d 块失败（offset=%d/%d）：%s"
                               % (序号 + 1, 起点, 总长, " | ".join(错们)))
        序号 += 1
    return {"群号": int(群号), "字节": 总长, "块数": 序号, "md5": 文件md5.hex()}
