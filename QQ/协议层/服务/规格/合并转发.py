#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并转发（长消息）—— 发出去那一条。

QQ 的合并转发分两步，和「发图片」一样是两段式：

    ① 把每个节点编成 PushMsgBody，整体 gzip，走
       trpc.group.long_msg_interface.MsgService.SsoSendLongMsg 上传，
       服务端回一个 **resId**（聊天记录在服务器上的取件号）。
    ② 再发一条普通消息，消息体里塞一个 **LightApp 元素**
       （app = com.tencent.multimsg，data = 0x01 + zlib(JSON)），
       客户端看到就拿 meta.detail.resid 去取①那份内容展开。

字段号全部取自参照物：
    proto-defs/longmsg.ts   SendLongMsgReq{2 info, 15 settings}
                            info{1 type, 2 {2 uid}, 3 groupUin, 4 payload}
                            LongMsgResult{2 action[]} action{1 命令, 2 {1 msgBody[]}}
                            SendLongMsgResp{2 {3 resId}}
    proto-defs/message.ts   PushMsgBody{1 responseHead, 2 contentHead, 3 body}
                            ResponseHead{1 fromUin, 2 fromUid, 6 toUid, 7 {6 friendName}}
                            ContentHead{1 msgType, 2 subType, 4 msgId, 5 sequence, 6 timestamp}
                            MessageBody{1 richText} · RichText{2 elems}
    proto-defs/element.ts   Elem{1 text, 51 lightApp} · TextElem{1 str} · LightAppElem{1 data}

踩过 / 记住：
  · **RichText.elems 是 repeated，每个元素各自一个 #2**（拼成一个就会串味）。
  · payload 用 **gzip**（不是 zlib），LightApp 的 data 才是 **0x01 + zlib**。
  · 节点里的 msgType=9 / subType=4 是「转发节点」的固定值，别填 1。
"""

import gzip
import os
import random
import time
import uuid
import zlib

from 编解码 import 消息构造 as _造

发送长消息命令 = "trpc.group.long_msg_interface.MsgService.SsoSendLongMsg"


def _随机号():
    return random.getrandbits(31)


def 文本元素(文本):
    """Elem{ text{ str } } —— 转发节点里的一个文本段。"""
    return _造._字节(1, _造._字节(1, str(文本).encode("utf-8")))


def 表情元素(号):
    """Elem{ face{ 1: id } } —— QQ 小黄脸。"""
    return _造._字节(2, _造._变长(1, int(号)))


def 上传图片元素(端, 路, 群号=0, 对方uid=""):
    """把本地图片传上去，返回一个能塞进转发节点的 Elem。

    和普通发图同一条链路：0x11c4_100(群)/0x11c5_100(私聊) 申请 → 没命中就 highway
    传字节 → 组 commonElem(serviceType 48)。转发节点里图片就是这个 elem，不用另编。
    """
    from 服务.规格 import 媒体上传 as _媒
    信息 = _媒.看图(路)
    码, _树, 正文 = _媒.请求上传(端, 信息, 群号=群号, 对方uid=对方uid,
                                秒传=True, 种类="图片")
    if 码 is None:
        raise RuntimeError("图片申请上传没等到应答：%s" % os.path.basename(路))
    if 码 != 0:
        raise RuntimeError("图片申请上传被拒（业务码 %s）：%s" % (码, os.path.basename(路)))
    解析 = _媒.解析上传回包(正文) or {}
    if not 解析.get("秒传命中"):
        _媒.传字节(端, 信息, 解析, 群号=群号, 种类="图片")
    return _媒.组图片元素(正文, 群号, 种类="图片")


def 节点体(昵称, uin, 元素们, 自己uid, uid="", 时间=None):
    """一个转发节点 → PushMsgBody 字节。元素们是若干**已编好的 Elem**。"""
    时间 = int(时间 or time.time())
    名 = (昵称 or str(uin or "")).strip() or str(uin or "")
    头 = _造._变长(1, int(uin or 0))
    if uid:
        头 += _造._字节(2, str(uid).encode("utf-8"))
    if 自己uid:
        头 += _造._字节(6, str(自己uid).encode("utf-8"))
    头 += _造._字节(7, _造._字节(6, 名.encode("utf-8")))
    内容头 = b"".join([
        _造._变长(1, 9),                 # msgType 9 = 转发节点
        _造._变长(2, 4),                 # subType 4
        _造._变长(4, _随机号()),          # msgId
        _造._变长(5, _随机号() % 9000000 + 1000000),
        _造._变长(6, 时间),
    ])
    if not 元素们:
        raise ValueError("节点里一个元素都没有")
    # RichText.elems 是 repeated：每个 Elem 各自一个 #2（拼一起会串味，老账）
    消息体 = _造._字节(1, b"".join(_造._字节(2, e) for e in 元素们))
    return _造._字节(1, 头) + _造._字节(2, 内容头) + _造._字节(3, 消息体)


def 上传长消息(端, 节点们, 群号=None, 对方uid=None):
    """① 上传节点，回 resId。节点们是已经编好的 PushMsgBody 字节列表。"""
    if not 节点们:
        raise ValueError("一个节点都没有")
    载荷 = _造._字节(2, _造._字节(1, b"MultiMsg")
                    + _造._字节(2, b"".join(_造._字节(1, n) for n in 节点们)))
    自己uid = 端.编解码.取uid(int(端.账号)) or "" if str(端.账号).isdigit() else ""
    if 群号:
        info = b"".join([_造._变长(1, 3),
                         _造._字节(2, _造._字节(2, str(自己uid).encode("utf-8"))),
                         _造._变长(3, int(群号)),
                         _造._字节(4, gzip.compress(载荷))])
    else:
        if not 对方uid:
            raise ValueError("私聊转发缺对方 uid")
        info = b"".join([_造._变长(1, 1),
                         _造._字节(2, _造._字节(2, str(对方uid).encode("utf-8"))),
                         _造._字节(4, gzip.compress(载荷))])
    体 = b"".join([
        _造._字节(2, info),
        _造._字节(15, b"".join([_造._变长(1, 4), _造._变长(2, 1),
                                _造._变长(3, 7), _造._变长(4, 0)])),
    ])
    起 = time.time()
    端.钩子.发包(发送长消息命令, 体, 想要回包=False)
    应答 = 端._等应答(发送长消息命令, 15.0, 起=起)
    if not 应答:
        raise RuntimeError("SsoSendLongMsg 无应答")
    裸 = 应答[1] if isinstance(应答, tuple) else 应答
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    根 = 线消息.decode(裸 or b"")
    res = None
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 2 and f.类型 == WireType_LengthDelimited:
            res = 线消息.decode(f.字节 or b"")
    if res is None:
        raise RuntimeError("SsoSendLongMsg 回包解析失败（%d 字节）" % len(裸 or b""))
    for f in res.全部字段:
        if f.字段号 == 3 and f.类型 == WireType_LengthDelimited and f.字节:
            return f.字节.decode("utf-8", "replace")
    raise RuntimeError("SsoSendLongMsg 没给 resId")


def _xml转义(值):
    """XML 里必须转义的五个字符 + 制表/换行。emoji 不用管，原样过。"""
    文 = str(值)
    for 原, 替 in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"),
                   ('"', "&quot;"), ("'", "&apos;"),
                   ("\t", "&#x9;"), ("\n", "&#xA;"), ("\r", "&#xD;")):
        文 = 文.replace(原, 替)
    return 文


def 转发元素(resId, 条数, 预览们, 来源="聊天记录", 摘要=None, 提示="[聊天记录]"):
    """② 外层那条消息里的卡片 —— **richMsg serviceID=35**，不是 LightApp。

    2026-11-22 修正：参照物 element-builder.ts 里写得很清楚——
        「Flat outer forwards use serviceID=35 RichMsg. Nested previews keep
          LightApp because their forwardUuid must match a piggyback actionCommand」
    也就是说**平铺合转发要用 richMsg(XML)**。以前用 LightApp，服务端会自己
    重新生成一份 XML（我们实测收到的就是 #12 richMsg），预览行是它拼的 ——
    所以我们在 news 里写的 emoji 到不了卡片上（用户看到的「emoji 不显示」）。
    现在自己拼 XML，卡片预览行就是我们的原文，emoji 原样保留。
    """
    命名 = str(uuid.uuid4())
    源 = _xml转义(来源 or "聊天记录")
    摘 = _xml转义(摘要 or "查看%d条转发消息" % int(条数))
    条们 = "".join('<title color="#777777" size="26">%s</title>' % _xml转义(x)
                  for x in (预览们 or []))
    xml = ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?> "
           '<msg serviceID="35" templateID="1" action="viewMultiMsg"'
           ' brief="%s" m_fileName="%s" m_resid="%s" tSum="%d" flag="3">'
           '<item layout="1">'
           '<title color="#000000" size="34">%s</title>%s'
           '<hr></hr><summary color="#808080">%s</summary>'
           '</item>'
           '<source name="%s"></source></msg>'
           % (_xml转义(提示), _xml转义(命名), _xml转义(resId), int(条数), 源, 条们, 摘, 源))
    数据 = b"\x01" + zlib.compress(xml.encode("utf-8"))
    return _造._字节(12, b"".join([                     # Elem{ richMsg{...} }
        _造._字节(1, 数据),                            # template1（0x01 + zlib）
        _造._变长(2, 35),                              # serviceId = 35
    ]))
