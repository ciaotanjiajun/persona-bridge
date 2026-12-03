#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""账号类接口 —— 这条协议端自己就能答（不碰 QQ），所以归 local 通路。

为什么需要：多账号之后，「这个号现在什么状态、QQ 在不在跑、数据在哪个目录」
不能靠人去 ps 猜。特别是**退出登录**这件事：

    QQ 是单实例 + 一份配置根只能一个号。旧进程不退，新进程登同一个号时
    要么被顶掉、要么停在登录页反复提示 —— 人看到的就是
    「旧的不退，新的怎么登同一个号」。

所以退出必须由程序按账号做全（进程 → 锁 → 记住的密码），做成动作以后
机器人/联调台也能调，不用每次现编一条 kill 命令。
"""

import os
import subprocess
import time

from .注册 import 动作
from ._跑 import _发包
from 编解码 import 消息构造
from 编解码 import 消息构造 as _构造
from 编解码 import 消息解析 as _解析

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 协议层
QQ根 = os.path.dirname(ROOT)                                          # 连接/QQ

import 层路径  # noqa: E402  （sys.path 已由 协议端.py 挂好）
import 日志控制  # noqa: E402
from 服务端 import 计数  # noqa: E402


def _读平铺(路径):
    结果 = {}
    try:
        with open(路径, encoding="utf-8") as f:
            for 行 in f:
                行 = 行.split("#")[0].rstrip()
                if not 行.strip() or ":" not in 行:
                    continue
                if len(行) - len(行.lstrip()):
                    continue
                k, v = 行.strip().split(":", 1)
                结果[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return 结果


def _展开(p):
    p = (p or "").strip()
    if p.startswith("~/"):
        return os.path.join(os.path.expanduser("~"), p[2:])
    return p


def _在跑(QQ配置):
    """这个配置根下面有没有活着的 QQ 主进程（不带 --type= 的那个）。"""
    根 = os.path.realpath(_展开(QQ配置)) if QQ配置 else os.path.realpath(
        os.path.join(os.path.expanduser("~"), ".config"))
    进程们 = []
    for 名 in os.listdir("/proc"):
        if not 名.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % 名, "rb") as f:
                命令 = [a for a in f.read().split(b"\0") if a]
            if not 命令:
                continue
            # 只认 QQ 本身：看 argv[0] 的文件名。别用「命令行里有 qq」这种松匹配，
            # chrome_crashpad_handler 的路径带 qq.com，会被误判成 QQ 主进程。
            if not os.path.basename(命令[0].decode("utf-8", "replace")).lower().startswith("qq"):
                continue
            if any(a.startswith(b"--type=") for a in 命令):
                continue
            with open("/proc/%s/environ" % 名, "rb") as f:
                环境 = f.read().split(b"\0")
            配置 = ""
            for 项 in 环境:
                if 项.startswith(b"XDG_CONFIG_HOME="):
                    配置 = 项.split(b"=", 1)[1].decode("utf-8", "replace")
                    break
            配置 = 配置 or os.path.join(os.path.expanduser("~"), ".config")
            if os.path.realpath(配置) == 根:
                进程们.append(int(名))
        except (OSError, ValueError):
            continue
    return 进程们


@动作("get_account_list")
def 账号清单(端, params):
    """所有账号目录 + 实时状态。状态不是查库，是现场看 /proc 和载荷登录态。"""
    自己 = str(getattr(端, "账号", "") or "")
    结果 = []
    for 软, 名, 目 in 层路径.账号们():
        单 = os.path.join(目, "账号信息.yaml")
        值 = _读平铺(单)
        进程 = _在跑(值.get("QQ配置"))
        # 登录态只有**本进程服务的那个号**才知道（载荷是按运行时目录一条一条连的）。
        # 别的号这里如实回 None＝未知，别假装 False —— 那会让人以为对方掉线了。
        在线 = None
        if 端.钩子 and 值.get("uin") and str(值.get("uin")) == str(
                (端.钩子.登录态 or {}).get("uin") or ""):
            在线 = bool((端.钩子.登录态 or {}).get("loggedIn"))
        elif str(值.get("uin") or 值.get("标签") or "") == str(
                getattr(端, "账号", "") or ""):
            在线 = False
        结果.append({
            "标签": 值.get("标签") or 名,
            "uin": 值.get("uin") or "",
            "别称": 值.get("别称") or "",
            "端口": 值.get("端口") or "",
            "运行时": 值.get("运行时") or "",
            "QQ配置": _展开(值.get("QQ配置")),
            "投递": 值.get("投递") or "",
            "平台": 软,
            "目录": 目,
            "进程": 进程,
            "在跑": bool(进程),
            "本协议端": bool(自己) and 自己 == str(值.get("uin") or 值.get("标签") or ""),
            "在线": 在线,
        })
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("logout")
def 退出登录(端, params):
    """把这个账号的 QQ 退干净（默认退自己）。

    做的是「退出登录」该有的全套，不是 kill 了事：
      1 还活着就让它自己忘掉本机记住的密码（resetLoginInfo）
      2 SIGTERM 主进程（QQ 会向服务端注销），等不到才 SIGKILL
      3 复核进程真的没了才回 ok —— 不假装成功

    参数：
      account  标签或 uin，默认本协议端服务的那个号
      forget   是否清掉本机记住的登录信息（默认 true）
    """
    目标 = str(params.get("account") or getattr(端, "账号", "") or "")
    if not 目标:
        return {"status": "failed", "retcode": 1400,
                "message": "不知道要退哪个号：协议端还没学到自己的账号，请传 account", "data": None}
    忘掉 = params.get("forget", True)
    命令 = ["sh", os.path.join(QQ根, "宿主层", "退出.sh"), 目标]
    if 忘掉 not in (False, 0, "false", "0", "no"):
        命令.append("--清登录")
    try:
        完成 = subprocess.run(命令, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return {"status": "failed", "retcode": 1500,
                "message": "退出超时（60 秒）", "data": None}
    输出 = (完成.stdout or "") + (完成.stderr or "")
    return {"status": "ok" if 完成.returncode == 0 else "failed",
            "retcode": 0 if 完成.returncode == 0 else 1500,
            "message": "" if 完成.returncode == 0 else "退出没干净，看 data.输出",
            "data": {"account": 目标, "输出": 输出.strip().splitlines()}}


# ---------------------------------------------------------------- 网页凭据（OneBot v11 那三个）
# qzone / qun 那一整片 CGI（说说、群公告、群相册…）只认 cookie + bkn。
# 以前这些散在 qzone_cookie_debug 里，外面调不到；抽成标准动作：
#   get_cookies      → 整套 cookie（字典 + 拼好的字符串）
#   get_csrf_token   → bkn（djb2(skey) & 0x7fffffff）
#   get_credentials → 上面两样 + uin，一次给全
def _网页凭据(端, 域名):
    from 服务.账号 import 网页凭据
    return 网页凭据.换cookie罐(端, 域名)


@动作("get_cookies", "get_cookies_str")
def 取cookie(端, params):
    """网页 cookie —— 参数 domain（默认 qun.qq.com）。

    回 data.cookies（字典）/ data.cookie（拼好的 Cookie 头）；
    缺 p_skey 时如实回失败并带调试信息（ptlogin2 状态、Set-Cookie 条数）。
    """
    域名 = str(params.get("domain") or params.get("域名") or "qun.qq.com")
    罐, 串, 调试 = _网页凭据(端, 域名)
    if not 罐:
        return {"status": "failed", "retcode": 1404,
                "message": "拿不到 %s 的 cookie（p_skey 都没有）" % 域名,
                "data": {"domain": 域名, "调试": 调试}}
    return {"status": "ok", "retcode": 0,
            "data": {"domain": 域名, "cookies": 罐, "cookie": 串, "调试": 调试}}


@动作("get_csrf_token")
def 取令牌(端, params):
    """bkn —— 参数 domain（默认 qun.qq.com）。"""
    from 服务.账号 import 网页凭据
    域名 = str(params.get("domain") or params.get("域名") or "qun.qq.com")
    罐, _, 调试 = _网页凭据(端, 域名)
    if not 罐:
        return {"status": "failed", "retcode": 1404,
                "message": "拿不到 %s 的 cookie，算不出 bkn" % 域名,
                "data": {"domain": 域名, "调试": 调试}}
    return {"status": "ok", "retcode": 0,
            "data": {"domain": 域名, "token": 网页凭据.算令牌(罐.get("skey") or ""),
                     "bkn_p_skey": 网页凭据.算令牌(罐.get("p_skey") or "")}}


@动作("get_credentials")
def 取凭据(端, params):
    """一次给全：cookie 串 + bkn + uin（域名见 domain，默认 qun.qq.com）。"""
    from 服务.账号 import 网页凭据
    域名 = str(params.get("domain") or params.get("域名") or "qun.qq.com")
    罐, 串, 调试 = _网页凭据(端, 域名)
    if not 罐:
        return {"status": "failed", "retcode": 1404,
                "message": "拿不到 %s 的 cookie" % 域名,
                "data": {"domain": 域名, "调试": 调试}}
    客户密钥 = 端._取clientKey() if hasattr(端, "_取clientKey") else None
    return {"status": "ok", "retcode": 0, "data": {
        "domain": 域名, "uin": 罐.get("uin") or "",
        "clientKey": (客户密钥[1] if 客户密钥 else ""),
        "keyIndex": (客户密钥[0] if 客户密钥 else 0),
        "cookie": 串, "cookies": 罐,
        "csrf_token": 网页凭据.算令牌(罐.get("skey") or ""),
        "bkn_p_skey": 网页凭据.算令牌(罐.get("p_skey") or ""),
        "调试": 调试}}


# ============================================================================
# 2026-11-27 重构：从 编解码/造包/账号.py 迁来（删掉编解码/造包/ 那层）
# get_profile_like 是 OneBot 标准动作：查名片获赞数
# ============================================================================

# 已 import：_发包 / 消息构造 / _解析（在文件顶部）


@动作("get_profile_like")
def 取获赞(端, params):
    """名片获赞：自己用 sub=13、查别人用 sub=12（GetLike 0x7ed）。"""
    号 = int(params.get("user_id") or 0)
    自己 = int(端.取自己账号() or 0)
    编 = getattr(端, "编解码", None)
    uid = 编.取uid(号 or 自己) if 编 else ""
    if not uid:
        raise NotImplementedError("不知道这个人的 uid")
    cmd, body = _构造.构造取获赞(uid, int(params.get("start") or 0),
                            int(params.get("count") or 10),
                            查自己=(not 号) or 号 == 自己)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "获赞查询被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


# ============================================================================
# 2026-11-27 补真缺口：机器侧真的在调、我们还没包的 @动作。
# 三个都用现成的 构造Xxx（消息构造.py 里早写好了），只是没暴露成 OneBot 动作。
# ============================================================================


@动作("set_self_longnick")
def 设个性签名(端, params):
    """改自己的个性签名（tag=102）。

    `构造改昵称(自己uin, 内容)` 名字起得有歧义（它做的是 0x112a_2 的 tag 102
    = 个性签名），所以这里按 OneBot 动作名写成 set_self_longnick —— 参照物里
    这个动作也是改签名的。
    """
    内容 = params.get("long_nick") or params.get("longnick") or params.get("content")
    if 内容 is None:
        raise NotImplementedError("set_self_longnick 缺 long_nick")
    自己 = int(端.取自己账号() or 0)
    if not 自己:
        raise NotImplementedError("还不知道自己的账号")
    cmd, body = _构造.构造改昵称(自己, str(内容))
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "改签名被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


@动作("set_input_status")
def 设输入状态(端, params):
    """告诉对方我在打字（0xcd4_1）。**必须先拿 uid**（构造要 uid 不是 uin）。

    chat_type：1=私聊，2=群；event_type：1=正在输入，2=正在录音（参照物这么标）。
    """
    uid = None
    编 = getattr(端, "编解码", None)
    目标 = int(params.get("user_id") or 0)
    if 编 and 目标:
        uid = 编.取uid(目标)
    if not uid:
        raise NotImplementedError("不知道 user_id=%s 的 uid（先让 TA 发条消息）"
                                  % params.get("user_id"))
    聊天类型 = 2 if params.get("group_id") else 1
    事件 = int(params.get("event_type") or 1)
    cmd, body = _构造.构造输入状态(uid, 聊天类型=聊天类型, 事件=事件)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "输入状态被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


@动作("send_like", "friend_poke", "group_poke")
def 点赞或戳一戳(端, params):
    """名片点赞（SendLike 0x7e5_104）或戳一戳（0x6a6 —— 让 QQ 顶一下）。

    三个共用入口，靠 action 名分流：
      send_like   → 构造点赞(uid, 次数)
      friend_poke → 构造戳一戳(uin) 私聊戳
      group_poke  → 构造戳一戳(uin, 群号=...) 群戳（必须带 group_id）
    """
    动作名 = params.get("_action") or "send_like"
    编 = getattr(端, "编解码", None)
    目标 = int(params.get("user_id") or 0)
    if not 目标:
        raise NotImplementedError("要 user_id")
    if 动作名 in ("friend_poke", "group_poke"):
        if 动作名 == "group_poke" and not params.get("group_id"):
            raise NotImplementedError("group_poke 缺 group_id")
        # 戳一戳按 uin 走（不是 uid），群戳要带 群号
        cmd, body = _构造.构造戳一戳(目标, 群号=params.get("group_id"))
    else:
        if not 编:
            raise NotImplementedError("协议端没绑编解码器")
        uid = 编.取uid(目标)
        if not uid:
            raise NotImplementedError("不知道 user_id=%s 的 uid（先让 TA 发条消息）" % 目标)
        次数 = int(params.get("count") or params.get("times") or 1)
        cmd, body = _构造.构造点赞(uid, 次数)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "%s 被拒：%s" % (动作名, 文), "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


# ============================================================================
# 能力查询（不发包，本地查）
# ============================================================================

@动作("can_send_image", "can_send_record")
def 能力查询(端, params, *, 动作名=""):
    """能不能发图片/语音 —— 纯客户端查询，不碰 QQ。"""
    可以 = bool(getattr(端, "can_send_image", True)) if 动作名 == "can_send_image" \
        else bool(getattr(端, "can_send_record", True))
    return {"status": "ok", "retcode": 0, "data": {"yes": 可以}}


@动作("get_status")
def 取状态(端, params):
    """账号状态：online / offline / hidden。

    OneBot 只要求 online/good/status，其余是我们自己加的（面板概览页要看的东西）：
    健康 / 消息源 / 时长 / 计数 / 上收 / 载荷pid，跟哔哩哔哩、抖音那份对齐。
    以前这里只回三个键，把 协议端.py 那版完整的挡在前面 —— 面板拿不到「健康」，
    概览页就一直写「通道未上报」。
    """
    连 = bool(getattr(端, "在线", True))
    钩 = getattr(端, "钩子", None)
    return {"status": "ok", "retcode": 0,
            "data": {
                "online": 连, "good": 连,
                "status": "online" if 连 else "offline",
                "app_name": "qqhook-protocol", "app_version": "0.1.0",
                "账号": str(getattr(端, "账号", "") or ""),
                "消息源": str(getattr(端, "消息源", "") or ""),
                "日志级别": 日志控制.级别(),
                "uptime": int(time.time() - getattr(端, "启动时刻", time.time())),
                "计数": 计数.快照(),
                "最后收包": int(getattr(钩, "_最后收包", 0) or 0),
                "健康": bool(钩.健康()) if 钩 and hasattr(钩, "健康") else None,
                "载荷pid": int(getattr(钩, "pid", 0) or 0) if 钩 else 0,
            }}


# ============================================================================
# 2026-11-27 补：set_qq_profile / set_qq_avatar
# ============================================================================

@动作("set_qq_profile")
def 设QQ资料(端, params):
    """设 QQ 资料（0x112a_2）：昵称 / 个人说明 / 性别。"""
    取 = params.get
    串表 = b""
    for 号, 名 in [(20002, "nickname"), (102, "personal_note")]:
        if 取(名) is not None:
            条 = 消息构造._变长(1, 号) + 消息构造._字节(2, str(取(名)).encode())
            串表 += 消息构造._字节(2, 条)
    整表 = b""
    if 取("sex") is not None:
        条 = 消息构造._变长(1, 31000) + 消息构造._变长(2, int(取("sex")))
        整表 += 消息构造._字节(3, 条)
    body = 消息构造._变长(1, int(取("user_id") or 0)) + 串表 + 整表
    cmd, oidb = 消息构造.构造Oidb(0x112a, 2, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"设资料被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"user_id": 取("user_id"),
                     "nickname": 取("nickname"),
                     "personal_note": 取("personal_note")}}


@动作("set_qq_avatar")
def 设QQ头像(端, params):
    """设 QQ 头像 —— highway 上传（cmdId=90）。参数：file（本地图片路径）。"""
    路 = str(params.get("file") or params.get("path") or "").strip()
    if not 路 or not os.path.isfile(路):
        return {"status": "failed", "retcode": 1400,
                "message": "set_qq_avatar 要本地图片 file", "data": None}
    try:
        from 服务.账号.设头像 import 设头像
        图片字节 = open(路, "rb").read()
        ok = 设头像(端, 图片字节)
    except Exception as e:
        return {"status": "failed", "retcode": 1500,
                "message": f"设头像失败：{e}", "data": None}
    return {"status": "ok" if ok else "failed",
            "retcode": 0 if ok else 1500, "data": {"ok": bool(ok)}}


@动作("request_decrypt_key")
def 解密钥匙(端, params):
    """解密钥匙（0xcde_2）：拿 NT 数据库的 SQLCipher dbKey。"""
    取 = params.get
    salt = str(取("db_salt") or "")
    if not salt:
        return {"status": "failed", "retcode": 1400,
                "message": "request_decrypt_key 要 db_salt", "data": None}
    info = 消息构造._字节(1, salt.encode())
    body = 消息构造._字节(2, info)
    if 取("session_data"):
        body += 消息构造._字节(10, bytes.fromhex(str(取("session_data"))))
    cmd, oidb = 消息构造.构造Oidb(0xcde, 2, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"拿解密钥匙被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}
