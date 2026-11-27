#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查询类接口 —— 只读、无副作用，最适合先批量补。

每个都照参照物的方案来：`构建/方案提取.py <action>` 看它调什么，再顺链追到 Oidb。
"""

import time as _t

from .注册 import 动作
from ._跑 import _发包 as _发包_别名
from 编解码 import 消息构造, 消息解析
from 编解码.线格式层 import WireType_LengthDelimited
_解析 = 消息解析
_发包 = _发包_别名


@动作("get_at_all_remain")
def 艾特全体剩余(端, params):
    """还能量几次 @全体 —— GetAtAllRemain 0x8a7_0

    请求：{#1:1, #2:2, #3:1, #4:自己uin, #5:群号, #6:0}（参照物 basic1/2/3 + uin/groupId/type）
    回包：#6 canAtAll(bool)、#2 groupRemain、#3 uinRemain

    以前这里把**正文**直接丢给 端.发包解析 —— 那个接口要的是整包（含 #1/#2/#4 外壳），
    少一层外壳服务端就不认，于是恒回 `{}` 还判成 ok。整包构造后再发才对。
    """
    群号 = int(params.get("group_id") or 0)
    自己 = int(getattr(getattr(端, "编解码", None), "账号", 0) or 0) or \
        (int(端.取自己账号()) if hasattr(端, "取自己账号") else 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    if not 自己:
        raise NotImplementedError("还不知道自己的账号")
    体 = b"".join([
        消息构造._变长(1, 1),
        消息构造._变长(2, 2),
        消息构造._变长(3, 1),
        消息构造._变长(4, 自己),
        消息构造._变长(5, 群号),
        消息构造._变长(6, 0),
    ])
    命令, 外壳 = 消息构造.构造Oidb(2215, 0, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "0x8a7_0 无应答", "data": None}
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数                       # 外层：OidbBase 的业务码
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""              # 外层 #4 才是正文
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "@全体剩余查询被拒（业务码=%s）" % 码, "data": None}
    # 正文里 #2 groupRemain、#3 uinRemain、#6 canAtAll（#4 是提示文案，不用）
    内 = 线消息.decode(正文)
    群剩 = 号剩 = 0
    可艾特 = False
    for f in (内.全部字段 if 内 is not None else []):
        if f.类型 == WireType_LengthDelimited:
            continue
        if f.字段号 == 2:
            群剩 = f.整数
        elif f.字段号 == 3:
            号剩 = f.整数
        elif f.字段号 == 6:
            可艾特 = bool(f.整数)
    return {"status": "ok", "retcode": 0, "data": {
        "can_at_all": 可艾特,
        "remain_at_all_count_for_group": 群剩,
        "remain_at_all_count_for_uin": 号剩,
    }}


@动作("oidb_dump")
def 原始转储(端, params):
    """把一条 Oidb 请求的**原始应答**整棵摊开 —— 用来分清「服务端拒绝」和「响应被包了一层」。

    参数：{ cmd: "0xcde", sub: 2, body: "<hex，可空>", 超时: 8 }
    返回：MSF 错误码、头三字段、#4 明文体（hex + 解到字典）、#11 附件（key → 长度/头 64 字节）。
    为什么要有它：批量探测只报了 MSF 的 errorCode，把 #3 的服务端业务码盖住了，
    「请求已通/响应加密」这个结论就是没看 #3 得出的。
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    from 编解码 import 消息解析
    名字 = str(params.get("名字") or "")      # 给了就按原名发，不再套 OidbBase 外壳
    主 = str(params.get("cmd") or "")
    if not 主 and not 名字:
        raise NotImplementedError("缺 cmd（形如 0xcde）或 名字（完整 serviceCmd）")
    子号 = int(params.get("sub") or 0)
    try:
        载荷 = bytes.fromhex(str(params.get("body") or ""))
    except ValueError:
        raise NotImplementedError("body 不是合法 hex") from None
    if 名字:
        命令, 体 = 名字, 载荷
    else:
        主号 = int(主, 16) if 主.lower().startswith("0x") else int(主)
        命令, 体 = 消息构造.构造Oidb(主号, 子号, 载荷)
    起 = _t.time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, float(params.get("超时") or 8.0), 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "%s 无应答" % 命令, "data": None}
    裸 = 应答[1] or b""
    根 = 线消息.decode(裸)
    头 = {}
    明文 = None
    附件 = []
    if 根 is not None:
        for f in 根.全部字段:
            if f.字段号 in (1, 2, 3) and f.类型 != WireType_LengthDelimited:
                头[f.字段号] = f.整数
            elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
                明文 = f.字节 or b""
            elif f.字段号 == 11 and f.类型 == WireType_LengthDelimited:
                项 = {"长": len(f.字节 or b"")}
                内 = 线消息.decode(f.字节 or b"")
                if 内 is not None:
                    for g in 内.全部字段:
                        if g.类型 == WireType_LengthDelimited and g.字节 and len(g.字节) <= 64:
                            try:
                                项[g.字段号] = g.字节.decode("utf-8")
                            except UnicodeDecodeError:
                                项[g.字段号] = g.字节.hex()
                        elif g.类型 != WireType_LengthDelimited:
                            项["%d号" % g.字段号] = g.整数
                附件.append(项)
    return {"status": "ok", "retcode": 0, "data": {
        "MSF错误码": (应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0),
        "字节数": len(裸),
        "头": 头,
        "明文体字节数": len(明文 or b""),
        "明文体": 消息解析.转字典(明文 or b"") if 明文 else None,
        "附件": 附件,
        "hex": 裸.hex(),
    }}


@动作("get_msg_emoji_likes", "oidb_get_emoji_likes")
def 消息表情回应(端, params):
    """谁给这条消息点了表情（表情回应）—— GetEmojiLikes 0x9083_1

    字段表（参照物 `__write_Oidb0x9083Req`）：
        #2 groupId  #3 sequence  #4 emojiType(1)  #5 emojiId(string)  #6 cookie  #8 count
    回包：#1 users[]（每个 `#1` 是 uin）、#2 cookie（翻页）、#3 isLast。
    以前这条记的是"响应加密"，其实只是没填 groupId/sequence —— 空体当然什么都不给。
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    群号 = int(params.get("group_id") or 0)
    序号 = int(params.get("sequence") or params.get("message_seq") or 0)
    if not 群号 or not 序号:
        raise NotImplementedError("缺 group_id / sequence（消息序号，不是全局 message_id）")
    体 = b"".join([
        消息构造._变长(2, 群号),
        消息构造._变长(3, 序号),
        消息构造._变长(4, int(params.get("emoji_type") or 1)),
        消息构造._字节(5, str(params.get("emoji_id") or "").encode()),
        消息构造._字节(6, str(params.get("cookie") or "").encode()),
        消息构造._变长(8, int(params.get("count") or 10)),
    ])
    命令, 外壳 = 消息构造.构造Oidb(36995, 1, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "0x9083_1 无应答", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    业务码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and 0 < f.字段号 and f.类型 != WireType_LengthDelimited:
            业务码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    if 业务码:
        return {"status": "failed", "retcode": int(业务码),
                "message": "表情回应被拒（业务码=%s）" % 业务码, "data": None}
    内 = 线消息.decode(正文)
    用户, cookie, 末页 = [], "", True
    for f in (内.全部字段 if 内 is not None else []):
        if f.类型 != WireType_LengthDelimited:
            if f.字段号 == 3:
                末页 = bool(f.整数)
            continue
        if f.字段号 == 1:
            号 = 0
            条 = 线消息.decode(f.字节 or b"")
            for g in (条.全部字段 if 条 is not None else []):
                if g.字段号 == 1 and g.类型 != WireType_LengthDelimited:
                    号 = g.整数
            用户.append({"user_id": 号})
        elif f.字段号 == 2:
            cookie = (f.字节 or b"").decode("utf-8", "ignore")
    return {"status": "ok", "retcode": 0,
            "data": {"users": 用户, "cookie": cookie, "is_last": 末页}}


@动作("oidb_fetch_robot_uin_ranges")
def 机器人号段(端, params):
    """机器人 uin 段位配置 —— FetchRobotUinRanges 0x496_0

    请求：{#5 justFetchMsgConfig=1, #6 type=1, #7 version=0, #8 aioKeywordVersion}
    回包：#4 段位配置、#5 关键字表（都是列表，原样给）。
    """
    体 = b"".join([
        消息构造._变长(5, 1),
        消息构造._变长(6, int(params.get("type") or 1)),
        消息构造._变长(7, int(params.get("version") or 0)),
        消息构造._变长(8, int(params.get("aio_keyword_version") or 0)),
    ])
    命令, 外壳 = 消息构造.构造Oidb(1174, 0, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0x496_0 无应答", "data": None}
    from 编解码.线格式层 import 线消息
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "机器人号段被拒（业务码=%s）" % 码, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": 消息解析.转字典(正文) or {}}


@动作("oidb_fetch_reaction_summary")
def 表情回应汇总(端, params):
    """一条消息上各种表情各被点了几次 —— FetchReactionSummary 0x9084_1

    请求：{#2 群号, #3 消息序号, #4 emojiId="", #5 emojiType=0, #6 cookie, #8 count=0, #12 field12=1}
    回包：#2 是 entries[]（每项 #3 emojiType / #4 emojiId 之类），原样给 + 尽量提字段。
    """
    群号 = int(params.get("group_id") or 0)
    序号 = int(params.get("sequence") or params.get("message_seq") or 0)
    if not 群号 or not 序号:
        raise NotImplementedError("缺 group_id / sequence")
    体 = b"".join([
        消息构造._变长(2, 群号),
        消息构造._变长(3, 序号),
        消息构造._字节(4, str(params.get("emoji_id") or "").encode()),
        消息构造._变长(5, int(params.get("emoji_type") or 0)),
        消息构造._字节(6, str(params.get("cookie") or "").encode()),
        消息构造._变长(8, int(params.get("count") or 0)),
        消息构造._变长(12, 1),
    ])
    命令, 外壳 = 消息构造.构造Oidb(36996, 1, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0x9084_1 无应答", "data": None}
    from 编解码.线格式层 import 线消息
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "表情回应汇总被拒（业务码=%s）" % 码, "data": None}
    内 = 线消息.decode(正文)
    条目 = []
    for f in (内.全部字段 if 内 is not None else []):
        if f.字段号 == 2 and f.类型 == WireType_LengthDelimited:
            条 = 线消息.decode(f.字节 or b"")
            # Entry 字段号（参照物 protobuf_decode_Oidb0x9084RespEntry 的 case 顺序）：
            #   #1 lastReactionTime(fixed64)  #2 emojiType  #3 count  #4 emojiId
            项 = {"emoji_id": "", "emoji_type": 1, "count": 0, "last_reaction_time": 0}
            for g in (条.全部字段 if 条 is not None else []):
                if g.类型 == WireType_LengthDelimited:
                    if g.字段号 == 4:
                        项["emoji_id"] = (g.字节 or b"").decode("utf-8", "ignore")
                    continue
                if g.字段号 == 1:
                    项["last_reaction_time"] = g.整数
                elif g.字段号 == 2:
                    项["emoji_type"] = g.整数
                elif g.字段号 == 3:
                    项["count"] = g.整数
            条目.append(项)
    return {"status": "ok", "retcode": 0,
            "data": {"entries": 条目, "原始": 消息解析.转字典(正文) or {}}}


@动作("decode_voice", "voice_to_wav")
def 语音转码(端, params):
    """把语音（SILK_V3）转成 wav —— QQ 语音不是 AMR，ffmpeg 解不了。

    参数：file / md5 / path 任一个（file 形如 <md5>.amr，path 直接给绝对路径）
    返回：{path: wav 路径, size, seconds}
    本机语音缓存在 nt_data/Ptt/<月>/Ori/<md5>.amr，先按 md5 找本地文件。
    """
    from 编解码 import 语音解码
    import os as _os
    路 = str(params.get("path") or "")
    if not 路:
        名 = str(params.get("file") or params.get("md5") or "")
        if not 名:
            raise NotImplementedError("缺 file / md5 / path")
        路 = _本地音频路径(端, 名)
    if not 路 or not _os.path.exists(路):
        return {"status": "failed", "retcode": 1404,
                "message": "本地找不到这个语音（QQ 要先收下并落盘）", "data": None}
    try:
        wav = 语音解码.转wav(路, str(params.get("out") or ""))
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500,
                "message": "转码失败：%s" % e, "data": None}
    return {"status": "ok", "retcode": 0, "data": {
        "path": wav, "url": "file://" + wav,
        "size": _os.path.getsize(wav),
        "seconds": 语音解码.时长(路)}}


def _本地音频路径(端, 名):
    """语音缓存查找：和图片同一套思路（按 md5 命中），只是目录换成 nt_data/Ptt。"""
    import glob as _glob
    import os as _os
    md5 = _os.path.splitext(str(名))[0].lower()
    # 只认原始语音后缀：转码产生的同名 .wav 不能反过来被当成源
    # （踩过：第二次转码时按 md5+* 挑中了上次生成的 wav，报"不是 SILK_V3"）
    候选 = []
    根们 = _glob.glob(_os.path.expanduser("~/.config/QQ/nt_qq_*/nt_data/Ptt/**/Ori"), recursive=True)
    根们 += _glob.glob(_os.path.expanduser("~/.config-*/QQ/nt_qq_*/nt_data/Ptt/**/Ori"),
                       recursive=True)
    for 根 in 根们:
        for 路 in _glob.glob(_os.path.join(根, md5 + "*")):
            if _os.path.splitext(路)[1].lower() not in (".amr", ".silk", ".slk"):
                continue
            if _os.path.getsize(路) > 0:
                候选.append(路)
    return 候选[0] if 候选 else ""


@动作("set_msg_emoji_like", "oidb_set_msg_emoji_like")
def 设表情回应(端, params):
    """给一条群消息贴 / 撤表情回应 —— SetReaction 0x9082。

    subCommand：**1 = 贴上，2 = 撤掉**（两个不是同一个命令）。
    体：`#2 群号 · #3 序号 · #4 表情码（字符串）· #5 类型`
    类型：表情码是数字（如 "128077"）就是 1，是中文/短码这类多字节的就填 2。
    序号取的是消息的 message_seq（我们索引里存的），不是全局 message_id。
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    码 = str(params.get("emoji_id") or params.get("code") or "").strip()
    if not 码:
        raise NotImplementedError("缺 emoji_id（表情码，比如 128077）")
    开 = params.get("set")
    开 = True if 开 is None else bool(开)
    群号 = int(params.get("group_id") or 0)
    序号 = int(params.get("sequence") or params.get("message_seq") or 0)
    if not 序号 and params.get("message_id") is not None:
        记 = 端._查消息(params.get("message_id"))
        if 记:
            if 记.get("私聊"):
                raise NotImplementedError("表情回应只有群消息有，私聊不支持")
            群号 = 群号 or int(记.get("群号") or 0)
            序号 = int(记.get("序号") or 0)
    if not 群号 or not 序号:
        raise NotImplementedError("缺 group_id / sequence（消息序号，不是全局 message_id）")
    体 = b"".join([
        消息构造._变长(2, 群号),
        消息构造._变长(3, 序号),
        消息构造._字节(4, 码.encode()),
        消息构造._变长(5, 2 if len(码) > 3 else 1),
    ])
    命令, 外壳 = 消息构造.构造Oidb(36994, 1 if 开 else 2, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "0x9082 无应答", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    业务码 = 0
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            业务码 = f.整数
    if 业务码:
        return {"status": "failed", "retcode": int(业务码),
                "message": "表情回应被拒（业务码=%s）" % 业务码, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"group_id": 群号, "sequence": 序号, "emoji_id": 码, "set": 开}}


@动作("q_recall_try")
def 试私聊撤回(端, params):
    """只为对字段用：按调用方给的数发一次 C2CRecallRequest，回原始回包。

    参数：uid · client_seq · random · msg_seq · timestamp · message_id
    还能给 空="" 来**故意不写某个字段**（试哪一种组合才认）。
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    记 = 端._查消息(params.get("message_id")) if params.get("message_id") else None
    uid = str(params.get("uid") or "")
    if not uid and 记:
        uid = 端.编解码.取uid(int(记.get("用户号") or 0)) or ""
    if not uid:
        raise NotImplementedError("缺 uid（也可以给 message_id，让它自己查）")
    随机 = int(params.get("random") or (记 or {}).get("随机") or 0)
    客户端 = int(params.get("client_seq")
             if params.get("client_seq") is not None else (记 or {}).get("客户端序号") or 0)
    序号 = int(params.get("msg_seq") or (记 or {}).get("序号") or 0)
    时间 = int(params.get("timestamp")
             if params.get("timestamp") is not None else (记 or {}).get("时间") or 0)
    消息号 = params.get("message_id")
    消息号 = int(消息号) if 消息号 is not None else ((0x1000000 << 32) | (随机 & 0xFFFFFFFF))
    信息 = b"".join([
        消息构造._变长(1, 客户端),
        消息构造._变长(2, 随机),
        消息构造._变长(3, 消息号),
        消息构造._变长(4, 时间),
        消息构造._变长(6, 序号),
    ])
    位 = str(params.get("位") or "3")
    if 位 == "53":
        体 = b"".join([
            消息构造._变长(1, int(params.get("type") or 1)),
            消息构造._字节(2, uid.encode("utf-8")),
            消息构造._字节(5, 消息构造._字节(3, 信息)),
        ])
    elif 位 == "5":
        体 = b"".join([
            消息构造._变长(1, int(params.get("type") or 1)),
            消息构造._字节(2, uid.encode("utf-8")),
            消息构造._字节(5, 信息),
        ])
    else:
        体 = b"".join([
            消息构造._变长(1, int(params.get("type") or 1)),
            消息构造._字节(2, uid.encode("utf-8")),
            消息构造._字节(3, 信息),
        ])
    命令 = params.get("命令") or 消息构造.命令名_私聊撤回
    起 = _t.time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "无应答", "data": None}
    回 = (应答[1] if isinstance(应答, tuple) else 应答) or b""
    码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
    根 = 线消息.decode(回)
    结果码, 说明 = 0, ""
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 == WireType_LengthDelimited:
            if f.字段号 == 2:
                说明 = (f.字节 or b"").decode("utf-8", "replace")
        elif f.字段号 == 1:
            结果码 = f.整数
    return {"status": "ok", "retcode": 0, "data": {
        "msf": int(码), "result": 结果码, "说明": 说明, "回包": 回.hex()[:100],
        "用的": {"uid": uid, "uid长度": len(uid), "client_seq": 客户端, "random": 随机,
                "msg_seq": 序号, "timestamp": 时间, "message_id": 消息号}}}


@动作("q_msg_index")
def 看消息索引(端, params):
    """把本地 message_id ↔ 序号 索引摊开（只看最近几条），对撤回字段用。"""
    上限 = int(params.get("count") or 6)
    with 端._索引锁:
        条们 = sorted(端._消息索引.items(), key=lambda kv: (kv[1].get("时间") or 0))
    return {"status": "ok", "retcode": 0, "data": [
        dict(消息号=k, **v) for k, v in 条们[-上限:]]}


def _名字缓存(端):
    """uin → 昵称，来源是本地名单快照（好友 + 各群成员）。取不到就空表。"""
    名 = {}
    try:
        快照 = 端._读快照() or {}
        for f in (快照.get("好友") or []):
            if f.get("user_id"):
                名.setdefault(f["user_id"], f.get("nickname") or "")
        for 组 in (快照.get("成员") or {}).values():
            for m in (组 or []):
                if m.get("user_id"):
                    名.setdefault(m["user_id"], m.get("nickname") or "")
    except Exception:  # noqa: BLE001  快照坏了不该让获赞列表整个失败
        return {}
    return 名


@动作("get_like_list")
def 获赞列表(端, params):
    """谁给我点过名片赞 —— 0xfd5_13（查自己）/ 0xfd5_12（查别人）。

    请求体与 `get_profile_like` 完全一样（`构造取获赞`），区别只在**怎么摆**：
    那边回原始嵌套字典，这边按 OneBot 习惯摊平成 [{user_id, uid, times, time}]。

    回包形状（2026-11-22 实测）：
        #4 正文 → #1[] 按天分桶 { 1 自己的 uid, 2 日期 yyyymmdd, 3 1, 4[] 明细 }
        明细每条：{#1 点赞人 uid, #2 次数, #3 时间戳, #4 1}
    """
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited
    from 编解码 import 消息构造 as _造

    号 = int(params.get("user_id") or 0)
    自己 = int(getattr(端, "账号", 0) or 0)
    uid = 端.编解码.取uid(号 or 自己) or ""
    if not uid:
        raise NotImplementedError("不知道这个人的 uid（先让 TA 发条消息）")
    命令, 外壳 = _造.构造取获赞(uid, int(params.get("start") or 0),
                            int(params.get("count") or 100),
                            查自己=(not 号) or 号 == 自己)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0xfd5 无应答", "data": None}
    体 = 应答[1] if isinstance(应答, tuple) else 应答
    根 = 线消息.decode(体 or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "获赞查询被拒（业务码=%s）" % 码, "data": None}
    # 用 转字典 走，别手搓嵌套。真实层级（2026-11-22 实测 dump）：
    #   正文.1[0]                       ← 一个「获赞档案」
    #     .1 = 自己的 uid
    #     .2 = 最后点赞时间
    #     .3[]  按天分桶 { 1 ?, 2 日期 yyyymmdd, 3 ?, 4[] 明细 }
    #           明细 { 1 点赞人 uid, 2 次数, 3 时间戳, 4 1 }
    #     .4[0].5[] 另一份明细（今天的），字段同上
    # 手搓第一版把 .1[0].4 当明细，只解出 1 条垃圾 —— 桶其实在 .3。
    from 编解码.消息解析 import 转字典

    def _首(条, 键):
        值 = 条.get(键) if isinstance(条, dict) else None
        return 值[0] if isinstance(值, list) and 值 else None

    树 = 转字典(正文 or b"") or {}
    出 = []
    名表 = _名字缓存(端)

    def _收(明细, 日期, 来源):
        for 条 in (明细 or []):
            if not isinstance(条, dict):
                continue
            uid = _首(条, "1") or ""
            if not isinstance(uid, str) or not uid.startswith("u_"):
                continue
            项 = {"uid": uid, "times": int(_首(条, "2") or 0),
                  "time": int(_首(条, "3") or 0), "date": 日期, "来源": 来源}
            项["user_id"] = int(端.编解码.取uin(uid) or 0)
            项["nickname"] = 名表.get(项["user_id"]) or ""
            出.append(项)

    for 档 in (树.get("1") or []):
        if not isinstance(档, dict):
            continue
        for 桶 in (档.get("3") or []):
            if isinstance(桶, dict):
                _收(桶.get("4"), _首(桶, "2") or 0, "按天")
        for 今 in (档.get("4") or []):
            if isinstance(今, dict):
                _收(今.get("5"), 0, "今日")
    出.sort(key=lambda x: x.get("time") or 0, reverse=True)
    return {"status": "ok", "retcode": 0, "data": 出}


@动作("get_friend_msg_history", "get_private_msg_history")
def 取私聊历史(端, params):
    """拉一页私聊（漫游）历史 —— SsoGetRoamMsg，按时间游标往回翻。

    参数：user_id · count（默认 20，上限 200）· time / random（上一页回的游标，
          第一次都给 0 = 从最新开始）· direction（默认 true）。
    回：data 是 OneBot 事件列表，另带 data 外的「分页」信息放在 message 里。

    群历史走 SsoGetGroupMsg（要本地序号），私聊**没有**序号可用，
    所以这里用 QQ 自己的漫游接口：不用序号，只认时间游标。
    """
    from 编解码 import 消息构造 as _造
    from 编解码.消息解析 import 私聊历史转事件

    号 = int(params.get("user_id") or 0)
    if not 号:
        raise NotImplementedError("缺 user_id")
    uid = 端.编解码.取uid(号)
    if not uid:
        raise NotImplementedError("不知道 user_id=%s 的 uid（先让 TA 发条消息）" % 号)
    条数 = int(params.get("count") or 20)
    # time 不能给 0：服务端直接回 `msg_time is illegal`（2026-11-22 实测）。
    # 第一页给「现在」，之后用上一页回的 下一页.time / .random 往回翻。
    时间 = int(params.get("time") or 0) or int(_t.time())
    命令, 体 = _造.构造拉私聊历史(uid, 时间,
                             int(params.get("random") or 0), 条数,
                             方向=params.get("direction") is not False)
    起 = _t.time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, 10.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "SsoGetRoamMsg 无应答", "data": None}
    裸 = 应答[1] if isinstance(应答, tuple) else 应答
    事件, 游标 = 私聊历史转事件(裸 or b"", 自号=int(端.账号) if str(端.账号).isdigit() else 0)
    if 游标.get("result"):
        return {"status": "failed", "retcode": int(游标["result"]),
                "message": "私聊历史被拒：%s（result=%s）"
                           % (游标.get("说明") or "无说明", 游标["result"]),
                "data": {"事件": 事件, "分页": 游标}}
    游标["条数"] = len(事件)
    return {"status": "ok", "retcode": 0, "data": 事件,
            "message": "共 %d 条 · 下一页游标 time=%s random=%s · 到底=%s"
                       % (len(事件), 游标["下一页"]["time"], 游标["下一页"]["random"],
                          游标.get("is_complete"))}


@动作("get_msg")
def 取单条消息(端, params):
    """按 message_id 取单条消息 —— 靠本地索引定位，再去服务端拉回来。

    QQ 没有「给我 id=X 那条」的接口，只有两种按范围拉的：
        群：trpc.msg.register_proxy.RegisterProxy.SsoGetGroupMsg（按群+序号）
        私聊：SsoGetC2cMsg（按对方 uid + 会话序号）
    所以先用 `_查消息` 把 message_id 翻成 (群号/对方, 序号)，再拉那一小段。
    索引里没有就如实回 1404（重启会清索引，这正是以前查不到的原因）。
    """
    from 编解码 import 消息构造 as _造
    from 编解码.消息解析 import 历史转事件, 私聊历史转事件

    mid = params.get("message_id")
    if mid is None:
        raise NotImplementedError("缺 message_id")
    记 = 端._查消息(mid)
    if not 记:
        raise NotImplementedError("本地索引里没有 message_id=%s（重启会清索引；"
                                  "也可以直接给 group_id + message_seq 去 pull" % (mid,))
    群号 = int(记.get("群号") or 0)
    序号 = int(记.get("序号") or 0)
    自号 = int(端.账号) if str(端.账号).isdigit() else 0
    起 = _t.time()
    if 群号 and 序号:
        命令, 体 = _造.构造拉群历史(群号, max(1, 序号 - 2), 序号)
        端.钩子.发包(命令, 体, 想要回包=False)
        应答 = 端._等应答(命令, 10.0, 起=起)
        if not 应答:
            return {"status": "failed", "retcode": 1500,
                    "message": "拉群历史没应答（可能被限流，隔几秒再试）", "data": None}
        事件 = 历史转事件((应答[1] if isinstance(应答, tuple) else 应答) or b"", 自号=自号)
    elif 序号:
        用户号 = int(记.get("用户号") or 0)
        uid = 端.编解码.取uid(用户号) if 用户号 else ""
        if not uid:
            raise NotImplementedError("不知道私聊对方 %s 的 uid" % (用户号,))
        命令, 体 = _造.构造私聊按序号(uid, max(1, 序号 - 2), 序号)
        端.钩子.发包(命令, 体, 想要回包=False)
        应答 = 端._等应答(命令, 10.0, 起=起)
        if not 应答:
            return {"status": "failed", "retcode": 1500,
                    "message": "拉私聊历史没应答（可能被限流，隔几秒再试）", "data": None}
        事件, _ = 私聊历史转事件((应答[1] if isinstance(应答, tuple) else 应答) or b"", 自号=自号)
    else:
        raise NotImplementedError("索引里这条消息没有序号，取不了")

    for ev in 事件:
        if int(ev.get("message_id") or 0) == int(mid) or int(ev.get("message_seq") or 0) == 序号:
            for e in 事件:
                e.pop("post_type", None)
            return {"status": "ok", "retcode": 0, "data": ev}
    事件 = [dict(e) for e in 事件]
    for e in 事件:
        e.pop("post_type", None)
    return {"status": "failed", "retcode": 1404,
            "message": "服务端这一段里没有这条（可能太老/已撤回），附近有 %d 条" % len(事件),
            "data": {"附近": 事件}}


@动作("get_msg_cache", "get_local_msg_history")
def 取本地消息缓存(端, params):
    """从 SQLite 本地缓存查消息历史（不发网络请求，秒回）。

    参数：
      group_id   群号（可选，不传查所有）
      user_id    发送者（可选）
      count      条数（默认 20）
      message_id 单条精确查（给这个就忽略其他条件）
    """
    持 = getattr(端, "持久", None)
    if not 持:
        return {"status": "failed", "retcode": 1500,
                "message": "持久化模块未初始化", "data": None}
    mid = params.get("message_id")
    if mid:
        hit = 持.查消息(mid)
        if hit:
            return {"status": "ok", "retcode": 0, "data": hit}
        return {"status": "failed", "retcode": 1404,
                "message": "本地缓存里没有 message_id=%s" % mid, "data": None}
    群号 = params.get("group_id")
    发送者 = params.get("user_id")
    条数 = int(params.get("count") or 20)
    私聊 = params.get("private") is True
    rows = 持.拉历史(群号=int(群号) if 群号 else None,
                    私聊=私聊,
                    发送者=int(发送者) if 发送者 else None,
                    条数=条数, 倒序=True)
    return {"status": "ok", "retcode": 0,
            "data": {"消息": rows, "条数": len(rows),
                     "统计": 持.统计()}}


@动作("get_uid_map")
def 取uid映射(端, params):
    """查 SQLite 里的 uin↔uid 映射表。

    参数：
      uin  给了就查单个，不给就返回全部
    """
    持 = getattr(端, "持久", None)
    if not 持:
        return {"status": "failed", "retcode": 1500,
                "message": "持久化模块未初始化", "data": None}
    uin = params.get("uin")
    if uin:
        uid = 持.查uid(int(uin))
        return {"status": "ok", "retcode": 0,
                "data": {"uin": int(uin), "uid": uid}}
    return {"status": "ok", "retcode": 0,
            "data": {"映射": 持.全部uid(), "条数": len(持.全部uid())}}


def _解已读回执(裸):
    """SsoReadedReportResp → {"码":, "说明":, "群": {群号: (readSeq, latestSeq)}, "私聊": {...}}"""
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited as _LD

    def _数(条, 号):
        值 = 0
        for f in 条.全部字段:
            if f.字段号 == 号 and f.类型 != _LD:
                值 = f.整数
        return 值

    根 = 线消息.decode(裸 or b"")
    出 = {"码": 0, "说明": "", "群": {}, "私聊": {}}
    if 根 is None:
        return 出
    for f in 根.全部字段:
        if f.类型 == _LD and f.字段号 == 2:
            出["说明"] = (f.字节 or b"").decode("utf-8", "replace")
        elif f.类型 != _LD and f.字段号 == 1:
            出["码"] = f.整数
    for f in 根.全部字段:
        if f.类型 != _LD or f.字段号 not in (3, 4):
            continue
        条 = 线消息.decode(f.字节 or b"")
        if 条 is None:
            continue
        if f.字段号 == 3:
            出["群"][_数(条, 3)] = (_数(条, 4), _数(条, 5))
        else:
            # 私聊回执 #3 是 targetUin（实测常是 0），#4 才是对方 uid —— 两个都当键，
            # 调用方按 uid 或 uin 查都能命中。
            值 = (_数(条, 5), _数(条, 6), _数(条, 7))
            uid键 = ""
            for g in 条.全部字段:
                if g.字段号 == 4 and g.类型 == _LD and g.字节:
                    uid键 = (g.字节 or b"").decode("utf-8", "replace")
            出["私聊"][uid键 or _数(条, 3)] = 值
            if _数(条, 3):
                出["私聊"][_数(条, 3)] = 值
    return 出


@动作("mark_msg_as_read")
def 标记已读(端, params):
    """把会话标成已读 —— SsoReadedReport，两步：先探 latestSeq，再用它确认。

    参数：group_id 或 user_id（也可以给 message_id，从索引里反查是哪个会话）。
    会话已读回执在 QQ 群里对别人可见（「已读」提示），所以这里只在真的落后时才补发。
    """
    from 编解码 import 消息构造 as _造

    群号 = int(params.get("group_id") or 0)
    用户号 = int(params.get("user_id") or 0)
    if params.get("message_id") is not None and not (群号 or 用户号):
        记 = 端._查消息(params.get("message_id"))
        if 记:
            群号 = int(记.get("群号") or 0)
            用户号 = int(记.get("用户号") or 0)
    if not (群号 or 用户号):
        raise NotImplementedError("缺 group_id / user_id（或给一条本地索引里的 message_id）")

    uid = ""
    if 用户号:
        uid = 端.编解码.取uid(用户号) or ""
        if not uid:
            raise NotImplementedError("不知道 user_id=%s 的 uid" % 用户号)

    def _发(群们, 私聊们):
        命令, 体 = _造.构造已读上报(群们, 私聊们)
        起 = _t.time()
        端.钩子.发包(命令, 体, 想要回包=False)
        应答 = 端._等应答(命令, 8.0, 起=起)
        if not 应答:
            return None
        return _解已读回执(应答[1] if isinstance(应答, tuple) else 应答)

    # 第一步：探（lastReadSeq=0 不会把已读位置往回推）
    探 = _发([(群号, 0)] if 群号 else [], [(uid, 0, 0)] if uid else [])
    if 探 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "已读上报没应答（可能被限流，隔几秒再试）", "data": None}
    if 探.get("码"):
        return {"status": "failed", "retcode": int(探["码"]),
                "message": "已读上报被拒：%s" % (探.get("说明") or 探["码"]), "data": None}

    群待补 = []
    私聊待补 = []
    if 群号:
        读, 最新 = 探["群"].get(群号, (0, 0))
        if 最新 > 读:
            群待补.append((群号, 最新))
    if uid:
        读, 最新, 时间 = 探["私聊"].get(uid) or 探["私聊"].get(用户号) or (0, 0, 0)
        if 最新 > 读:
            私聊待补.append((uid, 时间, 最新))

    if not (群待补 or 私聊待补):
        return {"status": "ok", "retcode": 0,
                "data": {"already_read": True, "group_id": 群号 or None,
                         "user_id": 用户号 or None, "探测": 探}}

    # 第二步：用 latestSeq 确认
    确 = _发(群待补, 私聊待补)
    if 确 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "已读确认没应答", "data": {"探测": 探}}
    结果 = {"群_log": {str(k): v for k, v in 探["群"].items()},
            "群_确认": {str(k): v for k, v in 确["群"].items()},
            "群号": 群号 or None, "用户号": 用户号 or None}
    if 群号:
        if 群号 in 确["群"]:
            读, 最新 = 确["群"][群号]
            结果.update({"read_seq": 读, "latest_seq": 最新, "已读到位": 读 >= 最新})
    if 用户号:
        结果["私聊_确认"] = {str(k): v for k, v in 确["私聊"].items()}
    if 确.get("码"):
        return {"status": "failed", "retcode": int(确["码"]),
                "message": "已读确认被拒：%s" % (确.get("说明") or 确["码"]), "data": 结果}
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("get_online_clients")
def 在线设备(端, params):
    """在线设备 —— QQ 只**推送**快照（Event 0x210 / subType 349），没有查询接口。

    所以这里给的是「最近一次推送到的快照」，不是实时查询：
    协议端收到那条推送就存一份（见 协议端.包转事件），这里原样给出。
    从来没收到过推送时返回空表 + 说明，不假装。
    """
    快照 = getattr(端, "_在线设备", None)
    if 快照 is None:
        return {"status": "ok", "retcode": 0,
                "data": {"clients": [], "收到过推送": False},
                "message": "还没收到过在线设备推送（QQ 只在设备变化时推，登录新设备/好友上线才会有）"}
    return {"status": "ok", "retcode": 0,
            "data": {"clients": list(快照), "收到过推送": True, "台数": len(快照)}}


# ---------------------------------------------------------------- 下载 rkey（0x9067_202）
# 图片/视频/语音的 CDN 直链现在都不带 rkey 了，要单独换：
#   req { 1 head{ 1 common{1 requestId=1, 2 command=202},
#                 2 scene{101 requestType=2, 102 businessType=1, 200 sceneType=0},
#                 3 client{1 agentType=2} },
#         4 downloadRkey{ 1 types[] = [10 私聊图, 20 群图, 2 兜底] } }
#   rsp { 1 respHead{2 retCode,3 message}, 4 downloadRkey{1 rkeys[]{1 rkey,2 ttl,5 type}} }
# 字段号取自参照物 proto-defs/oidb-actions/media.ts（NTV2RichMediaReq 那一族）。
RKEY_私聊图, RKEY_群图, RKEY_兜底 = 10, 20, 2


def 取下载rkey(端, 类型们=(RKEY_私聊图, RKEY_群图, RKEY_兜底)):
    """拿一组下载 rkey，返回 {类型: (rkey, 过期秒)}；失败回 {}。给别处复用。"""
    from 编解码 import 消息构造 as _造
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited as _LD

    头 = b"".join([
        _造._字节(1, _造._变长(1, 1) + _造._变长(2, 202)),          # common
        _造._字节(2, _造._变长(101, 2) + _造._变长(102, 1)
                  + _造._变长(200, 0)),                              # scene
        _造._字节(3, _造._变长(1, 2)),                                # client
    ])
    体 = b"".join([
        _造._字节(1, 头),
        _造._字节(4, b"".join(_造._变长(1, int(t)) for t in 类型们)),
    ])
    命令, 外壳 = _造.构造Oidb(36967, 202, 体, 保留=1)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 10.0, 起=起)
    if not 应答:
        return {}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    正文 = b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 4 and f.类型 == _LD:
            正文 = f.字节 or b""
    外层 = 线消息.decode(正文)
    if 外层 is None:
        return {}
    表 = {}
    for f in 外层.全部字段:
        if f.字段号 != 4 or f.类型 != _LD:
            continue
        组 = 线消息.decode(f.字节 or b"")
        for g in (组.全部字段 if 组 is not None else []):
            if g.字段号 != 1 or g.类型 != _LD:
                continue
            项 = 线消息.decode(g.字节 or b"")
            if 项 is None:
                continue
            值, 期, 类 = "", 0, 0
            for k in 项.全部字段:
                if k.类型 == _LD:
                    if k.字段号 == 1:
                        值 = (k.字节 or b"").decode("utf-8", "replace")
                elif k.字段号 == 2:
                    期 = k.整数
                elif k.字段号 == 5:
                    类 = k.整数
            if 值:
                表[类] = (值, 期)
    return 表


@动作("oidb_fetch_download_rkeys")
def 下载rkey(端, params):
    """换下载 rkey（私聊图 10 / 群图 20 / 兜底 2）。"""
    表 = 取下载rkey(端)
    if not 表:
        return {"status": "failed", "retcode": 1500,
                "message": "0x9067_202 没给 rkey（可能被限流，隔几秒再试）", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"rkeys": {str(k): {"rkey": v[0], "ttl": v[1]} for k, v in 表.items()},
                     "私聊图": (表.get(RKEY_私聊图) or ("", 0))[0][:12],
                     "群图": (表.get(RKEY_群图) or ("", 0))[0][:12],
                     "兜底": (表.get(RKEY_兜底) or ("", 0))[0][:12]}}


@动作("oidb_fetch_ai_voice_list")
def AI语音列表(端, params):
    """群里的 AI 语音包列表 —— 0x929d_0。

    2026-11-22 实测：体只要 `{2: 1}`、带保留位，就回明文
        { 1: 分类[]{ 2: 声音[]{ 1 voiceId, 2 {}, 3 试听 wav 直链 } } }
    返回 [{voice_id, sample_url}]，方便以后做「用某个声音说话」。
    """
    from 编解码 import 消息构造 as _造
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited as _LD
    from 编解码.消息解析 import 转字典

    体 = _造._变长(2, int(params.get("chat_type") or 1))
    命令, 外壳 = _造.构造Oidb(37533, 0, 体, 保留=1)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 10.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0x929d_0 无应答", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != _LD:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == _LD:
            正文 = f.字节 or b""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "AI 语音列表被拒（业务码=%s）" % 码, "data": None}
    树 = 转字典(正文 or b"") or {}

    def 首(条, 键):
        值 = 条.get(键) if isinstance(条, dict) else None
        return 值[0] if isinstance(值, list) and 值 else None

    出 = []
    for 分类 in (树.get("1") or []):
        for 声音 in ((分类 or {}).get("2") or []):
            if not isinstance(声音, dict):
                continue
            号 = 首(声音, "1") or ""
            if not 号:
                continue
            出.append({"voice_id": 号, "sample_url": 首(声音, "3") or ""})
    return {"status": "ok", "retcode": 0,
            "data": {"voices": 出, "条数": len(出), "结构": 树 if not 出 else None}}


# ---------------------------------------------------------------- AI 语音合成（0x929b_0）
# 参照物 extras/fetch-ai-voice.ts：req {1 群号, 2 voiceId, 3 文本, 4 chatType, 5 {1 sessionId}}
# 2026-11-22 实测通了：回包里是**一段服务器的 amr 媒体索引**
#   4#1#1#1#1 = {1 字节数, 2 md5, 3 sha1, 4 文件名, ...}
#   4#1#1#2   = fileUuid
#   4#1#1#5   = 604800（7 天有效）
# 也就是「文字 → QQ 自己合成语音」。要把它当语音发出去，还得再走一次下载
# （0x12a9_200 flash download，缺真实 node → 参数已在下面原样给出）。
@动作("oidb_fetch_ai_voice")
def AI语音合成(端, params):
    """让 QQ 用它自己的 AI 声音把文字念出来。参数：text · voice_id · group_id · chat_type。"""
    from 编解码 import 消息构造 as _造
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited as _LD
    from 编解码.消息解析 import 转字典

    文 = str(params.get("text") or "").strip()
    声音 = str(params.get("voice_id") or "").strip()
    if not 文 or not 声音:
        raise NotImplementedError("缺 text / voice_id（voice_id 用 oidb_fetch_ai_voice_list 拿）")
    群号 = int(params.get("group_id") or 0)
    体 = b"".join([
        _造._变长(1, 群号),
        _造._字节(2, 声音.encode("utf-8")),
        _造._字节(3, 文.encode("utf-8")),
        _造._变长(4, int(params.get("chat_type") or 1)),
        _造._字节(5, _造._字节(1, str(params.get("session_id") or "0").encode("utf-8"))),
    ])
    命令, 外壳 = _造.构造Oidb(37531, 0, 体, 保留=1)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 20.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "0x929b_0 无应答（合成可能要等十几秒）", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != _LD:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == _LD:
            正文 = f.字节 or b""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "AI 语音合成被拒（业务码=%s）" % 码, "data": None}
    结构 = 转字典(正文 or b"") or {}

    def 首(条, 键):
        值 = 条.get(键) if isinstance(条, dict) else None
        return 值[0] if isinstance(值, list) and 值 else None

    信息 = None
    try:
        # 实测层级：4[0]#1[0]#1[0]#1[0] = {1 文件信息{1 字节,2 md5,3 sha1,4 文件名,5 类型},
        #                                2 fileUuid, 3 ?, 4 时间, 5 ttl, 7 appId}
        节 = 结构["4"][0]["1"][0]["1"][0]
        文件 = 节["1"][0]
        信息 = {"size": 首(文件, "1"), "md5": 首(文件, "2"), "sha1": 首(文件, "3"),
                "name": 首(文件, "4"), "file_uuid": 首(节, "2"),
                "time": 首(节, "4"), "ttl": 首(节, "5"), "app_id": 首(节, "7"),
                "node": 节}
    except (KeyError, IndexError, TypeError):
        信息 = None
    if not 信息:
        return {"status": "failed", "retcode": 1500,
                "message": "合成回包结构没认出来", "data": {"结构": 结构}}
    信息["voice_id"] = 声音
    信息["备注"] = "只拿到媒体索引；要真把 amr 取回来还得走 0x12a9_200 下载（node 已附在返回里）"
    return {"status": "ok", "retcode": 0, "data": 信息}


# ============================================================================
# 2026-11-27 重构：从 编解码/造包/查询.py 迁来（删掉编解码/造包/ 那层）
# 这 6 个：群历史 / 撤回 / 库密钥 / 合并转发
# ============================================================================

from ._跑 import _发包
from 编解码.线格式层 import WireType_LengthDelimited as _WT, 线消息 as _线


@动作("get_group_msg_history")
def 取群历史(端, params):
    """拉群历史 0x10c0_？：要 message_seq（末位），先查最近序号。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("拉历史缺 group_id")
    末 = int(params.get("message_seq") or 0)
    if not 末:
        末 = 端._最新序号(群号) if hasattr(端, "_最新序号") else 0
    if not 末:
        raise NotImplementedError(
            "不知道这个群的消息序号（先让群里有人说句话，或直接带 message_seq）")
    条数 = int(params.get("count") or 20)
    cmd, body = 消息构造.构造拉群历史(群号, max(1, 末 - 条数), 末)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群历史被拒：%s" % 文, "data": None}
    自号 = int(端.取自己账号() or 0)
    消息们 = 消息解析.历史转事件(正文 or b"", 自号=自号) if 自号 else []
    return {"status": "ok", "retcode": 0,
            "data": {"messages": 消息们,
                     "原始": (正文 or b"").hex(),
                     "字节数": len(正文 or b"")}}


@动作("delete_msg")
def 撤回(端, params):
    """群撤回：group_id + message_seq，或 message_id（自动查索引换）。

    私聊撤回要四元组（随机/客户端序号/时间/序号）——
    只有本机发出去的才有，收到的消息撤不了（OneBot 也这么规定）。
    """
    群号 = params.get("group_id")
    序号 = params.get("message_seq")
    mid = params.get("message_id")
    记 = None
    if not (群号 and 序号) and mid:
        记 = 端._查消息(mid) if hasattr(端, "_查消息") else None
        if not 记:
            raise NotImplementedError(
                "撤回不了：message_id=%s 不在本地索引里；"
                "也可以直接给 group_id + message_seq" % mid)
        群号 = 记.get("群号")
        序号 = 记.get("序号")
        if 记.get("私聊"):
            # 私聊撤回要 (对方uid, 序号, mid, 随机, 时间, 客户端序号)
            if not 记.get("随机"):
                raise NotImplementedError(
                    "这条私聊不是本机发的（收到的消息不带 随机/客户端序号），撤回不了")
            编 = getattr(端, "编解码", None)
            对方uid = 编.取uid(int(记.get("用户号") or 0)) if 编 else ""
            if not 对方uid:
                raise NotImplementedError("私聊撤回还不知道对方 uid（先让 TA 发条消息）")
            cmd, body = 消息构造.构造私聊撤回(
                对方uid, int(记.get("序号") or 0), int(mid),
                int(记["随机"]), int(记.get("时间") or 0),
                int(记.get("客户端序号") or 0))
            try:
                码, _, 文 = _发包(端, cmd, body)
            except (RuntimeError, TimeoutError) as e:
                return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
            if 码:
                return {"status": "failed", "retcode": int(码),
                        "message": "私聊撤回被拒：%s" % 文, "data": None}
            return {"status": "ok", "retcode": 0, "data": {"done": True}}
    if not (群号 and 序号):
        raise NotImplementedError("撤回不了：缺 group_id 或 message_seq（或给 message_id）")
    cmd, body = 消息构造.构造群撤回(int(群号), int(序号))
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "撤回被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0, "data": {"done": True}}


@动作("get_db_key", "q_raw_dbkey")
def 取库密钥(端, params):
    """从 nt_db 头部抠 KDF salt，再问 QQ 要 dbKey。"""
    路 = params.get("db_path") or 消息构造.默认消息库路径() \
        if hasattr(消息构造, "默认消息库路径") else params.get("db_path") or ""
    if not 路:
        raise NotImplementedError("缺 db_path")
    try:
        salt = 消息构造.取库盐(路)
    except OSError as e:
        return {"status": "failed", "retcode": 1404,
                "message": "读不到库文件 %s：%s" % (路, e), "data": None}
    if not salt:
        return {"status": "failed", "retcode": 1404,
                "message": "%s 头部偏移 47 处不是 128 字符 hex 盐" % 路, "data": None}
    cmd, body = 消息构造.构造取库密钥(salt)
    try:
        码, 正文, 文 = _发包(端, cmd, body, 要头=False)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "0xcde_2 应答说不行：%s" % 文, "data": None}
    # 应答体里 #4 是 { 2: { 1: dbKey } }，两层 #2 / #1 才到 hex 字符串
    密钥 = ""
    内 = _线.decode(正文 or b"")
    for f in (内.全部字段 if 内 is not None else []):
        if f.字段号 != 2 or f.类型 != _WT:
            continue
        层 = _线.decode(f.字节 or b"")
        for g in (层.全部字段 if 层 is not None else []):
            if g.字段号 == 1 and g.类型 == _WT and g.字节:
                try:
                    密钥 = g.字节.decode("ascii")
                except UnicodeDecodeError:
                    密钥 = ""
    return {"status": "ok", "retcode": 0,
            "data": {"db_key": 密钥, "salt": salt}}


@动作("get_forward_msg", "q_raw_forward")
def 取合并转发(端, params):
    res = params.get("id") or params.get("res_id") or ""
    自己uid = 编解码器(端).取uid(端.取自己账号() or 0) \
        if hasattr(端, "取自己账号") else ""
    if not (res and 自己uid):
        raise NotImplementedError("合并转发缺 res_id 或自己的 uid")
    cmd, body = 消息构造.构造取合并转发(res, 自己uid)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "取合并转发被拒：%s" % 文, "data": None}
    解 = 端._解合并转发(正文) if hasattr(端, "_解合并转发") else None
    return {"status": "ok", "retcode": 0,
            "data": 解 if 解 is not None else {"原始": (正文 or b"").hex(),
                                              "字节数": len(正文 or b"")}}


def 编解码器(端):
    return getattr(端, "编解码", None) or 端


@动作("fetch_ptt_text", "get_ptt_text", "get_record_text")
def 语音转文字(端, params):
    """把语音消息转成文字。参数 message_id（必填）。

    流程：
      1. 消息缓存（SQLite 消息历史）里按 message_id 找 record 段元数据
      2. 调 pttTrans.Trans{C2C,Group}PttReq 发元数据
      3. 响应里直接拿 text（同步路径；异步 push 那条暂时没做）
    """
    from 服务 import 语音转写
    mid = params.get("message_id") or params.get("msg_id")
    if not mid:
        return {"status": "failed", "retcode": 1400,
                "message": "fetch_ptt_text 要 message_id", "data": None}
    try:
        结果 = 语音转写.转写(端, int(mid))
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("translate_en2zh", "en2zh")
def 英翻中(端, params):
    """英文翻译成中文（0x990_2）。"""
    words = params.get("words") or [params.get("text")]
    words = [w for w in words if w]
    if not words:
        return {"status": "failed", "retcode": 1400, "message": "缺 words/text", "data": None}
    翻译体 = b"".join([
        消息构造._字节(1, b"en"),
        消息构造._字节(2, b"zh"),
        *[消息构造._字节(3, w.encode()) for w in words],
    ])
    body = b"".join([
        消息构造._字节(2, 翻译体),
        消息构造._变长(10, 1),
        消息构造._变长(12, 1),
    ])
    cmd, oidb = 消息构造.构造Oidb(0x990, 2, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码), "message": f"翻译被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}
