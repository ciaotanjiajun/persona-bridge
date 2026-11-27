#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""好友 域接口 —— 陆续往里加，用 @动作("名字") 注册。"""

import time as _t

from .注册 import 动作
from 编解码 import 消息构造
from 编解码.线格式层 import WireType_LengthDelimited, 线消息


def _剥正文(端, 命令, 体, 超时=8.0):
    """发一个 Oidb 请求，返回 (服务端业务码 #3, #4 的正文)。"""
    起 = _t.time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    if not 应答:
        return None, b""
    裸 = 应答[1] if isinstance(应答, tuple) else 应答
    根 = 线消息.decode(裸 or b"")
    业务码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            业务码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    return 业务码, 正文


@动作("get_friend_list", "oidb_fetch_friend_list_page")
def 好友列表(端, params):
    """好友列表 —— FetchFriendListPage 0xfd4_1

    这条链上踩过两个坑，都是「看着像没权限，其实是自己编码错」：

      1. **字段 10001/10002/10003 的 tag 是三字节 varint**（0x8a 0xf1 0x04）。
         以前这一片接口一律按「空体」探测，回的都是业务码，就被记成"响应加密"了。
      2. **repeated 是逐元素带 tag 的，不是 packed**。按 packed 写回 160101004。

    两个都对上之后，只发 `#2 friendCount` 就能拿 uin/uid；
    带上 `#10001`（要哪些资料键）连昵称/备注/等级/所在地一起回来。

    本条只吐 uid/uin 这套骨架，昵称之类优先从本地名单快照补（快照是桥接来的，字段更全）。
    翻页：回包 `#2` 是 cookie，回填请求的 `#5`；没有 cookie 或这页没人就是到底了。
    """
    每页 = int(params.get("count") or 300)
    好友 = []
    见过 = set()
    cookie = b""
    while True:
        # 构造器给的是**整包**（含 #1/#2/#4 外壳），直接发；当初剥成 #4 再发，
        # 等于把外壳丢了 —— 回 236，看着像限频，其实是发了个空壳。
        命令, 外壳 = 消息构造.构造好友列表(每页, cookie)
        业务码, 正文 = _剥正文(端, 命令, 外壳)
        if 业务码 is None:
            return {"status": "failed", "retcode": 1500,
                    "message": "0xfd4_1 无应答", "data": None}
        if 业务码:
            return {"status": "failed", "retcode": int(业务码),
                    "message": "好友列表被拒（服务端业务码=%s）" % 业务码,
                    "data": {"已取": len(好友)}}
        根 = 线消息.decode(正文)
        新cookie = b""
        本页 = 0
        for f in (根.全部字段 if 根 is not None else []):
            if f.字段号 == 2 and f.类型 == WireType_LengthDelimited:
                新cookie = f.字节 or b""
            elif f.字段号 == 101 and f.类型 == WireType_LengthDelimited:
                项 = {"user_id": 0, "uid": "", "属性": {}}
                内 = 线消息.decode(f.字节 or b"")
                for g in (内.全部字段 if 内 is not None else []):
                    if g.字段号 == 3 and g.类型 != WireType_LengthDelimited:
                        项["user_id"] = g.整数
                    elif g.字段号 == 1 and g.类型 == WireType_LengthDelimited:
                        项["uid"] = (g.字节 or b"").decode("ascii", "ignore")
                    elif g.字段号 == 10001 and g.类型 == WireType_LengthDelimited:
                        属性 = 线消息.decode(g.字节 or b"")
                        码, 值 = 0, b""
                        for h in (属性.全部字段 if 属性 is not None else []):
                            if h.字段号 == 1 and h.类型 != WireType_LengthDelimited:
                                码 = h.整数
                            elif h.字段号 == 2:
                                值 = h.字节 if h.类型 == WireType_LengthDelimited else h.整数
                        项["属性"][码] = 值.hex() if isinstance(值, bytes) else 值
                好友.append(项)
                见过.add(项["user_id"])
                本页 += 1
        if not 新cookie or 新cookie == cookie or 本页 == 0:
            break
        cookie = 新cookie

    # 昵称/备注/分组这些快照里有更全的，按 uin 合进来
    快照 = {}
    try:
        快照 = {int(x.get("user_id") or 0): x for x in (端._读快照() or {}).get("好友") or []}
    except (TypeError, ValueError, AttributeError):
        pass
    for 项 in 好友:
        补 = 快照.get(项["user_id"])
        if not 补:
            continue
        for 键 in ("nickname", "remark", "category_id", "long_nick", "sex", "age", "level"):
            if 键 in 补 and 键 not in 项:
                项[键] = 补[键]
    缺 = [x for x in 快照.values() if int(x.get("user_id") or 0) not in 见过]
    return {"status": "ok", "retcode": 0, "data": 好友 + 缺}


# ---------------------------------------------------------------- 用户资料 0xfe1_2
# 属性码 → 含义（从参照物 deserializeWithFallback 里一个个对出来的）
属性码 = {
    103: "remark", 102: "sign", 20002: "nickname", 27394: "qid",
    101: "avatar", 20009: "sex", 20037: "age", 105: "level",
    20031: "birthday", 20020: "?", 20003: "?", 20026: "?",
    27372: "?", 27406: "?", 41756: "?", 41757: "?", 42241: "?",
    40410: "qidianCrewFlag", 42031: "qidianMasterFlag",
}
资料键 = [20002, 27394, 20009, 20031, 101, 103, 102, 20020, 20003, 20026,
         105, 27372, 27406, 20037, 41756, 41757, 42241, 40410, 42031]


def _取属性(根):
    """把 properties 拆成 {属性码: 值}；数字和字节分开解，别指望转字典认出中文。"""
    数字, 字节 = {}, {}
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 1 and f.类型 == WireType_LengthDelimited:      # numberProperties[]
            码, 值 = 0, 0
            内 = 线消息.decode(f.字节 or b"")
            for g in (内.全部字段 if 内 is not None else []):
                if g.类型 != WireType_LengthDelimited:
                    码, 值 = (g.整数, 值) if g.字段号 == 1 else (码, g.整数)
            数字[码] = 值
        elif f.字段号 == 2 and f.类型 == WireType_LengthDelimited:    # bytesProperties[]
            码, 值 = 0, b""
            内 = 线消息.decode(f.字节 or b"")
            for g in (内.全部字段 if 内 is not None else []):
                if g.字段号 == 1 and g.类型 != WireType_LengthDelimited:
                    码 = g.整数
                elif g.字段号 == 2 and g.类型 == WireType_LengthDelimited:
                    值 = g.字节 or b""
            字节[码] = 值
    return 数字, 字节


def _头像(字节):
    """101 号属性是 AvatarInfo，头像 url 在 #5；参照物在后面直接拼 "640"。"""
    if not 字节:
        return ""
    内 = 线消息.decode(字节)
    for f in (内.全部字段 if 内 is not None else []):
        if f.字段号 == 5 and f.类型 == WireType_LengthDelimited:
            return (f.字节 or b"").decode("utf-8", "ignore") + "640"
    return ""


def _资料转字典(结果):
    项 = {"user_id": 0, "uid": "", "nickname": "", "remark": "", "qid": "",
          "sex": "unknown", "age": 0, "sign": "", "avatar": "", "level": 0}
    for f in (结果.全部字段 if 结果 is not None else []):
        if f.字段号 == 1 and f.类型 == WireType_LengthDelimited:
            项["uid"] = (f.字节 or b"").decode("ascii", "ignore")
        elif f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            项["user_id"] = f.整数
        elif f.字段号 == 2 and f.类型 == WireType_LengthDelimited:
            数字, 字节 = _取属性(线消息.decode(f.字节 or b""))
            for 码, 名 in 属性码.items():
                if 码 in 字节 and 名 in 项:
                    try:
                        项[名] = 字节[码].decode("utf-8")
                    except UnicodeDecodeError:
                        pass
            项["avatar"] = _头像(字节.get(101, b""))
            if 20009 in 数字:
                项["sex"] = {1: "male", 2: "female"}.get(数字[20009], "unknown")
            项["age"] = 数字.get(20037, 0)
            项["level"] = 数字.get(105, 0)
            生 = 字节.get(20031, b"")
            if len(生) == 4:
                年 = (生[0] << 8) | 生[1]
                项["birthday"] = {"year": 年, "month": 生[2], "day": 生[3]}
    return 项


def _查资料(端, uid, 键=None):
    """0xfe1_2：**uid 形态**（#1 写字节串）才回数据。

    踩过的坑：`#1` 写 uin（数字）一直回业务码 316，看着像没权限；
    参照物其实有两套 spec（FetchUserProfile 用 uin、FetchUserProfileByUid 用 uid），
    wire type 不同 —— 服务端按字节串才认。改用 uid 立刻 0 + 资料。
    """
    体 = 消息构造._字节(1, uid.encode()) + b"".join(
        消息构造._字节(3, 消息构造._变长(1, 码)) for 码 in (键 or 资料键))
    # 保留位（OidbBase #12）**不能带**：参照物里 uin 形态才设 uinForm，
    # uid 形态不设。带上会回一个不相干的条目（uin=117 这种），比报错还误导。
    命令, 外壳 = 消息构造.构造Oidb(4065, 2, 体)
    业务码, 正文 = _剥正文(端, 命令, 外壳)
    if 业务码 is None:
        return None, "无应答"
    if 业务码:
        return None, "服务端业务码=%s" % 业务码
    根 = 线消息.decode(正文)
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 1 and f.类型 == WireType_LengthDelimited:
            return _资料转字典(线消息.decode(f.字节 or b"")), ""
    return None, "回包里没有资料条目"


def 编解码器(端):
    """uid 表挂在**编解码器**（协议端.py 的造包类）上，不在协议端身上，
    以前这里直接 端.取uid 撞过 AttributeError。"""
    for 源 in (getattr(端, "编解码", None), 端):
        if 源 is not None and hasattr(源, "取uid"):
            return 源
    return None


def 要uid(端, uin):
    器 = 编解码器(端)
    return (器.取uid(int(uin)) if 器 else "") or ""


def 补齐uid(端):
    """一次 0xfd4_1 把整份好友的 uin→uid 灌进表里。

    为什么要补：以前 uid 只能等 TA 在群里说句话才攒得到（收包里的 MsgPush 带两套号）。
    好友列表本来就一次给全，进来就记下来，陌生人资料/点赞才不会卡在"还不知道 uid"。
    每个进程只补一次，失败也不反复要（避免被服务端限频）。
    """
    器 = 编解码器(端)
    if 器 is None or getattr(器, "_uid已补", False):
        return
    器._uid已补 = True
    try:
        清单 = 好友列表(端, {"count": 300})
    except Exception:  # noqa: BLE001
        return
    for 项 in (清单.get("data") or []) if isinstance(清单, dict) else []:
        if 项.get("user_id") and 项.get("uid"):
            器.记uid(项["user_id"], 项["uid"])


@动作("get_stranger_info", "oidb_fetch_user_profile")
def 陌生人资料(端, params):
    """按 uin 查资料；uin → uid 靠本地样本表（取uid），样本里没有就如实说。"""
    uin = int(params.get("user_id") or 0)
    if not uin:
        raise NotImplementedError("缺 user_id")
    uid = 要uid(端, uin)
    if not uid:
        补齐uid(端)                      # 好友列表里一次拿全，省得干等 TA 说话
        uid = 要uid(端, uin)
    if not uid:
        return {"status": "failed", "retcode": 1404,
                "message": "还不知道 user_id=%s 的 uid（先让 TA 说句话）" % uin,
                "data": None}
    资料, 错 = _查资料(端, uid)
    if 资料 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "0xfe1_2 取资料失败：%s" % 错, "data": None}
    资料["user_id"] = 资料.get("user_id") or uin
    return {"status": "ok", "retcode": 0, "data": 资料}


@动作("oidb_fetch_user_profile_by_uid")
def 按uid查资料(端, params):
    """直接给 uid（u_xxx）查资料，省掉 uin→uid 那一步。"""
    uid = str(params.get("uid") or params.get("user_id") or "")
    if not uid.startswith("u_"):
        raise NotImplementedError("缺 uid（形如 u_xxx；用 get_stranger_info 传 uin 也行）")
    资料, 错 = _查资料(端, uid)
    if 资料 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "0xfe1_2 取资料失败：%s" % 错, "data": None}
    return {"status": "ok", "retcode": 0, "data": 资料}


@动作("get_unidirectional_friend_list", "oidb_get_unidirectional_friend_list")
def 单向好友(端, params):
    """单向好友（我删了对方、对方还留着我 的那批）—— 0xe17_0

    这条跟别的 Oidb 长得不一样，两处都得照参照物：

      1. **wireName 不是 `OidbSvcTrpcTcp.0xe17_0`**，是
         `MQUpdateSvc_com_qq_ti.web.OidbSvc.0xe17_0`。以前按通用规律拼，
         一直"无应答"，其实命令名根本没这个人。
      2. 请求体是 `{ #2 subCommand, #3 json 字符串 }` —— 业务参数是**JSON**，不是 protobuf。
         字段：uint64_uin / uint64_top / uint32_req_num / bytes_cookies（都是字符串数字）。

    回包 `#3` 业务码、`#4` 错误文案、`#5` JSON（ActionStatus=OK 才算成功，
    rpt_block_list 才是名单）。
    """
    import json as _json

    # 编解码器.账号要等第一次发包才学到，冷启动时是 0 —— 用协议端的取自己账号()
    自己 = int(端.取自己账号() or 0) if hasattr(端, "取自己账号") else 0
    if not 自己:
        raise NotImplementedError("还不知道自己的账号")
    请求 = {"uint64_uin": str(自己), "uint64_top": 0,
            "uint32_req_num": int(params.get("count") or 99), "bytes_cookies": ""}
    命令 = "MQUpdateSvc_com_qq_ti.web.OidbSvc.0xe17_0"
    体 = 消息构造._变长(2, 0) + 消息构造._字节(3, _json.dumps(请求).encode())

    起 = _t.time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "%s 无应答" % 命令, "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    业务码, 文案, 正文 = 0, "", ""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            业务码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = (f.字节 or b"").decode("utf-8", "ignore")     # JSON 在 #4
        elif f.字段号 == 2 and f.类型 == WireType_LengthDelimited:
            文案 = (f.字节 or b"").decode("utf-8", "ignore")
    if 业务码:
        return {"status": "failed", "retcode": int(业务码),
                "message": "单向好友被拒：%s" % (文案 or 业务码), "data": None}
    try:
        解 = _json.loads(正文 or "{}")
    except ValueError:
        return {"status": "failed", "retcode": 1500,
                "message": "回包不是 JSON：%s" % (正文[:80] or "空"), "data": None}
    if 解.get("ActionStatus") not in (None, "OK") or 解.get("ErrorCode"):
        return {"status": "failed", "retcode": int(解.get("ErrorCode") or 0),
                "message": "单向好友查询失败：%s" % (解.get("ErrorInfo") or ""), "data": None}
    名单 = 解.get("rpt_block_list") or []
    出 = []
    for 项 in 名单 if isinstance(名单, list) else []:
        号 = 0
        for 键 in ("uint64_uin", "uin", "uint64_uid"):
            值 = 项.get(键) if isinstance(项, dict) else None
            if 值 and str(值).isdigit():
                号 = int(值)
                break
        出.append({"user_id": 号, "原始": 项})
    return {"status": "ok", "retcode": 0, "data": 出}


@动作("oidb_get_stranger_status")
def 在线状态(端, params):
    """对方在线状态 —— GetStrangerStatus 0xfe1_2（**uin 形态**）

    和取资料同一条命令、同一个 subCommand，但两套 spec：
        · 取资料  → `#1` 写 uid 字节串，`uinForm` 没开
        · 取状态  → `#1` 写 uin 数字，`uinForm = true`（要带 OidbBase #12 保留位）
    以前 uin 形态回 316 就是漏了保留位。

    属性码 27372 是「在线状态字」，参考「参照物 unpackStatusWord」：
        v <= 10 → status = v*10（10 在线 / 20 离开 / 30 忙碌… ），否则是扩展状态字。
    """
    uin = int(params.get("user_id") or 0)
    if not uin:
        raise NotImplementedError("缺 user_id")
    体 = 消息构造._变长(1, uin) + 消息构造._字节(3, 消息构造._变长(1, 27372))
    命令, 外壳 = 消息构造.构造Oidb(4065, 2, 体, 保留=1)
    业务码, 正文 = _剥正文(端, 命令, 外壳)
    if 业务码 is None:
        return {"status": "failed", "retcode": 1500, "message": "0xfe1_2 无应答", "data": None}
    if 业务码:
        return {"status": "failed", "retcode": int(业务码),
                "message": "在线状态被拒（业务码=%s）" % 业务码, "data": None}
    根 = 线消息.decode(正文)
    值 = None
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited:
            continue
        条目 = 线消息.decode(f.字节 or b"")
        for g in (条目.全部字段 if 条目 is not None else []):
            if g.字段号 != 2 or g.类型 != WireType_LengthDelimited:
                continue
            属性 = 线消息.decode(g.字节 or b"")
            for h in (属性.全部字段 if 属性 is not None else []):
                if h.字段号 != 1 or h.类型 != WireType_LengthDelimited:
                    continue
                一 = 线消息.decode(h.字节 or b"")
                码, 数 = 0, 0
                for k in (一.全部字段 if 一 is not None else []):
                    if k.类型 == WireType_LengthDelimited:
                        continue
                    if k.字段号 == 1:
                        码 = k.整数
                    elif k.字段号 == 2:
                        数 = k.整数
                if 码 == 27372:
                    值 = 数
    if 值 is None:
        return {"status": "failed", "retcode": 1404,
                "message": "回包里没有在线状态属性（可能对方隐身）", "data": None}
    if 值 <= 10:
        状态, 扩展 = 值 * 10, 0
    else:
        状态, 扩展 = 10, (值 & 0xFF00) + ((值 >> 16) & 0xFF)
    return {"status": "ok", "retcode": 0, "data": {
        "user_id": uin, "status": 状态, "ext_status": 扩展, "原始": 值}}


@动作("oidb_fetch_user_profile")
def 按uin查资料(端, params):
    """按 uin 直接查资料 —— 0xfe1_2 的 **uin 形态**（带 #12 保留位）。

    和 uid 形态的区别只有一个：`#1` 写数字 uin 还是字节串 uid。
    好处是不用先有 uid 表，生人也能查。

    **查自己不回**（业务码 316），要查自己就走 uid 形态 —— 这也是当初误以为
    "uin 形态不通"的原因。
    """
    uin = int(params.get("user_id") or 0)
    if not uin:
        raise NotImplementedError("缺 user_id")
    体 = 消息构造._变长(1, uin) + b"".join(
        消息构造._字节(3, 消息构造._变长(1, 码)) for 码 in 资料键)
    命令, 外壳 = 消息构造.构造Oidb(4065, 2, 体, 保留=1)
    业务码, 正文 = _剥正文(端, 命令, 外壳)
    if 业务码 is None:
        return {"status": "failed", "retcode": 1500, "message": "0xfe1_2 无应答", "data": None}
    if 业务码 == 316:
        uid = 要uid(端, uin)
        if not uid:
            补齐uid(端)
            uid = 要uid(端, uin)
        if uid:
            资料, 错 = _查资料(端, uid)
            if 资料:
                资料["user_id"] = 资料.get("user_id") or uin
                return {"status": "ok", "retcode": 0, "data": 资料}
        return {"status": "failed", "retcode": 316,
                "message": "uin 形态被拒（查自己会这样），且没有 uid 可退回", "data": None}
    if 业务码:
        return {"status": "failed", "retcode": int(业务码),
                "message": "取资料被拒（业务码=%s）" % 业务码, "data": None}
    根 = 线消息.decode(正文)
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 1 and f.类型 == WireType_LengthDelimited:
            资料 = _资料转字典(线消息.decode(f.字节 or b""))
            资料["user_id"] = 资料.get("user_id") or uin
            return {"status": "ok", "retcode": 0, "data": 资料}
    return {"status": "failed", "retcode": 1404, "message": "回包里没有资料条目", "data": None}


# 别的域（群管、点赞…）也要 uin→uid，公开别名放这儿，别再各抄一份
_编解码 = 编解码器
_要uid = 要uid
_补齐uid = 补齐uid


def uid由uin(端, uin):
    """uin → uid 的最后一道兜底：直接问 0xfe1_2（uin 形态）。

    参照物的身份服务就是这么做的（`identity.resolveUid`）：
        缓存 → 群成员列表 → **fetchProfile(uin)** → 拿 .uid
    我们以前只做到前两步，所以"没在名单里的人"永远解析不到 uid
    （比如刚进群还没说话的、或者刚被踢掉的）。
    查自己会回 316，那就退回 uid 形态 —— 自己本来就有 uid。
    """
    uin = int(uin or 0)
    if not uin:
        return ""
    自己要 = 要uid(端, uin)
    if 自己要:
        return 自己要
    体 = 消息构造._变长(1, uin) + b"".join(
        消息构造._字节(3, 消息构造._变长(1, 码)) for 码 in 资料键)
    命令, 外壳 = 消息构造.构造Oidb(4065, 2, 体, 保留=1)
    业务码, 正文 = _剥正文(端, 命令, 外壳)
    if 业务码:
        return ""
    根 = 线消息.decode(正文)
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited:
            continue
        条目 = 线消息.decode(f.字节 or b"")
        for g in (条目.全部字段 if 条目 is not None else []):
            if g.字段号 == 1 and g.类型 == WireType_LengthDelimited:
                uid = (g.字节 or b"").decode("ascii", "ignore")
                if uid.startswith("u_"):
                    器 = 编解码器(端)
                    if 器 is not None and hasattr(器, "记uid"):
                        器.记uid(uin, uid)      # 顺手记进表，下次不用再问
                    return uid
    return ""


# ============================================================================
# 2026-11-27 重构：从 编解码/造包/好友.py 迁来（删掉编解码/造包/ 那层）
# 这 7 个：备注、分组、删好友、清备注、好友申请、陌生申请列表/处理
# ============================================================================

from ._跑 import _发包


@动作("set_friend_remark")
def 设好友备注(端, params):
    号 = int(params.get("user_id") or 0)
    uid = 编解码器(端).取uid(号)
    if not uid:
        raise NotImplementedError("不知道 user_id=%s 的 uid" % 号)
    cmd, body = 消息构造.构造设好友备注(
        号, uid, params.get("remark") or params.get("备注") or "")
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "设好友备注被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0, "data": {"done": True}}


@动作("set_friends_category")
def 设好友分组(端, params):
    uid = 编解码器(端).取uid(params.get("user_id"))
    if not uid:
        raise NotImplementedError("不知道 user_id 的 uid")
    cmd, body = 消息构造.构造设好友分组(uid, int(params.get("category_id") or 0))
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "设好友分组被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0, "data": {"done": True}}


@动作("delete_friend")
def 删好友(端, params):
    目标 = params.get("user_id")
    if not 目标:
        raise NotImplementedError("删好友缺 user_id")
    uid = 编解码器(端).取uid(int(目标))
    if not uid:
        raise NotImplementedError("不知道 user_id=%s 的 uid" % 目标)
    cmd, body = 消息构造.构造删好友(uid)
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "删好友被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0, "data": {"done": True}}


@动作("clear_friend_remark")
def 清好友备注(端, params):
    目标 = params.get("user_id")
    if not 目标:
        raise NotImplementedError("清备注缺 user_id")
    uid = 编解码器(端).取uid(int(目标))
    if not uid:
        raise NotImplementedError("不知道 user_id=%s 的 uid" % 目标)
    cmd, body = 消息构造.构造清好友备注(uid)
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "清备注被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0, "data": {"done": True}}


@动作("set_friend_add_request")
def 好友申请处理(端, params):
    uid = 编解码器(端).取uid(params.get("user_id") or params.get("flag"))
    if not uid:
        raise NotImplementedError(
            "不知道要处理谁的申请：flag 里没有 uid，user_id 也查不到")
    cmd, body = 消息构造.构造好友申请处理(uid, bool(params.get("approve", True)))
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "好友申请处理被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"done": True, "approve": bool(params.get("approve", True))}}


@动作("get_doubt_friends_add_request")
def 陌生申请列表(端, params):
    """陌生人申请（可能认识的人）。

    以前这里报"应答是 trpc-sso 密文"是**错的** —— 我们请求构造得不对
    （少了外层 #1=1），服务端只回空 body，我们当成密文。按 NRM 的
    GetDoubtBuddyReq 重写（0xd69_0）后能拿到结构化的列表。
    """
    cmd, body = 消息构造.构造陌生申请列表(
        int(params.get("count") or 20), params.get("cookie") or b"")
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "陌生申请列表被拒：%s" % 文, "data": None}
    解 = 消息构造.解陌生申请列表(正文 or b"")
    return {"status": "ok", "retcode": 0,
            "data": {"requests": 解["列表"], "reason": 解["理由"],
                     "状态": 解["状态"],
                     "字节数": len(正文 or b"")}}


@动作("set_doubt_friends_add_request")
def 陌生申请处理(端, params):
    uid = params.get("flag") or params.get("user_id")
    if not uid:
        raise NotImplementedError("缺 flag 或 user_id")
    同意 = bool(params.get("approve", True))
    if 同意:
        cmd, body = 消息构造.构造陌生申请同意(uid)
    else:
        cmd, body = 消息构造.构造陌生申请拒绝(uid)
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "陌生申请处理被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"done": True, "approve": 同意}}
