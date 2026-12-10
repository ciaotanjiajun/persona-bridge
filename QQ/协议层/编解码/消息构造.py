#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""消息构造 —— OneBot 动作 → MessageSvc.PbSendMsg 请求体

字段号来源：SnowLuma 的 index.mjs（TS 编译产物，注释与 protobuf 编解码代码都在），
从 __write_SendMessageRequest__SendRichText / __write_RoutingHead 等编码函数里抠出来的。
只取结构，代码自己写（我们自己有 线格式层，不依赖它的实现）。

    SendMessageRequest  routingHead=1 contentHead=2 messageBody=3
                        clientSequence=4 random=5 syncCookie=6 via=7 dataStatist=8
                        ctrl=9 multiSendSeq=10
    RoutingHead         c2c=1 grp=2 grpTmp=3 trans0x211=4
    RoutingC2C          uin=1 uid=2
    RoutingGroup        groupCode=1
    SendContentHead     type=1 subType=2 c2cCmd=3
    MessageBody         richText=1 msgContent=2
    RichText            elems=1 notOnlineFile=2 ptt=3
    Elem                text=1 face=2 onlineImage=3 … commonElem=15
    TextElem            str=1 link=2 …
    MessageControl      msgFlag=1

零值一律不写（与 SnowLuma 编码器的 `!= null && !== 0` 行为一致）。
"""

import os
import random as _random
import time

from .线格式层 import (WireType_LengthDelimited, WireType_Varint,
                       编变长整数, 编字段键)

# 私聊的 c2cCmd（SnowLuma: contentHead.c2cCmd = 11）
_C2C_CMD = 11


def _键(号, 类型):
    出 = bytearray()
    编字段键(号, 类型, 出)
    return bytes(出)


def _变长(号, 值):
    if not 值:
        return b""
    出 = bytearray(_键(号, WireType_Varint))
    编变长整数(int(值) & 0xFFFFFFFFFFFFFFFF, 出)
    return bytes(出)


def _变长含零(号, 值):
    """写一个**允许为 0** 的 varint 字段。

    `_变长` 为了贴近 protobuf 惯例，值 0 时整条都不写；绝大多数字段这样没问题，
    但有些字段"0"本身就是有意义的指令（关全员禁言就是 state=0）。
    用了 `_变长` 就会变成"没这项改动"，服务端回 ok 但什么都没发生 —— 踩过。
    """
    出 = bytearray(_键(号, WireType_Varint))
    编变长整数(int(值) & 0xFFFFFFFFFFFFFFFF, 出)
    return bytes(出)


def _字节(号, 数据):
    if not 数据:
        return b""
    出 = bytearray(_键(号, WireType_LengthDelimited))
    编变长整数(len(数据), 出)
    return bytes(出) + bytes(数据)


def _文本含空(号, 文本):
    """写一个**允许为空串**的 length-delimited 字段（tag + 长度 0）。

    和 `_变长含零` 一对：清空群名片 / 清空头衔这类"用空值表示清除"的操作，
    用 `_字节` 会把整条字段吞掉，服务端就回 1007（参数错误）。
    """
    原 = 文本 if isinstance(文本, bytes) else str(文本).encode("utf-8")
    出 = bytearray(_键(号, WireType_LengthDelimited))
    编变长整数(len(原), 出)
    return bytes(出) + 原


def _文本项(文本):
    """Elem{ text: TextElem{ str: 文本 } }"""
    return _字节(1, _字节(1, 文本.encode("utf-8")))


def 构造请求(文本, *, 群号=None, 用户号=None, 对方uid="", 随机=None, 客户端序号=None, 时间戳=None):
    """返回 MessageSvc.PbSendMsg 的请求体。群号给了就是群消息，否则按私聊。"""
    if not 文本:
        raise ValueError("文本为空")
    随机 = 随机 if 随机 is not None else _random.getrandbits(31)
    客户端序号 = 客户端序号 if 客户端序号 is not None else _random.getrandbits(31)
    时间戳 = 时间戳 if 时间戳 is not None else int(time.time())

    # 元素列表（repeated Elem，每个单独一个 #1）
    元素 = _文本项(文本)
    # RichText.elems 的字段号是 **2**（不是 1）！
    # 之前写成 1，QQ 把 elems 当未知字段 → 消息体里没有元素 →
    # 客户端显示「该消息类型暂不支持查看」。这条是从 proto-defs 的
    # `elems?: pb_repeated<2, Elem>` 核对出来的。
    富文本 = _字节(2, 元素)           # RichText{ elems = 2 }
    # 再包一层 MessageBody：richText 是它的 **field 1**。
    # 之前直接把 RichText 塞进 messageBody(3)，少包了这一层 ——
    # 服务端照收(result=0)，但客户端解不出元素，显示「该消息类型暂不支持查看」。
    消息体 = _字节(1, 富文本)         # MessageBody{ richText = 1 }

    if 群号:
        路由 = _字节(2, _变长(1, int(群号)))          # RoutingHead.grp -> RoutingGroup{groupCode}
        内容头 = _变长(1, 1)                          # type=1
    else:
        # RoutingC2C = { 1 uin, 2 uid } —— **uid 不能缺**。
        # 只给 uin 时纯文本还能发，但带 commonElem 的消息服务端会把元素丢掉
        # （2026-11-20 对照 SnowLuma 的 PbSendMsg 抓到的差异）。
        路由 = _字节(1, _变长(1, int(用户号 or 0))
                     + (_字节(2, str(对方uid).encode()) if 对方uid else b""))
        内容头 = _变长(1, 1) + _变长(3, _C2C_CMD)     # type=1, c2cCmd=11

    return b"".join([
        _字节(1, 路由),
        _字节(2, 内容头),
        _字节(3, 消息体),
        _变长(4, 客户端序号),
        _变长(5, 随机),
        # ctrl 的字段号是 **12**（权威定义 SendMessageRequest.ctrl = pb<12, MessageControl>）。
        # 之前写成 9，那是 dataStatist(uint32)，等于把一段 message 塞进 int 字段 →
        # QQ 客户端解不出内容，显示「该消息类型暂不支持查看」。
        _字节(12, _变长(1, 时间戳)),                  # ctrl{ msgFlag }
    ])


def 构造请求多段(元素们, *, 群号=None, 用户号=None, 对方uid="", 随机=None,
                 客户端序号=None, 时间戳=None):
    """和 构造请求 一样，只是元素列表由调用方给（文本段 + 图片段混着来）。

    `元素们` 是若干个**已经编好的 Elem 字节**，直接拼进 RichText.elems。
    """
    if not 元素们:
        raise ValueError("一个元素都没有")
    随机 = 随机 if 随机 is not None else _random.getrandbits(31)
    客户端序号 = 客户端序号 if 客户端序号 is not None else _random.getrandbits(31)
    时间戳 = 时间戳 if 时间戳 is not None else int(time.time())

    # **RichText.elems 是 repeated，每个元素要各自一个 #2**。
    # 以前写成 _字节(2, b"".join(元素们)) —— 那是把好几个 Elem 拼进同一个
    # length-delimited payload，服务端会把后一个元素的字段当成前一个 Elem 的
    # 字段解析，于是 commonElem 被静默丢掉（2026-11-20 找了半天）。
    富文本 = b"".join(_字节(2, 元素) for 元素 in 元素们)   # RichText{ elems = 2 × N }
    消息体 = _字节(1, 富文本)              # MessageBody{ richText = 1 }

    if 群号:
        路由 = _字节(2, _变长(1, int(群号)))
        内容头 = _变长(1, 1)
    else:
        路由 = _字节(1, _变长(1, int(用户号 or 0))
                     + (_字节(2, str(对方uid).encode()) if 对方uid else b""))
        内容头 = _变长(1, 1) + _变长(3, _C2C_CMD)

    return b"".join([
        _字节(1, 路由),
        _字节(2, 内容头),
        _字节(3, 消息体),
        _变长(4, 客户端序号),
        _变长(5, 随机),
        _字节(12, _变长(1, 时间戳)),
    ])


def 文本元素(文本):
    """造一条纯文本 Elem —— 给要自己拼多段消息的地方用。"""
    return _文本项(文本)


def 卡片元素(载荷):
    """造一条 LightApp 卡片 Elem（小程序 / 分享卡片 / 合并转发预览卡）。

    解析端（消息解析.py:409）已经认这个形状：
        Elem{ 51: LightApp{ 1: data } }
        data = b"\\x01" + zlib.deflate(JSON 字节)
    这里是它的对称逆：把 JSON 压成同一个形状发出去。
    参照物 element-builder.ts:makeJsonElem 也走 deflateSync + 0x01 头。

    `载荷` 可以是 dict（自动 dumps）或字符串（已经是 JSON）。
    """
    import json as _json
    import zlib as _zlib
    if isinstance(载荷, (dict, list)):
        载荷 = _json.dumps(载荷, ensure_ascii=False, separators=(",", ":"))
    载荷字节 = str(载荷).encode("utf-8")
    压 = _zlib.compress(载荷字节, 9)          # deflate（无 zlib 头），与解析端对齐
    数据 = b"\x01" + 压
    return _字节(51, _字节(1, 数据))


命令名 = "MessageSvc.PbSendMsg"


# ---------------------------------------------------------------- Oidb 类请求
# SnowLuma 的 155 个接口几乎全是这个模式：cmd = "OidbSvcTrpcTcp.0x{command:x}_{subCommand}"，
# body 是 OidbBase{command, subCommand, body}，内层再套具体结构。
# 从它的 index.mjs 里可以直接读出 command 号与各层字段号（见 逆向笔记）。

_OIDB_CMD_前缀 = "OidbSvcTrpcTcp."


def 构造Oidb(command, sub_command, body, 保留=0):
    """OidbBase{ 1: command, 2: subCommand, 4: body, 12: 保留 }

    `保留` 就是参照物里 OidbBase 编码器的第 12 号字段（它管它叫 `reserved`，
    各服务在 spec 上写 `uinForm: true` 时置 1）。
    **0xfe1_2 用户资料、0xfe5_2 群列表这类必须带它**，不带就一直回业务码 ——
    以前这一片全怪到"响应加密"头上，其实外壳少了一个字段。
    """
    内 = b"".join([
        _变长(1, command),
        _变长(2, sub_command),
        _字节(4, body),
        _变长(12, 保留),
    ])
    return "%s0x%x_%d" % (_OIDB_CMD_前缀, command, sub_command), 内


def 构造戳一戳(目标uin, *, 群号=None):
    """SendPoke：command=3795(0xed3) subCommand=1

    OidbPoke 的字段号（从参照物的 __write_OidbPoke 里读 tag：8/16/40/48）：
        1: uin, 2: groupUin, **5: friendUin**, **6: ext**
    早先按 3/4 写 —— 群戳凑巧能过（它不读 friendUin），私聊戳一直
    `-2 Process_Nudge failed`。字段号错位的典型症状：看着像权限问题。
    """
    uin = int(目标uin)
    群 = int(群号) if 群号 else 0
    poke = b"".join([
        _变长(1, uin),
        _变长(2, 群),
        _变长(5, 0 if 群 else uin),
        _变长(6, 0),
    ])
    return 构造Oidb(3795, 1, poke)


def 构造点赞(目标uid, 次数=1):
    """SendLike：command=2021(0x7e5) subCommand=104
    body{ targetUid, sourceId=71, count }"""
    # **字段号是 11 / 12 / 13，不是 1 / 2 / 3**。
    # 写成 1/2/3 时服务端回 1001「被点赞 QQ 号非法」——它去 #1 找 uid，
    # 那里是空的。字段号是从参照物 __write_OidbLike 的 tag 里读的（90/98/106）。
    体 = b"".join([
        _字节(11, str(目标uid).encode()),
        _变长(12, 71),
        _变长(13, int(次数)),
    ])
    return 构造Oidb(2021, 104, 体)


# ---------------------------------------------------------------- 资料类（第一批）

def 构造改昵称(自己uin, 内容):
    """SetSelfLongNick：OidbSvcTrpcTcp.0x112a_2
    Oidb0x112aReq{ 1: uin, 2: { 1: tag=102, 2: 值 } }
    tag=102 是「个性签名」，其它 tag 对应昵称/性别等，见 请求表.json。"""
    内 = b"".join([_变长(1, 102), _字节(2, str(内容).encode("utf-8"))])
    体 = b"".join([_变长(1, int(自己uin)), _字节(2, 内)])
    return 构造Oidb(4394, 2, 体)


def 构造改自己属性(自己uin, tag, 值):
    """同一接口的通用版：tag 决定改什么（102=签名）。"""
    内 = b"".join([_变长(1, int(tag)), _字节(2, str(值).encode("utf-8"))])
    体 = b"".join([_变长(1, int(自己uin)), _字节(2, 内)])
    return 构造Oidb(4394, 2, 体)


# ---------------------------------------------------------------- 群管类（Oidb 单层）
# 字段号来自 请求表.json 的结构字段顺序（OidbMemberMute/OidbRenameMember…），
# 组包方式是 SnowLuma 一路的 OidbBase{1:command, 2:subCommand, 4:body}。
# 「实证」的只有 send_poke / send_like / 改签名那几个；下面这些是「按目录组包、
# 回包 0 才算通」，第一次用都要看 [发包] 回包。

def 构造禁言(群号, 目标uid, 秒数):
    """MuteMember：OidbSvcTrpcTcp.0x1253_1
    { 1: groupUin, 2: type(=1), 3: { 1: targetUid, 2: duration } }；秒数 0 = 解禁。"""
    体 = b"".join([
        _变长(1, int(群号)),
        _变长(2, 1),
        _字节(3, b"".join([
            _字节(1, str(目标uid).encode("utf-8")),
            _变长(2, int(秒数)),
        ])),
    ])
    return 构造Oidb(4691, 1, 体)


def 构造踢人(群号, 目标uid, 拒绝再加=False):
    """KickMember：OidbSvcTrpcTcp.0x8a0_1
    { 1: groupUin, 2: targetUid, 3: rejectAddRequest, 4: reason }"""
    体 = b"".join([
        _变长(1, int(群号)),
        _字节(2, str(目标uid).encode("utf-8")),
        _变长(3, 1 if 拒绝再加 else 0),
        _字节(4, b""),
    ])
    return 构造Oidb(2208, 1, 体)


def 构造改群名片(群号, 目标uid, 名片):
    """SetMemberCard：OidbSvcTrpcTcp.0x8fc_3
    { 1: groupUin, 2: { 1: targetUid, 2: targetName } }"""
    体 = b"".join([
        _变长(1, int(群号)),
        _字节(2, b"".join([
            _字节(1, str(目标uid).encode("utf-8")),
            _字节(2, str(名片 or "").encode("utf-8")),
        ])),
    ])
    return 构造Oidb(2300, 3, 体)


def 构造改群名(群号, 新名):
    """SetGroupName：OidbSvcTrpcTcp.0x89a_15
    { 1: groupUin, 2: { 1: targetName } }"""
    体 = b"".join([
        _变长(1, int(群号)),
        _字节(2, _字节(1, str(新名).encode("utf-8"))),
    ])
    return 构造Oidb(2202, 15, 体)


def 构造全员禁言(群号, 开=True):
    """MuteAll：OidbSvcTrpcTcp.0x89a_0
    { 1: groupUin, 2: { 1: state } }；state=1 禁言、0 解除。"""
    体 = b"".join([
        _变长(1, int(群号)),
        _字节(2, _变长(1, 1 if 开 else 0)),
    ])
    return 构造Oidb(2202, 0, 体)


def 构造输入状态(uid, 聊天类型=1, 事件=1):
    """SetInputStatus：OidbSvcTrpcTcp.0xcd4_1
    { 1: uid, 2: chatType, 3: eventType }；eventType=1 表示「正在输入」。"""
    内 = b"".join([
        _字节(1, str(uid).encode("utf-8")),
        _变长(2, int(聊天类型)),
        _变长(3, int(事件)),
    ])
    体 = _字节(1, 内)      # 请求表里第一项就叫 reqBody —— 外面还包一层
    return 构造Oidb(3284, 1, 体)


def 解Oidb回包(体):
    """OidbSvcTrpcTcp 应答 → (错误码, 错误信息)。

    应答结构：{ 1: command, 2: subCommand, 3: errorCode, 5: errorMsg }。
    errorCode=0 才算真的成功 —— MSF 层 ack 成功只代表「包送到了服务端」，
    业务是否认账要看这个码（早先只看到 ack 就当成功，等于自欺）。
    """
    if not 体:
        return None
    from .线格式层 import 线消息
    m = 线消息.decode(体)
    if m is None:
        return None
    码, 信息 = 0, ""
    for f in m.全部字段:
        if f.字段号 == 3 and f.类型 == 0:
            码 = f.整数
        elif f.字段号 == 5 and f.类型 == 2 and f.字节:
            try:
                信息 = f.字节.decode("utf-8")
            except UnicodeDecodeError:
                信息 = ""
    return 码, 信息


# ---------------------------------------------------------------- 撤回
# trpc 的 msg_svc 命令（不在 97 个 Oidb 里），结构照 SnowLuma 的
# protobuf_encode_GroupRecallRequest 抄，逐字段核对过：
#   GroupRecallRequest { 1: type(=1), 2: groupUin, 3: info, 4: settings }
#   info     { 1: sequence, 2: random, 3: field3 }
#   settings { 1: field1 }

命令名_群撤回 = "trpc.msg.msg_svc.MsgService.SsoGroupRecallMsg"
命令名_私聊撤回 = "trpc.msg.msg_svc.MsgService.SsoC2CRecallMsg"


def 构造群撤回(群号, 序号):
    """群消息撤回。序号 = MsgPush 元信息里的 #5（message_seq），不是 message_id。"""
    信息 = b"".join([
        _变长(1, int(序号)),
        _变长(2, 0),
        _变长(3, 0),
    ])
    体 = b"".join([
        _变长(1, 1),
        _变长(2, int(群号)),
        _字节(3, 信息),
        _字节(4, _变长(1, 0)),
    ])
    return 命令名_群撤回, 体


def 构造私聊撤回(目标uid, 序号, message_id, random, 时间, 客户端序号=None):
    """私聊撤回。字段位置是**照着 QQ 自己发的包逐字节对出来的**（cap-000969.bin）：

        08 01                     #1 type = 1
        1a 18 <uid>               #3 targetUid   ← 是 #3，不是 #2
        22 1f <info>              #4 info        ← 是 #4，不是 #3
          08 <clientSequence>     info#1
          10 <random>             info#2
          18 <messageId>          info#3 = 0x1000000<<32 | random
          20 <timestamp>          info#4
          28 00                   info#5 = 0（要写出来）
          30 <seq>                info#6 = 会话序号
        2a 04 08 00 10 00         #5 settings{1:0, 2:0}（0 也得写）
        30 00                     #6 = 0（0 也得写）

    以前把 uid 放 #2、info 放 #3，服务端读到的是空的 msg_list ——
    回 `{result:1, "empty msg_list"}`，而 MSF error_code 一直是 0，
    所以界面上看着"撤回成功"，消息其实没动。
    """
    客户端序号 = int(客户端序号) if 客户端序号 else 0
    信息 = b"".join([
        _变长含零(1, 客户端序号),
        _变长(2, int(random)),
        _变长(3, (0x1000000 << 32) | (int(random) & 0xFFFFFFFF)),
        _变长(4, int(时间)),
        _变长含零(5, 0),
        _变长(6, int(序号)),
    ])
    体 = b"".join([
        _变长(1, 1),
        _字节(3, str(目标uid).encode("utf-8")),
        _字节(4, 信息),
        _字节(5, _变长含零(1, 0) + _变长含零(2, 0)),
        _变长含零(6, 0),
    ])
    return 命令名_私聊撤回, 体


# ---------------------------------------------------------------- 拉历史消息
# trpc.msg.register_proxy.RegisterProxy.SsoGetGroupMsg
#   req  { 1: info{ 1: groupUin, 2: startSequence, 3: endSequence }, 2: direction(true) }
#   rsp  { 1: groupUin, 2: startSequence, 3: endSequence, 4: messages(重复) }
命令名_群历史 = "trpc.msg.register_proxy.RegisterProxy.SsoGetGroupMsg"


def 构造拉群历史(群号, 起序号, 止序号):
    """拉 [起序号, 止序号] 这一段群消息。一次一包，调用方自己切片，别把频率限制撞了。"""
    信息 = b"".join([
        _变长(1, int(群号)),
        _变长(2, int(起序号)),
        _变长(3, int(止序号)),
    ])
    体 = b"".join([
        _字节(1, 信息),
        _变长(2, 1),
    ])
    return 命令名_群历史, 体


# ---------------------------------------------------------------- 已读上报
# trpc.msg.msg_svc.MsgService.SsoReadedReport（本机 wrapper.node 里实测存在）
#   req { 1: 群[]{1 groupUin, 2 lastReadSeq}, 2: 私聊[]{2 uid, 3 lastReadTime, 4 lastReadSeq} }
#   rsp { 1 resultCode, 2 errorMessage,
#         3: 群回执[]{1 码, 2 说明, 3 groupUin, 4 readSeq, 5 latestSeq},
#         4: 私聊回执[]{1 码, 2 说明, 3 targetUin, 4 uid, 5 readSeq, 6 latestSeq, 7 lastMsgTime} }
# **请求和应答字段号不一样**（应答的 #3 是群回执，不是请求里的群列表）。
# 参照物是两步走：先发 lastReadSeq=0 探出 latestSeq，再用 latestSeq 确认。
命令名_已读上报 = "trpc.msg.msg_svc.MsgService.SsoReadedReport"


def 构造已读上报(群们=None, 私聊们=None):
    """群们：[群号, ...]；私聊们：[(uid, 最后读到的序号), ...]（没给序号就 0）。"""
    体 = b""
    for 项 in (群们 or []):
        群号, 序号 = (项 if isinstance(项, (list, tuple)) else (项, 0))
        体 += _字节(1, _变长(1, int(群号)) + _变长(2, max(0, int(序号 or 0))))
    for 项 in (私聊们 or []):
        uid, 时间, 序号 = (项 if isinstance(项, (list, tuple)) else (项, 0, 0))
        体 += _字节(2, _字节(2, str(uid).encode("utf-8"))
                    + _变长(3, max(0, int(时间 or 0)))
                    + _变长(4, max(0, int(序号 or 0))))
    return 命令名_已读上报, 体


# ---------------------------------------------------------------- 私聊按「会话序号」取一段
# trpc.msg.register_proxy.RegisterProxy.SsoGetC2cMsg
#   req { 2 friendUid, 3 startSequence, 4 endSequence }
#   rsp { 1 result, 2 errorMessage, 4 friendUid, 7 messages(重复) }
# 与 SsoGetRoamMsg 的区别：这条**要序号**（我们索引里有），不用时间游标，
# 适合「按 message_id 取某一条」这种定点查询。字段号取自 proto-defs/get-c2c-msg.ts。
命令名_私聊按序号 = "trpc.msg.register_proxy.RegisterProxy.SsoGetC2cMsg"


def 构造私聊按序号(对方uid, 起序号, 止序号):
    if not 对方uid:
        raise ValueError("私聊按序号取消息缺对方 uid")
    体 = b"".join([
        _字节(2, str(对方uid).encode("utf-8")),
        _变长(3, max(0, int(起序号))),
        _变长(4, max(1, int(止序号))),
    ])
    return 命令名_私聊按序号, 体


# ---------------------------------------------------------------- 拉私聊（漫游）历史
# trpc.msg.register_proxy.RegisterProxy.SsoGetRoamMsg
#   req { 1: friendUid, 2: time(游标), 3: random(游标), 4: count, 5: direction(true) }
#   rsp { 1: result, 2: errorMessage, 3: friendUid, 4: isComplete,
#         5: timestamp(下一页游标), 6: random(下一页游标), 7: messages(重复) }
# 字段号取自参照物 proto-defs/get-c2c-msg.ts。它和 SsoGetC2cMsg 的区别：
# **不用先知道本地序号**，直接按时间游标拉最新一页 —— 私聊历史就该用它。
命令名_私聊历史 = "trpc.msg.register_proxy.RegisterProxy.SsoGetRoamMsg"


def 构造拉私聊历史(对方uid, 时间=0, 随机=0, 条数=20, 方向=True):
    """拉 [游标之前] 的一页私聊。时间/随机都给 0 = 从最新开始往回翻。"""
    体 = b"".join([
        _字节(1, str(对方uid).encode("utf-8")),
        _变长(2, int(时间)),
        _变长(3, int(随机)),
        _变长(4, max(1, min(int(条数), 200))),
        _变长(5, 1 if 方向 else 0),
    ])
    return 命令名_私聊历史, 体


# ---------------------------------------------------------------- 好友/陌生人申请
# HandleFriendRequest   OidbSvcTrpcTcp.0xb5d_44  { 1: accept, 2: targetUid }
#   accept = 3 同意 / 5 拒绝
# GetDoubtBuddyReq      OidbSvcTrpcTcp.0xd69_0  { 1: field1, 2: { 1: num, 2: uk } }
# RejectDoubtBuddyReq   OidbSvcTrpcTcp.0xd69_0  { 1: field1, 2: { 1: uid } }
# ApproveDoubtBuddyReq  OidbSvcTrpcTcp.0xd72_0  { 1: {…}, 2: targetUid }

def 构造好友申请处理(目标uid, 同意):
    """同意/拒绝一条好友申请。目标要先转成 uid。"""
    体 = b"".join([
        _变长(1, 3 if 同意 else 5),
        _字节(2, str(目标uid).encode("utf-8")),
    ])
    return 构造Oidb(2909, 44, 体)


def 构造陌生申请列表(条数=20, uk=b""):
    """拉「可能认识的人 / 陌生人申请」列表（0xd69_0，NRM 的 GetDoubtBuddyReq）。

    请求包：{ 1: 1, 2: { 1: num, 2: uk } }
    （注意是**两层**：外层 #1=1，内层 #1=条数、#2=翻页游标。我之前少一层，
      服务端只回了个空 body，就以为是"trpc-sso 密文"，其实是我们问得不对。）
    """
    内 = b"".join([_变长(1, int(条数)), _字节(2, uk or b"")])
    体 = _变长(1, 1) + _字节(2, 内)
    return 构造Oidb(3433, 0, 体)


def 解陌生申请列表(正文):
    """解 0xd69_0 应答（NRM 的 OidbDoubtGetResp）。

    响应：{ 1: status, 2: { 1: [item...], 2: reason } }
    item：{ 1: uid(str) | uin(num), 2: nick, 3: age, 4: sex, 5: msg, 6: source,
            7: reason, 8: reqTime, 9: groupCode, 10: commFriendNum }

    注意：item 的 #1 在不同 QQ 版本里**类型不一样**（有的 string uid，有的
    varint uin），NRM 是先解 string 形状、再解 numeric 形状，逐条 merge。
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited as LD

    def _解一层(字节):
        return 线消息.decode(字节 or b"") if 字节 else None

    根 = _解一层(正文)
    if 根 is None:
        return {"状态": 0, "理由": "", "列表": []}
    状态, 理由 = 0, ""
    项字节们 = []
    for f in 根.全部字段:
        if f.类型 == LD:
            if f.字段号 == 2:
                内 = _解一层(f.字节)
                for g in (内.全部字段 if 内 is not None else []):
                    if g.类型 == LD:
                        if g.字段号 == 1:
                            项字节们.append(g.字节 or b"")   # repeated #1
                        elif g.字段号 == 2:
                            理由 = (g.字节 or b"").decode("utf-8", "ignore")
        elif f.字段号 == 1:
            状态 = f.整数

    # 每个 #1 都是一个 item，decode 后逐个翻
    项们 = []
    for 字节 in 项字节们:
        节点 = _解一层(字节)
        项 = {}
        for f in (节点.全部字段 if 节点 is not None else []):
            if f.类型 == LD:
                if f.字段号 == 1:
                    项["uid"] = (f.字节 or b"").decode("utf-8", "ignore")
                elif f.字段号 == 2:
                    项["nick"] = (f.字节 or b"").decode("utf-8", "ignore")
                elif f.字段号 == 5:
                    项["msg"] = (f.字节 or b"").decode("utf-8", "ignore")
                elif f.字段号 == 6:
                    项["source"] = (f.字节 or b"").decode("utf-8", "ignore")
                elif f.字段号 == 7:
                    项["reason"] = (f.字节 or b"").decode("utf-8", "ignore")
            else:
                if f.字段号 == 1:
                    项["user_id"] = f.整数        # 部分版本把 uin 放 #1 varint
                elif f.字段号 == 3:
                    项["age"] = f.整数
                elif f.字段号 == 4:
                    项["sex"] = f.整数
                elif f.字段号 == 8:
                    项["reqTime"] = f.整数
                elif f.字段号 == 9:
                    项["group_code"] = f.整数
                elif f.字段号 == 10:
                    项["comm_friend_num"] = f.整数
        if 项:
            项们.append(项)
    return {"状态": 状态, "理由": 理由, "列表": 项们}


def 构造陌生申请拒绝(uid):
    """NRM 的 reject-doubt-buddy-req：{ 1: 1, 3: { 1: uid } }（cmd=3433 sub=0）"""
    体 = _变长(1, 1) + _字节(3, _字节(1, str(uid).encode("utf-8")))
    return 构造Oidb(3433, 0, 体)


def 构造陌生申请同意(uid):
    """NRM 的 approve-doubt-buddy-req：{ 1: selfUid, 2: targetUid }（cmd=3442 sub=0）"""
    自己 = _字节(1, b"")         # selfUid 用空串，让服务端按当前登录号
    目标 = _字节(2, str(uid).encode("utf-8"))
    体 = 自己 + 目标
    return 构造Oidb(3442, 0, 体)


# 群成员列表要的字段开关（Largrange.Core 的 FetchGroupMembersRequestBody 里全是 bool，
# 全开就是「每个字段都要」）。第一次只发了 {1:群号} → errorCode=120271009 input param err，
# 就是因为少了这一层 #4 body。结构照 Lagrange.Core/Internal/Packets/Service/FetchGroupMembers.cs 抄。
_成员字段开关 = (10, 11, 12, 13, 16, 17, 18, 20, 21, 100, 101, 102,
               103, 104, 105, 106, 107, 200, 201)


def 构造群成员列表(群号, cookie=b""):
    """FetchGroupMemberListPage：OidbSvcTrpcTcp.0xfe7_3
    { 1: groupUin, 2: field2, 3: field3, 4: body{ 10..201: true }, 15: cookie }"""
    体 = _变长(1, int(群号))
    体 += _字节(4, b"".join(_变长(号, 1) for 号 in _成员字段开关))
    if cookie:
        体 += _字节(15, cookie)
    return 构造Oidb(4071, 3, 体)


def 构造群申请处理(群号, 序号, 同意, 类型=1, 理由=""):
    """SetGroupNotification：{ 1: operate(1接受/2拒绝/3忽略), 2: {1:seq,2:type,3:群号,4:理由} }

    结构照 Lagrange.Core/Internal/Packets/Service/SetGroupNotification.cs。
    cmd 还要确认（候选 0x10c8_1 是群操作族）。
    """
    体 = b"".join([
        _变长(1, 1 if 同意 else 2),
        _字节(2, b"".join([
            _变长(1, int(序号)),
            _变长(2, int(类型)),
            _变长(3, int(群号)),
            _字节(4, str(理由 or "").encode("utf-8")),
        ])),
    ])
    return 构造Oidb(4296, 1, 体)


def 构造取pskey(域名列表):
    """GetPskey：OidbSvcTrpcTcp.0x102a_0 { 1: repeated domain }"""
    体 = b"".join(_字节(1, str(d).encode("utf-8")) for d in 域名列表)
    return 构造Oidb(4138, 0, 体)


# ---------------------------------------------------------------- 群管/好友 批量
# 字段号照 请求表.json 的结构定义（OidbSetAdmin / OidbLeaveGroup / …）

def 构造设管理员(群号, 目标uid, 开):
    """SetAdmin 0x1096_1 { 1: groupUin, 2: uid, 3: isAdmin }"""
    体 = b"".join([_变长(1, int(群号)), _字节(2, str(目标uid).encode()),
                  _变长(3, 1 if 开 else 0)])
    return 构造Oidb(4246, 1, 体)


def 构造退群(群号):
    """LeaveGroup 0x1097_1 { 1: groupUin }"""
    return 构造Oidb(4247, 1, _变长(1, int(群号)))


def 构造设头衔(群号, 目标uid, 头衔):
    """SetSpecialTitle 0x8fc_2 { 1: groupUin, 2: { 1: targetUid, 2: specialTitle } }"""
    体 = b"".join([
        _变长(1, int(群号)),
        _字节(2, b"".join([_字节(1, str(目标uid).encode()),
                          _字节(2, str(头衔 or "").encode("utf-8"))])),
    ])
    return 构造Oidb(2300, 2, 体)


def 构造设群备注(群号, 备注):
    """SetGroupRemark 0xf16_1 { 1: { 1: groupId, 2: remark } }"""
    体 = _字节(1, b"".join([_变长(1, int(群号)),
                           _字节(2, str(备注 or "").encode("utf-8"))]))
    return 构造Oidb(3862, 1, 体)


def 构造删好友(目标uid):
    """DeleteFriend 0x126b_0 { 1: { 1: targetUid }, … }"""
    体 = _字节(1, _字节(1, str(目标uid).encode("utf-8")))
    return 构造Oidb(4715, 0, 体)


def 构造清好友备注(目标uid):
    """ClearFriendRemark 0x912f_0 { 1: { 1: targetUid } }"""
    体 = _字节(1, _字节(1, str(目标uid).encode("utf-8")))
    return 构造Oidb(37167, 0, 体)


def 构造群分享链接(群号):
    """OidbGroupShareLinkRequest 0x9060_3（NRM 的 GetGroupShareLink）。

    请求：{ 1: type, 12: { 1: groupCode, 3: additionalParam, 4: needShortUrl } }
    （**group 在 #12**，不是 #2 —— NRM 的 proto-def 写得很清楚。
      group 内字段是 1/3/4，跳过 #2。之前我用 2 + 1/2/3，服务端一直拒。）
    type=2，uinForm=1（保留位）。
    """
    体 = b"".join([
        _变长(1, 2),                                    # type=2
        _字节(12, b"".join([_变长(1, int(群号)),
                           _字节(3, b""), _变长(4, 1)])),
    ])
    return 构造Oidb(36960, 3, 体, 保留=1)


def 构造群标签(群类型=0):
    """OidbGetGroupCategoryTags 0x967c_0 { 1: groupClass }"""
    return 构造Oidb(38524, 0, _变长(1, int(群类型)))


def 构造群待办(群号):
    """0x9474_0 { 1: groupId, 2: bannerFlag }"""
    体 = b"".join([_变长(1, int(群号)), _变长(2, 1)])
    return 构造Oidb(38004, 0, 体)


# ---------------------------------------------------------------- 群文件（0x6d8 一族）
# ⚠ 群文件已经搬到「服务层」：`服务/群文件/*.py`（一个服务一个文件，含 serialize+deserialize）。
#    下面这几个 构造Xxx 只剩历史用途，新代码别再调 —— 两套实现并存最容易两边都改一半。
#    迁移理由见 逆向笔记.md「参照物的分层」一节。
# 结构照 Lagrange.Core/Internal/Packets/Service/Oidb_0x6D8.cs：
#   D6D8ReqBody { 1: 单文件信息, 2: 文件列表, 3: 文件数, 4: 空间, 5: 预览 }
# 也就是说 0x6d8 是一个 cmd 按 #N 分流不同操作，不是五个独立接口。
_群文件appId = 7          # 群文件固定 appId


def 构造群文件空间(群号):
    """{ 4: { 1: groupCode, 2: appId } }"""
    return 构造Oidb(1752, 3, _字节(4, b"".join([
        _变长(1, int(群号)), _变长(2, _群文件appId)])))


def 构造群文件数(群号, bus_id=102):
    """{ 3: { 1: groupCode, 2: appId, 3: busId } }"""
    return 构造Oidb(1752, 2, _字节(3, b"".join([
        _变长(1, int(群号)), _变长(2, _群文件appId), _变长(3, int(bus_id))])))


def 构造群文件列表(群号, 文件夹="/", 条数=20, 起始=0):
    """ListGroupFilesPage 0x6d8_1

    { 2: list { 1: groupUin, 2: appId, 3: targetDirectory, 5: fileCount,
                9: sortBy, 13: startIndex, 17: field17 } }，且 uinForm → 带 #12 保留位。

    **根目录是 "/"，不是"不传"。** 这条坑了很久：不传 / 传空串，服务端回
    `{retCode:0, isEnd:1, totalCount:630, items:[]}` —— 总数有、条目为空，
    看着像"没权限"或"响应被加密"。传 "/" 立刻回 224 字节一条的完整条目。
    """
    内 = b"".join([
        _变长(1, int(群号)),
        _变长(2, _群文件appId),
        _字节(3, (文件夹 if isinstance(文件夹, bytes) else str(文件夹).encode())),
        _变长(5, int(条数)),
        _变长(9, 1),            # sortBy
        _变长(13, int(起始)),
        _变长(17, 2),
    ])
    return 构造Oidb(1752, 1, _字节(2, 内), 保留=1)


# ---------------------------------------------------------------- 群文件 0x6d6 / 0x6d7
# 同样是一族分红（subCommand = 体编号 - 1）：
#   D6D6ReqBody { 1:上传 2:重发 3:下载 4:删除 5:重命名 6:移动 }
#   D6D7ReqBody { 1:建文件夹 2:删文件夹 3:重命名 4:移动 }

def _群文件头(群号, bus_id=102):
    return _变长(1, int(群号)) + _变长(2, _群文件appId) + _变长(3, int(bus_id))


def 构造群文件下载(群号, file_id, 父文件夹="", bus_id=102, url_type=0):
    """GetGroupFileUrl 0x6d6_2 → #3 下载 {1:群号, 2:appId, 3:busId, 4:fileId}

    **`#6 urlType` 千万别给 1。** 给了 1，回包里 `#6` 是 32 字节的"过期/缩略"令牌，
    按参照物拼出来的 `https://dns/ftn_handler/<hex>/?fname=` 直接 400；
    不给（或给 0、2）回的是 64 字节令牌，链接能下（实测 curl 200）。
    参照物的 serialize 里压根只有四个字段，是我们自己多加的。
    """
    内 = _群文件头(群号, bus_id)
    内 += _字节(4, str(file_id).encode("utf-8"))
    内 += _变长(6, int(url_type))
    return 构造Oidb(1750, 2, _字节(3, 内), 保留=1)


def 构造群文件删除(群号, file_id, 父文件夹="", bus_id=102):
    """0x6d6_3 → #4 删除 {1:群号,2:appId,3:busId,4:父文件夹,5:fileId}"""
    内 = _群文件头(群号, bus_id)
    if 父文件夹:
        内 += _字节(4, str(父文件夹).encode("utf-8"))
    内 += _字节(5, str(file_id).encode("utf-8"))
    return 构造Oidb(1750, 3, _字节(4, 内))


def 构造群文件改名(群号, file_id, 新名, 父文件夹="", bus_id=102):
    """0x6d6_4 → #5 重命名 {1:群号,2:appId,3:busId,4:fileId,5:父文件夹,6:新名}"""
    内 = _群文件头(群号, bus_id)
    内 += _字节(4, str(file_id).encode("utf-8"))
    if 父文件夹:
        内 += _字节(5, str(父文件夹).encode("utf-8"))
    内 += _字节(6, str(新名).encode("utf-8"))
    return 构造Oidb(1750, 4, _字节(5, 内))


def 构造群文件移动(群号, file_id, 目标文件夹, 父文件夹="", bus_id=102):
    """0x6d6_5 → #6 移动 {1:群号,2:appId,3:busId,4:fileId,5:父文件夹,6:目标文件夹}"""
    内 = _群文件头(群号, bus_id)
    内 += _字节(4, str(file_id).encode("utf-8"))
    if 父文件夹:
        内 += _字节(5, str(父文件夹).encode("utf-8"))
    内 += _字节(6, str(目标文件夹).encode("utf-8"))
    return 构造Oidb(1750, 5, _字节(6, 内))


def 构造建群文件夹(群号, 名字, 父文件夹=""):
    """0x6d7_0 → #1 {1:群号,2:appId,3:父文件夹id,4:文件夹名}"""
    内 = b"".join([_变长(1, int(群号)), _变长(2, _群文件appId)])
    if 父文件夹:
        内 += _字节(3, str(父文件夹).encode("utf-8"))
    内 += _字节(4, str(名字).encode("utf-8"))
    return 构造Oidb(1751, 0, _字节(1, 内))


def 构造删群文件夹(群号, 文件夹id):
    """0x6d7_1 → #2 {1:群号,2:appId,3:文件夹id}"""
    内 = b"".join([_变长(1, int(群号)), _变长(2, _群文件appId),
                  _字节(3, str(文件夹id).encode("utf-8"))])
    return 构造Oidb(1751, 1, _字节(2, 内))


def 构造改群文件夹名(群号, 文件夹id, 新名):
    """0x6d7_2 → #3 {1:群号,2:appId,3:文件夹id,4:新名}"""
    内 = b"".join([_变长(1, int(群号)), _变长(2, _群文件appId),
                  _字节(3, str(文件夹id).encode("utf-8")),
                  _字节(4, str(新名).encode("utf-8"))])
    return 构造Oidb(1751, 2, _字节(3, 内))


# ---------------------------------------------------------------- 联系人/群详情
def 构造设好友分组(目标uid, 分组id):
    """SetFriendCategory 0x1255_0 { 1: uid, 2: categoryId }"""
    体 = b"".join([_字节(1, str(目标uid).encode("utf-8")),
                  _变长(2, int(分组id))])
    return 构造Oidb(4693, 0, 体)


def 构造群详情(群号, flags=0xFFFFFFFF):
    """FetchGroupDetail 0x88d_0 { 1: config{ 1: uin, 2: flags } }"""
    体 = _字节(1, b"".join([_变长(1, int(群号)), _变长(2, int(flags))]))
    return 构造Oidb(2189, 0, 体)




# ---------------------------------------------------------------- 合并转发正文
# RecvLongMsgReq { 1: info{ 1: {1: uid}, 2: resId, 3: acquire }, 15: settings{1..4} }
# 注意 settings 在 **#15**（tag 122），不是 #2 —— 从 __write_RecvLongMsgReq 的 tag 读出来的。
命令名_取合并转发 = "trpc.group.long_msg_interface.MsgService.SsoRecvLongMsg"


def 构造取合并转发(res_id, 自己uid):
    内 = b"".join([
        _字节(1, _字节(1, str(自己uid).encode("utf-8"))),
        _字节(2, str(res_id).encode("utf-8")),
        _变长(3, 1),
    ])
    设置 = b"".join([_变长(1, 2), _变长(2, 0), _变长(3, 0), _变长(4, 0)])
    return 命令名_取合并转发, _字节(1, 内) + _字节(15, 设置)


# ---------------------------------------------------------------- 名片赞
# 方案来自参照物：GetLike command=2029(0x7ed)，查自己用 subCommand=13，查别人用 12。
# 字段号从 __write_Oidb0x7edReq 的 tag 读：
#   1: targetUids(len)  2: basic  3: vote  4: favorite  21: userProfile  22: start  23: limit
def 构造取获赞(uid, start=0, limit=10, 查自己=True):
    体 = b"".join([
        _字节(1, str(uid).encode("utf-8")),
        _变长(2, 1),      # basic
        _变长(3, 1),      # vote
        _变长(4, 0),      # favorite
        _变长(21, 1),     # userProfile
        _变长(22, int(start)),
        _变长(23, int(limit)),
    ])
    return 构造Oidb(2029, 13 if 查自己 else 12, 体)


# ---------------------------------------------------------------- 群申请列表
# 方案来自参照物 FetchGroupRequests：command=4288(0x10c0)，
# 请求 { 1: count, 2: cursor }（tag 8/16），subCommand 1=按 uin 2=按 uid。
def 构造群申请列表(条数=50, 游标=0):
    体 = _变长(1, int(条数))
    if 游标:
        体 += _变长(2, int(游标))
    return 构造Oidb(4288, 1, 体)


def 构造设好友备注(目标uin, 目标uid, 备注, 场景=0):
    """SetFriendRemark 0x912e_0

    OidbSetFriendRemark { 1: change{ 1: target{ 1: targetUin, 2: targetUid }, 2: remark },
                          2: scene }
    注意 target 是**两层**（{uin, uid}），我之前少写过一层。
    """
    目标 = _变长(1, int(目标uin or 0)) + _字节(2, str(目标uid).encode("utf-8"))
    变更 = _字节(1, 目标) + _字节(2, str(备注 or "").encode("utf-8"))
    体 = _字节(1, 变更) + _变长(2, int(场景))
    return 构造Oidb(37166, 0, 体)


# nt_db 头部：0x00 起 "SQLite header 3\0"（16 字节，**不是**真 SQLite 魔数），
# 0x2c 起是 protobuf 风格的 { 2: <128 个十六进制字符> }，那 128 个字符才是 KDF salt。
库盐偏移 = 47
库盐长度 = 128


def 取库盐(路径):
    """从 nt_db 任意一个 .db 文件里抠 KDF salt（128 个十六进制字符，已小写）。

    踩过的坑：早先按「第 1 页前 16 字节就是 salt」写，取到的是 "SQLite header 3\0"，
    于是 0xcde_2 一直回 1005。参照物是从**偏移 47 读 128 字节当字符串**，照它来。
    """
    with open(路径, "rb") as f:
        头 = f.read(库盐偏移 + 库盐长度)
    if len(头) < 库盐偏移 + 库盐长度:
        return ""
    盐 = 头[库盐偏移:库盐偏移 + 库盐长度]
    文字 = 盐.decode("ascii", "ignore").lower()
    if len(文字) != 库盐长度 or any(c not in "0123456789abcdef" for c in 文字):
        return ""
    return 文字


def 构造取库密钥(salt):
    """RequestDbKey 0xcde_2 —— 拿 QQ 本地库的解密密钥（AES-256 密钥的 hex）

    方案来自参照物的 RequestDbKey.serialize：`{ info: { db_salt } }`，
    而 proto 里 info 是 **#2**、db_salt 是 info 的 **#1**，所以线上是
        OidbBase{ 1: 3294, 2: 2, 4: { 2: { 1: db_salt } } }

    历史上写错过两次：先写成 `{2: salt}`（少了 info 层），后写成 `{1: {2: salt}}`
    （info/db_salt 的字段号对调）。两次都只表现为「服务端给个错误码、#4 是空的」，
    看上去像"响应被加密"，其实是请求本身就错了。
    """
    盐 = salt.encode("ascii") if isinstance(salt, str) else bytes(salt)
    体 = _字节(2, _字节(1, 盐))
    return 构造Oidb(3294, 2, 体)


# ---------------------------------------------------------------- 好友列表
# 0xfd4_1 要的「资料键」列表（参照物 FetchFriendListPage.serialize 原样抄的）
资料键 = [103, 102, 20002, 27394,
          102, 105, 107, 20003, 20004, 20020, 20009, 20011, 20016, 20021,
          20031, 20037, 41756, 41757, 42241]


def _重复(号, 值们):
    """repeated varint —— **不打包**：每个元素自己带一个 tag。

    踩过的坑：第一版按 protobuf 惯例写成 packed（一个长度 + 一串 varint），
    服务端直接回 160101004，看着像"接口没权限"，其实是它按非 packed 解析，
    把长度字节当成了元素。参照物 `__write_OidbFriendListNumber` 是逐元素写 tag 的。
    """
    return b"".join(_变长(号, 值) for 值 in 值们)


def 构造好友列表(条数=300, cookie=b"", 末键=4051):
    """FetchFriendListPage 0xfd4_1

    字段表（从参照物 __write_OidbFriendListRequest 的 tag 机械还原）：
        #2   friendCount      一页多少条
        #4   field4
        #6   field6
        #7   field7           = 2147483647
        #5   cookie           翻页用，第一页不传
        #10001 body[]         { #1 type, #2 { #1 numbers[] } }
            type=1 要哪些资料键；type=4 要哪些分组键
        #10002 repeated        [13578,13579,13573,13572,13568]
        #10003                = 4051
    字段是 10001 这种三位数，tag 要三字节 varint（0x8a 0xf1 0x04），
    别当成 5 号 —— 早先这一片接口全按「空体」发，回的都是业务码而不是数据。
    """
    体 = b"".join([
        _变长(2, 条数),
        _变长(4, 0),
        _变长(6, 1),
        _变长(7, 2147483647),
        _字节(5, cookie),
        _字节(10001, _变长(1, 1) + _字节(2, _重复(1, 资料键))),
        _字节(10001, _变长(1, 4) + _字节(2, _重复(1, [100, 101, 102]))),
        _重复(10002, [13578, 13579, 13573, 13572, 13568]),
        _变长(10003, 末键),
    ])
    return 构造Oidb(4052, 1, 体)


# ---------------------------------------------------------------- 发送的参数与回执
def 取发送参数(体):
    """从 PbSendMsg 请求体里把 客户端序号(#4) / 随机(#5) / 时间(#12#1) 读回来。

    这三个是**私聊撤回的唯一凭据**：撤回时要按「客户端序号 + 随机 + 时间 + 序号」
    那个四元组去认消息，事后拼不出来，所以发的时候就得记住。
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    根 = 线消息.decode(体 or b"")
    出 = {"客户端序号": 0, "随机": 0, "时间": 0}
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 != WireType_LengthDelimited:
            if f.字段号 == 4:
                出["客户端序号"] = f.整数
            elif f.字段号 == 5:
                出["随机"] = f.整数
            continue
        if f.字段号 == 12:
            内 = 线消息.decode(f.字节 or b"")
            for g in (内.全部字段 if 内 is not None else []):
                if g.字段号 == 1 and g.类型 != WireType_LengthDelimited:
                    出["时间"] = g.整数
    return 出


def 解发送回包(体):
    """解 SendMessageResponse（照参照物字段表逐条核过）：

        #1 result · #2 errMsg · #3 timestamp1 · #6 reviewResult · #7 serverResult
        #10 field10 · #11 groupSequence · #12 timestamp2 · #14 privateSequence
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    根 = 线消息.decode(体 or b"")
    出 = {"result": 0, "errMsg": "", "时间": 0, "群序号": 0, "私聊序号": 0}
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 == WireType_LengthDelimited:
            if f.字段号 == 2:
                出["errMsg"] = (f.字节 or b"").decode("utf-8", "replace")
            continue
        if f.字段号 == 1:
            出["result"] = f.整数
        elif f.字段号 == 3:
            出["时间"] = f.整数
        elif f.字段号 == 11:
            出["群序号"] = f.整数
        elif f.字段号 == 14:
            出["私聊序号"] = f.整数
    return 出


def 构造文件请求(元素, *, 用户号=None, 对方uid="", 随机=None, 客户端序号=None, 时间戳=None):
    """私聊文件消息：MessageBody 用的是 **msgContent(#2)**，不是 richText(#1)。

    整条包**照 QQ 自己发的那条抄**（2026-11-21 16:39 `cap-000054.bin`，
    `MessageSvc.PbSendMsg`，349 字节）——以前按 SnowLuma 的
    「routingHead.c2c + contentHead{c2cCmd:11}」写，机器人这边回 message_id 成功，
    对面 QQ 却只显示「该消息类型暂不支持查看」，等于发了个废包。逐字段对完：

        根 #1 routingHead = { #15 = { #2 = 4, #8 = 对方 uid } }   ← 私聊文件走 #15，不是 c2c(#1)
        根 #2 contentHead = { #1 = 1, #2 = 0, #3 = 0 }            ← c2cCmd 是 0，不是 11
        根 #3 messageBody = { #2 = { #1 = FileExtra, #4 = 空, #999 = { #2 = 20 字节随机 } } }
        根 #4 = 客户端序号 · #5 = 随机 · #6 = { #1 = 时间戳 }
    """
    随机 = 随机 if 随机 is not None else _random.getrandbits(31)
    客户端序号 = 客户端序号 if 客户端序号 is not None else _random.getrandbits(31)
    时间戳 = 时间戳 if 时间戳 is not None else int(time.time())
    路由 = _字节(15, _变长(2, 4) + (_字节(8, str(对方uid).encode()) if 对方uid else b""))
    内容头 = _变长(1, 1) + _变长含零(2, 0) + _变长含零(3, 0)
    消息体 = _字节(2, b"".join([
        _字节(1, 元素),
        _文本含空(4, b""),        # QQ 明确写了这个空字段（2200），吞掉消息类型就变了
        _字节(999, _字节(2, bytes(_random.getrandbits(8) for _ in range(20)))),
    ]))
    return b"".join([
        _字节(1, 路由),
        _字节(2, 内容头),
        _字节(3, 消息体),
        _变长(4, 客户端序号),
        _变长(5, 随机),
        _字节(6, _变长(1, 时间戳)),
    ])




# ============================================================================
# 消息段：表情 / 自定义表情
# ============================================================================

def 表情元素(号):
    """QQ 系统表情 —— Elem #2 face。
    { 1: face_id, 2: 0, 3: 0, 4: 空 }
    """
    return _字节(2, _变长(1, int(号)) + _变长(2, 0) + _变长(3, 0) + _字节(4, b""))


def 自定义表情元素(md5: bytes, 文件名="", 大小=0, 宽=0, 高=0, 缩略图url=""):
    """收藏表情（custom face）—— Elem #8 customFace。

    群聊和私聊都是 customFace 段（NRM 里 element.ts:311 `customFace?: pb<8, CustomFace>`）。
    关键字段：
      #1  guid = 空（NRM 不写）
      #2  filePath = `${md5hex}.png`
      #13 md5 = 二进制（不是 hex 字符串）
      #14 thumbUrl
      #15 bigUrl
      #16 origUrl
      #22 width / #23 height / #25 size
    """
    名 = 文件名 or ("%s.png" % md5.hex())
    body = b"".join([
        _字节(1, b""),                        # guid
        _字节(2, 名.encode()),                # filePath
        _字节(13, md5),                       # md5 二进制
    ])
    if 缩略图url:
        body += _字节(14, 缩略图url.encode())
        body += _字节(15, 缩略图url.encode())
        body += _字节(16, 缩略图url.encode())
    body += b"".join([
        _变长(22, int(宽)),
        _变长(23, int(高)),
        _变长(25, int(大小)),
    ])
    return _字节(8, body)


def _落盘base64(串):
    """把 base64:// 的图片落到临时文件，回路径。

    用内容的 md5 当文件名 —— 同一张图发多次只写一次盘。
    后缀按魔数判，因为上传时要靠后缀定 picFormat。
    """
    import base64 as _b64
    import hashlib as _hash
    import tempfile as _tmp

    try:
        原 = _b64.b64decode(串, validate=False)
    except Exception:  # noqa: BLE001
        return None
    if not 原:
        return None
    if 原[:8] == b"\x89PNG\r\n\x1a\n":
        后 = ".png"
    elif 原[:6] in (b"GIF87a", b"GIF89a"):
        后 = ".gif"
    elif 原[:4] == b"RIFF" and 原[8:12] == b"WEBP":
        后 = ".webp"
    else:
        后 = ".jpg"
    名 = _hash.md5(原).hexdigest() + 后
    路 = os.path.join(_tmp.gettempdir(), "qqbot-img-" + 名)
    if not os.path.isfile(路):
        try:
            with open(路, "wb") as f:
                f.write(原)
        except OSError:
            return None
    return 路
