#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""登录.py —— 哔哩哔哩的登录：短信 / 密码 / cookie（三种）。

**扫码不在这儿**，在 `平板登录.py`。为什么挪走：网页扫码只给 cookie，平板扫码一次给
cookie **加** access_token，后者是发分享卡的前提。既然一份码能同时给两样，就没必要留两种扫码
（PiliPlus 也是只有一套：`loginByQRCode()` 走 android_hd，回包 `cookie_info` 直接当登录态存）。
2026-11-23 用户定：**每种登录方式只留一种**。网页扫码那套（`扫码开` / `扫码查` / `跟跨域登录`）
连同面板入口一起删了，见 进度.md 第 24 条。

为什么单独放一层：
    登录走的是 `passport.bilibili.com`，跟私信那套（`api.vc.bilibili.com`）是两个域、
    两套规则；而且**只在换登录态那一下用得上**，机器人跑起来之后一次都不碰它。
    混进 私信.py 会让那个文件天天跟着登录接口变。

剩下的三种（2026-11-23 实测，不是看文档抄的）：

| 方式 | 走不走得通 | 说明 |
|---|---|---|
| cookie | ✅ | 浏览器里抄一份，这儿只管把「一整串」拆成键值 |
| 密码 | ✅（要人过极验） | 打 `web/login` 回 -105 时才知道要极验；面板会弹极验让人自己划一下，拿到票据再登 |
| 短信 | ✅（要人过极验） | 连**发码**那一步（`web/sms/send`）都要极验，同样由面板弹出来让人验证 |

    极验怎么接（2026-11-23 摸清）：
      1. `x/passport-login/captcha?source=main_web` → `{token, geetest:{gt, challenge}}`
      2. 页面里载极验 **v3**（`static.geetest.com/static/js/gt.0.4.9.js`）——
         判据：`api.geetest.com/gettype.php?gt=<这个gt>` 回 success + fullpage 脚本；v4 的 gt 会 fail
      3. 人划完，极验给 `getValidate()` → `{geetest_challenge, geetest_validate, geetest_seccode}`
         —— 就是 B 站要的 `gee_challenge / gee_validate / gee_seccode`（改个前缀），
         外加 captcha 那一步的 `token`
    绕是绕不过去的：极验是人机验证，我们只把它原样弹给人，不猜也不伪造。

    登录态最后都落成同一份东西：`账号信息.yaml` 的 `cookie:` 段（SESSDATA + bili_jct）。
    机器人那边不关心你是扫码来的、密码来的还是抄来的。

    二维码底下不摆「原文地址」—— 用户要的是干净的一张码，不是让人对着链接猜
    （2026-11-23）。
"""

import base64
import io
import json
import time

import 签名


# ---------------------------------------------------------------- 画码
# 只留画码这一件事：二维码内容现在由 平板登录.取码() 给，画成 PNG 的活儿还在这儿。
# （下面这几个函数已删：扫码开 / 扫码查 / 跟跨域登录 / _扫码状态 —— 网页扫码整套下线，
#  扫码统一走 平板登录.py 的 android_hd，一次同时拿 cookie 和 access_token。）


def 二维码图(内容):
    """把一段文字画成二维码 PNG 的 data URL —— 面板 <img src> 直接用，不落文件。"""
    try:
        import qrcode
    except Exception:                                      # noqa: BLE001
        return ""
    img = qrcode.make(内容)
    缓 = io.BytesIO()
    img.save(缓, format="PNG")
    return "data:image/png;base64," + base64.b64encode(缓.getvalue()).decode()


def 拆cookie串(文本):
    """把「SESSDATA=…; bili_jct=…」或者一整条 URL 的 query 拆成 dict。

    面板上人可能粘三种东西：① 浏览器里复制的 cookie 串 ② 整条回调 URL
    ③ 只要 SESSDATA 一个值。三种都认，认不出就返回空 dict（调用方如实报错）。

    2026-12-03 加强**自动识别**：粘的东西常混进中文标点（「，」「；」）、说明文字、
    换行、整条 URL —— 以前值里带着中文逗号，发请求时 latin-1 编不了就崩
    （UnicodeEncodeError: '\uff0c'）。现在先把非 cookie 的杂物清掉，只认标准键，
    值里只留 cookie 合法字符（字母数字 + % _ - . 等），SESSDATA / bili_jct 自动挑出来。
    """
    文 = str(文本 or "").strip()
    if not 文:
        return {}
    if "?" in 文 and "=" in 文:                            # 整条 URL：只取 query
        文 = 文.split("?", 1)[1]
    # 中文标点/空白/换行 → 英文分隔（cookie 只认 ; & =）。中文逗号/分号混进来是常事。
    for 中, 英 in (("，", ";"), ("；", ";"), ("、", ";"), ("\n", ";"), ("\r", ";"), ("\t", ";")):
        文 = 文.replace(中, 英)
    if ";" not in 文 and "&" not in 文 and "=" not in 文:   # 裸的 SESSDATA
        裸 = "".join(c for c in 文 if c.isalnum() or c in "%_-.")
        return {"SESSDATA": 裸} if len(裸) > 40 else {}
    出 = {}
    for 段 in 文.replace("&", ";").split(";"):
        if "=" not in 段:
            continue
        k, v = 段.split("=", 1)
        # 键：只留字母数字下划线（cookie 键名都是这个）；值：只留 cookie 合法字符，
        # 去掉中文逗号、说明文字等杂物（latin-1 就是栽在这些非法字符上）。
        k = "".join(c for c in k.strip() if c.isalnum() or c == "_")
        v = v.strip().strip("'\"")
        # 值：cookie 值是 URL 编码的（含 %XX），只删中文标点/说明文字这类杂物，
        # 别把 %2C 这种 URL 编码拆坏（% 和十六进制、字母数字、URL 编码常用符都留）。
        v = "".join(c for c in v if ord(c) < 128 and (c.isalnum() or c in "%_-./+@=:"))
        if k and v:
            出[k] = v
    return 出


def 验登录态(cookie):
    """拿这份 cookie 问一次 nav：回来就是真登录态，-101 就是白搭。

    返回 {登录, uin, 昵称, 头像}。QQ 那边的对应物是"载荷在不在跑"，这里没有进程可看，
    只有这一问 —— 所以面板上「换完 cookie」也该看到这一行的答案。
    """
    if isinstance(cookie, dict):
        串 = "; ".join("%s=%s" % (k, v) for k, v in cookie.items() if v)
    else:
        串 = str(cookie or "")
    # cookie 串只可能是 ASCII；万一粘的时候带进中文标点/说明文字，这里再清一道 ——
    # 发请求的 HTTP 头是 latin-1 编码，混进 \uff0c 之类就 UnicodeEncodeError 直接崩
    # （2026-12-03 用户粘的 cookie 带中文逗号，报 latin-1 编不了）。
    串 = "".join(c for c in 串 if ord(c) < 128 and (c.isalnum() or c in "%_-./+@=:; &"))
    if not 串:
        return {"登录": False, "uin": "", "昵称": "", "头像": "", "错误": "没给 cookie"}
    try:
        d = 签名.请求("https://api.bilibili.com/x/web-interface/nav", 签名.补buvid(串),
                     头={"Referer": "https://www.bilibili.com/"})
    except Exception as e:                                 # noqa: BLE001
        return {"登录": False, "uin": "", "昵称": "", "头像": "", "错误": "%s: %s" % (type(e).__name__, e)}
    if d.get("code") != 0:
        return {"登录": False, "uin": "", "昵称": "", "头像": "",
                "错误": "code=%s %s" % (d.get("code"), d.get("message"))}
    值 = d.get("data") or {}
    return {"登录": bool(值.get("isLogin")), "uin": str(值.get("mid") or ""),
            "昵称": 值.get("uname") or "", "头像": 值.get("face") or "",
            "错误": "" if 值.get("isLogin") else "nav 说没登录（SESSDATA 过期或不是这个站的）"}


# ---------------------------------------------------------------- 密码 / 短信（要极验）
def 取极验():
    """问 B 站要一组极验参数（gt / challenge / token），给页面弹验证框用。

    challenge 是一次性的、gt 会轮换，所以**每次登录前现拿**，不能缓存。
    """
    d = 签名.请求("https://passport.bilibili.com/x/passport-login/captcha"
                 "?source=main_web&t=%.6f" % time.time(),
                 cookie=签名.补buvid(), 头={"Referer": "https://www.bilibili.com/"})
    if d.get("code") != 0:
        raise RuntimeError("取极验参数失败：code=%s %s" % (d.get("code"), d.get("message")))
    值 = d.get("data") or {}
    极 = 值.get("geetest") or {}
    if not 极.get("gt") or not 极.get("challenge"):
        raise RuntimeError("B 站这次没给极验（type=%s）｜换一次再试" % 值.get("type"))
    return {"type": 值.get("type") or "geetest", "gt": 极.get("gt"),
            "challenge": 极.get("challenge"), "token": 值.get("token") or ""}


def _极验参数(极, token=""):
    """把人过完极验拿到的那三项，摆成 B 站要的字段名。

    极验 v3 的 getValidate() 给的是 geetest_challenge / geetest_validate / geetest_seccode，
    B 站要的 gee_challenge / gee_validate / gee_seccode —— 就是换个前缀。
    也认已经带 gee_ 前缀的写法（面板怎么传都行），省得两边对不上。
    """
    极 = 极 or {}
    取 = lambda *名: next((str(极[n]) for n in 名 if 极.get(n)), "")
    return {"gee_challenge": 取("gee_challenge", "geetest_challenge", "challenge"),
            "gee_validate": 取("gee_validate", "geetest_validate", "validate"),
            "gee_seccode": 取("gee_seccode", "geetest_seccode", "seccode"),
            "token": str(token or 极.get("token") or "")}


def _极验缺(回包):
    """B 站的「要人机验证」长什么样：-105 验证码错误 / -352 风控。"""
    码 = (回包 or {}).get("code")
    return 码 in (-105, -352, -412)


_极验过期话 = "极验没过或过期了（%s %s）—— 再点一次，重新弹出来划一下"


def 密码登(用户名, 密码, 极=None, token=""):
    """账号密码登录。**必须带极验票据**（没带就是 -105）：面板会先弹极验让人过。

    极 是 {"geetest_challenge","geetest_validate","geetest_seccode"}（v3 的 getValidate()），
    带 gee_ 前缀的写法也认；token 是 captcha 那一步给的。
    """
    用户 = str(用户名 or "").strip()
    if not 用户 or not 密码:
        raise RuntimeError("用户名和密码都要填")
    参数 = {"username": 用户, "password": str(密码), "keep": "true",
            "source": "main_web", "csrf": ""}
    参数.update({k: v for k, v in _极验参数(极, token).items() if v})
    d = 签名.请求("https://passport.bilibili.com/x/passport-login/web/login",
                 cookie=签名.补buvid(), 表单=True,
                 头={"Referer": "https://www.bilibili.com/"}, 数据=参数)
    if d.get("code") != 0:
        提示 = (_极验过期话 % (d.get("code"), d.get("message"))) if _极验缺(d) else \
               "密码登录失败：code=%s %s" % (d.get("code"), d.get("message"))
        raise RuntimeError(提示)
    return _收登录态(d)


def 短信发(tel, 极=None, token=""):
    """发验证码。**这一步就要极验**（-105），面板先弹验证再调这里。"""
    号 = str(tel or "").strip()
    if not 号:
        raise RuntimeError("手机号要填")
    参数 = {"tel": 号, "cid": "86", "source": "main_web", "csrf": ""}
    参数.update({k: v for k, v in _极验参数(极, token).items() if v})
    d = 签名.请求("https://passport.bilibili.com/x/passport-login/web/sms/send",
                 cookie=签名.补buvid(), 表单=True,
                 头={"Referer": "https://www.bilibili.com/"}, 数据=参数)
    if d.get("code") != 0:
        提示 = (_极验过期话 % (d.get("code"), d.get("message"))) if _极验缺(d) else \
               "发验证码失败：code=%s %s" % (d.get("code"), d.get("message"))
        raise RuntimeError(提示)
    return {"已发": True, "说明": str((d.get("data") or {}).get("captcha_key") or "")}


def 短信登(tel, code, 极=None, token=""):
    """短信验证码登录。发码那次用掉的极验票据作废，这里要**再弹一次**。"""
    号 = str(tel or "").strip()
    码 = str(code or "").strip()
    if not 号 or not 码:
        raise RuntimeError("手机号和验证码都要填")
    参数 = {"tel": 号, "code": 码, "cid": "86", "source": "main_web", "csrf": ""}
    参数.update({k: v for k, v in _极验参数(极, token).items() if v})
    d = 签名.请求("https://passport.bilibili.com/x/passport-login/web/login/sms",
                 cookie=签名.补buvid(), 表单=True,
                 头={"Referer": "https://www.bilibili.com/"}, 数据=参数)
    if d.get("code") != 0:
        提示 = (_极验过期话 % (d.get("code"), d.get("message"))) if _极验缺(d) else \
               "短信登录失败：code=%s %s" % (d.get("code"), d.get("message"))
        raise RuntimeError(提示)
    return _收登录态(d)


def _收登录态(d):
    """密码/短信登录成功后的两种回包都收拾成「一份 cookie」。"""
    值 = d.get("data") or {}
    串 = ""
    if isinstance(值.get("cookie_info"), dict):
        串 = "; ".join("%s=%s" % (c.get("name"), c.get("value"))
                       for c in (值["cookie_info"].get("cookies") or []))
    if not 串:
        串 = str(值.get("url") or "")                         # 有的版本把 cookie 挂在 url 上
    cookie = 拆cookie串(串)
    if not cookie.get("SESSDATA"):
        raise RuntimeError("登录接口说成功，但回包里没有 SESSDATA｜原样记下来：%s"
                           % json.dumps(值, ensure_ascii=False)[:300])
    我 = 验登录态(cookie)
    return {"登录": bool(我.get("登录")), "cookie": cookie,
            "uin": str(我.get("uin") or cookie.get("DedeUserID") or ""),
            "昵称": 我.get("昵称") or ""}


# ---------------------------------------------------------------- 命令行自测
def main():
    import sys
    if len(sys.argv) < 2 or sys.argv[1] == "qr":
        import 平板登录
        码 = 平板登录.取码()
        print("平板码已生成｜url=%s" % 码["url"])
        print("用手机 App 扫它。轮询在面板里由前端驱动（/api/login/qr?方式=tv）。")
        return 0
    if sys.argv[1] == "cookie":
        串 = sys.argv[2] if len(sys.argv) > 2 else ""
        print(json.dumps(验登录态(拆cookie串(串)), ensure_ascii=False, indent=2))
        return 0
    if sys.argv[1] == "password":
        试 = {"用户名": sys.argv[2] if len(sys.argv) > 2 else "x", "密码": "x"}
        try:
            print(json.dumps(密码登(**试), ensure_ascii=False))
        except RuntimeError as e:
            print("密码登录：", e)
        return 0
    if sys.argv[1] == "sms":
        try:
            print(短信发(sys.argv[2] if len(sys.argv) > 2 else ""))
        except RuntimeError as e:
            print("短信：", e)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(main())
