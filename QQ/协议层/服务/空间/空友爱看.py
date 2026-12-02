#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""空友爱看（公开空间推荐）—— 走 web trpc，不是 OIDB。

POST https://h5.qzone.qq.com/http2rpc/gotrpc/v1/{service}/{method}?g_tk=<bkn>
x-oidb 头 = {"uint32_command": "0x9a38", "uint32_service_type": "0"}
body = JSON（不是 protobuf）
"""

import urllib.request, json as _json
from 服务.账号 import 网页凭据


def _请求(端, service, method, oidb, params):
    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 qzone p_skey")
    头 = 网页凭据.请求头(凭据)
    头["Content-Type"] = "application/json"
    头["Referer"] = "https://h5.qzone.qq.com/pc-qzone/index.html"
    头["x-web-qua"] = "V1_HT5_QZ_9.9.32_001_IDC_B"
    命令, 子 = oidb.split("_")
    头["x-oidb"] = _json.dumps({
        "uint32_command": 命令,
        "uint32_service_type": 子,
    })
    url = f"https://h5.qzone.qq.com/http2rpc/gotrpc/v1/{service}/{method}?g_tk={凭据['bkn']}"
    body = _json.dumps(params).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers=头)
    with urllib.request.urlopen(req, timeout=15) as r:
        j = _json.loads(r.read())
    if j.get("retcode") != 0:
        raise RuntimeError(f"qzone-public 失败: {j.get('message')}")
    return j.get("data") or {}


def 拉推荐(端, 参数):
    """拉空友爱看推荐流。"""
    我 = str(getattr(端, "uin", 0) or 0)
    refresh_id = 参数.get("refresh_id") or f"{我}_{int(__import__('time').time()*1000)}"
    参 = {"refresh_id": refresh_id}
    if 参数.get("cursor"):
        参["attach_info"] = 参数["cursor"]
    return _请求(端, "trpc.qzone.feeds_reader.FeedsReader",
                  "GetPublicRecomFeeds", "0x9a38_0", 参)


def 点赞(端, 参数):
    """点赞/取消赞推荐动态。"""
    参 = {
        "feed": 参数.get("feed"),
        "enable": bool(参数.get("enable", True)),
    }
    return _请求(端, "trpc.qzone.interaction_writer.InteractionWriter",
                  "SetFeedLike", "0x9a3b_1", 参)


def 评论(端, 参数):
    """评论推荐动态。"""
    参 = {
        "feed": 参数.get("feed"),
        "content": 参数.get("content") or "",
    }
    return _请求(端, "trpc.qzone.interaction_writer.InteractionWriter",
                  "CommentFeed", "0x9a3b_2", 参)
