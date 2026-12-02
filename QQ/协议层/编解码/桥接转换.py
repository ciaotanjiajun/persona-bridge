#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桥接转换 —— QQ 自己解析好的消息对象 → OneBot v11 事件。

数据来源：`载荷层/桥接引导.js` 在 QQ 进程里挂的 `addKernelMsgListener`，
它把 QQ 给的对象原样写进 bridge-events.jsonl。一条长这样：

    {"msgId":"7709692620933247956","msgSeq":"726617","chatType":2,
     "senderUin":"100000002","peerUin":"700000001","peerName":"示例群",
     "sendNickName":"漓凪~喵喵","msgTime":"1795052694",
     "elements":[{"elementType":1,"textElement":{"content":"可以了","atType":0}}]}

跟字节解析比，好处是**不用猜**：`elements` 里每种元素都有自己的槽位
（textElement / faceElement / picElement / replyElement / multiForwardMsgElement …），
哪个不是 null 就是哪种，不用再靠类型号 16/37/45/53 一个个逆。
"""

import os
import re

# QQ 的 chatType
私聊 = 1
群聊 = 2


def _整(值):
    try:
        return int(str(值 or "0").strip() or 0)
    except (TypeError, ValueError):
        return 0


def _昵称(数据):
    return (数据.get("sendMemberName") or 数据.get("sendRemarkName")
            or 数据.get("sendNickName") or "").strip()


def 解元素(e):
    """一个 element 槽位 → 片段 dict；认不出返回 None（比如灰条、系统提示）。"""
    if not isinstance(e, dict):
        return None
    if e.get("textElement"):
        te = e["textElement"]
        文 = te.get("content") or ""
        if _整(te.get("atType")) == 2:
            # @ 某人。字段名是 atUid，里面**直接就是 QQ 号**（atUin 根本不存在，
            # 早先按 atUin 取，一直是 0，只能靠 uid 反查）。
            return {"类型": "at", "qq": _整(te.get("atUid")),
                    "uid": te.get("atNtUid") or "", "名字": 文}
        return {"类型": "文本", "文本": 文}
    if e.get("faceElement"):
        fe = e["faceElement"]
        return {"类型": "表情", "id": _整(fe.get("faceIndex") or fe.get("faceType")),
                "名字": fe.get("faceText") or ""}
    if e.get("replyElement"):
        # 字段名就是 replay（不是 reply）。
        # sourceMsgIdInRecords 才是被引消息真正的 msgId，replayMsgId 常常是 "0"。
        re_ = e["replyElement"]
        摘要 = "".join((x or {}).get("textElemContent") or ""
                      for x in (re_.get("sourceMsgTextElems") or []))
        return {"类型": "引用",
                "id": _整(re_.get("sourceMsgIdInRecords")) or _整(re_.get("replayMsgId")),
                "seq": _整(re_.get("replayMsgSeq")),
                "摘要": 摘要, "uid": re_.get("senderUidStr") or ""}
    if e.get("picElement"):
        # 桥接直接把**本地文件路径**给了（sourcePath），连 md5 查缓存都不用。
        # 表情包的 picType=2000、summary="[动画表情]"。
        pe = e["picElement"]
        路 = pe.get("sourcePath")
        if not isinstance(路, str):
            路 = ""
        return {"类型": "图片", "文件名": pe.get("fileName") or "image.jpg",
                "md5": (pe.get("md5HexStr") or "").lower(), "本地": 路,
                "宽": _整(pe.get("picWidth")), "高": _整(pe.get("picHeight")),
                "摘要": pe.get("summary") or "",
                "表情包": _整(pe.get("picType")) == 2000 or "动画表情" in (pe.get("summary") or "")}
    if e.get("pttElement"):
        # 语音也直接给本地文件路径（QQ 收下就落到 nt_data/Ptt/<月>/Ori/<md5>.amr），
        # 比去 0x126d_200 要直链省事：那条路能发出去但服务端回 155（文件查不到）。
        pe = e["pttElement"]
        路 = pe.get("filePath")
        if not isinstance(路, str):
            路 = ""
        return {"类型": "语音", "时长": _整(pe.get("duration")),
                "文件名": pe.get("fileName") or "",
                "md5": (pe.get("md5HexStr") or "").lower(),
                "大小": _整(pe.get("fileSize")),
                "本地": 路, "fileUuid": pe.get("fileUuid") or ""}
    if e.get("videoElement"):
        return {"类型": "视频"}
    if e.get("multiForwardMsgElement"):
        # 合并转发：xmlContent 里 short 属性就有摘要（brief="[聊天记录]"），
        # resId 才是去拉正文的钥匙（SsoRecvLongMsg / forward.fetch）。
        mf = e["multiForwardMsgElement"]
        xml = mf.get("xmlContent") or ""
        摘要 = "[聊天记录]"
        m = re.search(r'brief="([^"]*)"', xml)
        if m and m.group(1):
            摘要 = m.group(1)
        return {"类型": "转发", "摘要": 摘要,
                "resId": mf.get("resId") or "", "文件名": mf.get("fileName") or ""}
    if e.get("fileElement"):
        fe = e["fileElement"]
        return {"类型": "文件", "文件名": fe.get("fileName") or "",
                "大小": _整(fe.get("fileSize"))}
    if e.get("arkElement") or e.get("structMsgElement"):
        return {"类型": "卡片"}
    if e.get("grayTipElement"):
        return None          # 灰条（进群、撤回提示之类），不当消息内容
    return None


def 拼文本(片段):
    """片段 → raw_message（CQ 码形式）。和字节解析那边保持同一套写法。"""
    出 = []
    for p in 片段:
        t = p.get("类型")
        if t == "文本":
            出.append(p.get("文本") or "")
        elif t == "at":
            出.append("[CQ:at,qq=%s]" % (p.get("qq") or p.get("uid") or 0))
        elif t == "表情":
            出.append("[CQ:face,id=%s]" % (p.get("id") or 0))
        elif t == "引用":
            出.append("[CQ:reply,id=%s]" % (p.get("id") or 0))
        elif t == "图片":
            路 = p.get("本地") or ""
            if 路 and os.path.exists(路):
                出.append("[CQ:image,file=%s,url=file://%s]"
                          % (p.get("文件名") or "image.jpg", 路))
            else:
                出.append("[CQ:image,file=%s]" % (p.get("文件名") or "image.jpg"))
        elif t == "转发":
            出.append("[CQ:forward,id=%s]" % (p.get("resId") or ""))
        elif t == "语音":
            # 有本地文件就给 file:// 直链，bot 侧 _fetch_bytes 认它
            路 = p.get("本地") or ""
            名 = p.get("文件名") or ((p.get("md5") or "") + ".amr")
            if 路 and os.path.exists(路):
                出.append("[CQ:record,file=%s,url=file://%s]" % (名, 路))
            else:
                出.append("[CQ:record,file=%s]" % 名)
        elif t == "视频":
            出.append("[CQ:video]")
        elif t == "文件":
            出.append("[CQ:file,name=%s]" % (p.get("文件名") or ""))
        # 转发/卡片不出 CQ，留给上层当"未解析片段"
    return "".join(出)


def 转事件(数据, 自号=0):
    """一条 QQ 消息对象 → OneBot 事件；不是聊天消息返回 None。"""
    if not isinstance(数据, dict):
        return None
    类型 = _整(数据.get("msgType"))
    # msgType：1=系统提示 2=普通 3=？；灰条和系统提示不该当聊天
    子类型 = _整(数据.get("subMsgType"))
    聊天 = _整(数据.get("chatType"))
    if 聊天 not in (私聊, 群聊):
        return None

    片段 = []
    for e in 数据.get("elements") or []:
        p = 解元素(e)
        if p:
            片段.append(p)

    文本 = 拼文本(片段)
    发送者 = _整(数据.get("senderUin"))
    是群 = 聊天 == 群聊
    群号 = _整(数据.get("peerUin")) if 是群 else 0

    if not 文本 and not 片段:
        return None          # 纯灰条/系统，丢掉

    ev = {
        "post_type": "message",
        "message_type": "group" if 是群 else "private",
        "time": _整(数据.get("msgTime")),
        "self_id": 自号 or 0,
        "message_id": _整(数据.get("msgId")),
        "message_seq": _整(数据.get("msgSeq")),
        "raw_message": 文本,
        "message": 文本,
        "sender": {
            "user_id": 发送者,
            "uid": 数据.get("senderUid") or "",
            "nickname": _昵称(数据),
            "card": (数据.get("sendMemberName") or "").strip(),
        },
        "_原始": {"来源": "桥接", "msgType": 类型, "subMsgType": 子类型,
                  "peerUin": 数据.get("peerUin"), "peerName": 数据.get("peerName")},
    }
    if 是群:
        ev["group_id"] = 群号
        ev["user_id"] = 发送者
        if 数据.get("peerName"):
            ev["_原始"]["群名"] = 数据.get("peerName")
    else:
        ev["user_id"] = 发送者
    return ev


def 事件文件():
    """桥接事件的落盘位置（和 载荷层/桥接引导.js 里一致）。"""
    目录 = os.environ.get("QQHOOK_RUNTIME_DIR") or "/run/user/1000/qqprobe"
    return os.path.join(目录, "bridge-events.jsonl")
