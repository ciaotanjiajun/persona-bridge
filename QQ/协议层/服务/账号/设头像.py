#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设 QQ 头像 —— 走 highway HTTP 上传（cmdId=90），不走 OIDB。

流程：
  1. HttpConn.0x6ff_501 拿 highway 会话
  2. highway POST 0x6FF0087 上传图片字节（cmdId=90，跟头像绑定）

跟 收藏表情（表情收藏.py）一样，但 cmdId 不同：
  收藏表情 = 9，普通图 = 1003/1004，头像 = 90，群头像 = 3000
"""

from 编解码.线格式层 import 线消息
import hashlib


def 设头像(端, 图片字节: bytes):
    """把 bytes 传上去当头像。返回 True/False。"""
    if not 图片字节:
        raise ValueError("图片字节是空的")
    # 1. 取 highway 会话（复用 媒体上传.取高速会话，实证通）
    from 服务.规格 import 媒体上传
    会话 = 媒体上传.取高速会话(端, 超时=10.0, 全服务=True)
    if not 会话:
        raise RuntimeError("highway 会话拿不到")
    sig = 会话["sigSession"]
    服务器 = [(ip, 口) for ip, 口, _ in 会话["服务器"]] if 会话["服务器"] and isinstance(会话["服务器"][0], tuple) and len(会话["服务器"][0]) == 3 else 会话["服务器"]
    if not sig or not 服务器:
        raise RuntimeError("highway 会话没 sigSession 或服务器")

    # 2. highway 上传（cmdId=90）。复用 媒体上传._组头 —— 它就是嵌套 ReqDataHighwayHead
    #    （proto-defs/src/highway.ts）：
    #      #1 msgBaseHead  = DataHighwayHead{1 ver,2 uin(str),3 PicUp.DataUp,4 seq,5 retry,6 appId,7 dataFlag=16,8 cmdId}
    #      #2 msgSegHead   = SegHead{1 serviceId,2 filesize,3 dataOffset,4 dataLength,6 serviceTicket=sigSession,8 md5,9 fileMd5}
    #      #3 bytesReqExtendInfo = 扩展（头像空 b""）
    #      #5 msgLoginSigHead = LoginSigHead{1 loginSigType=8,3 appId=1600001604}
    # 之前 设头像 用平铺 {1:cmdId,2:seq,...} 是错的 —— highway 回 errorCode=96。
    # 头像和群头像共用这套 head，只有 cmdId（90/3000）和 #3 扩展（空/GroupAvatarExtra）不同。
    uin = int((端.钩子.登录态 or {}).get("uin") or 端.账号 or 0)
    md5 = hashlib.md5(图片字节).digest()
    head = 媒体上传._组头(uin, 90, len(图片字节), 0, len(图片字节), md5, md5,
                        sig, b"", 序号=0)
    帧 = 媒体上传._打包帧(head, 图片字节)
    ip, 口 = 服务器[0]
    状态, _头段, 体段 = 媒体上传._发一帧(ip, 口, uin, 帧, 超时=15.0)
    回头, _回体 = 媒体上传._解帧(体段)
    if 回头 is None:
        raise RuntimeError(f"highway 回包不是帧：{状态} {体段[:60]!r}")
    根2 = 线消息.decode(回头)
    错误码 = 媒体上传._取数(根2, 3)                  # RespDataHighwayHead.errorCode
    段回 = 媒体上传._取子(根2, 2)                   # RespDataHighwayHead.msgSegHead
    段码 = 媒体上传._取数(段回, 5) if 段回 is not None else 0   # msgSegHead.retCode
    if 错误码 != 0 or 段码 != 0:
        raise RuntimeError(f"highway 拒了 errorCode={错误码} segRetCode={段码} 状态={状态!r}")
    return True
