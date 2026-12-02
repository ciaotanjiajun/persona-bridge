#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""App私信.py —— 用 access_token 走 gRPC 发私信（App 那条路）。

为什么另起一个文件：
    `私信.py` 走的是 `api.vc.bilibili.com/web_im/v1/web_im/send_msg`，cookie 身份，
    实测只放行 1（文本）/ 2（图）/ 5（撤回）。分享卡（7）在那里**永远 -400** ——
    六种 content 写法、mobi_app=android、补 msg_source / at_uids / msg_key 全试过，
    同一个参数换 msg_type=1 就 code=0，所以不是内容错，是通道不认。
    卡片在 App 那边才发得出去，而 App 认的是 `access_token`（不是 cookie）。

照谁抄的（PiliPlus `lib/grpc/im.dart` + `grpc_req.dart` + `utils/accounts/grpc_headers.dart`）：
    端点  https://app.bilibili.com/bilibili.im.interface.v1.ImInterface/SendMsg
    帧    1 字节压缩标志(0/1) + 4 字节大端长度 + protobuf
    身份  头 `authorization: identify_v1 <access_token>`，另外 `x-bili-metadata-bin`
          里也要塞一份 access_key（服务端两处会交叉看）

两个坑：
    1. 文本 content 在 gRPC 这边是 JSON 包着的 —— `{"content": "你好"}`，不是裸文本。
       卡片 content 跟 web 那边一模一样（id/title/headline/source/thumb/author/author_id）。
    2. 帧长度是**大端** 32 位，且不计那 5 字节头。写小端会静默收到 grpc-status=13。
"""

import base64
import gzip
import http.client
import json
import os
import struct
import time

UA = ("Mozilla/5.0 BiliDroid/2.0.1 (bbcallen@gmail.com) os/android "
      "model/android_hd mobi_app/android_hd build/2001100 channel/master "
      "innerVer/2001100 osVer/15 network/2")

主机 = "app.bilibili.com"
发送路径 = "/bilibili.im.interface.v1.ImInterface/SendMsg"

_BUILD = 2001100
_MOBI_APP = "android_hd"
_DEVICE = "android"
_VERSION = "2.0.1"
_CHANNEL = "master"
_TRACE = "11111111111111111111111111111111:1111111111111111:0:0"


# ---------------------------------------------------------------- protobuf 手写
def _变长(值):
    """varint。负数按 64 位补码写成 10 字节（protobuf 的 int64 负值就是这么存的）。"""
    值 = int(值)
    if 值 < 0:
        值 += 1 << 64
    出 = bytearray()
    while True:
        段 = 值 & 0x7F
        值 >>= 7
        if 值:
            出.append(段 | 0x80)
        else:
            出.append(段)
            return bytes(出)


def _键(号, 线型):
    return _变长((号 << 3) | 线型)


def _整数(号, 值):
    """int32 / int64 / bool / enum 都是 varint（线型 0）。0 不写，跟 protobuf 的省略规则一致。"""
    if 值 in (None, 0, False, ""):
        return b""
    return _键(号, 0) + _变长(值)


def _串(号, 值):
    if not 值:
        return b""
    字 = str(值).encode()
    return _键(号, 2) + _变长(len(字)) + 字


def _消息(号, 字节):
    return _键(号, 2) + _变长(len(字节)) + 字节


def _重复整数(号, 们):
    """repeated int64 默认 packed：一个 length-delimited 里连着排 varint。"""
    if not 们:
        return b""
    体 = b"".join(_变长(v) for v in 们)
    return _键(号, 2) + _变长(len(体)) + 体


def _解包(字节):
    """最小 protobuf 解析：认 0（varint）/ 1（定长8）/ 2（长度前缀）/ 5（定长4）。

    返回 {字段号: [值, …]}。长度前缀的默认给原字节，`文本字段` 里给了号就当 utf-8 解。
    够用就行 —— 我们只解自己发的这几个回包。
    """
    出 = {}
    i, n = 0, len(字节)
    while i < n:
        头, i = _读变长(字节, i)
        号, 线型 = 头 >> 3, 头 & 7
        if 线型 == 0:
            值, i = _读变长(字节, i)
        elif 线型 == 1:
            值 = 字节[i:i + 8]
            i += 8
        elif 线型 == 2:
            长, i = _读变长(字节, i)
            值 = 字节[i:i + 长]
            i += 长
        elif 线型 == 5:
            值 = 字节[i:i + 4]
            i += 4
        else:
            break
        出.setdefault(号, []).append(值)
    return 出


def _读变长(字节, i):
    """读一个 varint，返回 (值, 新下标)。"""
    值, 移 = 0, 0
    while True:
        段 = 字节[i]
        i += 1
        值 |= (段 & 0x7F) << 移
        移 += 7
        if not 段 & 0x80:
            return 值, i


def _文本(解, 号):
    值 = (解.get(号) or [b""])[0]
    return 值.decode("utf-8", "replace") if isinstance(值, bytes) else str(值)


def _数字(解, 号):
    值 = (解.get(号) or [0])[0]
    return 值 if isinstance(值, int) else 0


# ---------------------------------------------------------------- 那几个 pb 头
def _meta(access_key, buvid):
    """bilibili.metadata.Metadata —— 服务端会拿这里的 access_key 和 authorization 对一遍。"""
    return (_串(1, access_key) + _串(2, _MOBI_APP) + _串(3, _DEVICE)
            + _整数(4, _BUILD) + _串(5, _CHANNEL) + _串(6, buvid) + _串(7, _DEVICE))


def _设备(buvid):
    """bilibili.metadata.device.Device —— 指纹，缺了容易 grpc-status 13/风控。"""
    return (_整数(1, 5) + _整数(2, _BUILD) + _串(3, buvid) + _串(4, _MOBI_APP)
            + _串(5, _DEVICE) + _串(7, _CHANNEL) + _串(8, _DEVICE)
            + _串(9, _DEVICE) + _串(10, "15") + _串(13, _VERSION))


def _fawkes():
    """bilibili.metadata.fawkes.FawkesReq：appkey / env / sessionId。sessionId 每次现摇 8 位。"""
    名 = base64.b16encode(os.urandom(4)).decode().lower()
    return _串(1, _MOBI_APP) + _串(2, "prod") + _串(3, 名[:8])


def _语言():
    """bilibili.metadata.locale.Locale：语区。不写默认也行，写上更像客户端。"""
    单 = lambda: _串(1, "zh") + _串(2, "Hans") + _串(3, "CN")  # noqa: E731
    return _消息(1, 单()) + _消息(2, 单()) + _串(4, "Asia/Shanghai")


def _头(access_key, buvid, cookie=""):
    包 = lambda 字: base64.b64encode(字).decode()  # noqa: E731
    头 = {
        "User-Agent": UA,
        "content-type": "application/grpc",
        "grpc-encoding": "gzip",
        "gzip-accept-encoding": "gzip,identity",
        "x-bili-gaia-vtoken": "",
        "x-bili-aurora-zone": "",
        "x-bili-trace-id": _TRACE,
        "bili-http-engine": "cronet",
        "authorization": "identify_v1 %s" % access_key,
        "buvid": buvid,
        "x-bili-fawkes-req-bin": 包(_fawkes()),
        "x-bili-device-bin": 包(_设备(buvid)),
        "x-bili-metadata-bin": 包(_meta(access_key, buvid)),
        "x-bili-locale-bin": 包(_语言()),
        "x-bili-network-bin": 包(_整数(1, 1)),          # NetworkType.WIFI = 1
    }
    if cookie:
        头["Cookie"] = cookie
    return 头


# ---------------------------------------------------------------- 发送
def _解错误(details_b64):
    """grpc-status-details-bin = base64(google.rpc.Status)，里面 details 又套一层 Status。"""
    try:
        外 = _解包(base64.b64decode(details_b64 + "=" * (-len(details_b64) % 4)))
        话 = []
        for 项 in (外.get(3) or []):
            内 = _解包(_解包(项).get(2, [b""])[0])
            码 = _数字(内, 1)
            文 = _文本(内, 2)
            if 文:
                话.append("%s(%s)" % (文, 码) if 码 else 文)
        return " / ".join(话) or _文本(外, 2) or ""
    except Exception:                                       # noqa: BLE001
        return ""


def 发消息(access_key, 自己uid, 对方id, 内容, msg_type=1, buvid="", cookie="",
        dev_id="", 超时=20):
    """发一条。`内容` 是**字符串**（文本要给 `{"content": …}`，卡片给那张卡的 JSON）。

    返回 (msg_key, 原始 dict)。失败抛 RuntimeError（带 grpc-status 与解出来的话）。
    """
    if not access_key:
        raise RuntimeError("App私信：缺 access_token（要先用平板扫码换一个）")
    if not dev_id:
        dev_id = "bili-onebot-" + str(自己uid)

    消息 = (_整数(1, int(自己uid)) + _整数(2, 1) + _整数(3, int(对方id))
            + _整数(4, int(time.time() * 1000))       # cli_msg_id：客户端消息号，毫秒够用
            + _整数(5, int(msg_type)) + _串(6, 内容)
            + _整数(8, int(time.time())) + _整数(12, 0) + _整数(16, 1))
    体 = _消息(1, 消息) + _串(5, dev_id)
    帧 = b"\x00" + struct.pack(">I", len(体)) + 体

    连 = http.client.HTTPSConnection(主机, 443, timeout=超时)
    try:
        连.request("POST", 发送路径, body=帧, headers=_头(access_key, buvid, cookie))
        r = 连.getresponse()
        原 = r.read()
        状 = r.getheader("grpc-status")
        细 = r.getheader("grpc-status-details-bin") or ""
    finally:
        连.close()

    if 状 not in (None, "0"):
        话 = _解错误(细) or "（没解出原因）"
        raise RuntimeError("App私信 grpc-status=%s %s" % (状, 话))

    数 = {}
    if len(原) >= 5:
        压 = 原[0]
        长 = struct.unpack(">I", 原[1:5])[0]
        身 = 原[5:5 + 长] if 长 else 原[5:]
        if 压 == 1:
            身 = gzip.decompress(身)
        解 = _解包(身)
        数 = {"msg_key": str(_数字(解, 1) or ""), "msg_content": _文本(解, 3),
              "seqno": _数字(解, 6)}
    键 = 数.get("msg_key") or ""
    return 键, 数


def 发文本(access_key, 自己uid, 对方id, 文本, buvid="", cookie="", **其他):
    """文本在 gRPC 这边要包成 `{"content": …}` —— 跟 web 那边给裸 `{"content"}` 一样的壳，
    但**别**把 web 的 msg[...] 表单那套搬过来，这条是 JSON 字符串直接塞 content 字段。"""
    return 发消息(access_key, 自己uid, 对方id,
                json.dumps({"content": 文本}, ensure_ascii=False),
                msg_type=1, buvid=buvid, cookie=cookie, **其他)


def 发卡片(access_key, 自己uid, 对方id, 卡, buvid="", cookie="", **其他):
    """分享卡。`卡` 是 dict（id/title/headline/source/thumb/author/author_id）。

    source 是数字 → msg_type=7（SHARE_V2）；是字符串 → 14（通用分享卡）。
    跟 PiliPlus `RequestUtils.pmShare` 的判法一致。
    """
    号 = 14 if isinstance((卡 or {}).get("source"), str) else 7
    return 发消息(access_key, 自己uid, 对方id,
                json.dumps(卡, ensure_ascii=False), msg_type=号,
                buvid=buvid, cookie=cookie, **其他)
