#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平板登录.py —— android_hd 端扫码，换 access_token（App 身份）。

为什么要有这一层：
    `登录.py` 那套是**网页**扫码（`x/passport-login/web/qrcode/*`），
    拿到的是 SESSDATA / bili_jct 这些 cookie，只能走 web 接口。
    而 web 的 `web_im/v1/web_im/send_msg` 实测只放行 1（文本）/ 2（图）/ 5（撤回），
    分享卡（msg_type=7）**永远 -400** —— 不是 content 拼错，是这条路不认。
    卡片、以及其它 app-only 的东西，要的是 App 身份：`access_token`。

    access_token 的来路就是这里：平板（android_hd）扫码。
    跟 `登录.py` 是**并行**的两套，不是替换 —— web 那条现在跑得好好的，
    token 只用来补 web 干不了的部分。

照谁抄的（PiliPlus `lib/http/login.dart` + `lib/utils/app_sign.dart`）：
    ① POST passport.bilibili.com/x/passport-tv-login/qrcode/auth_code
       参数 local_id=0 / platform=android / mobi_app=android_hd（+ appkey / ts / sign）
       → {url, auth_code}；url 就是那张二维码里装的内容
    ② POST …/x/passport-tv-login/qrcode/poll（auth_code / local_id=0）
       → access_token / refresh_token / expires_in / mid / cookie_info.cookies
    ③ 过期用 POST …/x/passport-tv-login/qrcode/refresh（access_token / refresh_token）

**为什么 appkey 是 android_hd（dfca71928277209b）而不是云视听 TV 的 4409e2ce8ffd12b8**：
    后者拿普通号去扫，手机 App 会回「该账号暂不支持该平台登录」——
    当初「TV 入口」整个回退，就是栽在这个 appkey 上。
    android_hd 这一对没有这个限制（PiliPlus 用户天天在用），2026-11-23 实测 auth_code 返回 code=0。

**国际版账号走不通这套（2026-12-06 用户定）**：
    机器人在用的 B 站号是国际版账号，**只能 cookie 登录** —— 这套 app 码、
    以及 密码/短信，对国际版号都不行。PiliPlus 里也只有「Cookie」那条路是它的活路。
    所以给国际版号换登录态：浏览器里登 B 站，从登录态取 SESSDATA/bili_jct
    写进 账号信息.yaml 的 cookie: 段（面板的「Cookie」登录方式干的就是这个）。
    国内号不受影响，仍以这套 app 扫码为主路径（一次给 cookie + access_token）。
"""

import hashlib
import json
import time
import urllib.parse
import urllib.request

# android_hd（平板）那一对。云端视听 TV 的 4409e2ce8ffd12b8 / 59b43e04… 不要用，会拒号。
APPKEY = "dfca71928277209b"
APPSEC = "b5475a8825547a4fc26c7d518eaaa02e"

# 这套接口认 UA 里的 mobi_app，换成浏览器 UA 会不一致，别改。
UA = ("Mozilla/5.0 BiliDroid/2.0.1 (bbcallen@gmail.com) os/android "
      "model/android_hd mobi_app/android_hd build/2001100 channel/master "
      "innerVer/2001100 osVer/15 network/2")

登录域 = "https://passport.bilibili.com"

# poll 的几个 code：0 才有 token，其余都是「还没成」的中间态，调用方照着说话。
# 86039 / 86101 都是「还没扫」：**86039 是实测到的**（2026-11-23 用一张没扫过的码查出来的），
# 86101 是文档里的写法；86090 是「扫了没点确认」。不认识的码也照中间态处理 ——
# 抛出去的话面板会显示「失败」，其实只是人还没掏手机，最容易误判。
码_成功 = 0
码_已失效 = 86038
中间态 = {
    86039: ("待扫", "手机还没扫"),
    86101: ("待扫", "手机还没扫"),
    86090: ("已扫未确认", "扫到了，手机那头点「确认登录」"),
}


class 失败(Exception):
    """接口回非 0。带上 code，让面板能分清「过期」和「扫了没确认」。"""

    def __init__(self, 接口, 回包):
        self.接口 = 接口
        self.code = (回包 or {}).get("code")
        self.msg = (回包 or {}).get("message") or (回包 or {}).get("msg") or ""
        super().__init__("%s 失败：code=%s %s" % (接口, self.code, self.msg))


def _编码(值):
    return urllib.parse.quote(str(值), safe="")


def _排序串(参数):
    """按 key 排序拼 `k=v&k=v`，值按 Dart 的 Uri.encodeComponent（= quote 不转空格成 +）。"""
    return "&".join("%s=%s" % (_编码(k), _编码(v)) for k, v in sorted(参数.items()))


def 签名(参数):
    """补 appkey / ts / sign。**不改传入的那个 dict**（排序前先复制，免得多签一次变味）。"""
    p = {k: v for k, v in (参数 or {}).items() if v is not None}
    p["appkey"] = APPKEY
    p["ts"] = str(int(time.time()))
    p["sign"] = hashlib.md5((_排序串(p) + APPSEC).encode()).hexdigest()
    return p


def _请求(路径, 参数, buvid="", cookie="", 超时=15):
    """参数全走 query、body 空 —— 跟 PiliPlus 的 `post(url, queryParameters:)` 一致。

    不要在 body 里也塞一份：两边都带时 passport 只认 query，
    而且 sign 是对 query 算的，body 多一份会被当重放。
    """
    头 = {"User-Agent": UA, "app-key": "android_hd", "env": "prod",
          "content-type": "application/x-www-form-urlencoded; charset=utf-8"}
    if buvid:
        头["buvid"] = buvid
    if cookie:
        头["Cookie"] = cookie
    url = 登录域 + 路径 + "?" + _排序串(参数)
    req = urllib.request.Request(url, data=b"", headers=头, method="POST")
    with urllib.request.urlopen(req, timeout=超时) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def 取码(buvid="", cookie=""):
    """申请一张平板扫码的二维码。返回 {url, auth_code}。

    url 直接丢进 `登录.二维码图()` 就行（跟网页扫码那张长得一样）。
    """
    回 = _请求("/x/passport-tv-login/qrcode/auth_code",
              签名({"local_id": "0", "platform": "android", "mobi_app": "android_hd"}),
              buvid=buvid, cookie=cookie)
    if 回.get("code") != 0:
        raise 失败("auth_code", 回)
    数 = 回.get("data") or {}
    if not 数.get("auth_code") or not 数.get("url"):
        raise 失败("auth_code", {"code": -1, "message": "回包里没有 auth_code/url：%s" % 数})
    return {"url": 数["url"], "auth_code": 数["auth_code"]}


def 查码(auth_code, buvid="", cookie=""):
    """查一次扫码结果。返回 dict：

        状态：待扫 / 已扫未确认 / 已失效 / 成功
        成功时还带：access_token / refresh_token / expires_in / mid / cookie（dict）
        其它情况带：code / 提示

    调用方（面板）拿到「待扫」「已扫未确认」就继续轮询，别当失败。
    """
    auth_code = str(auth_code or "").strip()
    if not auth_code:
        raise 失败("poll", {"code": -1, "message": "缺 auth_code"})
    回 = _请求("/x/passport-tv-login/qrcode/poll",
              签名({"auth_code": auth_code, "local_id": "0"}),
              buvid=buvid, cookie=cookie)
    码 = 回.get("code")
    if 码 == 码_已失效:
        return {"状态": "已失效", "code": 码, "提示": "二维码过期了，刷新一张"}
    if 码 != 0:
        态, 话 = 中间态.get(码, ("待扫", 回.get("message") or "还没成"))
        return {"状态": 态, "code": 码, "提示": 话}
    数 = 回.get("data") or {}
    if not 数.get("access_token"):
        raise 失败("poll", {"code": -1, "message": "确认了但没给 access_token：%s" % 数})
    cookie = {}
    for c in ((数.get("cookie_info") or {}).get("cookies") or []):
        if c.get("name"):
            cookie[c["name"]] = c.get("value") or ""
    return {"状态": "成功", "code": 0,
            "access_token": 数.get("access_token") or "",
            "refresh_token": 数.get("refresh_token") or "",
            "expires_in": int(数.get("expires_in") or 0),
            "mid": str(数.get("mid") or ""),
            "cookie": cookie}


def 刷新(access_token, refresh_token, buvid="", cookie=""):
    """拿 refresh_token 续一次。返回 {access_token, refresh_token, expires_in, mid, cookie}。

    **接口是 /api/v2/oauth2/refresh_token，不是 /x/passport-tv-login/…/refresh**
    （后者 404，2026-11-23 实测）。这是老 app 那个 v2 登录口，参数叫 `access_key`
    （不是 access_token），但传的是同一串东西；签名规则跟本文件其它接口一样。
    回包在 `data.token_info` 里，另外带一份 cookie_info。

    expires_in 是**秒**（android_hd 给 15552000 ≈ 180 天）。
    refresh_token 也跟着换新的、旧的立刻作废 —— 所以拿到必须马上覆盖写回，
    要是这里抛了异常而调用方没写，那号就得重新扫码。
    """
    if not access_token or not refresh_token:
        raise 失败("refresh", {"code": -1, "message": "缺 access_token/refresh_token"})
    回 = _请求("/api/v2/oauth2/refresh_token",
              签名({"access_key": access_token, "refresh_token": refresh_token}),
              buvid=buvid, cookie=cookie)
    if 回.get("code") != 0:
        raise 失败("refresh", 回)
    数 = 回.get("data") or {}
    词 = 数.get("token_info") or {}
    if not 词.get("access_token"):
        raise 失败("refresh", {"code": -1, "message": "没给新 access_token：%s" % 数})
    cookie = {}
    for c in ((数.get("cookie_info") or {}).get("cookies") or []):
        if c.get("name"):
            cookie[c["name"]] = c.get("value") or ""
    return {"access_token": 词.get("access_token") or "",
            "refresh_token": 词.get("refresh_token") or "",
            "expires_in": int(词.get("expires_in") or 0),
            "mid": str(词.get("mid") or ""),
            "cookie": cookie}
