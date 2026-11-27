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

from 服务 import 合并转发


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


@动作("send_ark_share", "send_tuwen_ark", "send_group_ark_share")
def 发卡片(端, params):
    """发 LightApp 卡片（小程序 / 分享卡片 / 图文卡片）。

    入参（OneBot v11 的 NapCat 同款形状）：
      · group_id 或 user_id（发到哪）
      · json（dict 或字符串，卡片的 LightApp JSON 载荷）

    实现：调 消息构造.卡片元素 把 JSON 压成 Elem{51: LightApp{1: data}}，
    再走 构造请求多段 + MessageSvc.PbSendMsg（和发文本/图片同一条路）。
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
            "message": "已发卡片",
            "data": {"message_id": 序号, "message_seq": 序号}}
