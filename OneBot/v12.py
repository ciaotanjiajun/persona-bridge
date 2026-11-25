#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v12.py —— OneBot 12 那一代的外壳，向下兼容 OneBot 11

这一层只做翻译。没有 QQ 知识，也不碰网络，纯函数，好测。

    动作  12 的动作名翻成 11 的名字交给 处理动作，结果再翻回 12 的形状。
          11 的名字原样直通 —— 老机器人一个字都不用改，这就是「向下兼容」。
    事件  11 的事件翻成 12 的事件：消息变段数组，ID 全变字符串，多一个 self 对象。
          只在 账号信息.yaml 写了 协议版本: 12 时才翻，见 服务端.py 的 投递。

为什么动作能两代并存、事件不能：动作是请求，谁发谁选代，服务端两套名字都认；
事件是推送，接收方只有一套解析，同一个 message 键不能既是字符串又是数组，
只能按配置挑一代。所以 12 是「动作双栈 + 事件按开关」，不是「全双发」。
"""

import re
import time

平台 = "qq"
版本号 = "12"

# 12 的 ID 一律是字符串（规范硬要求）。11 那边全是整数，翻的时候统一 str。
def _串(值):
    return "" if 值 is None else str(值)


def _整数(值, 默认=0):
    try:
        return int(值)
    except (TypeError, ValueError):
        return 默认


def _浮(值):
    try:
        return float(值)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- CQ 串 → 段
# 11 的 message 是一整串文本，里面混着 [CQ:xxx,...]；12 的 message 是段数组。
# 这段解析只认 11 那一套写法，别的语法不去猜。
_CQ = re.compile(r"\[CQ:([A-Za-z_]+)((?:,[^\]]*)?)\]")


def _反转(文):
    """CQ 参数里的转义。顺序要紧：&amp; 最后解，否则 &#91; 会先被拆坏。"""
    文 = str(文 or "").replace("&#91;", "[").replace("&#93;", "]")
    文 = 文.replace("&#44;", ",")
    return 文.replace("&amp;", "&")


def _参数(串):
    出 = {}
    for 块 in str(串 or "").lstrip(",").split(","):
        if not 块 or "=" not in 块:
            continue
        名, _, 值 = 块.partition("=")
        出[名.strip()] = _反转(值)
    return 出


def _段(码, 参):
    if 码 == "at":
        # 12 叫 mention，字段是 user_id 不是 qq
        return {"type": "mention", "data": {"user_id": _串(参.get("qq"))}}
    if 码 == "face":
        return {"type": "face", "data": {"id": _串(参.get("id"))}}
    if 码 == "reply":
        # 11 拿 seq 指代被引用的消息，12 要 message_id。老消息没有真 ID，就用 seq
        值 = 参.get("id") if 参.get("id") not in (None, "") else 参.get("seq")
        return {"type": "reply", "data": {"message_id": _串(值)}}
    if 码 == "image":
        数据 = {"file_id": 参.get("file") or "", "url": 参.get("url") or ""}
        if 参.get("sub_type"):
            数据["sub_type"] = 参["sub_type"]
        return {"type": "image", "data": 数据}
    if 码 == "record":
        return {"type": "record", "data": {"file_id": 参.get("file") or "",
                                           "url": 参.get("url") or ""}}
    if 码 == "file":
        return {"type": "file", "data": {"file_id": 参.get("file_id") or 参.get("file") or "",
                                         "file_name": 参.get("file") or ""}}
    # 认不出的码不吞字：原样留一段文本，人一眼能看出哪段没转
    return {"type": "text", "data": {"text": "[CQ:%s]" % 码}}


def 段们(文本):
    """11 的 CQ 串 → 12 的段数组。空串也回一个空文本段，12 不允许 message 是空数组。"""
    文 = str(文本 or "")
    出 = []
    位 = 0
    for 配 in _CQ.finditer(文):
        if 配.start() > 位:
            出.append({"type": "text", "data": {"text": 文[位:配.start()]}})
        出.append(_段(配.group(1), _参数(配.group(2))))
        位 = 配.end()
    if 位 < len(文):
        出.append({"type": "text", "data": {"text": 文[位:]}})
    if not 出:
        出.append({"type": "text", "data": {"text": ""}})
    return 出


# ---------------------------------------------------------------- 事件 11 → 12
def 转事件(事件):
    """一条 11 的事件 → 12 的事件。

    12 的事件是 11 的超集思路：type 取代 post_type、detail_type 取代 message_type、
    self 取代 self_id，多一个 id 和 alt_message。老字段不保留 —— 同一个键骗不了
    两套解析（message 只能是段数组），所以这条事件出去以后只讲 12。
    """
    源 = dict(事件 or {})
    类 = 源.get("post_type") or ""
    出 = {
        "id": "%s-%s" % (平台, 源.get("message_id") or 源.get("time") or int(time.time())),
        "time": _浮(源.get("time")),
        "type": "message" if 类 == "message_sent" else 类,
        "detail_type": "",
        # 12 没有 message_sent 这个事件类型，她自己发的话也是 message。
        # 用 sub_type 留一个记号：接收方靠 user_id == self 也能判出来，
        # 但留着记号，内部还原成 message_sent 就不用猜。
        "sub_type": "message_sent" if 类 == "message_sent" else "",
        "self": {"platform": 平台, "user_id": _串(源.get("self_id"))},
    }

    if 类 in ("message", "message_sent"):
        细 = 源.get("message_type") or "private"
        出["detail_type"] = 细
        出["message_id"] = _串(源.get("message_id"))
        备 = 源.get("raw_message")
        if 备 in (None, "") and isinstance(源.get("message"), str):
            备 = 源.get("message")
        备 = str(备 or "")
        出["message"] = 段们(备)
        出["alt_message"] = 备
        出["user_id"] = _串(源.get("user_id"))
        if 细 == "group":
            出["group_id"] = _串(源.get("group_id"))
        # 发送者资料照 11 的 sender 搬过去，12 里叫 sender 也认
        if isinstance(源.get("sender"), dict):
            出["sender"] = {k: v for k, v in 源["sender"].items() if v not in (None, "")}
        return 出

    if 类 == "notice":
        出["detail_type"] = 源.get("notice_type") or ""
        出["sub_type"] = 源.get("sub_type") or ""
        出["user_id"] = _串(源.get("user_id"))
        出["message_id"] = _串(源.get("message_id"))
        if 源.get("group_id"):
            出["group_id"] = _串(源.get("group_id"))
        if 源.get("target_id"):
            出["target_id"] = _串(源.get("target_id"))
        if 源.get("operator_id"):
            出["operator_id"] = _串(源.get("operator_id"))
        return 出

    if 类 == "request":
        出["detail_type"] = 源.get("request_type") or ""
        出["sub_type"] = 源.get("sub_type") or ""
        出["user_id"] = _串(源.get("user_id"))
        if 源.get("group_id"):
            出["group_id"] = _串(源.get("group_id"))
        出["comment"] = 源.get("comment") or ""
        出["flag"] = 源.get("flag") or ""
        return 出

    if 类 == "meta_event":
        出["detail_type"] = 源.get("meta_event_type") or ""
        # 心跳的 间隔 / 在线 原样带过去，字段名 12 没改
        for 键 in ("interval", "status", "online"):
            if 键 in 源:
                出[键] = 源[键]
        return 出

    return 出


# ---------------------------------------------------------------- 动作 12 → 11
# 只列真的不一样的名字。同名的（get_group_list 之类）不用写，直通即可。
_同名动作 = {
    "get_group_list": "get_group_list",
    "get_friend_list": "get_friend_list",
    "get_group_info": "get_group_info",
    "get_group_member_info": "get_group_member_info",
    "get_group_member_list": "get_group_member_list",
    "set_group_name": "set_group_name",
    "set_group_leave": "set_group_leave",
    "set_group_ban": "set_group_ban",
    "get_status": "get_status",
    "get_version": "get_version",
    "delete_msg": "delete_msg",
}

# 换了名字的
_改名动作 = {
    "get_self_info": "get_login_info",
    "get_user_info": "get_stranger_info",
    "get_message": "get_msg",
    "delete_message": "delete_msg",
    "get_file": "get_file",
}

# 12 里有、11 里没有对应动作的：要么自己造，要么如实说没有
_特殊动作 = {"get_supported_actions", "send_message", "upload_file"}


def 支持动作():
    """12 这一侧对外承认的动作清单，get_supported_actions 直接回这个。"""
    名单 = sorted(set(_同名动作) | set(_改名动作) | _特殊动作)
    return 名单


def 动作(名, 参数=None):
    """12 的动作名 → (11 动作名, 11 参数)。不认得的同名透传，让 处理动作 去报 1404。"""
    参 = dict(参数 or {})
    名 = str(名 or "")

    if 名 == "send_message":
        # 12 用 detail_type 分私聊群聊；11 是两条不同的动作
        细 = 参.pop("detail_type", "") or 参.pop("message_type", "") or ""
        if 细 == "group" or (参.get("group_id") and not 参.get("user_id")):
            return "send_group_msg", {"group_id": 参.get("group_id"),
                                      "message": 参.get("message")}
        return "send_private_msg", {"user_id": 参.get("user_id"),
                                    "message": 参.get("message")}

    if 名 == "upload_file":
        细 = 参.pop("detail_type", "") or ""
        if 细 == "group":
            return "upload_group_file", {"group_id": 参.get("group_id"),
                                         "file": 参.get("file"),
                                         "name": 参.get("name") or "",
                                         "folder": 参.get("folder") or ""}
        return "upload_private_file", {"user_id": 参.get("user_id"),
                                       "file": 参.get("file"),
                                       "name": 参.get("name") or ""}

    if 名 == "get_file":
        # 12 的 file_id 就是 11 的 file
        if 参.get("file_id") and not 参.get("file"):
            参["file"] = 参.pop("file_id")
        return "get_file", 参

    if 名 in _改名动作:
        return _改名动作[名], 参
    if 名 in _同名动作:
        return _同名动作[名], 参
    return 名, 参


# ---------------------------------------------------------------- 结果 11 → 12
def _用户(项):
    项 = 项 or {}
    号 = _串(项.get("user_id"))
    名 = 项.get("nickname") or 项.get("card") or ""
    # 12 里 user_name 是必填。11 那边好友资料经常只有原始 hex（还没解析出昵称），
    # 这时候宁可回号本身，也不给空串 —— 空的在客户端上就是一片白。
    return {
        "user_id": 号,
        "user_name": 名 or 号,
        "user_remark": 项.get("remark") or "",
        "user_displayname": 名 or 号,
    }


def _群(项):
    项 = 项 or {}
    return {
        "group_id": _串(项.get("group_id")),
        "group_name": 项.get("group_name") or "",
        "member_count": _整数(项.get("member_count")),
        "max_member_count": _整数(项.get("max_member_count")),
    }


def _成员(项):
    项 = 项 or {}
    号 = _串(项.get("user_id"))
    名 = 项.get("nickname") or ""
    出 = {
        "user_id": 号,
        "user_name": 名 or 号,
        "user_displayname": 项.get("card") or 名 or 号,
    }
    if 项.get("role"):
        出["role"] = 项["role"]
    return 出


def 转结果(名, 回包):
    """11 的回包 → 12 的形状。外层 status / retcode / message 三个字段两代一样，不动。"""
    if not isinstance(回包, dict):
        return 回包
    名 = str(名 or "")
    数据 = 回包.get("data")
    包 = dict(回包)

    if 名 == "get_self_info":
        登 = 数据 or {}
        包["data"] = {"user_id": _串(登.get("user_id")),
                      "user_name": 登.get("nickname") or "",
                      "user_displayname": 登.get("nickname") or ""}
        return 包
    if 名 == "get_version":
        # 11 给的是 app_name / app_version / protocol_version，12 要 impl / version / onebot_version
        槽 = 数据 or {}
        包["data"] = {"impl": 槽.get("app_name") or "persona-bridge",
                      "version": 槽.get("app_version") or "",
                      "onebot_version": 版本号}
        return 包
    if 名 == "get_status":
        # 12 的 get_status 是 {good, bots: [{self, online}]}，11 是扁的
        槽 = 数据 or {}
        在线 = bool(槽.get("online", True))
        包["data"] = {"good": 在线,
                      "bots": [{"self": {"platform": 平台,
                                         "user_id": _串(槽.get("self_id") or 槽.get("账号"))},
                                "online": 在线,
                                "message": ""}]}
        return 包
    if 名 == "get_user_info":
        包["data"] = _用户(数据 or {})
        return 包
    if 名 in ("get_friend_list",):
        包["data"] = [_用户(x) for x in (数据 or []) if isinstance(x, dict)]
        return 包
    if 名 == "get_group_list":
        包["data"] = [_群(x) for x in (数据 or []) if isinstance(x, dict)]
        return 包
    if 名 == "get_group_info":
        包["data"] = _群(数据 or {})
        return 包
    if 名 == "get_group_member_list":
        包["data"] = [_成员(x) for x in (数据 or []) if isinstance(x, dict)]
        return 包
    if 名 == "get_group_member_info":
        包["data"] = _成员(数据 or {})
        return 包
    if 名 == "send_message":
        槽 = 数据 if isinstance(数据, dict) else {}
        包["data"] = {"message_id": _串(槽.get("message_id")),
                      "time": _浮(槽.get("time") or time.time())}
        return 包
    if 名 == "get_message":
        槽 = 数据 if isinstance(数据, dict) else {}
        包["data"] = {
            "message_id": _串(槽.get("message_id")),
            "time": _浮(槽.get("time")),
            "message": 段们(槽.get("raw_message") or 槽.get("message") or ""),
            "alt_message": str(槽.get("raw_message") or 槽.get("message") or ""),
            "user_id": _串(槽.get("user_id")),
            "sender": _用户(槽.get("sender") or {}),
        }
        if 槽.get("group_id"):
            包["data"]["group_id"] = _串(槽.get("group_id"))
        return 包
    if 名 == "get_supported_actions":
        包["data"] = 支持动作()
        return 包
    return 回包


# ---------------------------------------------------------------- 认不认这是 12 的请求
def 是十二(路径="", 参数=None, 版本头=""):
    """判断一个请求该按 12 还是 11 处理。

    三条依据，命中一条就算 12：
      路径带 v12 前缀（12 的客户端一般 POST /<action>，我们用 /v12/<action> 分开；
      没有前缀但动作名只有 12 才有，也算；请求头写了 12 也算。
    11 的客户端不会碰到这三条里任何一条，所以老调用一个都不受影响。
    """
    路 = str(路径 or "").strip("/")
    if 路 == "v12" or 路.startswith("v12/"):
        return True
    if str(版本头 or "").strip() in ("12", "v12", "onebot12"):
        return True
    动作名 = 路.split("/")[-1] if 路 else str((参数 or {}).get("action") or "")
    参 = 参数 or {}
    if 动作名 in _特殊动作 or 动作名 in _改名动作:
        return True
    if 参.get("detail_type") in ("private", "group"):
        return True
    return False


def 动作名(路径="", 参数=None):
    """从路径或请求体里取出裸动作名，去掉 v12 前缀。"""
    路 = str(路径 or "").strip("/")
    if 路.startswith("v12/"):
        路 = 路[4:]
    elif 路 == "v12":
        路 = ""
    return 路 or str((参数 or {}).get("action") or "")


if __name__ == "__main__":      # 手工看一眼：python3 连接/OneBot/v12.py
    import json
    样 = {"post_type": "message", "message_type": "group", "time": 1700000000,
           "self_id": 1508472365, "message_id": 88, "group_id": 123,
           "user_id": 456, "raw_message": "你好[CQ:at,qq=456] 看图[CQ:image,file=a.jpg,url=http://x/y]",
           "sender": {"user_id": 456, "uid": "u_abc"}}
    print(json.dumps(转事件(样), ensure_ascii=False, indent=1))
    print(动作("send_message", {"detail_type": "group", "group_id": 1, "message": "hi"}))
    print(动作名("/v12/get_self_info", {}))
    print(json.dumps(转结果("get_self_info", {"status": "ok", "retcode": 0,
                                              "data": {"user_id": 1, "nickname": "喵"}}),
                     ensure_ascii=False))
