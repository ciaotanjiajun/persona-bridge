#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""私信.py —— 抖音私信（imapi.douyin.com 的 protobuf）读的一侧。

## 这条路是怎么来的

参考项目 dsh-douyin-scroll（MIT）里的 `tools/im-http.py` 把抖音网页版自己的 IM 请求
**从零照着页面请求比出来**了：`POST https://imapi.douyin.com/v1/message/get_message_by_init`，
body 是一个「信封」protobuf，里面裹着 cmd=2043 的内层请求。
一次请求就拿到**全部已建立会话 + 每个会话最近 20 条**，每条带真实毫秒时间戳和发送者 uid。
只认 Cookie，**不签名、不起浏览器** —— 这两点决定了它能不能进协议端。

## 为什么只做「读」

参考实现自己写得很清楚：发私信只能开**无头 Chrome 跑抖音自己的前端**去点
（`tools/im-send.mjs`），而且判「这条是谁发的」靠**头像落在列表左半边还是右半边**。
没有可用的 HTTP 发送口。所以这里**一行发送代码都不写** —— 写了就是假装能发，
真到要发的时候才发现对面根本没收到。协议端那边也是这么解释给机器人听的。

## 信封为什么自己拼

参考实现那句注释值得抄下来：不复制任何第三方 base64 常量（别人的信封里嵌着他们
自己的会话 ID，抄进来是脏东西）。所以下面按字段含义逐段拼，常量只有页面同款那几个版本串。

## 本机实测（2026-11-26，没有 cookie）

- `POST imapi…/get_message_by_init` → HTTP 200、`application/x-protobuf`，
  回包 field4 = `unexepcted session length`（对面自己的拼写错误）。
  说明信封形状被吃下去了，卡在「没有会话」这一步，不是被墙、不是 403。
- `GET www.douyin.com/aweme/v1/web/user/profile/self/` → HTTP 200、`status_code=8`（没登录）。
  见 登录.py。
"""

import json
import time
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
IM根 = "https://imapi.douyin.com"
网页根 = "https://www.douyin.com"
COMMON = ("device_platform=webapp&aid=6383&channel=channel_pc_web&pc_client_type=1"
          "&version_code=190500&version_name=19.5.0&cookie_enabled=true"
          "&screen_width=1920&screen_height=1080&browser_language=zh-CN"
          "&browser_platform=Win32&browser_name=Chrome&browser_version=130.0.0.0"
          "&engine_name=Blink&engine_version=130.0.0.0&os_name=Windows"
          "&os_version=10&platform=PC")

# 抖音网页版有群聊，但「这个号在群里叫什么」要额外一整套，第一期只投私聊（type=1）。
私聊类型 = 1


class 失败(Exception):
    """拉不动。`是过期` / `是风控` 让协议端决定是「换 cookie」还是「退避」。"""

    def __init__(self, 说明, 是过期=False, 是风控=False):
        super().__init__(说明)
        self.是过期 = 是过期
        self.是风控 = 是风控


# ---------------------------------------------------------------- protobuf（最小实现）
def _变长(n):
    出 = bytearray()
    v = int(n)
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            出.append(b | 0x80)
        else:
            出.append(b)
            return bytes(出)


def _整数(字段号, n):
    return _变长((字段号 << 3) | 0) + _变长(n)


def _字节(字段号, 值):
    b = 值 if isinstance(值, bytes) else str(值).encode("utf-8")
    return _变长((字段号 << 3) | 2) + _变长(len(b)) + b


def _空段(字段号):
    return _变长((字段号 << 3) | 2) + _变长(0)


def _读变长(b, i):
    shift = 0
    值 = 0
    while True:
        if i >= len(b):
            raise IndexError
        x = b[i]
        i += 1
        值 |= (x & 0x7F) << shift
        if not (x & 0x80):
            return 值, i
        shift += 7


def 解(b):
    """宽容解析：{字段号: [值, …]}。坏字节直接停 —— 响应里允许有我们不认识的字段。"""
    表, i = {}, 0
    while i < len(b):
        try:
            标, i = _读变长(b, i)
        except IndexError:
            break
        号, 型 = 标 >> 3, 标 & 7
        if not 号:
            break
        try:
            if 型 == 0:
                值, i = _读变长(b, i)
            elif 型 == 1:
                值, i = b[i:i + 8], i + 8
            elif 型 == 5:
                值, i = b[i:i + 4], i + 4
            elif 型 == 2:
                长, i = _读变长(b, i)
                值, i = b[i:i + 长], i + 长
            else:
                break
        except IndexError:
            break
        表.setdefault(号, []).append(值)
    return 表


def _一(表, 号, 缺=None):
    值 = 表.get(号)
    return 值[0] if 值 else 缺


def 字(值):
    if isinstance(值, bytes):
        return 值.decode("utf-8", "replace")
    return "" if 值 is None else str(值)


def _块们(表, 号):
    return [x for x in (表.get(号) or []) if isinstance(x, bytes)]


# ---------------------------------------------------------------- 信封
_序 = [10000 + int(time.time() * 1000) % 89]


def 信封(cmd, 内层):
    """页面同款信封：cmd 是命令号，内层是裸 protobuf（外面再包一层）。"""
    _序[0] += 1

    def 头(k, v):
        return _字节(15, _字节(1, k) + _字节(2, v))

    return b"".join([
        _整数(1, cmd),
        _整数(2, _序[0]),
        _字节(3, "0.1.8"),                       # 协议版本
        _空段(4),
        _整数(5, 3),
        _整数(6, 1),
        _字节(7, "0d50935:feat/pc-im-group"),    # 前端构建标识（页面同款）
        _字节(8, 内层),
        _字节(9, "0"),
        _字节(11, "douyin_pc"),
        _字节(14, "360000"),
        头("session_aid", "6383"), 头("session_did", "0"),
        头("app_name", "douyin_pc"), 头("priority_region", "cn"),
        头("user_agent", UA), 头("cookie_enabled", "true"),
        头("browser_language", "zh-CN"), 头("browser_platform", "Win32"),
        头("browser_name", "Mozilla"), 头("browser_version", UA.split("/", 1)[1]),
        头("browser_online", "true"), 头("screen_width", "800"),
        头("screen_height", "600"), 头("timezone_name", "Asia/Shanghai"),
        头("deviceId", "0"), 头("is-retry", "0"),
        _整数(18, 1),
        _字节(21, "douyin_web"), _字节(22, "web_sdk"),
    ])


def _请求(路径, 体=b"", cookie="", 超时=12, 方法="POST"):
    """一个地方管住所有出站：头、UA、cookie、超时、错误分类。"""
    头们 = {"User-Agent": UA, "Referer": 网页根 + "/", "Origin": 网页根,
          "Accept-Language": "zh-CN,zh;q=0.9"}
    if cookie:
        头们["Cookie"] = cookie
    if 方法 == "POST":
        头们["Content-Type"] = "application/x-protobuf"
        头们["Accept"] = "application/x-protobuf"
    请 = urllib.request.Request(IM根 + 路径 if 路径.startswith("/v1/") else 路径,
                              data=体 if 方法 == "POST" else None,
                              headers=头们, method=方法)
    try:
        with urllib.request.urlopen(请, timeout=超时) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        原 = e.read()[:300].decode("utf-8", "replace")
        raise 失败("抖音接口 HTTP %s：%s" % (e.code, 原[:200])) from None
    except Exception as e:                                   # noqa: BLE001
        raise 失败("抖音接口打不通：%s" % e) from None


def 网页请求(路径, cookie="", 超时=12):
    return _请求(网页根 + 路径, cookie=cookie, 超时=超时, 方法="GET")


def 会话们(cookie, 超时=12):
    """一次请求拿到全部已建立会话 + 每会话最近 20 条。

    返回 {我自己, 会话们:[{conv_id, 短号, 类型, ticket, 对端uid, 消息们}]}，
    消息按时间从旧到新。没有 cookie 时对面回 `unexepcted session length` ——
    那是「没有会话」，不是坏包。
    """
    原 = _请求("/v1/message/get_message_by_init",
              体=信封(2043, _字节(2043, b"")), cookie=cookie, 超时=超时)
    外层 = 解(原)
    状态 = 字(_一(外层, 4))
    if 状态 and 状态 != "OK":
        低 = 状态.lower()
        空会话 = "session length" in 低
        raise 失败("抖音私信接口说：%s%s" % (
            状态,
            "（这句的意思是「没有可用会话」—— 要么 cookie 没填 / 失效，"
            "要么这个号真的一个会话都没有）" if 空会话 else ""),
            是过期=空会话 or "login" in 低,
            是风控=("too many" in 低 or "frequen" in 低))
    包 = 解(_一(外层, 6) or b"")
    内 = 解(_一(包, 2043) or b"")
    我 = 自己号(cookie)
    出 = []
    for 块 in _块们(内, 1):
        会话 = 解(块)
        核心 = 解(_一(会话, 1) or b"")
        conv_id = 字(_一(核心, 1))
        if not conv_id:
            continue
        消息们 = []
        for 原条 in _块们(会话, 2):
            条 = 解(原条)
            发件人 = 字(_一(条, 7))
            正文 = 字(_一(条, 8))
            时刻 = int(_一(条, 10) or 0)
            解出的 = 解正文(正文)
            if 解出的 is None:
                continue
            消息们.append({"uid": 发件人, "at": 时刻, "文字": 解出的["文字"],
                           "型": 解出的["型"], "自己的": bool(我) and 发件人 == 我})
        # 线序实测不稳定（参考实现也这么说），一律按时间排
        消息们.sort(key=lambda x: x["at"] or 0)
        出.append({"conv_id": conv_id,
                   "短号": 字(_一(核心, 2)),
                   "类型": int(_一(核心, 3) or 0),
                   "ticket": 字(_一(核心, 4)),
                   "对端uid": 对端uid(conv_id, 我),
                   "成员们": 成员们(核心),
                   "消息们": 消息们[-20:]})
    return {"我自己": 我, "会话们": 出}


def 解正文(原):
    """一条消息的正文是 JSON 字符串。不是文字的（卡片/表情/系统提示）先认出来，别硬当话。"""
    原 = (原 or "").strip()
    if not 原:
        return None
    try:
        值 = json.loads(原)
    except Exception:                                        # noqa: BLE001
        return {"文字": 原[:2000], "型": "text"}
    if not isinstance(值, dict):
        return {"文字": str(值)[:2000], "型": "text"}
    文字 = str(值.get("text") or 值.get("content_title") or "").strip()
    型 = "card" if int(值.get("aweType") or 0) == 800 else "text"
    if not 文字:
        return None                       # 纯表情 / 纯图片：一期不投（投了也没正文）
    return {"文字": 文字[:2000], "型": 型}


def 对端uid(conv_id, 我=""):
    """会话 id 是 `0:<类型>:<uidA>:<uidB>`，把「我自己」那个剔掉就是对面。

    段长短不设门槛：早期号里有短 id，卡长度只会把「对面是谁」判成空。
    """
    段们 = [x for x in str(conv_id or "").split(":") if x.isdigit()]
    别人 = [x for x in 段们 if x != str(我)]
    return 别人[-1] if 别人 else (段们[-1] if 段们 else "")


_自己缓存 = {"v": "", "ts": 0.0}


def 成员们(核心):
    """群会话里带的**成员名册**：`[{uid, sec_uid}]`（私聊会话没有，回空表）。

    2026-11-26 摊开 blob 看出来的：核心字段 6 下第一层是 1 条，里面 `field 1` 重复 N 次，
    每一次是 `{1:{1:uid, 5:sec_uid}, 2:…}`。**没有昵称** —— 名字要拿 sec_uid 去
    `名片.查名片`（profile/other）换。这条路补上了「uid → 名字」中间缺的那格：
    以前 uid 和昵称之间隔着 sec_uid，而 sec_uid 只有浏览器会话列表里有。

    只做**已经在这一份名册里的人**（实测这个群的 152 人只列出十几个活跃的）——
    不在名册里的，发群时 @ 不出来就退回纯文字，不假装。
    """
    出 = []
    原 = _一(核心, 6)
    if not isinstance(原, bytes):
        return 出
    try:
        块 = 解(原)
    except Exception:                                        # noqa: BLE001
        return 出
    if not isinstance(块, dict):
        return 出
    for 条 in _块们(块, 1):
        人 = 解(条)
        if not isinstance(人, dict):
            continue
        uid = _一(人, 1)                    # 1 = 数字 uid
        sec = 字(_一(人, 5) or b"")        # 5 = sec_uid（字符串）
        if isinstance(uid, int) and sec:
            出.append({"uid": str(uid), "sec_uid": sec})
    return 出


def 自己号(cookie):
    """我这个号是谁。缓存 10 分钟：每轮轮询都要用它判「这条是不是我自己发的」。"""
    if _自己缓存["v"] and time.time() - _自己缓存["ts"] < 600:
        return _自己缓存["v"]
    try:
        import 登录
        名 = 登录.自己(cookie)
    except Exception:                                        # noqa: BLE001
        return ""          # 失败别缓存：缓存空串等于十分钟全瞎（回声防护一起瞎）
    值 = str(名.get("uid") or "")
    if 值:
        _自己缓存.update(v=值, ts=time.time())
    return 值


def 转事件(会话, 消息, 自己uin, 自己的uid="", 昵称=""):
    """一条抖音私信 → 一条 OneBot 11 消息事件；不值得投的返回 None。

    · 自己发的（手机那头回的）不投 —— 机器人不需要自己的回声
    · 卡片 / 表情这类没有正文的，一期不投（解正文 那边已经丢掉）
    · message_id 是拼出来的：对面没给消息 id，只有毫秒时间戳，所以用
      `conv_id:时间戳:发件人`。它**只在本连接内有意义**，反查要去本地索引里找。
    """
    发件人 = str(消息.get("uid") or "")
    # 自查双保险：自己的uid 是从 profile/self 接口拿的，那个接口一抖就空串，
    # 只比它就把机器人自己发的话当用户消息投回去了（回声：她答自己）。
    # 消息解析里那条「自己的」标记也依赖同一个空串 —— 所以拿不到接口结果时
    # 退回用账号 uin（自己uin）比一遍。
    我是谁 = str(自己的uid or "").strip() or str(自己uin or "").strip()
    if not 发件人 or (我是谁 and 发件人 == 我是谁) or 消息.get("自己的"):
        return None
    文字 = str(消息.get("文字") or "").strip()
    if not 文字:
        return None
    私聊 = int(会话.get("类型") or 0) == 私聊类型
    对端 = str(会话.get("对端uid") or 发件人)
    事件 = {
        "time": int((消息.get("at") or 0) // 1000 or time.time()),
        "self_id": _整(自己uin),
        "post_type": "message",
        "message_type": "private" if 私聊 else "group",
        "sub_type": "friend" if 私聊 else "normal",
        "message_id": "%s:%s:%s" % (会话.get("conv_id"), 消息.get("at"), 发件人),
        "user_id": _整(发件人),
        "message": [{"type": "text", "data": {"text": 文字}}],
        "raw_message": 文字,
        "font": 0,
        "sender": {"user_id": _整(发件人), "nickname": 昵称 or 发件人,
                   "card": 昵称 or 发件人, "role": "member", "sex": "unknown", "age": 0},
    }
    if 私聊:
        事件["target_id"] = _整(对端)
    else:
        事件["group_id"] = _整(对端)
    # 快捷回的原始结构：机器人不读它，只是把「这条是哪来的」留成证据
    事件["抖音"] = {"conv_id": 会话.get("conv_id"), "ticket": 会话.get("ticket"),
                    "uid": 发件人, "at": 消息.get("at"), "型": 消息.get("型")}
    return 事件


def _整(值):
    """能当 int 就当 int（OneBot 11 的 id 是数字），太长或不是数字就原样给字符串。"""
    s = str(值 or "").strip()
    try:
        n = int(s)
    except Exception:                                        # noqa: BLE001
        return s
    return n if -(2 ** 62) < n < 2 ** 62 else s


def 段们转纯文本(段们):
    """OneBot 段 → 纯文本。抖音私信**没有发送这条路**（见文件头），
    这个函数留着只为一件事：哪天有了发送口，解析不用再写一遍。"""
    出 = []
    for 段 in 段们 or []:
        if not isinstance(段, dict):
            continue
        if 段.get("type") == "text":
            出.append(str((段.get("data") or {}).get("text") or ""))
        elif 段.get("type") == "image":
            出.append("[图片]")
        elif 段.get("type") == "face":
            出.append("[表情]")
    return "".join(出)
