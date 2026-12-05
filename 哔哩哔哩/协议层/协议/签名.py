#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""签名.py —— 哔哩哔哩的 wbi 签名 + 登录态（cookie）管理。

为什么单独一层：
    私信那套接口（`api.vc.bilibili.com`）全都要 `wts` + `w_rid`，
    而 `w_rid` 又依赖每天换一次的「混音键」。把它关在一个文件里，
    出错时只有一处要看：`-352 风控校验失败` = 签名不对，
    `-101 账号未登录` = 签名对、cookie 过期。这两个码分得开，排查省一半时间。

wbi 规则（照参考实现 PiliPlus `lib/utils/wbi_sign.dart` 与 bilibili-API-collect）：
    1. 打 `x/web-interface/nav` 拿 `wbi_img.img_url` / `wbi_img.sub_url`，取文件名（去掉 .png）
    2. 拼成 imgKey + subKey，按重排表取**前 32 位**当混音键
    3. 参数按 key 排序、值里剔掉 `!'()*`、urlencode 拼成 q，再加 wts
    4. w_rid = md5(q + 混音键)

buvid3/4：不登录也能拿（`x/frontend/finger/spi`），但**缺了容易被打回 -352**，
所以每次自己补上；拿到了就进 cookie 串一起发。
"""

import hashlib
import json
import os
import threading
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0.0.0 Safari/537.36")

_TAB = [46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
        33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13]

_锁 = threading.Lock()
_混音 = {"key": "", "ts": 0.0}
_buvid = {"串": "", "ts": 0.0}


class 接口失败(Exception):
    """接口回了非 0 的 code。带上 code 与 message，方便判断是风控还是过期。

    两个派生判断是排查的关键（实测分得开）：
        -352/-412/-509/-799 是风控（签名错、频率高、指纹怪）→ 退避
        -101                是没登录（签名其实是对的）→ 换 cookie
        -400 是请求参数不对，跟登录态无关 —— 曾把它算进「过期」，结果一撞上
              就提示换 SESSDATA，换完照样 -400（误导排查）。它走普通重试。
    """

    def __init__(self, 接口, 回包):
        self.接口 = 接口
        self.code = (回包 or {}).get("code")
        self.msg = (回包 or {}).get("message") or (回包 or {}).get("msg") or ""
        super().__init__("%s 失败：code=%s %s" % (接口, self.code, self.msg))

    @property
    def 是风控(self):
        return self.code in (-352, -412, -799, -509)

    @property
    def 是过期(self):
        return self.code in (-101,)


# 私信.py / 视频操作.py 都用这个名字（历史上它在 私信.py 里，挪上来是为了两边都能用）
失败 = 接口失败


# ---------------------------------------------------------------- HTTP
def 请求(url, cookie="", 数据=None, 表单=False, 超时=15, 头=None):
    """GET/POST 一个 JSON 接口。给了 数据 就是 POST（表单或 JSON 看 表单）。"""
    头们 = {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
    头们.update(头 or {})
    if cookie:
        头们["Cookie"] = cookie
    体 = None
    if 数据 is not None:
        if 表单:
            体 = urllib.parse.urlencode(数据).encode()
            头们["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            体 = json.dumps(数据, ensure_ascii=False).encode()
            头们["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=体, headers=头们,
                                 method="POST" if 体 is not None else "GET")
    with urllib.request.urlopen(req, timeout=超时) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# ---------------------------------------------------------------- cookie
def 补buvid(cookie="", 超时=10):
    """把 buvid3/buvid4 补进 cookie 串（有就不动）。缺这两个是 -352 的常见原因。"""
    if "buvid3=" in (cookie or ""):
        return cookie
    with _锁:
        现 = _buvid["串"]
        if 现 and time.time() - _buvid["ts"] < 12 * 3600:
            return (cookie + "; " if cookie else "") + 现
    try:
        d = 请求("https://api.bilibili.com/x/frontend/finger/spi", 超时=超时).get("data") or {}
        串 = "buvid3=%s; buvid4=%s" % (d.get("b_3") or "", d.get("b_4") or "")
    except Exception:                                      # noqa: BLE001
        串 = ""
    if (d := 串.split("buvid3=", 1)[-1].split(";")[0]):
        with _锁:
            _buvid.update(串=串, ts=time.time())
        return (cookie + "; " if cookie else "") + 串
    return cookie


def 拼cookie(登录态, 超时=10):
    """登录态字典 → (cookie 串, 补过 buvid 的字典)。"""
    有 = {k: v for k, v in (登录态 or {}).items() if v}
    串 = "; ".join("%s=%s" % (k, v) for k, v in 有.items())
    串 = 补buvid(串, 超时)
    for 段 in 串.split(";"):
        if "=" in 段:
            k, v = 段.split("=", 1)
            有[k.strip()] = v.strip()
    return 串, 有


# ---------------------------------------------------------------- wbi
def _混音键(img, sub):
    原 = img + sub
    return "".join(原[i] for i in _TAB if i < len(原))[:32]


def 混音键(cookie="", 超时=15):
    """今天这把混音键（缓存 6 小时，官方每天换）。拿不到返回空串。"""
    with _锁:
        if _混音["key"] and time.time() - _混音["ts"] < 6 * 3600:
            return _混音["key"]
    nav = 请求("https://api.bilibili.com/x/web-interface/nav", cookie, 超时=超时)
    图 = ((nav.get("data") or {}).get("wbi_img") or {})
    img = os.path.basename(str(图.get("img_url") or "")).split(".")[0]
    sub = os.path.basename(str(图.get("sub_url") or "")).split(".")[0]
    if not img or not sub:
        return ""
    key = _混音键(img, sub)
    with _锁:
        _混音.update(key=key, ts=time.time())
    return key


def 签名(参数, cookie="", 超时=15):
    """加 wts + w_rid，返回新参数字典；混音键拿不到返回 {}（调用方据此报错，别硬发）。"""
    key = 混音键(cookie, 超时)
    if not key:
        return {}
    p = {k: str(v) for k, v in (参数 or {}).items()}
    p["wts"] = str(int(time.time()))
    q = urllib.parse.urlencode({k: v for k, v in sorted(p.items())})
    q = "".join(ch for ch in q if ch not in "!'()*")
    p["w_rid"] = hashlib.md5((q + key).encode()).hexdigest()
    return p


def 带参数(base, 参数=None):
    """base + ?普通参数（不需要 wbi 的那几个接口用）。空值和 None 直接丢掉。"""
    干净 = {k: v for k, v in (参数 or {}).items() if v not in (None, "")}
    拼 = urllib.parse.urlencode(干净, doseq=True)
    return base + ("?" + 拼 if 拼 else "")


def 取字节(url, cookie="", 超时=60, 头=None):
    """下载一份原始字节（发图要把别处的图先拿下来，再传去 B 站）。"""
    头们 = {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
    头们.update(头 or {})
    if cookie:
        头们["Cookie"] = cookie
    req = urllib.request.Request(url, headers=头们, method="GET")
    with urllib.request.urlopen(req, timeout=超时) as r:
        体 = r.read()
        return 体, (r.headers.get("Content-Type") or "").split(";")[0]


def _multipart(字段, 字段名, 文件名, 文件字节, 文件类型="application/octet-stream"):
    """手搓 multipart/form-data：标准库没有现成的，upload_bfs/upload_image 要这个。"""
    界 = "----bili-onebot-%s" % hashlib.md5(("%s%f" % (文件名, time.time())).encode()).hexdigest()
    片 = []
    for k, v in (字段 or {}).items():
        if v is None:
            continue
        片.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                  % (界, k, v)).encode())
    片.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
               "Content-Type: %s\r\n\r\n"
               % (界, 字段名, 文件名, 文件类型)).encode() + 文件字节 + b"\r\n")
    片.append(("--%s--\r\n" % 界).encode())
    return b"".join(片), "multipart/form-data; boundary=%s" % 界


def 上传(url, cookie="", 字段=None, 文件名="up.bin", 文件字节=b"", 超时=120,
       文件类型="", 字段名="file_up"):
    """POST 一个文件（multipart）。B 站是先传文件拿 url，再拿 url 去发消息。

    `字段名` 和 `文件类型` 别省 —— 实测 `upload_bfs` 要 `file_up` + 真 MIME，
    写成别的名字或 `application/octet-stream` 都回 `4100001 参数错误`（同一份图换回来就成）。
    """
    if not 文件字节:
        raise ValueError("上传的字节是空的")
    体, 类型 = _multipart(字段, 字段名, 文件名, 文件字节, 文件类型 or _mime(文件名))
    头们 = {"User-Agent": UA, "Referer": "https://www.bilibili.com/",
            "Content-Type": 类型, "Content-Length": str(len(体))}
    if cookie:
        头们["Cookie"] = cookie
    req = urllib.request.Request(url, data=体, headers=头们, method="POST")
    with urllib.request.urlopen(req, timeout=超时) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
         ".mp4": "video/mp4", ".amr": "audio/amr"}


def _mime(文件名):
    扩 = os.path.splitext(str(文件名 or ""))[1].lower()
    return _MIME.get(扩, "application/octet-stream")


def 带签名(base, 参数, cookie="", 超时=15):
    """base + ?签名参数。签不成返回空串 —— 宁可报错，也不发一个必被 -352 的请求。"""
    p = 签名(参数, cookie, 超时)
    return (base + "?" + urllib.parse.urlencode(p)) if p else ""


def 签名串(参数, cookie="", 超时=15):
    """只要 querystring（不带 base），给 `send_msg` 那种「路径后面挂签名」的接口用。"""
    p = 签名(参数, cookie, 超时)
    return urllib.parse.urlencode(p) if p else ""
