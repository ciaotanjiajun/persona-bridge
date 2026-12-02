#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群管 域动作 —— 参数归一 + 调服务 + 翻字典。

协议细节在 `服务/群管/*`（一个服务一个文件）。写操作的目标一律先换成 **uid**：
QQ 现在只认 u_xxx，传 uin 会回业务码（我们在这上面浪费过一天）。

诚实标注：禁言/踢人/设管理/改名/退群这些**只在结构上对齐了参照物**，
没在真群上跑过（要管理员权限，不拿用户的群当试验田）。
"""

import 服务

from .注册 import 动作
from .好友 import 补齐uid, uid由uin, 要uid
from 服务.规格 import 规格定义
from 编解码 import 消息构造
from 编解码.线格式层 import WireType_LengthDelimited, 线消息


def _跑(端, 名字, 参数):
    if not 服务.表:
        服务.载入()
    规格 = 服务.拿(名字)
    if 规格 is None:
        raise NotImplementedError("服务层里没有「%s」" % 名字)
    return 规格定义.执行(端, 规格, 参数)


def _失败(结果):
    return {"status": "failed", "retcode": int(结果.get("业务码") or 0) or 1500,
            "message": 结果.get("错误") or "调用失败", "data": None}


def _ok(结果):
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


def _目标uid(端, 群号, uin):
    """uin → uid，缺就先用好友/群成员把表补一次。"""
    uid = 要uid(端, uin)
    if uid:
        return uid
    补齐uid(端)
    uid = 要uid(端, uin)
    if uid:
        return uid
    # 群成员列表里也有 uid（进了群还没说过话的人只能从这儿拿）
    # 注意：get_group_member_list 是协议端里的**硬编码分支**，不在 接口注册 表里，
    # 从注册表拿永远是 None —— 之前就是这里拿不到，踢人时一直报"还不知道 uid"。
    成员 = []
    try:
        if hasattr(端, "_Oidb群成员"):
            成员 = 端._Oidb群成员(群号) or []
        else:
            成员 = (端.处理动作("get_group_member_list",
                                {"group_id": 群号}).get("data") or [])
    except Exception:  # noqa: BLE001
        成员 = []
    for m in 成员:
        if int(m.get("user_id") or 0) == int(uin) and m.get("uid"):
            return m["uid"]
    # 最后一道：直接问 0xfe1_2（参照物 identity.resolveUid 的 fetchProfile 那步）
    return uid由uin(端, uin)


# ---------------------------------------------------------------- 群列表
@动作("get_group_list", "oidb_fetch_group_list")
def 群列表(端, params):
    """群列表 —— 0xfe5_2 的开关表全置 1；拿不到就退回桥接/名单快照。"""
    if not 服务.表:
        服务.载入()
    群 = _群列表Oidb(端, params)
    if 群:
        return {"status": "ok", "retcode": 0, "data": 群}
    if hasattr(端, "_桥接群列表"):
        快 = 端._桥接群列表()
        if 快:
            return {"status": "ok", "retcode": 0, "data": 快}
    快照 = (端._读快照() or {}).get("群") if hasattr(端, "_读快照") else None
    if 快照:
        return {"status": "ok", "retcode": 0, "data": 快照}
    return {"status": "failed", "retcode": 1500,
            "message": "群列表取不到（Oidb/桥接/快照都空）", "data": []}


def _群列表Oidb(端, params):
    """群列表还是走老的整包构造（这一族有 33+8+2 个开关，等会儿再搬进服务层）。"""
    开 = [1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
          22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 5001]
    内 = 消息构造._字节(1, b"".join(消息构造._变长(号, 1) for 号 in 开))
    内 += 消息构造._字节(2, 消息构造._变长(3, 1))
    内 += 消息构造._字节(3, 消息构造._变长(5, 1) + 消息构造._变长(6, 1))
    命令, 外壳 = 消息构造.构造Oidb(4069, 2, 消息构造._字节(1, 内), 保留=1)
    业务码, 正文, _ = 规格定义.剥壳(_发(端, 命令, 外壳))
    if 业务码 or not 正文:
        return []
    根 = 线消息.decode(正文)
    出 = []
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 != 2 or f.类型 != WireType_LengthDelimited:
            continue
        条 = 线消息.decode(f.字节 or b"")
        信息 = 线消息.decode(规格定义.取字节(条, 4))
        项 = {"group_id": 规格定义.取变长(条, 3),
              "group_name": 规格定义.取文本(信息, 5),
              "member_count": 规格定义.取变长(信息, 4),
              "member_max": 规格定义.取变长(信息, 3),
              "create_time": 规格定义.取变长(信息, 2),
              "question": 规格定义.取文本(信息, 19),
              "owner_uid": 规格定义.取文本(线消息.decode(规格定义.取字节(信息, 1)), 2),
              "remark": 规格定义.取文本(条, 5),
              # 全员禁言标志在**群信息 #10**（开=0xFFFFFFFF，关=字段不出现）。
              # 这个位是 A/B 对比出来的：开一次/关一次，看哪个字段翻了。
              "mute_all": 规格定义.取变长(信息, 10) == 4294967295}
        if 项["group_id"]:
            出.append(项)
    return 出


def _发(端, 命令, 外壳, 超时=8.0):
    import time as _t
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    return (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""


# ---------------------------------------------------------------- 查询类
@动作("get_at_all_remain", "oidb_get_at_all_remain")
def 艾特全体剩余(端, params):
    """还能量几次 @全体 —— 0x8a7_0。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    自己 = int(端.取自己账号() or 0) if hasattr(端, "取自己账号") else 0
    if not 自己:
        raise NotImplementedError("还不知道自己的账号")
    结果 = _跑(端, "艾特全体", {"group_id": 群号, "uin": 自己})
    if not 结果["ok"]:
        return _失败(结果)
    return _ok(结果)


@动作("oidb_fetch_group_ext_info")
def 群扩展信息(端, params):
    """群的扩展开关 —— 0xef0_1。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    结果 = _跑(端, "群扩展信息", {"group_id": 群号})
    if not 结果["ok"]:
        return _失败(结果)
    return _ok(结果)


@动作("oidb_get_admin_permissions")
def 管理权限(端, params):
    """某人在群里的管理权限位 —— 0x9164_2（要管理员）。"""
    群号 = int(params.get("group_id") or 0)
    用户 = int(params.get("user_id") or 0)
    if not (群号 and 用户):
        raise NotImplementedError("缺 group_id / user_id")
    结果 = _跑(端, "管理权限", {"group_id": 群号, "uin": 用户})
    if not 结果["ok"]:
        return _失败(结果)
    return _ok(结果)


# ---------------------------------------------------------------- 写操作
@动作("set_group_ban")
def 禁言(端, params):
    """禁言 / 解禁某人 —— 0x1253_1（duration=0 就是解禁）。"""
    群号 = int(params.get("group_id") or 0)
    用户 = int(params.get("user_id") or 0)
    if not (群号 and 用户):
        raise NotImplementedError("缺 group_id / user_id")
    uid = _目标uid(端, 群号, 用户)
    if not uid:
        return {"status": "failed", "retcode": 1404,
                "message": "还不知道 user_id=%s 的 uid" % 用户, "data": None}
    结果 = _跑(端, "单人禁言", {"group_id": 群号, "uid": uid,
                                "duration": int(params.get("duration") or 0)})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


@动作("set_group_whole_ban")
def 全员禁言(端, params):
    """全群禁言开关 —— 0x89a_0。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    开 = params.get("enable")
    if 开 is None:
        开 = True
    结果 = _跑(端, "全员禁言", {"group_id": 群号, "enable": bool(开)})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


@动作("set_group_kick")
def 踢人(端, params):
    """踢出群 —— 0x8a0_1。"""
    群号 = int(params.get("group_id") or 0)
    用户 = int(params.get("user_id") or 0)
    if not (群号 and 用户):
        raise NotImplementedError("缺 group_id / user_id")
    uid = _目标uid(端, 群号, 用户)
    if not uid:
        return {"status": "failed", "retcode": 1404,
                "message": "还不知道 user_id=%s 的 uid" % 用户, "data": None}
    结果 = _跑(端, "踢出成员", {"group_id": 群号, "uid": uid,
                                "reject_add": bool(params.get("reject_add_request")),
                                "reason": params.get("reason") or ""})
    if not 结果["ok"]:
        return _失败(结果)
    # #3=0 只说明"服务端收下了"，不代表人真出去了：
    # 踢**群主**（含机器人自己是群主时）服务端也回 ok，但成员数一点没动。
    # 所以默认回读成员列表确认，确认不到就如实说"没生效"。
    if params.get("no_confirm"):
        return _ok(结果)
    成员 = []
    try:
        if hasattr(端, "_Oidb群成员"):
            成员 = 端._Oidb群成员(群号) or []
        else:
            成员 = (端.处理动作("get_group_member_list",
                                {"group_id": 群号}).get("data") or [])
    except Exception:  # noqa: BLE001
        return _ok(结果)
    if any(int(m.get("user_id") or 0) == 用户 for m in 成员):
        return {"status": "failed", "retcode": 1404,
                "message": "服务端回了成功，但 %s 还在群里（踢群主不会有任何效果）" % 用户,
                "data": {"kicked": False, "members": len(成员)}}
    return {"status": "ok", "retcode": 0,
            "data": {"kicked": True, "members": len(成员)}}


@动作("set_group_admin")
def 设管理员(端, params):
    """设置 / 取消群管理员 —— 0x1096_1。"""
    群号 = int(params.get("group_id") or 0)
    用户 = int(params.get("user_id") or 0)
    if not (群号 and 用户):
        raise NotImplementedError("缺 group_id / user_id")
    uid = _目标uid(端, 群号, 用户)
    if not uid:
        return {"status": "failed", "retcode": 1404,
                "message": "还不知道 user_id=%s 的 uid" % 用户, "data": None}
    开 = params.get("enable")
    结果 = _跑(端, "设管理员", {"group_id": 群号, "uid": uid,
                                "enable": True if 开 is None else bool(开)})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


@动作("set_group_card")
def 改群名片(端, params):
    """改群名片 —— 0x8fc_3。"""
    群号 = int(params.get("group_id") or 0)
    用户 = int(params.get("user_id") or 0)
    if not (群号 and 用户):
        raise NotImplementedError("缺 group_id / user_id")
    uid = _目标uid(端, 群号, 用户)
    if not uid:
        return {"status": "failed", "retcode": 1404,
                "message": "还不知道 user_id=%s 的 uid" % 用户, "data": None}
    结果 = _跑(端, "改群名片", {"group_id": 群号, "uid": uid,
                                "card": params.get("card") or ""})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


@动作("set_group_name")
def 改群名(端, params):
    """改群名 —— 0x89a_15。"""
    群号 = int(params.get("group_id") or 0)
    名 = str(params.get("group_name") or params.get("name") or "")
    if not (群号 and 名):
        raise NotImplementedError("缺 group_id / group_name")
    结果 = _跑(端, "改群名称", {"group_id": 群号, "name": 名})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


@动作("set_group_leave")
def 退群(端, params):
    """退出群 —— 0x1097_1。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    结果 = _跑(端, "退出群聊", {"group_id": 群号})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


@动作("set_group_special_title")
def 设头衔(端, params):
    """设群头衔 —— 0x8fc_2。"""
    群号 = int(params.get("group_id") or 0)
    用户 = int(params.get("user_id") or 0)
    if not (群号 and 用户):
        raise NotImplementedError("缺 group_id / user_id")
    uid = _目标uid(端, 群号, 用户)
    if not uid:
        return {"status": "failed", "retcode": 1404,
                "message": "还不知道 user_id=%s 的 uid" % 用户, "data": None}
    结果 = _跑(端, "设置头衔", {"group_id": 群号, "uid": uid,
                                "title": params.get("special_title") or ""})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


@动作("set_group_remark")
def 设群备注(端, params):
    """群备注（只有自己看得到）—— 0xf16_1。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    结果 = _跑(端, "设群备注", {"group_id": 群号,
                                "remark": params.get("remark") or params.get("content") or ""})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


# ---------------------------------------------------------------- 群公告（走网页）
# 群公告不在 OIDB 上：QQ 自己也是走 web.qun.qq.com 的 CGI（服务/网页凭据.py 那套
# p_skey + bkn）。参照物是 SnowLuma 的 setGroupNoticeWebAPI / getGroupNoticeWebAPI /
# deleteGroupNotice 三个函数，字段照抄。
def _群网页(端, 路径, 表单, 来源):
    """POST 一个群网页 CGI，body 里的 bkn 用 skey 算、URL 上的 bkn 用 p_skey 算。

    2026-11-22 对着参照物 setGroupNoticeWebAPI 改的：
      · QQ 两边**分别校验** —— body bkn = djb2(skey)，URL bkn = djb2(p_skey)
      · Cookie 必须是 `uin=o<uin>; skey=…; p_skey=…` 三件套。
        以前只塞 p_skey 就把 skey 顶上去，服务端一律回 `no login`。
    """
    import urllib.parse as _up

    from 服务.账号 import 网页凭据
    罐, 串, 调试 = 网页凭据.换cookie罐(端, "qun.qq.com")
    if not 罐:
        return None, "拿不到 qun.qq.com 的 cookie（%s）" % (调试 or "p_skey 都没有")
    体bkn = 网页凭据.算令牌(罐.get("skey") or "")
    址bkn = 网页凭据.算令牌(罐.get("p_skey") or 罐.get("skey") or "")
    头 = {
        "Cookie": 串,
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": 来源,
        "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                       " (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    }
    表单 = dict(表单)
    表单["bkn"] = 体bkn
    址 = "https://web.qun.qq.com/cgi-bin/announce/%s?bkn=%d" % (路径, 址bkn)
    码, 数据 = 网页凭据.取网页文本(址, _up.urlencode(表单), 头)
    if 码 != 200:
        return None, "群公告接口 HTTP %s：%s" % (码, str(数据)[:200])
    return 数据, None


@动作("get_group_notice")
def 取群公告(端, params):
    """列群公告 —— web.qun.qq.com/cgi-bin/announce/list_announce。

    参数：group_id；起止页码 s/n 可省（默认最近 20 条）。
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    数据, 错 = _群网页(端, "list_announce", {
        "qid": 群号,
        "ft": 23,
        "s": int(params.get("start") if params.get("start") is not None else -1),
        "n": int(params.get("count") or 20),
        "i": 1, "ni": 1,
    }, "https://web.qun.qq.com/mannounce/index.html?_wv=1031&_bid=148")
    if 错:
        return {"status": "failed", "retcode": 1500, "message": 错, "data": None}
    if isinstance(数据, dict) and 数据.get("ec"):
        # HTTP 200 + {"ec":..} = 凭据不被认，不能回 ok 假装成功。
        # 2026-11-22 实测：带 p_uin 后从 `ec=1 no login` 变成 `ec=4 bkn error`
        # —— 登录态已经认到了，只差用**真 skey** 算 bkn（ptlogin2 jump 一直 403 拿不到）。
        说明 = 数据.get("em") or 数据.get("ec")
        提示 = "缺 qun 域的真 skey，bkn 算不对" if "bkn" in str(说明) \
            else "cookie 里缺真 skey；ptlogin2 jump 现在回 403"
        return {"status": "failed", "retcode": int(数据.get("ec") or 1),
                "message": "群公告被拒：%s（%s）" % (说明, 提示), "data": {"原始": 数据}}
    条们 = []
    for 条 in ((数据 or {}).get("notice") or (数据 or {}).get("notices") or []):
        条们.append({
            "id": str(条.get("fid") or 条.get("id") or ""),
            "text": 条.get("msg") or 条.get("text") or "",
            "time": 条.get("t") or 条.get("time") or 条.get("pubt") or 0,
            "pinned": bool(条.get("pinned") or 条.get("pin") or 0),
            "sender": 条.get("u") or 条.get("sender") or "",
        })
    return {"status": "ok", "retcode": 0, "data": {
        "notices": 条们, "原始": 数据 if not 条们 else None}}


@动作("send_group_notice")
def 发群公告(端, params):
    """发群公告 —— add_qun_notice（发给新成员那份是 add_qun_instruction）。

    参数：group_id、content、pinned（置顶 0/1）、type（默认 1）、
          to_new_members（发成「新成员指引」）。
    """
    群号 = int(params.get("group_id") or 0)
    正文 = str(params.get("content") or params.get("text") or "")
    if not (群号 and 正文):
        raise NotImplementedError("缺 group_id / content")
    import json as _json
    设置 = _json.dumps({
        "is_show_edit_card": 0,
        "tip_window_type": 1,
        "confirm_required": 0,
    })
    数据, 错 = _群网页(端,
                     "add_qun_instruction" if params.get("to_new_members")
                     else "add_qun_notice", {
                         "qid": 群号,
                         "text": 正文,
                         "pinned": int(params.get("pinned") or 0),
                         "type": int(params.get("type") or 1),
                         "settings": 设置,
                     }, "https://web.qun.qq.com/mannounce/index.html?_wv=1031&_bid=148")
    if 错:
        return {"status": "failed", "retcode": 1500, "message": 错, "data": None}
    if (数据 or {}).get("ec"):
        return {"status": "failed", "retcode": int(数据["ec"]),
                "message": "群公告被拒：%s" % (数据.get("em") or 数据.get("ec")), "data": None}
    return {"status": "ok", "retcode": 0, "data": {
        "notice_id": str((数据 or {}).get("fid") or ""), "原始": 数据}}


@动作("delete_group_notice")
def 删群公告(端, params):
    """删群公告 —— 要 fid（列表里那个 id）。"""
    群号 = int(params.get("group_id") or 0)
    fid = str(params.get("notice_id") or params.get("fid") or "")
    if not (群号 and fid):
        raise NotImplementedError("缺 group_id / notice_id")
    数据, 错 = _群网页(端, "del_feed", {
        "qid": 群号,
        "fid": fid,
    }, "https://web.qun.qq.com/mannounce/index.html?_wv=1031&_bid=148")
    if 错:
        return {"status": "failed", "retcode": 1500, "message": 错, "data": None}
    if (数据 or {}).get("ec"):
        return {"status": "failed", "retcode": int(数据["ec"]),
                "message": "删公告被拒：%s" % (数据.get("em") or 数据.get("ec")), "data": None}
    return {"status": "ok", "retcode": 0, "data": {"原始": 数据}}


# ---------------------------------------------------------------- 群精华（0xeac）
# SetEssence 0xEAC：subCommand **1 = 设精华 / 2 = 撤精华**，体 {1 群号, 2 序号, 3 random}。
# 字段号取自参照物 oidb-actions/base.ts 的 OidbEssence。
# random 是那条消息「线上那个随机数」，服务端靠它锁定唯一一条消息。
_精华命令 = 3756   # 0xeac


def _精华定位(端, params):
    """从参数里拿 (群号, 序号, random)。

    优先认 message_id（我们本地索引里有 序号 + 随机），也可以直接给
    group_id + sequence(+random)。
    """
    群号 = int(params.get("group_id") or 0)
    序号 = int(params.get("sequence") or params.get("message_seq") or 0)
    随机 = int(params.get("random") or 0)
    if params.get("message_id") is not None:
        记 = 端._查消息(params.get("message_id"))
        if 记:
            群号 = 群号 or int(记.get("群号") or 0)
            序号 = 序号 or int(记.get("序号") or 0)
            随机 = 随机 or int(记.get("随机") or 0)
    if not 群号 or not 序号:
        raise NotImplementedError("缺 group_id / sequence（或给一条本地索引里有的 message_id）")
    return 群号, 序号, 随机


def _发精华(端, 子命令, 群号, 序号, 随机):
    体 = b"".join([消息构造._变长(1, 群号), 消息构造._变长(2, 序号),
                  消息构造._变长(3, 随机)])
    命令, 外壳 = 消息构造.构造Oidb(_精华命令, 子命令, 体)
    起 = __import__("time").time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return None, "0xeac_%d 无应答" % 子命令
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码 = 0
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
    return 码, None


@动作("set_essence_msg")
def 设群精华(端, params):
    """把一条群消息设成精华。参数：message_id 或 group_id + sequence(+random)。"""
    群号, 序号, 随机 = _精华定位(端, params)
    码, 错 = _发精华(端, 1, 群号, 序号, 随机)
    if 错:
        return {"status": "failed", "retcode": 1500, "message": 错, "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "设精华被拒（业务码=%s）" % 码,
                "data": {"group_id": 群号, "sequence": 序号, "random": 随机}}
    return {"status": "ok", "retcode": 0,
            "data": {"group_id": 群号, "sequence": 序号, "random": 随机}}


@动作("delete_essence_msg")
def 撤群精华(端, params):
    """把一条消息从群精华里撤掉（参数同上）。"""
    群号, 序号, 随机 = _精华定位(端, params)
    码, 错 = _发精华(端, 2, 群号, 序号, 随机)
    if 错:
        return {"status": "failed", "retcode": 1500, "message": 错, "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "撤精华被拒（业务码=%s）" % 码, "data": None}
    return {"status": "ok", "retcode": 0, "data": {"group_id": 群号, "sequence": 序号}}


@动作("get_essence_msg_list", "q_essence_list")
def 群精华列表(端, params):
    """列群精华 —— **走 qun.qq.com 的网页 CGI，不是 0xeac_0**。

    2026-11-22 12:xx 分水岭：`0xeac_0` 一直回业务码 150（那压根不是列表接口），
    而参照物 0.10.0 新增的 `web/group-essence.ts` 用的是
        GET https://qun.qq.com/cgi-bin/group_digest/digest_list
            ?bkn=<djb2(p_skey)>&page_start=&page_limit=&group_code=
    实测这条**用我们现有的 qun.qq.com p_skey 就能通**（retcode=0，真拿到精华消息），
    说明「no login」只是 web.qun.qq.com 那个域的事，qun.qq.com 这个域是好的。

    参数：group_id · page_start（默认 0）· page_limit（默认 50）。
    """
    import urllib.parse as _up

    from 服务.账号 import 网页凭据
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    罐, 串, 调试 = 网页凭据.换cookie罐(端, "qun.qq.com")
    if not 罐:
        return {"status": "failed", "retcode": 1404,
                "message": "拿不到 qun.qq.com 的 cookie（%s）" % (调试 or "p_skey 都没有"),
                "data": None}
    令牌 = 网页凭据.算令牌(罐.get("p_skey") or 罐.get("skey") or "")
    址 = "https://qun.qq.com/cgi-bin/group_digest/digest_list?" + _up.urlencode({
        "bkn": 令牌,
        "page_start": int(params.get("page_start") or params.get("start") or 0),
        "page_limit": int(params.get("page_limit") or params.get("count") or 50),
        "group_code": 群号,
    })
    码, 数据 = 网页凭据.取网页文本(址, None, {
        "Cookie": 串,
        "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                       " (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    })
    if 码 != 200 or not isinstance(数据, dict):
        return {"status": "failed", "retcode": 1500,
                "message": "群精华接口 HTTP %s：%s" % (码, str(数据)[:200]), "data": None}
    if 数据.get("retcode"):
        return {"status": "failed", "retcode": int(数据.get("retcode") or 1),
                "message": "群精华被拒：%s" % (数据.get("retmsg") or 数据.get("retcode")),
                "data": {"原始": 数据}}
    内 = 数据.get("data") or {}
    条们 = []
    for 条 in (内.get("msg_list") or []):
        段们 = []
        for 段 in (条.get("msg_content") or []):
            类 = 段.get("msg_type")
            if 段.get("text"):
                段们.append(段["text"])
            elif 段.get("image_url"):
                段们.append("[图片]")
            elif 段.get("file_name"):
                段们.append("[文件:%s]" % 段["file_name"])
            elif 段.get("share_title"):
                段们.append("[分享:%s]" % 段["share_title"])
            elif 类 == 0:
                段们.append("")
        条们.append({
            "group_id": int(条.get("group_code") or 群号),
            "message_seq": int(条.get("msg_seq") or 0),
            "random": int(条.get("msg_random") or 0),
            "sender_id": int(条.get("sender_uin") or 0),
            "sender_name": 条.get("sender_nick") or "",
            "operator_id": int(条.get("add_digest_uin") or 0),
            "operator_name": 条.get("add_digest_nick") or "",
            "time": int(条.get("sender_time") or 0),
            "digest_time": int(条.get("add_digest_time") or 0),
            "content": "".join(段们),
            "can_be_removed": bool(条.get("can_be_removed")),
            "片段": 条.get("msg_content") or [],
        })
    return {"status": "ok", "retcode": 0,
            "data": {"messages": 条们, "is_end": bool(内.get("is_end")),
                     "total": int(内.get("total_count") or len(条们))}}


@动作("set_group_portrait")
def 改群头像(端, params):
    """把本地图片设成群头像 —— 纯 highway 上传，命令号 3000。

    参数：group_id · file（本地路径）。
    参照物 setGroupAvatar：扩展 GroupAvatarExtra{1:101, 2:群号, 3:{1:1}, 5:3, 6:1}，
    传完就生效，**没有后续 OIDB 提交**。
    ⚠ 换头像是全群可见的，且旧头像拿不回来（要留底就先把
    `https://p.qlogo.cn/gh/<群号>/<群号>/640` 存下来）。
    """
    import os as _os

    from 服务.规格 import 媒体上传
    群号 = int(params.get("group_id") or 0)
    路 = str(params.get("file") or params.get("path") or "")
    if not 群号 or not 路:
        raise NotImplementedError("缺 group_id / file（本地图片路径）")
    if 路.startswith("file://"):
        路 = 路[7:]
    路 = _os.path.abspath(路)
    if not _os.path.isfile(路):
        raise NotImplementedError("本地找不到这个文件：%s" % 路)
    try:
        结果 = 媒体上传.改群头像(端, 群号, 路)
    except (RuntimeError, ValueError, OSError) as e:
        return {"status": "failed", "retcode": 1500,
                "message": "改群头像失败：%s" % e, "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


# ---------------------------------------------------------------- 群签到（0xeb7_1）
# 参照物 SendGroupSign：体 {2 signInInfo{1 uin(字符串), 2 groupId(字符串), 3 版本号}}
# 注意 uin/群号都编码成**字符串**，不是 varint。
# （2026-11-22 12:xx 重写群精华列表时把这段误删过一次，13:0x 补回 —— 改文件尾巴要小心）
@动作("send_group_sign", "set_group_sign", "oidb_send_group_sign")
def 群签到(端, params):
    """群签到。参数：group_id。"""
    import time as _t
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    内 = b"".join([
        消息构造._字节(1, str(端.账号).encode("utf-8")),
        消息构造._字节(2, str(群号).encode("utf-8")),
        消息构造._字节(3, str(params.get("version") or "9.0.90").encode("utf-8")),
    ])
    命令, 外壳 = 消息构造.构造Oidb(3767, 1, 消息构造._字节(2, 内))
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0xeb7_1 无应答", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码 = 0
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群签到被拒（业务码=%s）" % 码, "data": {"group_id": 群号}}
    return {"status": "ok", "retcode": 0, "data": {"group_id": 群号}}


# ---------------------------------------------------------------- 群荣誉（走网页，不需要 bkn）
# 参照物 NotRainMeow group-honor.ts：GET qun.qq.com/interactive/honorlist?gc=群号&type=类型
# 返回 HTML 里解析 window.__INITIAL_STATE__ JSON（talkativeList / actorList）。
# **不需要 bkn**（URL 只带 gc + type，Cookie 只要有 p_skey 就行）——
# 这跟群公告不同（那个要 skey 算 bkn）。所以用 p_skey（OIDB 拿）就能通，不用等 ptlogin2。
#
# 荣誉类型（NRM WebHonorType）：
#   1 = 龙王（talkative）   2 = 群聊之火（performer）
#   3 = 群聊之火·巅峰（legend）   6 = 善用者（emotion）
@动作("get_group_honor_info", "oidb_get_group_honor_info")
def 取群荣誉(端, params):
    """查群荣誉（龙王/群聊之火/巅峰/善用者）。

    参数：group_id · type（可选，"talkative"/"performer"/"legend"/"emotion"/"all"，
          默认 "all"，返回所有四类）。
    """
    import re
    import json as _json

    import requests as _rq

    from 服务.账号 import 网页凭据

    群号 = str(params.get("group_id") or "").strip()
    if not 群号:
        raise NotImplementedError("缺 group_id")
    类型 = str(params.get("type") or "all").strip().lower()
    类型表 = {"talkative": 1, "performer": 2, "legend": 3, "emotion": 6}
    想要 = [类型表[类型]] if 类型 in 类型表 else [1, 2, 3, 6]

    罐, 串, 调试 = 网页凭据.换cookie罐(端, "qun.qq.com")
    if not 罐:
        return {"status": "failed", "retcode": 1403,
                "message": "拿不到 qun.qq.com 的 cookie：%s" % (调试 or "p_skey 都没有"),
                "data": None}

    头 = {
        "Cookie": 串,
        "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                       " (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
        "Referer": "https://qun.qq.com/",
    }

    def _拉(类型号):
        url = "https://qun.qq.com/interactive/honorlist?gc=%s&type=%d" % (群号, 类型号)
        try:
            回 = _rq.get(url, headers=头, timeout=15)
            if 回.status_code != 200:
                return None, "HTTP %s" % 回.status_code
            文 = 回.text or ""
            m = re.search(r"window\.__INITIAL_STATE__=(.*?);", 文)
            if not m:
                return None, "页面里没找到 __INITIAL_STATE__（可能被风控）"
            raw = _json.loads(m.group(1).strip())
            列 = raw.get("talkativeList") if 类型号 == 1 else raw.get("actorList")
            return 列 or [], None
        except Exception as e:  # noqa: BLE001
            return None, str(e)[:120]

    结果 = {
        "group_id": int(群号),
        "current_talkative": None,
        "talkative_list": [],
        "performer_list": [],
        "legend_list": [],
        "emotion_list": [],
        "strong_newbie_list": [],
    }
    错们 = []
    for 号 in 想要:
        列, 错 = _拉(号)
        if 错:
            错们.append("type=%d: %s" % (号, 错))
            continue
        条们 = [{"user_id": (i.get("uin") if isinstance(i.get("uin"), (int, float)) else None),
                 "nickname": str(i.get("name") or ""),
                 "avatar": str(i.get("avatar") or ""),
                 "description": str(i.get("desc") or "")} for i in (列 or [])]
        if 号 == 1:
            结果["talkative_list"] = 条们
            if 条们:
                结果["current_talkative"] = 条们[0]
        elif 号 == 2:
            结果["performer_list"] = 条们
        elif 号 == 3:
            结果["legend_list"] = 条们
        elif 号 == 6:
            结果["emotion_list"] = 条们

    if 错们 and not any([结果["talkative_list"], 结果["performer_list"],
                         结果["legend_list"], 结果["emotion_list"]]):
        return {"status": "failed", "retcode": 1500,
                "message": "群荣誉全部拉取失败：%s" % "; ".join(错们), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


# ------------------------------------------------------------------ 真验证过的补充
# 对照 NotRainMeow v0.10.0 补的，**每一个都在 78 物业（764364674）真机 curl 过**。
# 不靠猜字段、不靠反推，没验过的一律不加（D2.1 那批 0x89a_0 群管延伸就是猜字段号
# 被服务端拒（业务码 150）的教训）。


@动作("get_group_shut_list")
def 群禁言名单(端, params):
    """群里正在被禁言的成员 —— 不是独立 Oidb，是成员列表的派生视图。

    参照物 extended.ts 的 get_group_shut_list 注释明说「无独立禁言列表 cmd」，
    就是从 fetchGroupMemberList 的 shutUpTime 过滤出「仍在禁言中」的成员。
    我们这边成员解析已经在 消息解析.py 给了 shut_up_timestamp（#102），直接过滤。

    返回：[{user_id, nickname, shut_up_time}]，shut_up_time 是禁言到期秒级时间戳。
    实测（2026-11-27 78 物业）：0 人禁言时回 ok + 空表，符合预期。
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    出 = 端.处理动作("get_group_member_list", {"group_id": 群号})
    if 出.get("status") != "ok":
        return 出
    成员们 = 出.get("data") or []
    import time as _t
    现在 = int(_t.time())
    名单 = []
    for m in 成员们:
        到期 = int(m.get("shut_up_timestamp") or 0)
        if 到期 > 现在:
            名单.append({
                "user_id": m.get("user_id"),
                "nickname": m.get("nickname") or m.get("card") or "",
                "shut_up_time": 到期,
            })
    return {"status": "ok", "retcode": 0,
            "data": 名单,
            "message": "共 %d 人禁言中" % len(名单)}


# ---------------------------------------------------------------- 群签到名单
# qun.qq.com 的 v2/signin/trpc/GetDaySignedList（HTTP + p_skey/g_tk），
# 参照物 group-signin.ts 的实现。和 _群网页（announce CGI）的区别：
#   · 域名不同：qun.qq.com（不是 web.qun.qq.com）
#   · 不是表单 POST，是 JSON POST
#   · 路径不是 /cgi-bin/announce/*，是 /v2/signin/trpc/*
# 所以不复用 _群网页，单起一个函数。


def _群JSON(端, 路径, 载荷):
    """POST 一个 qun.qq.com 的 JSON CGI，URL 上的 g_tk 用 p_skey 算。

    参照物 group-signin.ts：POST JSON + Cookie + g_tk。和 _群网页 的差别：
    那边是 web.qun.qq.com 的表单，这边是 qun.qq.com 的 JSON。
    """
    import json as _json

    from 服务.账号 import 网页凭据
    罐, 串, 调试 = 网页凭据.换cookie罐(端, "qun.qq.com")
    if not 罐:
        return None, "拿不到 qun.qq.com 的 cookie（%s）" % (调试 or "p_skey 都没有")
    gtk = 网页凭据.算令牌(罐.get("p_skey") or 罐.get("skey") or "")
    头 = {
        "Cookie": 串,
        "Content-Type": "application/json",
        "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                       " (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    }
    址 = "https://qun.qq.com/%s?g_tk=%d" % (路径, gtk)
    码, 数据 = 网页凭据.取网页文本(址, _json.dumps(载荷, ensure_ascii=False), 头)
    if 码 != 200:
        return None, "qun.qq.com %s HTTP %s：%s" % (路径, 码, str(数据)[:200])
    if isinstance(数据, str):
        try:
            数据 = _json.loads(数据)
        except ValueError:
            return None, "回包不是 JSON：%s" % str(数据)[:200]
    return 数据, None


@动作("get_group_signed_list")
def 群今日签到名单(端, params):
    """今日群打卡名单 —— qun.qq.com/v2/signin/trpc/GetDaySignedList

    参照物 group-signin.ts：POST JSON + Cookie(p_skey) + g_tk。
    入参：group_id · date（YYYYMMDD，缺省今天）
    返回：[{user_id, nick, time, rank}]，time 是打卡时刻（秒级时间戳），rank 是排名。

    实测（2026-11-27 78 物业）：0 人签到时回 ok + 空表，回包格式对。
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    自己 = str(getattr(端, "账号", "") or "")
    if not 自己:
        raise NotImplementedError("还不知道自己的账号")
    日 = str(params.get("date") or "")
    if not 日:
        import time as _t
        日 = _t.strftime("%Y%m%d", _t.localtime())
    数据, 错 = _群JSON(端, "v2/signin/trpc/GetDaySignedList", {
        "dayYmd": 日,
        "offset": 0,
        "limit": 100,
        "uid": 自己,
        "groupId": str(群号),
    })
    if 错:
        return {"status": "failed", "retcode": 1500, "message": 错, "data": None}
    # 参照物：response.page 缺失 = 凭据失效（不是空签到）
    页 = ((数据 or {}).get("response") or {}).get("page")
    if 页 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "签到接口回包里没有 response.page（凭据失效？）",
                "data": 数据}
    条们 = ((数据.get("response") or {}).get("data") or {}).get("infos") or []
    名单 = []
    for 条 in 条们:
        名单.append({
            "user_id": int(条.get("uin") or 0),
            "nick": 条.get("nick") or "",
            "time": int(条.get("time") or 0),
            "rank": int(条.get("rank") or 0),
        })
    return {"status": "ok", "retcode": 0,
            "data": 名单, "message": "共 %d 人签到" % len(名单)}


@动作("get_group_admin_permissions")
def 群管权限查询(端, params):
    """某人在群里的管理权限位 —— GetAdminPermissions 0x9164_2（封包已在 服务/群管/管理权限.py）

    入参：group_id · user_id（单人）或 user_ids（多人）
    回包：原始结构（_反序列化=转字典），参照物还没把字段号映射成人类可读的权限名，
    所以如实给整棵树 —— 比编一个"看起来像"的映射诚实。

    实测（2026-11-27 78 物业）：能拿到 {1: [群号], 2: [...], 3: [...]} 这种原始树。
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    单 = int(params.get("user_id") or 0)
    多 = params.get("user_ids") or []
    uins = ([单] if 单 else []) + [int(x) for x in 多 if x]
    if not uins:
        raise NotImplementedError("缺 user_id 或 user_ids")
    结果 = _跑(端, "管理权限", {"group_id": 群号, "uins": uins})
    return _失败(结果) if not 结果["ok"] else _ok(结果)


# ============================================================================
# 2026-11-27 重构：从 编解码/造包/群管.py 迁来（删掉编解码/造包/ 那层）
# 这 4 个：群详情 / 群成员列表（原始）/ 群申请列表 / 群申请处理
# ============================================================================

from ._跑 import _发包
from 编解码 import 消息解析 as _解析
from 编解码 import 消息构造 as _构造


@动作("get_group_member_list_raw")
def 群成员列表原始(端, params):
    """0xfe7_3 的**原始结构**，给调试用；常规的 get_group_member_list 走快照。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    cmd, body = _构造.构造群成员列表(群号)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群成员列表被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


@动作("get_group_system_msg")
def 群申请列表(端, params):
    """FetchGroupRequests 0x10c0_1：入群申请。"""
    cmd, body = _构造.构造群申请列表(int(params.get("count") or 50),
                                 int(params.get("cursor") or 0))
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群申请列表被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


@动作("set_group_add_request")
def 群申请处理(端, params):
    """SetGroupNotification 0x10c8_1：同意 / 拒绝入群申请。"""
    cmd, body = _构造.构造群申请处理(
        int(params.get("group_id") or 0),
        int(params.get("sequence") or 0),
        bool(params.get("approve")),
        int(params.get("type") or 1),
        params.get("reason") or "")
    try:
        码, _, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群申请处理被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"done": True,
                     "approve": bool(params.get("approve"))}}


# ============================================================================
# 2026-11-27 参考 NRM 补：群成员权限（0x89a_0 的 settings #23/#24 形状）
# ============================================================================

@动作("set_group_member_permission", "oidb_set_member_permission")
def 设成员权限(端, params):
    """改群成员的「上传相册 / 临时会话 / 创建群」三个能力之一（NRM 的 SetMemberPermission）。

    permission: "upload_album" | "create_group" | "temporary_session"
    allow: true=允许（清 deny 位）、false=禁止（置 deny 位）
    current_privilege_flag: 群当前的 appPrivilegeFlag（从 群扩展信息 里查）。
    QQ 服务端一次只改一位 —— 改多个就依次调（NRM 也是这么写的）。
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    参数 = {"group_id": 群号,
            "permission": params.get("permission") or "",
            "allow": bool(params.get("allow", True)),
            "current_privilege_flag": int(params.get("current_privilege_flag") or 0)}
    结果 = _跑(端, "成员权限", 参数)
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("set_group_admin_permissions", "oidb_set_admin_permissions")
def 设管理员细分权限(端, params):
    """给某个管理员细调权限（0x9c1c_2）—— 撤回群员消息 / 踢人（含每日上限）。

    和 set_group_admin（0x1096_1，设/取消管理员）**不是一回事**。
    kick_member 启用时 kick_member_per_day 必填：0/5/10/20/50/100/200。
    """
    群号 = int(params.get("group_id") or 0)
    用户 = int(params.get("user_id") or 0)
    if not 群号 or not 用户:
        raise NotImplementedError("缺 group_id / user_id")
    参数 = {"group_id": 群号, "user_id": 用户,
            "recall_member_message": params.get("recall_member_message"),
            "kick_member": params.get("kick_member"),
            "kick_member_per_day": params.get("kick_member_per_day")}
    结果 = _跑(端, "管理员权限", 参数)
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


# ============================================================================
# 2026-11-27 参考 NRM 补：入群方式（0x89a_0 的 settings #16 形状）
# ============================================================================

@动作("set_group_add_option", "oidb_set_add_option")
def 设入群方式(端, params):
    """设入群方式（0x89a_0）。

    参数：
        group_id: 群号
        add_type: 0 允许任何人 / 1 验证问题 / 2 答对问题 / 3 群主审批 /
                  4 答对问题（带 answer） / 5 或 55 只发问题
        group_question: 问题（add_type 是 1/2/4/5/55 时用）
        group_answer: 答案（add_type=4 时用；5/55 自动清空）
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    类型 = int(params.get("add_type") or 0)
    if 类型 not in (0, 1, 2, 3, 4, 5, 55):
        raise NotImplementedError("add_type 只能是 0/1/2/3/4/5/55")
    参数 = {"group_id": 群号, "add_type": 类型,
            "group_question": params.get("group_question") or "",
            "group_answer": params.get("group_answer") or ""}
    结果 = _跑(端, "入群方式", 参数)
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


# ============================================================================
# 2026-11-27 参考 NRM 补：新成员可看历史（0x89a_0 的 settings #42/#43）
# ============================================================================

@动作("set_new_member_history_visibility", "oidb_set_new_member_history_visibility")
def 设新成员可看历史(端, params):
    """设新成员入群后能不能看历史消息。

    参数：
        group_id: 群号
        visible: True 允许 / False 禁止
        current_group_flag_ext4: 当前的 groupFlagExt4（位掩码）；
            不知道就传 0（只改这一位，其他位不动）
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    参数 = {"group_id": 群号,
            "visible": bool(params.get("visible", True)),
            "current_group_flag_ext4": int(params.get("current_group_flag_ext4") or 0)}
    结果 = _跑(端, "新成员历史", 参数)
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


# ============================================================================
# 2026-11-27 参考 NRM 补：群搜索开关（0x89a_0 的 settings #35/#36）
# ============================================================================

@动作("set_group_search", "oidb_set_group_search")
def 设群搜索开关(端, params):
    """设群的"被搜索方式"。

    参数：
        group_id: 群号
        no_finger_open: 0/1，关键词/群指纹搜索（None=不改）
        no_code_finger_open: 0/1，群号搜索（None=不改）
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    参数 = {"group_id": 群号}
    if params.get("no_finger_open") is not None:
        参数["no_finger_open"] = int(params["no_finger_open"])
    if params.get("no_code_finger_open") is not None:
        参数["no_code_finger_open"] = int(params["no_code_finger_open"])
    结果 = _跑(端, "搜索开关", 参数)
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


# ============================================================================
# 2026-11-27 补缺的 @动作：群分类 / 群管理员接验证 / 群待办 CRUD / 群相册
# ============================================================================

@动作("add_group_tag", "oidb_add_group_tag")
def 加群分类标签(端, params):
    """加群分类标签（0x967d）。参数：group_id, name, group_class(默认1)。"""
    群号 = int(params.get("group_id") or 0)
    名 = str(params.get("name") or "")
    if not 群号 or not 名:
        raise NotImplementedError("缺 group_id / name")
    结果 = _跑(端, "加群分类标签", {
        "group_id": 群号,
        "name": 名,
        "group_class": int(params.get("group_class") or 1),
    })
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("delete_group_tag", "oidb_delete_group_tag")
def 删群分类标签(端, params):
    """删群分类标签（0x967e）。参数同上。"""
    群号 = int(params.get("group_id") or 0)
    名 = str(params.get("name") or "")
    if not 群号 or not 名:
        raise NotImplementedError("缺 group_id / name")
    结果 = _跑(端, "删群分类标签", {
        "group_id": 群号, "name": 名,
        "group_class": int(params.get("group_class") or 1),
    })
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("set_group_admin_receive_verify", "oidb_set_group_admin_receive_verify")
def 设管理员接验证(端, params):
    """设群管理员能不能看进群申请（0x904_1）。参数：group_id, user_id, enable。"""
    群号 = int(params.get("group_id") or 0)
    用户号 = int(params.get("user_id") or 0)
    if not 群号 or not 用户号:
        raise NotImplementedError("缺 group_id / user_id")
    结果 = _跑(端, "群管理员接验证", {
        "group_id": 群号, "user_id": 用户号,
        "enable": bool(params.get("enable", True)),
    })
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


# ============================================================================
# 群待办 CRUD（0xf90_{1,2,3}）
# ============================================================================

def _群待办(端, params, 子命令):
    群号 = int(params.get("group_id") or 0)
    序号 = int(params.get("message_seq") or params.get("sequence") or 0)
    if not 群号 or not 序号:
        raise NotImplementedError("缺 group_id / message_seq")
    body = 消息构造._变长(1, 群号) + 消息构造._变长(2, 序号)
    cmd, oidb = 消息构造.构造Oidb(0xf90, 子命令, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"群待办被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"group_id": 群号, "message_seq": 序号}}


@动作("set_group_todo", "oidb_set_group_todo")
def 设群待办(端, params):
    return _群待办(端, params, 1)


@动作("complete_group_todo", "oidb_complete_group_todo")
def 完成群待办(端, params):
    return _群待办(端, params, 2)


@动作("cancel_group_todo", "oidb_cancel_group_todo")
def 取消群待办(端, params):
    return _群待办(端, params, 3)


# ============================================================================
# 群相册列表（web CGI）
# ============================================================================

@动作("get_group_album_list", "get_qun_album_list")
def 取群相册(端, params):
    """群相册列表（走 web CGI qun_list_album_v2）。"""
    try:
        from 服务.群相册.群相册列表 import 取列表
        结果 = 取列表(端, params)
    except Exception as e:
        return {"status": "failed", "retcode": 1500,
                "message": f"取群相册失败：{e}", "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


# ============================================================================
# 空友爱看（qzone-public）
# ============================================================================

@动作("get_qzone_public_feeds")
def 取空友爱看(端, params):
    """拉空友爱看推荐流（trpc over HTTPS）。"""
    try:
        from 服务.空间.空友爱看 import 拉推荐
        结果 = 拉推荐(端, params)
    except Exception as e:
        return {"status": "failed", "retcode": 1500,
                "message": f"拉推荐失败：{e}", "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("set_qzone_public_like")
def 空友点赞(端, params):
    """点赞/取消赞推荐动态。"""
    try:
        from 服务.空间.空友爱看 import 点赞
        结果 = 点赞(端, params)
    except Exception as e:
        return {"status": "failed", "retcode": 1500,
                "message": f"点赞失败：{e}", "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("comment_qzone_public_feed")
def 空友评论(端, params):
    """评论推荐动态。"""
    try:
        from 服务.空间.空友爱看 import 评论
        结果 = 评论(端, params)
    except Exception as e:
        return {"status": "failed", "retcode": 1500,
                "message": f"评论失败：{e}", "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}
