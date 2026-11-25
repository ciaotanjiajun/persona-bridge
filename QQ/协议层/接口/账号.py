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

from .注册 import 动作

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 协议层
QQ根 = os.path.dirname(ROOT)                                          # 连接/QQ

import 层路径  # noqa: E402  （sys.path 已由 协议端.py 挂好）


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
    from 服务 import 网页凭据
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
    from 服务 import 网页凭据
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
    from 服务 import 网页凭据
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
