#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""登录.py —— 抖音这边「我是谁」和「这个人是谁」的几条口。

只做三件事，全是只读：
  · 自己()          GET /aweme/v1/web/user/profile/self/       → uid / 昵称 / 有没有登录
  · 别人的uid()     GET /aweme/v1/web/user/profile/other/?sec_user_id=… → sec_uid 反查数字 uid
  · 别人的名片()    同上，把昵称也带出来

为什么反查要单独一条：抖音 IM 的会话 id 里只有**数字 uid**，而「你想找谁」在网页上
永远是 `sec_uid`（MS4wLjAB…那串）。参考项目在这一点上栽过一次「认错人」
（peer_uid 是数字、toId 是 sec_uid 永远比不中，实际全靠「只有一个会话就拿它用」
这种捷径在撑）。所以这里也不猜：要么反查成功、严格相等；要么说认不出来。

⚠️ 这几条口没有签名要求，但**要 cookie**。没登录时 profile/self 回 `status_code=8`
（本机实测 2026-11-26），不是 401、不是空 body —— 所以「没登录」这件事能一眼分清。
"""

import json
import urllib.parse

import 私信


def 拆cookie串(串):
    """`a=1; b=2`（或整条从浏览器里复制出来的一串）→ dict。

    跟哔哩哔哩那份同名同用：控制台的「粘 Cookie」那一格不关心平台，它只调这个名字。
    认不出来就回空 dict，由调用方说清「没有 sessionid」。
    """
    出 = {}
    for 段 in str(串 or "").replace("\n", ";").split(";"):
        if "=" in 段:
            k, v = 段.split("=", 1)
            if k.strip():
                出[k.strip()] = v.strip().strip('"')
    return 出


def _串(cookie):
    """cookie 统一折成 `a=1; b=2` 那一串。

    为什么要有这一步：`私信._请求` 的 `cookie` 参数直接塞进 `Cookie` 请求头，
    它只吃字符串。而控制台/账号信息.yaml 给进来的是 dict —— 2026-11-26
    `自己(dict)` 就是这么炸的（`expected string or bytes-like object, got 'dict'`）。
    外面 `验登录态` 先把 dict 折成串，所以只有它没出事，其余几个口全埋着这个坑。
    """
    if isinstance(cookie, dict):
        return "; ".join("%s=%s" % (k, v) for k, v in cookie.items() if v)
    return str(cookie or "")


def 验登录态(cookie):
    """控制台「验一下」那一格要的形状：{登录, uin, 昵称, 错误}。

    cookie 既收 dict 也收整串：控制台那条路给的是 dict，人从命令行试的时候多半是整串。
    """
    if not isinstance(cookie, dict):
        cookie = 拆cookie串(cookie)
    串 = _串(cookie)
    if not 串:
        return {"登录": False, "uin": "", "昵称": "", "错误": "空 cookie"}
    我 = 自己(串)
    return {"登录": bool(我.get("登录")), "uin": str(我.get("uid") or ""),
            "昵称": 我.get("昵称") or "",
            "错误": "" if 我.get("登录") else "profile/self 说没登录（status_code=8）"}


def 自己(cookie, 超时=12):
    """{uid, 昵称, 登录, 原样} —— 没登录时 uid 为空、登录=False，不抛。"""
    cookie = _串(cookie)
    if not cookie:
        return {"uid": "", "昵称": "", "登录": False, "原样": {"说明": "没有 cookie"}}
    try:
        原 = 私信.网页请求("/aweme/v1/web/user/profile/self/?" + 私信.COMMON,
                        cookie=cookie, 超时=超时)
        值 = json.loads(原.decode("utf-8", "replace") or "{}")
    except 私信.失败:
        raise
    except Exception as e:                                   # noqa: BLE001
        raise 私信.失败("查登录态失败：%s" % e) from None
    用户 = 值.get("user") if isinstance(值.get("user"), dict) else {}
    uid = str(用户.get("uid") or "")
    return {"uid": uid,
            "昵称": str(用户.get("nickname") or ""),
            "登录": bool(uid) and 值.get("status_code") in (0, None),
            "原样": {"status_code": 值.get("status_code")}}


def 别人的uid(cookie, sec_uid, 超时=12):
    """sec_uid → 数字 uid。查不到返回空串（调用方自己决定是「跳过」还是「报错」）。"""
    sec_uid = str(sec_uid or "").strip()
    if not sec_uid:
        return ""
    return str((别人的名片(cookie, sec_uid, 超时=超时) or {}).get("uid") or "")


def 别人的名片(cookie, sec_uid, 超时=12):
    """{uid, 昵称, sec_uid}。抖音这条口只认 sec_uid —— 拿数字 uid 去问会返回空。"""
    sec_uid = str(sec_uid or "").strip()
    cookie = _串(cookie)
    if not sec_uid:
        return {}
    try:
        原 = 私信.网页请求("/aweme/v1/web/user/profile/other/?" + 私信.COMMON
                        + "&sec_user_id=" + urllib.parse.quote(sec_uid),
                        cookie=cookie, 超时=超时)
        值 = json.loads(原.decode("utf-8", "replace") or "{}")
    except Exception:                                        # noqa: BLE001
        return {}
    用户 = 值.get("user") if isinstance(值.get("user"), dict) else {}
    if not 用户:
        return {}
    return {"uid": str(用户.get("uid") or ""),
            "昵称": str(用户.get("nickname") or ""),
            "sec_uid": sec_uid}


def 名片们(cookie, sec_uid们, 超时=12):
    """一次问一串，返回 {sec_uid: 名片}。省得调用方自己循环时忘了限速。"""
    出 = {}
    for s in sec_uid们 or []:
        卡 = 别人的名片(cookie, s, 超时=超时)
        if 卡:
            出[str(s)] = 卡
    return 出
