#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转发类接口 —— 目前就一个：send_forward_msg（发合并转发）。

为什么单独一个文件：合并转发是「两段式」（先上传拿 resId，再发一张卡片），
和普通发消息不是一条路，塞进 接口/查询.py 会让人误以为它只是查东西。

OneBot v11 的入参形状（两种写法都认）：

    {"group_id": 123, "messages": [
        {"type": "node", "data": {"user_id": 10001, "nickname": "小明",
                                  "content": [{"type": "text", "data": {"text": "你好"}}]}},
        {"type": "node", "data": {"name": "小红", "uin": "10002",
                                  "content": "纯文本也认"}}
    ]}

目前节点内容**只支持文本段**（`image`/`face` 这些还没接 —— 转发里塞图片要
在 long-msg 那条链路上另走一遍上传，见参照物 forward.ts 的 forwardFake 分支）。
遇到非文本段会如实告诉调用方「跳过了几段」，不假装成功。
"""

import os
import time

from .注册 import 动作

from 服务.规格 import 合并转发


def _节点元素(端, 内容, 群号=0, 对方uid=""):
    """把一个节点的 content 编成 Elem 列表，顺便数一下跳过了几段。

    文本 → Elem{text}；图片 → 先走图片上传（和普通发图同一条链路）再组 elem。
    表情/语音/文件这些暂不支持，会计进「跳过的段」如实告诉调用方。
    """
    段们, 丢, 预览 = [], 0, []
    if isinstance(内容, str):
        return ([合并转发.文本元素(内容)] if 内容 else []), 0, ([内容] if 内容 else [])
    for 段 in (内容 or []):
        if isinstance(段, str):
            段们.append(合并转发.文本元素(段))
            预览.append(段)
            continue
        if not isinstance(段, dict):
            丢 += 1
            continue
        类 = 段.get("type")
        数据 = 段.get("data") or {}
        if 类 == "text":
            文 = str(数据.get("text") or "")
            if 文:
                段们.append(合并转发.文本元素(文))
                预览.append(文)
        elif 类 == "image":
            路 = str(数据.get("file") or 数据.get("path") or "")
            if 路.startswith("file://"):
                路 = 路[7:]
            if not 路 or not os.path.isfile(路):
                丢 += 1
                continue
            段们.append(合并转发.上传图片元素(端, 路, 群号=群号, 对方uid=对方uid))
            预览.append("[图片]")
        elif 类 == "face":
            # QQ 小黄脸：Elem{ face{ 1: id } }。QQ 自己的转发预览里会显示成
            # 「赞」这类文字；我们没表情名表，预览先写 [表情]（点开卡片照样是那个脸）。
            号 = int(数据.get("id") or 0)
            if 号 <= 0:
                丢 += 1
                continue
            段们.append(合并转发.表情元素(号))
            预览.append("[表情]")
        else:
            丢 += 1
    return 段们, 丢, 预览


def _拆节点(端, 消息们):
    """把入参摊成 [(uin, 昵称, content)]。content 原样留着，等知道群号/对方 uid
    之后才元素化（图片上传要用到那个场景）。"""
    自己 = int(端.账号) if str(端.账号).isdigit() else 0
    出 = []
    for 条 in (消息们 or []):
        if not isinstance(条, dict):
            continue
        数据 = 条.get("data") if 条.get("type") in (None, "node") else None
        if 数据 is None:
            数据 = 条
        uin = int(数据.get("user_id") or 数据.get("uin") or 自己 or 0)
        昵称 = str(数据.get("nickname") or 数据.get("name") or uin)
        内容 = 数据.get("content") if "content" in 数据 else 数据.get("message")
        出.append((uin, 昵称, 内容))
    return 出


@动作("send_forward_msg")
def 发合并转发(端, params):
    """发一条合并转发（聊天记录卡片）。group_id 或 user_id 二选一。"""
    from 编解码 import 消息构造 as _造

    群号 = int(params.get("group_id") or 0)
    用户号 = int(params.get("user_id") or 0)
    if not (群号 or 用户号):
        raise NotImplementedError("缺 group_id 或 user_id")
    节点们 = _拆节点(端, params.get("messages") or params.get("nodes") or [])
    if not 节点们:
        raise NotImplementedError("缺 messages（要 [{type:node,data:{...}}]）")
    自己uid = 端.编解码.取uid(int(端.账号)) or "" if str(端.账号).isdigit() else ""
    对方uid = ""
    if 用户号:
        对方uid = 端.编解码.取uid(用户号) or ""
        if not 对方uid:
            raise NotImplementedError("不知道 user_id=%s 的 uid（先让 TA 发条消息）" % 用户号)

    体们, 预览们, 丢 = [], [], 0
    try:
        for uin, 昵称, 内容 in 节点们:
            元素们, 本丢, 本预览 = _节点元素(端, 内容, 群号=群号, 对方uid=对方uid)
            丢 += 本丢
            体们.append(合并转发.节点体(昵称, uin, 元素们, 自己uid,
                                   时间=params.get("time")))
            预览们.append("%s: %s" % (昵称, "".join(本预览)[:60] or "[空]"))
    except (RuntimeError, ValueError) as e:
        return {"status": "failed", "retcode": 1500,
                "message": "编转发节点失败：%s" % e, "data": None}
    try:
        resId = 合并转发.上传长消息(端, 体们, 群号=群号 or None, 对方uid=对方uid or None)
    except (RuntimeError, ValueError) as e:
        return {"status": "failed", "retcode": 1500,
                "message": "上传聊天记录失败：%s" % e, "data": None}

    # 预览就用**节点里真实的文本**（2026-11-22 修：以前拿 isinstance(content,str)
    # 判断，而 OneBot 的 content 是「段列表」，纯文本节点也被当成图片，
    # 卡片外面就显示成「图片、图片」——用户一眼看出来的那个 bug）。
    元素 = 合并转发.转发元素(resId, len(节点们), 预览们)
    请求 = _造.构造请求多段([元素], 群号=群号 or None, 用户号=用户号 or None,
                        对方uid=对方uid)
    起 = time.time()
    端.钩子.发包(_造.命令名, 请求, 想要回包=False)
    应答 = 端._等应答(_造.命令名, 12.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "聊天记录卡片发出去了但没等到回包", "data": {"res_id": resId}}
    回执 = _造.解发送回包(应答[1] if isinstance(应答, tuple) else 应答)
    if 回执.get("result"):
        return {"status": "failed", "retcode": int(回执["result"]),
                "message": "卡片被拒（result=%d）%s" % (回执["result"], 回执.get("errMsg")),
                "data": {"res_id": resId}}
    序号 = int(回执.get("群序号") or 回执.get("私聊序号") or 0)
    提示 = "" if not 丢 else "（跳过 %d 段暂不支持的类型：表情/语音/文件）" % 丢
    return {"status": "ok", "retcode": 0,
            "message": "已发合并转发 %d 条%s" % (len(节点们), 提示),
            "data": {"res_id": resId, "message_id": 序号, "message_seq": 序号,
                     "节点数": len(节点们), "跳过的段": 丢}}


# ------------------------------------------------------------------ LightApp 卡片
# 真缺口：能**收**小程序/Ark/分享卡片（消息解析.py:409 认 Elem{51: LightApp{1: data}}），
# 但**发不出去**（消息构造.py 之前只造文本/图片/表情）。
#
# 对照 NotRainMeow v0.10.0 的 element-builder.ts:makeJsonElem 与 makeDeflatedPayload：
#     lightApp.data = b"\x01" + deflate(JSON)
# 我们解析端 `_zlib.decompress(裸[1:])` 也是这个形状（裸[0]==0x01），完全对称。
#
# 这条能力补上后，她能发小程序分享、图文分享卡片、JSON 卡片，但**Ark 的具体
# meta 结构是各业务自己的**（QQ 音乐 / 小程序 / 分享 url 各不一样），我们不做
# schema 校验 —— 给什么 JSON 就压什么发出去，发不出去服务端会拒、我们如实回。


@动作("send_json_card")
def 发LightApp卡片(端, params):
    """发 LightApp 卡片（小程序 / 结构化分享卡）—— **不冒充 NapCat 的 send_ark_share**。

    这条走 MessageSvc.PbSendMsg + Elem{51: LightApp{1: data}}，data = 0x01 + zlib(JSON)。
    能发**结构化分享卡**（QQ 音乐、小程序等），但 **meta 必须是业务真实 schema**，
    不然对方显示「发送者版本过低，无法展示内容」（2026-11-27 78 物业实测）。
    所以只推荐在**已知 meta 真实结构**时用（比如从别人那里原样复制一份）。

    想发**图文 URL 分享卡**走 send_tuwen_ark（0xdc2_34，专用封包）；
    想拿**推荐联系人/群的 Ark JSON** 走 send_ark_share（0x8b7_5 / 0x12b6_0）。
    """
    from 编解码 import 消息构造 as _造

    群号 = int(params.get("group_id") or 0)
    用户号 = int(params.get("user_id") or 0)
    if not (群号 or 用户号):
        raise NotImplementedError("缺 group_id 或 user_id")
    载荷 = params.get("json") or params.get("data") or params.get("content")
    if not 载荷:
        raise NotImplementedError("缺 json（卡片的 LightApp JSON 载荷）")
    对方uid = ""
    if 用户号:
        对方uid = 端.编解码.取uid(用户号) or ""
        if not 对方uid:
            return {"status": "failed", "retcode": 1404,
                    "message": "还不知道 user_id=%s 的 uid（先让 TA 发条消息）" % 用户号,
                    "data": None}

    try:
        元素 = _造.卡片元素(载荷)
    except (TypeError, ValueError) as e:
        return {"status": "failed", "retcode": 1400,
                "message": "json 编不出来：%s" % e, "data": None}

    请求 = _造.构造请求多段([元素], 群号=群号 or None, 用户号=用户号 or None,
                        对方uid=对方uid)
    起 = time.time()
    端.钩子.发包(_造.命令名, 请求, 想要回包=False)
    应答 = 端._等应答(_造.命令名, 12.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "卡片发出去了但没等到回包", "data": None}
    回执 = _造.解发送回包(应答[1] if isinstance(应答, tuple) else 应答)
    if 回执.get("result"):
        return {"status": "failed", "retcode": int(回执["result"]),
                "message": "卡片被拒（result=%d）%s" % (回执["result"], 回执.get("errMsg")),
                "data": None}
    序号 = int(回执.get("群序号") or 回执.get("私聊序号") or 0)
    return {"status": "ok", "retcode": 0,
            "message": "已发 LightApp 卡片",
            "data": {"message_id": 序号, "message_seq": 序号}}


# ------------------------------------------------------------------ 图文 Ark 卡片
# NapCat 的 send_tuwen_ark —— 发图文 URL 分享卡（不是 LightApp）。
# 走 OidbSvcTrpcTcp.0xdc2_34 专用封包，字段号来自
# proto-defs/oidb-actions/contact-ark.ts（RE 自 QQ Android 9.3.25 抓包）。
#
#   appInfo #1 {
#     appId #1 = 100446242,
#     field2 #2 = 1, field3 #3 = 0, field5 #5 { field1 #1 = 1 },
#     targetId #11 = <群号/用户号>,
#     content #12 { flag #1 = 1, title #10, desc #11, summary #12,
#                    jumpUrl #13, previewUrl #14 }
#   }
#   meta #2 { peerType #1 = 0|1, targetId #2 = <同上> }
#
# 回包：results #1[]{ errorCode #4, errorMessage #5 }，任一 errorCode 非 0 即失败。


def _图文ark封包(目标, 私聊, 标题, 描述, 摘要, 跳转, 预览):
    from 编解码 import 消息构造 as _造
    内容 = b"".join([
        _造._变长(1, 1),
        _造._字节(10, str(标题).encode("utf-8")),
        _造._字节(11, str(描述).encode("utf-8")),
        _造._字节(12, str(摘要).encode("utf-8")),
        _造._字节(13, str(跳转).encode("utf-8")),
        _造._字节(14, str(预览).encode("utf-8")),
    ])
    卡 = b"".join([
        _造._变长(1, 100446242),       # appId（图文 Ark 固定）
        _造._变长(2, 1),
        _造._变长(3, 0),
        _造._字节(5, _造._变长(1, 1)),
        _造._变长(11, int(目标)),
        _造._字节(12, 内容),
    ])
    元 = b"".join([
        _造._字节(1, 卡),
        _造._字节(2, _造._变长(1, 0 if 私聊 else 1)
                 + _造._变长(2, int(目标))),
    ])
    return _造.构造Oidb(3522, 34, 元)   # 0xdc2 = 3522


@动作("send_tuwen_ark")
def 发图文ark(端, params):
    """发图文 URL 分享卡片 —— OidbSvcTrpcTcp.0xdc2_34（NapCat 同款）。

    入参：group_id 或 user_id · title · desc · summary（默认 [分享]）
          · jump_url · preview_url（默认 QQ 通用缩略图）
    """
    群号 = int(params.get("group_id") or 0)
    用户号 = int(params.get("user_id") or 0)
    if not (群号 or 用户号):
        raise NotImplementedError("缺 group_id 或 user_id")
    标题 = params.get("title") or ""
    if not 标题:
        raise NotImplementedError("缺 title")
    跳转 = params.get("jump_url") or ""
    if not 跳转:
        raise NotImplementedError("缺 jump_url")
    描述 = params.get("desc") or ""
    摘要 = params.get("summary") or "[分享]"
    预览 = params.get("preview_url") or (
        "https://tangram-1251316161.file.myqcloud.com/files/20210721/"
        "e50a8e37e08f29bf1ffc7466e1950690.png")

    目标 = 群号 or 用户号
    私聊 = bool(用户号)
    命令, 外壳 = _图文ark封包(目标, 私聊, 标题, 描述, 摘要, 跳转, 预览)
    起 = time.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 12.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "0xdc2_34 无应答", "data": None}
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    裸 = 应答[1] if isinstance(应答, tuple) else 应答
    根 = 线消息.decode(裸 or b"")
    业务码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            业务码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    if 业务码:
        return {"status": "failed", "retcode": int(业务码),
                "message": "0xdc2_34 被拒（服务端业务码=%s）" % 业务码, "data": None}
    结果树 = 线消息.decode(正文)
    错 = []
    for f in (结果树.全部字段 if 结果树 is not None else []):
        if f.字段号 == 1 and f.类型 == WireType_LengthDelimited:
            条 = 线消息.decode(f.字节 or b"")
            码, 文 = 0, ""
            for g in (条.全部字段 if 条 is not None else []):
                if g.字段号 == 4 and g.类型 != WireType_LengthDelimited:
                    码 = g.整数
                elif g.字段号 == 5 and g.类型 == WireType_LengthDelimited:
                    文 = (g.字节 or b"").decode("utf-8", "replace")
            if 码:
                错.append({"errorCode": 码, "errorMessage": 文})
    if 错:
        return {"status": "failed", "retcode": 1500,
                "message": "图文卡片被拒：%s" % 错, "data": {"results": 错}}
    return {"status": "ok", "retcode": 0,
            "message": "已发图文 ark 卡片", "data": None}


# ------------------------------------------------------------------ 推荐联系人 Ark
# NapCat 的 send_ark_share —— 不是发卡片，是**返回**服务端生成的推荐联系人/群
# Ark JSON 字符串。返回的是 payload，调用方拿到之后可以再用 send_json_card 发。
#
#   群：0x8b7_5  {1: reqType=1, 2: groupCode, 5: flag=1}  → 回 {5: arkJson}
#   好友：0x12b6_0  {1: uin, 2: phone, 3: jump_url}        → 回 {1: ark}


@动作("send_ark_share", "send_group_ark_share", "share_group_ex")
def 取ark推荐卡(端, params):
    """生成推荐联系人/群的 Ark 卡片 JSON —— **不发消息**，只返回 payload。

    NapCat 的 send_ark_share 语义就是这个：服务端造好 JSON 字符串给你，
    你自己决定要不要再用 send_json_card 发出去。

    入参：group_id（群卡）或 user_id（好友卡）· phone_number / jump_url（可选）
    """
    群号 = int(params.get("group_id") or 0)
    用户号 = int(params.get("user_id") or 0)
    if not (群号 or 用户号):
        raise NotImplementedError("缺 group_id 或 user_id")
    from 编解码 import 消息构造 as _造
    if 群号:
        # 0x8b7_5 GetGroupRecommendArk { 1: reqType=1, 2: groupCode, 5: flag=1 }
        体 = b"".join([
            _造._变长(1, 1),
            _造._变长(2, 群号),
            _造._变长(5, 1),
        ])
        命令, 外壳 = _造.构造Oidb(2231, 5, 体)   # 0x8b7 = 2231
        目标字段 = 5
    else:
        # 0x12b6_0 GetBuddyRecommendArk { 1: uin, 2: phone, 3: jump_url }
        体 = b"".join([
            _造._变长(1, 用户号),
            _造._字节(2, str(params.get("phone_number") or "").encode("utf-8")),
            _造._字节(3, str(params.get("jump_url") or "").encode("utf-8")),
        ])
        命令, 外壳 = _造.构造Oidb(4790, 0, 体)   # 0x12b6 = 4790
        目标字段 = 1
    起 = time.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 12.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "%s 无应答" % 命令, "data": None}
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    裸 = 应答[1] if isinstance(应答, tuple) else 应答
    根 = 线消息.decode(裸 or b"")
    业务码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            业务码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    if 业务码:
        return {"status": "failed", "retcode": int(业务码),
                "message": "取 ark 被拒（服务端业务码=%s）" % 业务码, "data": None}
    内 = 线消息.decode(正文)
    JSON串 = ""
    for f in (内.全部字段 if 内 is not None else []):
        if f.字段号 == 目标字段 and f.类型 == WireType_LengthDelimited:
            JSON串 = (f.字节 or b"").decode("utf-8", "replace")
            break
    return {"status": "ok", "retcode": 0,
            "message": "已生成 ark payload（不发送）",
            "data": {"arkMsg": JSON串}}
