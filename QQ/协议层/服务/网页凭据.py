#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网页凭据 —— QQ 空间、群网页那些 CGI 要的 p_skey 与 bkn。

为什么单独一个模块：QQ 有一整片功能不在 oidb 里，而在 **h5/qun 的 HTTP CGI** 上
（发说说、删说说、说说列表、评论、点赞、群精华、群相册……）。这些接口只认两样东西：

    Cookie: p_skey=xxx
    URL:    ...?g_tk=<bkn>        # bkn = djb2(p_skey) & 0x7fffffff

p_skey 拿法（两步，都是 oidb，实测通）：

    0x102a_1   空体            → clientKey(60 位十六进制) + keyIndex
    0x102a_0   domainList      → 每个域一条 p_skey

以前这一片被记成"没权限"，其实只是没人去取 p_skey。取到之后整片都是普通 HTTP。
"""

import json

from 编解码 import 消息构造
from 编解码.线格式层 import WireType_LengthDelimited, 线消息

_取密钥号 = 4138        # 0x102a


def _剥(端, 命令, 体, 超时=8.0):
    """发一个 Oidb 请求，回 (业务码 #3, 正文 #4)。"""
    起 = __import__("time").time()
    端.钩子.发包(命令, 体, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    if not 应答:
        return None, b""
    裸 = 应答[1] if isinstance(应答, tuple) else 应答
    根 = 线消息.decode(裸 or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    return 码, 正文


def 客户端密钥(端):
    """0x102a_1 → clientKey / keyIndex。

    这两个是 "去 ptlogin2 换 cookie 罐" 的门票，也是 get_credentials 那类接口的原料。
    """
    码, 正文 = _剥(端, *消息构造.构造Oidb(_取密钥号, 1, b"", 保留=1))
    if not 正文:
        return None
    树 = 线消息.decode(正文)
    if 树 is None:
        return None
    出 = {}
    for f in (树.全部字段 or []):
        值 = f.字节.decode("utf-8", "replace") if f.类型 == WireType_LengthDelimited else f.整数
        出[f.字段号] = 值
    return {
        "clientKey": str(出.get(3) or ""),
        "keyIndex": str(出.get(2) or "19"),
        "expireTime": str(出.get(4) or "1800"),
        "业务码": 码,
    }


def 域密钥(端, 域名):
    """0x102a_0 → 某个域的 p_skey。

    请求体是 repeated #1 字符串，**逐元素带 tag，不是 packed**；响应每条是
    PskeyItem{1 domain, 2 pskey, 3 expire}，同一个域名可能回多条，取第一条。
    """
    体 = b"".join(消息构造._字节(1, d.encode("utf-8")) for d in 域名) \
        if isinstance(域名, (list, tuple)) else 消息构造._字节(1, str(域名).encode("utf-8"))
    码, 正文 = _剥(端, *消息构造.构造Oidb(_取密钥号, 0, 体, 保留=1))
    if not 正文:
        return None
    树 = 线消息.decode(正文)
    if 树 is None:
        return None
    表 = {}
    for f in (树.全部字段 or []):
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited:
            continue
        项 = 线消息.decode(f.字节 or b"")
        if 项 is None:
            continue
        条 = {}
        for g in (项.全部字段 or []):
            条[g.字段号] = (g.字节.decode("utf-8", "replace")
                           if g.类型 == WireType_LengthDelimited else g.整数)
        if 条.get(1) and 条.get(2):
            表.setdefault(str(条[1]), str(条[2]))
    return 表


def 算令牌(skey):
    """标准 QQ bkn：djb2 哈希截到 31 位。头部的 @ 不用去掉，参照物也没去。"""
    if not skey:
        return 0
    哈希 = 5381
    for 字符 in str(skey):
        哈希 += (哈希 << 5) + ord(字符)
    return 哈希 & 2147483647


def 取凭据(端, 域名="qzone.qq.com"):
    """一次拿全：p_skey + bkn + 本号 uin。

    p_skey 的域要和 CGI 的父域一致：taotao.qzone.qq.com 用 qzone.qq.com 的那条，
    qun.qq.com 的群接口用 qun.qq.com 那条。
    """
    表 = 域密钥(端, [域名])
    p_skey = None
    if 表:
        p_skey = 表.get(域名)
        if not p_skey:
            # 回的是子域时按后缀兜一下
            for 域, 值 in 表.items():
                if 域.endswith(域名) or 域名.endswith(域):
                    p_skey = 值
                    break
    if not p_skey:
        return None
    uin = str((端.钩子.登录态 or {}).get("uin") or "")
    return {"p_skey": p_skey, "bkn": 算令牌(p_skey), "uin": uin, "域": 域名}


def 请求头(凭据, uin=None, 来源=None):
    """拼 CGI 的请求头。qzone 的 CGI 对 Referer 是挑的，给上本号空间。"""
    号 = str(uin or 凭据.get("uin") or "")
    头 = {
        "Cookie": "p_skey=%s; uin=o%s; skey=%s" % (凭据["p_skey"], 号, 凭据["p_skey"]),
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": 来源 or "https://user.qzone.qq.com/%s" % 号,
        "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                       " (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    }
    return 头


def 取网页文本(址, 体=None, 头=None, 超时=20):
    """POST 一个表单，把 qzone 那层 JSON 外套剥掉再返回解析好的 dict。

    qzone 的响应有两种外套：裸 JSON，或者 `_Callback({...});`。
    """
    import requests

    if 体 is None:
        回 = requests.get(址, headers=头 or {}, timeout=超时)
    else:
        回 = requests.post(址, data=体, headers=头 or {}, timeout=超时)
    文本 = (回.text or "").strip()
    for 前缀 in ("_Callback(", "callback(", "frameElement.callback("):
        if 文本.startswith(前缀):
            文本 = 文本[len(前缀):]
            while 文本.endswith(")") or 文本.endswith(";"):
                文本 = 文本[:-1]
            文本 = 文本.strip()
            break
    try:
        return 回.status_code, json.loads(文本)
    except ValueError:
        return 回.status_code, {"_原文": 文本[:300]}


# ---------------------------------------------------------------- cookie 罐（网页侧要的那整套）
跳转模板 = ("https://ssl.ptlogin2.qq.com/jump?ptlang=1033&clientuin=%s"
        "&clientkey=%s&u1=https%%3AFF%sF%sFinfocenter&keyindex=%s")


def 拼cookie(罐):
    """把 cookie 字典拼成请求头里那一串。

    web.qun.qq.com 这类 CGI 认的是 **uin=o<uin> + skey + p_skey** 三件套；
    只有 p_skey 时它照样回 `no login` —— 这是 21 号那次误判的根因。
    """
    罐 = 罐 or {}
    号 = str(罐.get("uin") or "")
    条 = []
    if 号:
        条.append("uin=o%s" % 号)
        # p_uin 必须带：2026-11-22 实测，web.qun.qq.com 只给 uin 时回 `no login`，
        # 加上 p_uin 就变成 `bkn error` —— 说明**登录态认到了**，只差真 skey 算 bkn。
        # qun.qq.com 的 digest_list 加不加都不影响（照样 retcode=0）。
        条.append("p_uin=o%s" % 号)
    for 键 in ("skey", "p_skey", "p_uin", "puin", "rv2", "pt2gguin", "ldw", "uid"):
        值 = 罐.get(键)
        if 值:
            条.append("%s=%s" % (键, 值))
    return "; ".join(条)


def 换cookie罐(端, 域名="qun.qq.com"):
    """clientKey → ssl.ptlogin2.qq.com/jump → Set-Cookie，拿整套网页 cookie。

    返回 (罐, Cookie串, 调试)；罐里没有 p_skey 时返回 (None, "", 调试)。
    p_skey 缺了就退回 OIDB 0x102a_0（那条一直稳），skey 缺了就拿 p_skey 顶上。

    2026-11-22：以前这里把 u1 写成 `https%AFF...`（少了 `3`），
    ptlogin2 直接 403，于是"网页 cookie 拿不到"，群公告跟着一起卡死。
    """
    调试 = {}
    罐 = {}
    ck = None
    try:
        ck = 端._取clientKey()
    except Exception as e:  # noqa: BLE001
        调试["clientKey错"] = str(e)[:80]
    if ck:
        键号, 密钥 = ck
        号 = str(getattr(端, "账号", "") or "")
        if 号.isdigit():
            url = 跳转模板 % (号, 密钥, 域名, 号, 键号)
            try:
                import requests
                回 = requests.get(url, timeout=10, allow_redirects=False,
                                 headers={"User-Agent": "Mozilla/5.0"})
                调试.update({"状态": 回.status_code,
                             "位置": (回.headers.get("Location") or "")[:120],
                             "SetCookie数": len(回.headers.get("Set-Cookie") or "")})
                for 值 in (回.cookies or []):
                    罐[值.name] = 值.value
            except Exception as e:  # noqa: BLE001
                调试["跳转错"] = str(e)[:80]
        else:
            调试["uin"] = "不是纯数字：%r" % (号,)
    if not 罐.get("p_skey"):
        表 = 域密钥(端, [域名]) or {}
        值 = 表.get(域名)
        if not 值:
            for 域, v in 表.items():
                if 域.endswith(域名) or 域名.endswith(域):
                    值 = v
                    break
        if 值:
            罐["p_skey"] = 值
            调试["p_skey来源"] = "oidb"
    if 罐.get("p_skey") and not 罐.get("skey"):
        罐["skey"] = 罐["p_skey"]       # 网页两个 bkn 都用它兜底
        调试["skey来源"] = "p_skey顶替"
    罐["uin"] = str(getattr(端, "账号", "") or "")
    if not 罐.get("p_skey"):
        return None, "", 调试
    return 罐, 拼cookie(罐), 调试
