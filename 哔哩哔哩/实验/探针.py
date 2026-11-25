#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探针.py —— 哔哩哔哩「私信」接口摸底（只读为主，只动 vc 那几个接口）。

为什么先写探针：
    参考实现 PiliPlus 2.2.1 只做了**读**私信（`http/msg.dart` 里 sendMsg 整段是注释掉的），
    收是轮询、不是长连（它没有任何 IM WebSocket）。所以「能不能接成 OneBot」的关键
    不是协议多难，而是三件事能不能成立：
        ① wbi 签名对不对（不对就是 -352 风控，什么都拉不到）
        ② cookie 里那点东西（SESSDATA + buvid3/4）够不够拉会话与消息
        ③ 发消息这条路通不通（要对真人发，必须有人点头才做）
    这个脚本就是把 ①② 摊开给人看，③ 单独一个开关，默认不碰。

用法：
    python3 探针.py                        # ① 签名自测 + ② 会话列表（只报数量与 uid，不打印内容）
    python3 探针.py --会话 <talker_id>      # 拉那个会话最近几条，内容脱敏
    python3 探针.py --会话 <talker> --全看   # 内容照原样打（自己看，别贴出去）
    python3 探针.py --发 <uid> "文本"       # 真发一条私信（要有 bili_jct，且对方最好是自己小号）

和另外两把工具的分工（2026-11-23 起）：
    · 探针.py       ← 你在这儿：**自带一份独立的 wbi 实现**，用来交叉验证签名算法对不对
    · 验接口.py     ← 用 协议层 的 签名.py/私信.py 真打新接口（只读默认全跑，写操作要点名）
    · 自测_动作.py  ← 完全离线，一个包都不发，验的是「动作分派 / 段怎么拆 / msg_type 映射」

登录态从哪来（按顺序找第一个有的）：
    --cookie-file <路径>   →  环境变量 BILI_SESSDATA  →  机器/数据/密钥配置.yaml 的 bilibili_sessdata
（最后那条是"实验期图省事"：连接侧本不该读机器侧的数据，等真做成协议端时，
  cookie 会挪进 连接/人格/<人格>/哔哩哔哩/<uid>/账号信息.yaml，跟 QQ 的 token 一个待遇。）

已验证（2026-11-23 03:2x，本机）：
    · nav.code=0 / isLogin=True / mid=200000001 / uname=喵呜在b站
    · get_sessions code=0，1 个会话（talker=844424930131964，session_type=1，未读 0）
    · fetch_session_msgs code=0，2 条（msg_type=10 系统通知，字段齐全：
      sender_uid / receiver_type / receiver_id / msg_type / content / msg_seqno /
      timestamp / at_uids / msg_key / msg_status / msg_source）
    · 不带 cookie 打 get_sessions 回 -101「账号未登录」——说明签名被接受了，
      签名错会是 -352 风控校验失败。这一步是判断「wbi 移植对不对」的分水岭。
"""

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request

本层 = os.path.dirname(os.path.abspath(__file__))
连接根 = os.path.dirname(os.path.dirname(本层))            # …/连接
Bot根 = os.path.dirname(连接根)                           # …/Bot
密钥配置 = os.path.join(Bot根, "机器", "数据", "密钥配置.yaml")

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0.0.0 Safari/537.36")

# wbi 的字符重排表：官方 64 项里的前 32 项（混音键只取前 32 位，见 bilibili-API-collect）
_WBI_TAB = [46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
            33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13]
_wbi = {"key": "", "ts": 0.0}


# ---------------------------------------------------------------- HTTP
def _请求(url, cookie="", 数据=None, 表单=False, 超时=15):
    """GET/POST 一个 JSON 接口。数据给了就是 POST（表单或 JSON，看 表单）。"""
    头 = {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
    if cookie:
        头["Cookie"] = cookie
    体 = None
    if 数据 is not None:
        if 表单:
            体 = urllib.parse.urlencode(数据).encode()
            头["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            体 = json.dumps(数据, ensure_ascii=False).encode()
            头["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=体, headers=头,
                                 method="POST" if 体 is not None else "GET")
    with urllib.request.urlopen(req, timeout=超时) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# ---------------------------------------------------------------- 登录态
def 读登录态(指定=""):
    """返回 (登录态字典, 来源)。认三种写法：整串 cookie、纯 SESSDATA、JSON。"""
    文本 = ""
    来源 = ""
    if 指定:
        文本 = open(指定, encoding="utf-8").read().strip()
        来源 = 指定
    elif os.environ.get("BILI_SESSDATA"):
        文本 = os.environ["BILI_SESSDATA"].strip()
        来源 = "环境变量 BILI_SESSDATA"
    elif os.path.isfile(密钥配置):
        try:
            import yaml
            值 = yaml.safe_load(open(密钥配置, encoding="utf-8")) or {}
        except Exception:                                  # noqa: BLE001
            值 = {}
        文本 = str(值.get("bilibili_sessdata") or "").strip()
        来源 = 密钥配置
    登录态 = {}
    if 文本.startswith("{"):
        登录态 = json.loads(文本)
    elif "=" in 文本:
        for 段 in 文本.replace("\n", ";").split(";"):
            if "=" in 段:
                k, v = 段.split("=", 1)
                登录态[k.strip()] = v.strip()
    elif 文本:
        登录态["SESSDATA"] = 文本
    return 登录态, 来源


def 拼cookie(登录态):
    """SESSDATA + buvid3/4（后者不登录也能拿，缺了容易被 -352）。"""
    有 = dict(登录态)
    if not 有.get("buvid3"):
        try:
            spi = _请求("https://api.bilibili.com/x/frontend/finger/spi").get("data") or {}
            有["buvid3"] = spi.get("b_3") or ""
            有["buvid4"] = spi.get("b_4") or ""
        except Exception:                                  # noqa: BLE001
            pass
    return "; ".join("%s=%s" % (k, v) for k, v in 有.items() if v), 有


# ---------------------------------------------------------------- wbi 签名
def _混音键(img, sub):
    原 = img + sub
    return "".join(原[i] for i in _WBI_TAB if i < len(原))[:32]


def wbi_key(cookie="", 超时=15):
    if _wbi["key"] and time.time() - _wbi["ts"] < 6 * 3600:
        return _wbi["key"]
    nav = _请求("https://api.bilibili.com/x/web-interface/nav", cookie, 超时=超时)
    图 = ((nav.get("data") or {}).get("wbi_img") or {})
    img = os.path.basename(str(图.get("img_url") or "")).split(".")[0]
    sub = os.path.basename(str(图.get("sub_url") or "")).split(".")[0]
    if not img or not sub:
        return ""
    _wbi.update(key=_混音键(img, sub), ts=time.time())
    return _wbi["key"]


def 签名(参数, cookie="", 超时=15):
    """加 wts + w_rid 并返回新参数字典（值里的 !'()* 要去掉，官方就这么算的）。"""
    key = wbi_key(cookie, 超时)
    if not key:
        return {}
    p = {k: str(v) for k, v in (参数 or {}).items()}
    p["wts"] = str(int(time.time()))
    q = urllib.parse.urlencode({k: v for k, v in sorted(p.items())})
    q = "".join(ch for ch in q if ch not in "!'()*")
    p["w_rid"] = hashlib.md5((q + key).encode()).hexdigest()
    return p


def _带签名(base, 参数, cookie=""):
    p = 签名(参数, cookie)
    return (base + "?" + urllib.parse.urlencode(p)) if p else ""


# ---------------------------------------------------------------- 接口
def 我的信息(cookie):
    return _请求("https://api.bilibili.com/x/web-interface/nav", cookie)


def 会话列表(cookie, session_type=1):
    url = _带签名("https://api.vc.bilibili.com/session_svr/v1/session_svr/get_sessions",
                  {"session_type": session_type, "group_fold": 1, "unfollow_fold": 0,
                   "sort_rule": 2, "build": 0, "mobi_app": "web"}, cookie)
    return _请求(url, cookie)


def 会话消息(cookie, talker, session_type=1, size=20):
    url = _带签名("https://api.vc.bilibili.com/svr_sync/v1/svr_sync/fetch_session_msgs",
                  {"talker_id": talker, "session_type": session_type, "size": size,
                   "sender_device_id": 1, "build": 0, "mobi_app": "web",
                   "web_location": 333.1296}, cookie)
    return _请求(url, cookie)


def 标已读(cookie, talker, ack_seqno, csrf="", session_type=1):
    url = _带签名("https://api.vc.bilibili.com/session_svr/v1/session_svr/update_ack",
                  {"talker_id": talker, "session_type": session_type,
                   "ack_seqno": ack_seqno, "build": 0, "mobi_app": "web",
                   "csrf_token": csrf, "csrf": csrf}, cookie)
    return _请求(url, cookie)


def 发私信(cookie, csrf, 自己uid, 对方uid, 文本, dev_id="", 对方是群=False):
    """web_im/send_msg。PiliPlus 里这段是注释掉的 —— 说明他们没做发送，得自己验。"""
    import uuid
    dev_id = dev_id or str(uuid.uuid4())
    体 = {"msg[sender_uid]": str(自己uid),
          "msg[receiver_id]": str(对方uid),
          "msg[receiver_type]": "2" if 对方是群 else "1",
          "msg[msg_type]": "1",
          "msg[msg_status]": "0",
          "msg[dev_id]": dev_id,
          "msg[timestamp]": str(int(time.time())),
          "msg[new_face_version]": "1",
          "msg[content]": json.dumps({"content": 文本}, ensure_ascii=False),
          "from_firework": "0", "build": "0", "mobi_app": "web",
          "csrf_token": csrf, "csrf": csrf}
    p = 签名(体, cookie)
    查询 = "w_sender_uid=%s&w_receiver_id=%s&w_dev_id=%s&w_rid=%s&wts=%s" % (
        urllib.parse.quote(str(自己uid)), urllib.parse.quote(str(对方uid)),
        urllib.parse.quote(dev_id), p.get("w_rid", ""), p.get("wts", ""))
    return _请求("https://api.vc.bilibili.com/web_im/v1/web_im/send_msg?" + 查询,
                 cookie, 数据=体, 表单=True)


def 内容摘要(内容, 全看=False):
    """content 是个 JSON 字符串，长什么样取决于 msg_type，这里只给一眼能认的摘要。"""
    try:
        文 = json.loads(内容) if isinstance(内容, str) else (内容 or {})
    except Exception:                                      # noqa: BLE001
        文 = {}
    if 全看:
        return json.dumps(文, ensure_ascii=False)[:500]
    for k in ("content", "title", "text", "msg", "summary"):
        if 文.get(k):
            值 = str(文[k]).replace("\n", " ")
            return 值[:60] + ("…" if len(值) > 60 else "")
    if 文.get("url"):
        return "<%s>" % str(文["url"])[:60]
    return "<没法摘要，键：%s>" % ",".join(list(文)[:6])


# ---------------------------------------------------------------- 主流程
def 主():
    a = argparse.ArgumentParser(description="哔哩哔哩私信接口探针")
    a.add_argument("--cookie-file", default="", help="登录态文件：SESSDATA=… 或整串 cookie 或 JSON")
    a.add_argument("--会话", type=int, default=0, help="拉这个 talker 的消息")
    a.add_argument("--群", action="store_true", help="会话类型按粉丝群（session_type=2）")
    a.add_argument("--条数", type=int, default=5)
    a.add_argument("--全看", action="store_true", help="内容不脱敏")
    a.add_argument("--发", nargs=2, metavar=("UID", "文本"), help="真发一条私信")
    a.add_argument("--已读", type=int, default=0, help="把这个 ack_seqno 标已读")
    o = a.parse_args()

    登录态, 来源 = 读登录态(o.cookie_file)
    if not 登录态:
        print("没有登录态：--cookie-file / BILI_SESSDATA / 密钥配置.yaml 三处都没找到 SESSDATA")
        return 2
    cookie, 全 = 拼cookie(登录态)
    print("登录态来源：%s（SESSDATA %d 字符，bili_jct %s）"
          % (来源, len(全.get("SESSDATA") or ""), "有" if 全.get("bili_jct") else "没有"))

    nav = 我的信息(cookie)
    d = nav.get("data") or {}
    print("[1] nav：code=%s 登录=%s uid=%s 名字=%s"
          % (nav.get("code"), d.get("isLogin"), d.get("mid"), d.get("uname")))
    if not d.get("isLogin"):
        print("    SESSDATA 过期了，换一个再来")
        return 1

    key = wbi_key(cookie)
    print("[2] wbi 混音键：%s（%d 位）" % (key or "拿不到", len(key)))

    r = 会话列表(cookie, 2 if o.群 else 1)
    print("[3] get_sessions：code=%s %s" % (r.get("code"), r.get("message")))
    if r.get("code") != 0:
        print("    负数多半是风控或过期：-352 风控 / -101 没登录 / -412 请求被拦")
        return 1
    ss = (r.get("data") or {}).get("session_list") or []
    print("    会话 %d 个（只报数量与 talker，不打印内容）" % len(ss))
    for s in ss[:10]:
        print("      talker=%-20s type=%-3s 未读=%-3s 时间=%s"
              % (s.get("talker_id"), s.get("session_type"),
                 s.get("unread_count"), s.get("timestamp")))

    if o.会话:
        m = 会话消息(cookie, o.会话, 2 if o.群 else 1, o.条数)
        print("[4] fetch_session_msgs(talker=%s)：code=%s %s"
              % (o.会话, m.get("code"), m.get("message")))
        for x in ((m.get("data") or {}).get("messages") or [])[:o.条数]:
            print("      seqno=%s from=%s type=%-3s ts=%s %s"
                  % (x.get("msg_seqno"), x.get("sender_uid"), x.get("msg_type"),
                     x.get("timestamp"), 内容摘要(x.get("content"), o.全看)))

    if o.已读:
        回 = 标已读(cookie, o.会话 or 0, o.已读, 全.get("bili_jct", ""), 2 if o.群 else 1)
        print("[5] update_ack：code=%s %s" % (回.get("code"), 回.get("message")))

    if o.发:
        对方, 文本 = o.发
        if not 全.get("bili_jct"):
            print("[6] 没 bili_jct（csrf）发不了：从浏览器 cookie 里把 bili_jct 也填进来")
            return 1
        print("[6] 准备真发：%s → %s「%s」" % (d.get("mid"), 对方, 文本[:30]))
        回 = 发私信(cookie, 全["bili_jct"], d.get("mid"), 对方, 文本, 对方是群=o.群)
        print("    send_msg：code=%s %s %s"
              % (回.get("code"), 回.get("message"),
                 json.dumps(回.get("data") or {}, ensure_ascii=False)[:200]))
    return 0


if __name__ == "__main__":
    sys.exit(主())
