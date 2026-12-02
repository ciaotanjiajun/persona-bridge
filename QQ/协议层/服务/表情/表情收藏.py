#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收藏表情（add_favorite_sticker）—— 把图片加进 QQ 的收藏表情。

三步，抄参照物 add-custom-face.ts：

    1. HttpConn.0x6ff_501           拿 highway 会话（sigSession + 服务器）  ← 复用 媒体上传.取高速会话
    2. ImgStore.BDHExpressionRoam   申请上传 token（trpc）
    3. highway POST 0x6FF0087       上传图片字节                          ← 复用 媒体上传._发一帧

跟普通图片上传的差别在：
  · commandId = 9（普通图片是 1003/1004）
  · serviceTicket = BDH token（不是 sigSession）
  · head 顶层 #3 是 emojiIdWrap（{#1: emojiId}）
  · emojiId = "<uin>_0_0_0_<MD5HEX 大写>_0_0"

没抄的部分（先用串行单连接）：并发上传、每块重试、节点历史排序。
真机测过单张小图就够了。
"""

import hashlib

from 编解码 import 消息构造
from 编解码.线格式层 import 线消息
from 服务.规格 import 媒体上传

表情命令号 = 9          # highway 的 commandId（普通图片是 1003/1004）


def _组BDH请求(uin, md5, 字节数):
    """ImgStore.BDHExpressionRoam 的 body（抄参照物 BDHExpressionRoamReq）。"""
    内 = b"".join([
        消息构造._变长(1, 0),                            # field1
        消息构造._变长(2, int(uin)),                    # uin
        消息构造._变长(3, 0),                            # field3
        消息构造._字节(4, md5),                          # md5（16B 二进制）
        消息构造._变长(5, int(字节数)),                  # filesize
        消息构造._变长(7, 2),
        消息构造._变长(8, 0),
        消息构造._变长(9, 1),
        消息构造._字节(13, b"1.0.0"),                    # ver
        消息构造._变长(16, 1),
    ])
    尾 = b"".join([
        消息构造._字节(1, b"".join([
            消息构造._变长(1, 0),
            消息构造._变长(2, 0),
            消息构造._字节(3, b"0"),
        ])),
        消息构造._变长(2, 1),
    ])
    return b"".join([
        消息构造._变长(1, 3),
        消息构造._变长(2, 1),
        消息构造._字节(3, 内),
        消息构造._变长(7, 9),
        消息构造._字节(1001, 尾),
    ])


def _组表情头(uin, 总长, md5, token, emoji_id):
    """highway head（commandId=9）。顶层 #3 是 emojiIdWrap（{#1: emojiId}），
    #4=0、#8=9。serviceTicket 用 BDH token，不是 sigSession。"""
    基 = b"".join([
        消息构造._变长(1, 1),                            # version
        消息构造._字节(2, str(uin).encode()),            # uin（字符串）
        消息构造._字节(3, b"PicUp.DataUp"),              # command
        消息构造._变长(4, 1),                            # seq
        消息构造._变长(5, 0),                            # retryTimes
        消息构造._变长(6, 总长),                         # filesize
        消息构造._变长(7, 16),                           # dataFlag
        消息构造._变长(8, 表情命令号),                   # commandId=9
    ])
    段 = b"".join([
        消息构造._变长(1, 0),                            # serviceId
        消息构造._变长含零(2, 总长),                     # filesize
        消息构造._变长含零(3, 0),                        # dataOffset
        消息构造._变长含零(4, 总长),                     # dataLength
        消息构造._字节(6, token),                        # serviceTicket = BDH token
        消息构造._字节(8, md5),                          # md5
        消息构造._字节(9, md5),                          # fileMd5
    ])
    emojiWrap = 消息构造._字节(1, emoji_id.encode("utf-8"))
    return b"".join([
        消息构造._字节(1, 基),
        消息构造._字节(2, 段),
        消息构造._字节(3, emojiWrap),
        消息构造._变长(4, 0),
        消息构造._变长(8, 9),
    ])


def 收藏(端, 图片路径, 超时=15.0):
    """把本地图片加进 QQ 收藏表情。返回 emojiId（后续能用它引用）。"""
    try:
        数据 = open(图片路径, "rb").read()
    except OSError as e:
        raise RuntimeError("读不到图片：%s" % e)
    if not 数据:
        raise RuntimeError("图片是空的")
    md5 = hashlib.md5(数据).digest()
    uin = 端.账号
    emoji_id = "%s_0_0_0_%s_0_0" % (uin, md5.hex().upper())

    # 1. 取 highway 会话
    会话 = 媒体上传.取高速会话(端, 超时=min(超时, 10.0))
    if not 会话:
        raise RuntimeError("取 highway 会话失败（HttpConn.0x6ff_501 没给 sigSession 或服务器）")

    # 2. BDHExpressionRoam 申请 token
    命令 = "ImgStore.BDHExpressionRoam"
    体 = _组BDH请求(uin, md5, len(数据))
    import time as _t
    起 = _t.time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""
    if not 裸:
        raise RuntimeError("BDHExpressionRoam 无应答")
    根 = 线消息.decode(裸)
    内 = 媒体上传._取子(根, 3)      # body 是 #3 inner
    token = 媒体上传._取字节(内, 8) if 内 is not None else b""
    if not token:
        raise RuntimeError("BDHExpressionRoam 响应里没 token（#3.inner.#8）")

    # 3. highway 上传（一帧搞定 —— 收藏表情都是小图）
    ip, 口 = 会话["服务器"][0]
    头 = _组表情头(uin, len(数据), md5, token, emoji_id)
    帧 = 媒体上传._打包帧(头, 数据)
    状态, _头段, 体段 = 媒体上传._发一帧(ip, 口, uin, 帧, 超时=超时)
    回头, _回体 = 媒体上传._解帧(体段)
    if 回头 is None:
        raise RuntimeError("highway 回包不是帧（%s）%r" % (状态, 体段[:60]))
    根2 = 线消息.decode(回头)
    错误码 = 媒体上传._取数(根2, 3)
    段回 = 媒体上传._取子(根2, 2)
    段码 = 媒体上传._取数(段回, 5) if 段回 is not None else 0
    if 错误码 != 0 or 段码 != 0:
        raise RuntimeError("highway 上传被拒 errorCode=%s segRetCode=%s（%s:%d）"
                           % (错误码, 段码, ip, 口))
    return {"emoji_id": emoji_id, "bytes": len(数据), "md5": md5.hex()}
