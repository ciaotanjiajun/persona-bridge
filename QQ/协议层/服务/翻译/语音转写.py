#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""语音转文字（fetch_ptt_text）—— 把语音消息里的 silk 转成文字。

抄参照物 onebot/modules/media-actions.ts 的 fetchPttText + proto-defs/ptt-trans.ts：

    1. 从消息缓存（SQLite 消息历史）按 message_id 找出 record 段元数据
    2. 调 pttTrans.Trans{C2C,Group}PttReq，发消息元数据（uuid/md5/duration/size/format）
    3. 响应可能直接带 text（errCode=0 且 text 非空），也可能要等 push（Event 0x210 subType=61）

字段号（从 NRM proto-defs/ptt-trans.ts 读）：
  PttTransReq { 1 type, 2 groupItem, 3 c2cItem }
    GroupPttTransItem { 1 msgId, 2 senderUin, 3 groupUin, 4 fileId, 5 md5,
                        6 duration, 7 size, 8 format, 9 uuid, 10 eventType, 11 ext }
    C2CPttTransItem   { 1 msgId, 2 senderUin, 3 receiverUin, 4 uuid, 5 duration,
                        6 size, 7 format, 8 eventType, 9 md5 }
  PttTransResp { 1 type, 2 groupResult, 3 c2cResult }
    GroupResult { 2 errCode, 9 text }
    C2CResult   { 2 errCode, 8 text }

注意：md5 是 **hex 字符串**（32 位小写），不是二进制（否则 errCode=-1079）。

还没做的（如果响应用 text 空）：等 0x210 subType=61 的异步 push。
跑通同步响应就够了；异步那条等真机测了再补。
"""

from 编解码 import 消息构造
from 编解码.线格式层 import 线消息


def _构造群组请求(item):
    """GroupPttTransItem → protobuf 字节。"""
    出 = b"".join([
        消息构造._变长含零(1, item.get("msgId") or 0),
        消息构造._变长含零(2, item.get("senderUin") or 0),
        消息构造._变长含零(3, item.get("groupUin") or 0),
        消息构造._变长含零(4, item.get("fileId") or 0),
        消息构造._字节(5, str(item.get("md5") or "").encode("ascii")),
        消息构造._变长含零(6, item.get("duration") or 0),
        消息构造._变长含零(7, item.get("size") or 0),
        消息构造._变长含零(8, item.get("format") or 0),
        消息构造._字节(9, str(item.get("uuid") or "").encode("utf-8")),
        消息构造._变长含零(10, item.get("eventType") or 0),
    ])
    return 出


def _构造c2c请求(item):
    """C2CPttTransItem → protobuf 字节。"""
    出 = b"".join([
        消息构造._变长含零(1, item.get("msgId") or 0),
        消息构造._变长含零(2, item.get("senderUin") or 0),
        消息构造._变长含零(3, item.get("receiverUin") or 0),
        消息构造._字节(4, str(item.get("uuid") or "").encode("utf-8")),
        消息构造._变长含零(5, item.get("duration") or 0),
        消息构造._变长含零(6, item.get("size") or 0),
        消息构造._变长含零(7, item.get("format") or 0),
        消息构造._变长含零(8, item.get("eventType") or 0),
        消息构造._字节(9, str(item.get("md5") or "").encode("ascii")),
    ])
    return 出


def 构造请求(是群, item):
    """PttTransReq。type=1 群、2 c2c。"""
    体 = b"".join([
        消息构造._变长(1, 1 if 是群 else 2),
    ])
    if 是群:
        体 += 消息构造._字节(2, _构造群组请求(item))
    else:
        体 += 消息构造._字节(3, _构造c2c请求(item))
    return 体


def 解回包(裸):
    """PttTransResp → {"errCode":..., "text":...}。"""
    根 = 线消息.decode(裸 or b"")
    if 根 is None:
        return {"errCode": -1, "text": ""}
    类型 = 0
    for f in 根.全部字段:
        if f.字段号 == 1 and f.类型 == 0:
            类型 = f.整数
    容 = None
    for f in 根.全部字段:
        if f.字段号 == (2 if 类型 == 1 else 3) and f.类型 == 2:
            容 = f.字节
            break
    if 容 is None:
        return {"errCode": -2, "text": ""}
    内 = 线消息.decode(容)
    if 内 is None:
        return {"errCode": -3, "text": ""}
    err = 0
    text = ""
    for f in 内.全部字段:
        if f.字段号 == 2 and f.类型 == 0:
            err = f.整数
        elif f.字段号 == (9 if 类型 == 1 else 8) and f.类型 == 2:
            text = (f.字节 or b"").decode("utf-8", "ignore")
    return {"errCode": err, "text": text}


def 转写(端, mid, 超时=10.0):
    """按 message_id 调 pttTrans 拿文字。"""
    消息 = 端.持久.查消息(mid) if 端.持久 else None
    if not 消息:
        raise RuntimeError("消息不存在或还没到（缓存里没 mid=%s）" % mid)
    内容 = 消息.get("内容") or ""
    段 = []
    if isinstance(内容, str) and 内容.startswith("{"):
        try:
            import json as _j
            段 = (_j.loads(内容) or {}).get("段") or []
        except Exception:  # noqa: BLE001
            段 = []
    语音 = [s for s in 段 if isinstance(s, dict) and s.get("类型") == "record"]
    if not 语音:
        raise RuntimeError("这条消息里没语音段（可能是文本消息）")
    r = 语音[0]
    是群 = not 消息.get("私聊")
    item = {
        "msgId": int(mid),
        "senderUin": 消息.get("发送者") or 0,
        "groupUin": 消息.get("群号") or 0,
        "receiverUin": 端.取自己账号() or 0,
        "uuid": r.get("fileUuid") or "",
        "md5": r.get("md5") or "",
        "duration": r.get("duration") or 0,
        "size": r.get("fileSize") or 0,
        "format": r.get("voiceFormat") or 0,
        "fileId": r.get("fileId") or 0,
        "eventType": 0,
    }
    命令 = "pttTrans.TransGroupPttReq" if 是群 else "pttTrans.TransC2CPttReq"
    体 = 构造请求(是群, item)
    import time as _t
    起 = _t.time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""
    if not 裸:
        raise RuntimeError("%s 无应答" % 命令)
    回 = 解回包(裸)
    if 回["errCode"] != 0:
        raise RuntimeError("%s 被拒 errCode=%s" % (命令, 回["errCode"]))
    return {"text": 回["text"], "errCode": 0, "mid": int(mid), "是群": 是群}
