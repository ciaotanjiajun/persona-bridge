#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""协议端.py —— 抖音「私信」→ OneBot 11（收 + 发）

    python3 协议端.py --账号 <账号目录名>        # 连接/账号/抖音/<账号>/账号信息.yaml
    python3 协议端.py --账号 <号> --补历史       # 首轮把会话里的历史也投一遍（调试用）

## 这一版能干什么、不能干什么（先说清楚，别让人以为接上了）

**收**：把这个号的**抖音私信收进来**，按 OneBot 11 的消息事件投给机器人。
一次请求拿全部会话 + 每个会话最近 20 条，只认 cookie，不签名、不起浏览器
（见 私信.py 的文件头、接口实测.md）。

**发**：能发了，走的是**浏览器那条路**（`发送.py` + `浏览器桥.mjs`，无头 Chrome 跑
抖音自己的前端：点开会话 → 粘正文 → 回车 → 回读确认）。之前这一格写的是「不做」，
理由是「没有 HTTP 发送口」—— 那仍然成立（参考实现 dsh-douyin-scroll 也这么结论），
但「没有 HTTP 口」不等于「发不出去」，只等于**不能用 HTTP 发**。2026-11-26 补上这条
浏览器路之后，`send_private_msg` 是真发的，成功的判据是**回读**（我发的条数 +1
且输入框空了），不是「点了一下就报成功」。

代价写在明处：发一条要起一次无头 Chrome（几秒），坏得也脆（抖音改版就坏）。
所以它跟收的那条路**完全分开**：浏览器起不来 / 没登录 / 页面改版，只影响发，不影响收。

**群发不做**：网页端发的群里人可能收不到（参考实现在一个号上实测回执 7523，
自己重新登录能看到、群里别人没收到）。手机端正常。这种事没有第二个号验过，
就不假装能发 —— `send_group_msg` 回明确的失败并说明原因。

## 为什么收是轮询

抖音私信没有推送（没有可用的 WebSocket）。跟哔哩哔哩那边一个形状：
`get_message_by_init` 定期扫，延迟 = 轮询秒。区别是抖音一次就把所有会话都给了，
所以一轮只要一个请求，比 B 站那套（先列会话再逐会话拉消息）轻得多。

## 游标与本地索引

每条带毫秒时间戳，没有消息 id。所以游标就是「每个会话已经投到哪一刻」：
`运行时/私信游标.json = {conv_id: 毫秒}`。首轮只种游标、不投递 ——
不然第一次启动会把二十条历史当成刚说的话灌给机器人。

顺手记一份 `运行时/私信消息.json`（最近 300 条，`message_id → {conv, uid, 文字, at}`）：
`get_msg`（按 id 查一条）在抖音这边本来无路可走，有了这份索引，**本进程投出去过的**
就查得到；没投过的如实回 1404，不假装。

## 认人（昵称 / sec_uid）

会话包里只有数字 uid。昵称与 sec_uid 由 `名片.py` 刷出来（浏览器会话列表 +
profile/other 反查），落在 `运行时/私信名片.json`。这一层每轮读一次那份文件，
所以人跑一遍 `名片.py`，这里不用重启就认得人了。
"""

import argparse
import json
import os
import sys
import threading
import time

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "浏览器")            # …/连接/抖音/协议层
协议层 = os.path.dirname(本层)                                  # …/连接/抖音/协议层
平台根 = os.path.dirname(协议层)                                # …/连接/抖音
连接根 = os.path.dirname(平台根)                                # …/连接
ONEBOT = os.path.join(连接根, "OneBot")
for _p in (ONEBOT, 本层):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 日志控制        # noqa: E402
import 私信            # noqa: E402
import 登录            # noqa: E402
import 发送            # noqa: E402   ← 发私信 / 读会话（无头浏览器那条路）
import 刷视频          # noqa: E402   ← 推荐流 / 评论 / 弹幕（另一条无头浏览器路）
import 名片            # noqa: E402   ← uid → 昵称 + sec_uid
from 服务端 import OneBot端, 动作服务   # noqa: E402


def _回执码(答):
    """从桥抄回来的回执里读服务端的状态码（protobuf 第 3 字段）。

    抖音 `/v1/message/send` 回的是 protobuf 不是 JSON：
        `08 64 10 9e 4e 18 00 22 02 4F 4B` → 第 3 字段 = 0，后面跟 "OK"
    群聊那边出过 7523（页面看得见、群里别人收不到），就是这一字段。
    认不出来返回 None —— 不假装知道。
    """
    for 条 in (答 or {}).get("回执们") or []:
        话 = str((条 or {}).get("话") or "")
        头 = 话.find("hex ")
        if 头 < 0:
            continue
        十六 = 话[头 + 4:].split()[0] if len(话) > 头 + 4 else ""
        try:
            原 = bytes.fromhex(十六)
        except ValueError:
            continue
        i, 读 = 0, {}
        while i < len(原):
            标 = 0
            for 位移 in range(0, 64, 7):
                if i >= len(原):
                    break
                b = 原[i]
                i += 1
                标 |= (b & 0x7F) << 位移
                if not b & 0x80:
                    break
            号, 型 = 标 >> 3, 标 & 7
            if not 号:
                break
            if 型 == 0:
                值 = 0
                for 位移 in range(0, 64, 7):
                    if i >= len(原):
                        break
                    b = 原[i]
                    i += 1
                    值 |= (b & 0x7F) << 位移
                    if not b & 0x80:
                        break
                读.setdefault(号, 值)
            elif 型 == 2:
                长 = 0
                for 位移 in range(0, 64, 7):
                    if i >= len(原):
                        break
                    b = 原[i]
                    i += 1
                    长 |= (b & 0x7F) << 位移
                    if not b & 0x80:
                        break
                i += 长
            elif 型 == 1:
                i += 8
            elif 型 == 5:
                i += 4
            else:
                break
        if 3 in 读:
            return int(读[3])
    return None


def _读json(路径, 默认):
    try:
        with open(路径, encoding="utf-8") as f:
            值 = json.load(f)
        return 值 if isinstance(值, dict) else dict(默认)
    except Exception:                                       # noqa: BLE001
        return dict(默认)


def _写json(路径, 值):
    os.makedirs(os.path.dirname(路径), exist_ok=True)
    临时 = 路径 + ".tmp"
    with open(临时, "w", encoding="utf-8") as f:
        json.dump(值, f, ensure_ascii=False, indent=1)
    os.replace(临时, 路径)


def _读yaml(路径):
    try:
        import yaml
        with open(路径, encoding="utf-8") as f:
            值 = yaml.safe_load(f) or {}
        return 值 if isinstance(值, dict) else {}
    except Exception:                                       # noqa: BLE001
        return {}


class 协议端(OneBot端):
    """一个抖音号 = 一个进程 = 一个 OneBot 端点（跟 QQ / 哔哩哔哩同构）。"""

    # 12 事件里的 self.platform。机器人那边靠它分平台，不能标成 qq。
    平台 = "douyin"

    def __init__(self, 账号目录, 配置):
        self.账号目录 = 账号目录
        self.配置 = 配置
        self.uin = str(配置.get("uin") or os.path.basename(账号目录))
        self.投递地址 = str(配置.get("投递") or "").strip()
        self.协议版本 = str(配置.get("协议版本") or OneBot端.协议版本).strip() or "12"
        self.轮询秒 = max(5.0, float(配置.get("轮询秒") or 15))
        self._停 = threading.Event()
        self._运行目录 = os.path.join(账号目录, "运行时")
        self._游标路径 = os.path.join(self._运行目录, "私信游标.json")
        self._昵称路径 = os.path.join(self._运行目录, "私信昵称.json")
        self._消息路径 = os.path.join(self._运行目录, "私信消息.json")
        self._群名路径 = os.path.join(self._运行目录, "群名.json")
        self._群成员路径 = os.path.join(self._运行目录, "群成员.json")
        self._游标 = _读json(self._游标路径, {})       # conv_id → 已投到的毫秒
        self._昵称 = _读json(self._昵称路径, {})
        self._消息 = _读json(self._消息路径, {})       # message_id → {conv, uid, 文字, at}
        self._名片 = 名片.读名片(账号目录)             # uid → {昵称, sec_uid}（名片.py 刷的）
        self._名片时刻 = 0.0
        self._群成员 = _读json(self._群成员路径, {})     # 群号 → {uid: sec_uid}（从群名册里来）
        self._群成员时刻 = 0.0
        self._发送超时 = max(30.0, float(配置.get("发送超时秒") or 120))
        self.cookie = self._拼cookie()
        self.自己 = {"uin": self.uin, "昵称": ""}
        self._种子 = False                             # 首轮只种游标，不投递
        self._退避 = self.轮询秒
        self._统计 = {"轮": 0, "失败": 0, "事件": 0, "投递消息": 0, "会话": 0}
        self._最后成功 = 0.0
        self._启动时刻 = time.time()

    # ------------------------------------------------------------ 配置
    def _登录态源(self):
        """cookie 从 账号信息.yaml 的 cookie: 段来（跟哔哩哔哩同一个位置）。

        也认一整串 `a=1; b=2` 的写法 —— 人从浏览器 F12 里复制出来的就是那一串。
        """
        ck = self.配置.get("cookie") or {}
        if isinstance(ck, str):
            出 = {}
            for 段 in ck.replace("\n", ";").split(";"):
                if "=" in 段:
                    k, v = 段.split("=", 1)
                    出[k.strip()] = v.strip()
            return 出
        return {str(k).strip(): str(v).strip() for k, v in dict(ck).items()}

    def _拼cookie(self):
        源 = self._登录态源()
        return "; ".join("%s=%s" % (k, v) for k, v in 源.items() if v)

    def 重新拼cookie(self):
        self.cookie = self._拼cookie()
        return self.cookie

    def 有登录态(self):
        """够不够拿去打接口。抖音只要 `sessionid`（其余几个缺了也能拉，只是更容易被风控）。"""
        return "sessionid=" in (self.cookie or "")

    # ------------------------------------------------------------ 状态
    def 刷新自己(self):
        try:
            我 = 登录.自己(self.cookie)
        except 私信.失败 as e:
            日志控制.打("错误", "查登录态失败：%s" % e)
            我 = {"uid": "", "昵称": "", "登录": False}
        if 我.get("uid"):
            self.自己 = {"uin": str(我["uid"]), "昵称": 我.get("昵称") or ""}
        return self.自己

    def _昵称查(self, uid):
        """这个人叫什么。三档，从前到后：

        ① `名片.py` 刷出来的名片表（真昵称，同时带 sec_uid —— 发私信要点人，靠的就是它）
        ② 人手填的 `运行时/私信昵称.json`（没跑名片.py 时的兜底）
        ③ 都没有就返回空串 —— **不拿 uid 当昵称装作认识**，投出去时调用方会退回 uid
        """
        键 = str(uid or "")
        卡 = self._名片.get(键)
        if isinstance(卡, dict) and 卡.get("昵称"):
            return str(卡["昵称"])
        return self._昵称.get(键) or ""

    def _sec_uid查(self, uid):
        """这个人的 sec_uid（浏览器会话列表里的稳定 id）。没有就空 —— 不猜。"""
        卡 = self._名片.get(str(uid or ""))
        return str(卡.get("sec_uid") or "") if isinstance(卡, dict) else ""

    def 重读名片(self, 最短间隔=30.0):
        """名片表是**别的进程**（名片.py）写的，这里按需重读，人刷完不用重启协议端。"""
        现在 = time.time()
        if 现在 - self._名片时刻 < 最短间隔:
            return self._名片
        self._名片时刻 = 现在
        self._名片 = 名片.读名片(self.账号目录)
        return self._名片

    # ------------------------------------------------------------ 事件
    def 投递事件(self, 事件):
        self._统计["事件"] = self._统计.get("事件", 0) + 1
        self.投递(事件)

    def _记消息(self, 事件):
        """把投出去的消息留一份索引（最近 300 条）。

        抖音没有「按 id 查一条」的口，消息 id 还是我们拿时间戳拼的；
        但机器人拿 message_id 回来问「这条说的是什么」是常事（引用回复、撤回、
        重新生成），所以至少**本进程投过的**要查得到，查不到就如实说查不到。
        """
        键 = str(事件.get("message_id") or "")
        if not 键:
            return
        self._消息[键] = {
            "conv": (事件.get("抖音") or {}).get("conv_id") or "",
            "uid": str(事件.get("user_id") or ""),
            "at": int(事件.get("time") or 0),
            "文字": str(事件.get("raw_message") or "")[:2000],
            "昵称": (事件.get("sender") or {}).get("nickname") or "",
            "自己": False,
        }
        if len(self._消息) > 300:
            旧 = sorted(self._消息.items(), key=lambda kv: int((kv[1] or {}).get("at") or 0))
            for k, _ in 旧[:len(self._消息) - 300]:
                self._消息.pop(k, None)
        self._存消息()

    def _存消息(self):
        try:
            _写json(self._消息路径, self._消息)
        except Exception:                                    # noqa: BLE001
            pass                                             # 索引写不进去不影响收消息

    def _收件人(self, 人物):
        """把 OneBot 的 user_id（数字 uid）翻成「浏览器页面上怎么找到他」。

        优先 **sec_uid**（重名也不怕，点下去一定是他）；没有再退回昵称
        （桥那边只在昵称唯一时才点，重名会明确失败，不会点错人）。
        """
        uid = str(人物 or "")
        卡 = self._名片.get(uid)
        if isinstance(卡, dict) and 卡.get("sec_uid"):
            return str(卡["sec_uid"]), "sec_uid"
        名 = self._昵称查(uid)
        if 名:
            return 名, "昵称"
        return "", ""

    def _群名(self, 群):
        """群号（19 位数字）→ 页面上那一行叫什么。

        私信接口**没有群名**：2026-11-26 探针（（已删）群会话探针.py）把整个群会话 blob
        走了一遍，只有群号、ticket、成员 uid / sec_uid，一个名字字符串都没有；
        浏览器会话项的 React props 更狠，群那行连 sec_uid 都是空的。
        群名只活在**页面那几行字**里，所以要发群的时候去列一遍：列表里
        **没有 sec_uid 的那几行就是群**。只有一个群就直接用；好几个群分不清就如实说。
        """
        群 = str(群 or "").strip()
        缓存 = _读json(self._群名路径, {})
        if 缓存.get(群):
            return str(缓存[群]), "缓存"
        怎么 = ""
        try:
            表 = 发送.列(self.账号目录, 超时=self._发送超时)
        except 发送.桥失败 as e:
            return "", "会话列表读不出来（%s）" % e
        if not isinstance(表, list):
            表 = []
        群行 = [x for x in 表 if not str((x or {}).get("sec_uid") or "").strip()]
        群行 = [x for x in 群行 if str((x or {}).get("昵称") or "").strip()]
        怎么 = "列表里 %d 行，其中看起来像群的有 %d 行" % (len(表), len(群行))
        if len(群行) == 1:
            名 = str(群行[0].get("昵称") or "").strip()
            if 名:
                缓存[群] = 名
                _写json(self._群名路径, 缓存)
                return 名, "会话列表（只有一个群）"
            return "", 怎么
        if not 群行:
            return "", 怎么 + "；一个群都没认出来"
        名字们 = "、".join(str(x.get("昵称") or "") for x in 群行[:5])
        return "", 怎么 + "（%s），分不清哪个是这个群" % 名字们

    def _群成员表(self, 群, 最短间隔=600.0):
        """群号 → `{uid: sec_uid}`。**群名册**只在会话包里，跟着私信轮询一起下来。

        为什么要它：要在群里 @ 回一个人，页面上要的是**他在群里叫什么名字**，
        而我们手上只有 uid。以前这条路是断的（uid 和昵称之间隔着 sec_uid，
        sec_uid 只有浏览器里才有）。2026-11-26 发现群的会话 blob 里带一份成员名册
        （私信.成员们），`uid → sec_uid` 就有了，剩下的 `sec_uid → 昵称` 走 名片.查名片。
        名册只覆盖**活跃的十几个**（实测 152 人的群只列 12 个），不在里面的就 @ 不出来。
        """
        群 = str(群 or "")
        缓存 = self._群成员.get(群) or {}
        现在 = time.time()
        if 缓存 and 现在 - self._群成员时刻 < 最短间隔:
            return 缓存
        try:
            # 跟轮询抢同一个口，偶尔会慢一拍：给足 20 秒，失败就用上次那份（不阻断发送）
            答 = 私信.会话们(self.cookie, 超时=20)
        except Exception as e:                               # noqa: BLE001
            日志控制.打("常规", "群成员名册没刷新（%s）—— 先用上次那份" % e)
            return 缓存
        表 = {}
        for 会话 in (答 or {}).get("会话们") or []:
            if int(会话.get("类型") or 0) == 私信.私聊类型:
                continue
            if str(会话.get("对端uid") or "") != 群:
                continue
            for 人 in 会话.get("成员们") or []:
                if 人.get("uid") and 人.get("sec_uid"):
                    表[str(人["uid"])] = str(人["sec_uid"])
        if 表:
            self._群成员[群] = 表
            self._群成员时刻 = 现在
            _写json(self._群成员路径, self._群成员)
        return 表 or 缓存

    def _群里的名(self, 群, uid):
        """uid → 这个人在**群里**叫什么。三档，都拿不到就回空（调用方退回纯文字 @）。

        ① 名片表 / 手填的私信昵称（同一个人发过私信就有）
        ② 群名册里的 sec_uid → 名片.查名片（profile/other）→ 昵称，顺手记进名片表
        """
        uid = str(uid or "")
        名 = self._昵称查(uid)
        if 名:
            return 名
        sec = self._群成员表(群).get(uid) or ""
        if not sec:
            return ""
        try:
            卡 = 名片.查名片(self.cookie, sec)
        except Exception as e:                               # noqa: BLE001
            日志控制.打("常规", "查群成员名片没成（uid %s）：%s" % (uid, e))
            return ""
        名 = str((卡 or {}).get("昵称") or "")
        if 名:
            self._昵称[uid] = 名
            self._名片[uid] = {"昵称": 名, "sec_uid": sec}
            try:
                _写json(self._昵称路径, self._昵称)
            except Exception:                                # noqa: BLE001
                pass
        return 名

    def _拆提到(self, 原话):
        """OneBot 的 message 段里挑出 at 段：`([uid…], 纯文字)`。

        QQ 那边 @ 是 `{"type":"at","data":{"qq":"123"}}`，抖音这边没有 at 段 ——
        名字得从 uid 换出来，再在浏览器里**真 @ 一下**（见 浏览器桥.mjs 的 --at）。
        `qq` 是数字或 "all"；"all"（@全体）抖音这边没有，忽略。
        """
        提 = []
        文 = []
        段们 = 原话 if isinstance(原话, list) else []
        for 段 in 段们:
            if not isinstance(段, dict):
                continue
            if 段.get("type") == "at":
                到 = str((段.get("data") or {}).get("qq") or "").strip()
                if 到 and 到.isdigit():
                    提.append(到)
                continue
            文.append(私信.段们转纯文本([段]))
        if 段们:
            return 提, "".join(文)
        return [], (原话 if isinstance(原话, str) else "")

    def _码(self, 类别):
        """桥的失败类别 → OneBot 的 retcode。让机器人那边一眼看出「该换登录态还是该重试」。"""
        return {发送.桥失败.没登录: 1401,      # 登录态没了：重试没用，要去扫码
                发送.桥失败.被占用: 1402,      # 浏览器资料被别人占着：等会儿再来
                发送.桥失败.没找到人: 1404,    # 页面上找不到这个人：先刷名片
                发送.桥失败.起不来: 1501,      # node / puppeteer / 显示环境没齐
                发送.桥失败.没发出去: 1500,    # 页面没认：可以重试
                }.get(类别, 1500)

    def _刷失败(self, e):
        """刷视频/评论/弹幕那一路没成。跟发私信一样，把「要不要重试」带给上层。"""
        日志控制.打("错误", "刷视频没成（%s）：%s" % (e.类别, e))
        return {"status": "failed", "retcode": self._码(e.类别),
                "message": "%s" % e,
                "data": {"类别": e.类别, "可重试": e.值得重试}}

    def 心跳(self):
        while not self._停.wait(30):
            self.投递({
                "time": int(time.time()), "self_id": 私信._整(self.uin),
                "post_type": "meta_event", "meta_event_type": "heartbeat",
                "status": {"online": True, "good": True}, "interval": 30000,
                "平台": "抖音",
            })

    # ------------------------------------------------------------ 轮询
    def 扫一轮(self):
        """拉一次，把游标之后的消息投出去。返回投了几条。"""
        if not self.有登录态():
            self.重新拼cookie()
        if not self.有登录态():
            raise 私信.失败("没有登录态：账号信息.yaml 的 cookie.sessionid 是空的",
                          是过期=True)
        self.重读名片()                                # 名片.py 刚刷过的话，这一轮就认得人
        结果 = 私信.会话们(self.cookie)
        我 = 结果.get("我自己") or ""
        投了 = 0
        self._统计["会话"] = len(结果.get("会话们") or [])
        for 会话 in 结果.get("会话们") or []:
            conv = str(会话.get("conv_id") or "")
            if not conv:
                continue
            消息们 = 会话.get("消息们") or []
            if not 消息们:
                continue
            最新 = max(int(m.get("at") or 0) for m in 消息们)
            上回 = int(self._游标.get(conv) or 0)
            # 第一次见这个会话：只种游标，别把历史灌进机器人
            if not 上回 and not self._种子:
                self._游标[conv] = 最新
                continue
            新 = [m for m in 消息们 if int(m.get("at") or 0) > 上回]
            新.sort(key=lambda m: int(m.get("at") or 0))
            for 消息 in 新:
                昵称 = self._昵称查(消息.get("uid"))
                事件 = 私信.转事件(会话, 消息, self.uin, 自己的uid=我, 昵称=昵称)
                if not 事件:
                    continue
                self.投递事件(事件)
                self._记消息(事件)                     # 留索引：get_msg 靠它
                投了 += 1
                if 日志控制.要("详细"):
                    日志控制.打("详细", "投递 %s → %s: %s"
                                     % (消息.get("uid"), 会话.get("对端uid"),
                                        (事件.get("raw_message") or "")[:60]))
            self._游标[conv] = max(上回, 最新)
        if self._游标:
            _写json(self._游标路径, self._游标)
        return 投了

    def 轮询(self):
        while not self._停.is_set():
            try:
                n = self.扫一轮()
                self._种子 = True
                self._退避 = self.轮询秒
                self._统计["轮"] = self._统计.get("轮", 0) + 1
                self._统计["投递消息"] = self._统计.get("投递消息", 0) + int(n or 0)
                self._最后成功 = time.time()
                self._停.wait(1 if n else self.轮询秒)   # 有新消息就快点看下一轮
            except 私信.失败 as e:
                self._种子 = True
                self._统计["失败"] = self._统计.get("失败", 0) + 1
                if e.是过期:
                    日志控制.打("错误", "%s —— 把 账号信息.yaml 里 cookie.sessionid 换一份，"
                                       "五分钟后再试。" % e)
                    self._停.wait(300)
                elif e.是风控:
                    self._退避 = min(max(self._退避 * 1.6, 120), 300)
                    日志控制.打("错误", "%s —— 退避到 %.0f 秒（抖音对频率敏感，别硬刷）"
                                       % (e, self._退避))
                    self._停.wait(self._退避)
                else:
                    日志控制.打("错误", "%s —— %.0f 秒后重试" % (e, self.轮询秒))
                    self._停.wait(self.轮询秒)
            except Exception as e:                           # noqa: BLE001
                self._种子 = True
                # 网络/TLS 抖动别按原节拍硬刷（跟 B 站一个口径）：起步 1 分钟、爬到 5 分钟顶。
                # 原来这里 wait(轮询秒) 是零退避，断一次就连着撞。
                self._退避 = min(max(self._退避 * 1.5, 60), 300)
                日志控制.打("错误", "轮询出错：%s: %s —— %.0f 秒后重试"
                                    % (type(e).__name__, e, self._退避))
                self._停.wait(self._退避)

    # ------------------------------------------------------------ 动作
    def 处理动作(self, action, params):
        # -------------------------------------------------- 我是谁 / 健康
        if action == "get_login_info":
            self.刷新自己()
            return {"status": "ok", "retcode": 0,
                    "data": {"user_id": 私信._整(self.自己.get("uin") or self.uin),
                             "nickname": self.自己.get("昵称") or ""}}

        # -------------------------------------------------- 认人（名片）
        if action in ("douyin_nicknames", "get_nicknames"):
            # 刷一遍名片表：开一次无头浏览器读会话列表，再逐条 profile/other 反查 uid。
            # 慢（十几秒，还要一份登录态），所以做成动作让人显式催，不偷偷跑。
            try:
                表, 小结 = 名片.刷新(self.账号目录, cookie=self.cookie, 超时=self._发送超时)
            except 发送.桥失败 as e:
                return {"status": "failed", "retcode": self._码(e.类别),
                        "message": "名片刷不了：%s" % e, "data": None}
            self._名片 = 表
            self._名片时刻 = time.time()
            return {"status": "ok", "retcode": 0, "data": 小结}

        if action in ("douyin_nickname_list", "get_nickname_list"):
            self.重读名片(最短间隔=0)
            return {"status": "ok", "retcode": 0,
                    "data": [{"user_id": 私信._整(uid), "nickname": 卡.get("昵称") or "",
                              "sec_uid": 卡.get("sec_uid") or ""}
                             for uid, 卡 in self._名片.items()]}

        if action in ("get_status", "get_version_info", "get_version"):
            存活 = int(time.time() - self._启动时刻)
            健康 = bool(self._最后成功) and (time.time() - self._最后成功) <= max(self.轮询秒 * 3, 90)
            return {"status": "ok", "retcode": 0,
                    "data": {"online": bool(self.有登录态()), "good": True,
                             "app_name": "qqhook-douyin", "app_version": "0.1.0",
                             "账号": self.uin,
                             "消息源": "私信轮询",
                             "uptime": 存活,
                             "日志级别": 日志控制.级别(self.uin),
                             "健康": 健康,
                             "最后收包": int(self._最后成功) or None,
                             "名片": len(self._名片),
                             "计数": {"收包": self._统计.get("轮", 0),
                                      "发包": self._统计.get("发包", 0),
                                      "事件": self._统计.get("事件", 0),
                                      "投递消息": self._统计.get("投递消息", 0),
                                      "轮询失败": self._统计.get("失败", 0),
                                      "会话": self._统计.get("会话", 0)}}}

        # -------------------------------------------------- 只读：会话 / 历史
        if action in ("douyin_conversations", "get_friend_list", "get_group_list"):
            try:
                结果 = 私信.会话们(self.cookie)
            except 私信.失败 as e:
                return {"status": "failed", "retcode": 100, "message": str(e), "data": None}
            会话们 = 结果.get("会话们") or []
            只要私聊 = action == "get_friend_list"
            只要群 = action == "get_group_list"
            列出 = []
            for 会话 in 会话们:
                私聊 = int(会话.get("类型") or 0) == 私信.私聊类型
                if 只要私聊 and not 私聊:
                    continue
                if 只要群 and 私聊:
                    continue
                对端 = str(会话.get("对端uid") or "")
                条 = {"user_id": 私信._整(对端), "nickname": self._昵称查(对端) or 对端,
                      "remark": "", "conv_id": 会话.get("conv_id"),
                      "会话类型": "私聊" if 私聊 else "群聊"}
                if not 私聊:
                    条["group_id"] = 私信._整(对端)
                列出.append(条)
            return {"status": "ok", "retcode": 0, "data": 列出}

        if action in ("get_friend_msg_history", "get_group_msg_history", "get_msg_history"):
            # 协议口一次只给每个会话最近 20 条，而且**没有翻页**（不是藏着参数，是真没有）。
            # 但页面那边能给出「现在这个会话里看得见的那些」——比 20 条多，也不保证到底。
            # 所以这条路走浏览器桥（慢、要登录态），说清楚给的是哪一段，别让人以为能全量翻。
            对象 = params.get("user_id") or params.get("group_id")
            if not 对象:
                raise ValueError("没给 %s" % ("group_id" if action == "get_group_msg_history"
                                             else "user_id"))
            self.重读名片()
            到, _ = self._收件人(对象)
            if not 到:
                return {"status": "failed", "retcode": 1404,
                        "message": "不知道这个人在页面上是哪一行（缺 sec_uid）：先跑一次 名片.py",
                        "data": None}
            try:
                消息们, 原 = 发送.读(self.账号目录, 到, 超时=self._发送超时)
            except 发送.桥失败 as e:
                return {"status": "failed", "retcode": self._码(e.类别),
                        "message": "翻不了：%s" % e, "data": None}
            出 = []
            for i, 消 in enumerate(消息们):
                键 = "桥:%s:%d" % (原.get("sec_uid") or 到, i)
                出.append({"time": 0, "message_type": "private",
                           "message_id": 键,
                           "user_id": 私信._整(对象),
                           "message": [{"type": "text", "data": {"text": 消.get("文字") or ""}}],
                           "raw_message": 消.get("文字") or "",
                           "sender": {"user_id": 私信._整(对象),
                                      "nickname": 消.get("昵称") or self._昵称查(对象) or "",
                                      "card": "", "role": "member"},
                           "自己的": 消.get("谁") == "me"})
            return {"status": "ok", "retcode": 0, "data": 出,
                    "note": "浏览器桥读的是页面上现在看得见的那一段（旧→新）：没有时间戳、"
                            "没有消息 id（id 是拼的），也不保证从头到尾全在"}

        if action == "get_msg":
            # 抖音没有「按 id 查一条」的口（消息 id 本来就是我们拿时间戳拼的）。
            # 但**本进程投出去过的**都留了索引，查得到就照实给，查不到就明说查不到。
            键 = str(params.get("message_id") or params.get("msg_id") or "")
            if not 键:
                raise ValueError("没给 message_id")
            记 = self._消息.get(键) or {}
            if not 记:
                return {"status": "failed", "retcode": 1404,
                        "message": "这条不在本地索引里（抖音没有按 id 查的口，只记了本进程"
                                   "投出去过的最近 300 条）", "data": None}
            return {"status": "ok", "retcode": 0,
                    "data": {"time": int(记.get("at") or 0),
                             "message_type": "private",
                             "message_id": 键,
                             "user_id": 私信._整(记.get("uid")),
                             "message": [{"type": "text",
                                          "data": {"text": 记.get("文字") or ""}}],
                             "raw_message": 记.get("文字") or "",
                             "sender": {"user_id": 私信._整(记.get("uid")),
                                        "nickname": 记.get("昵称") or "",
                                        "card": "", "role": "member"}}}

        # -------------------------------------------------- 发（无头浏览器那条路）
        if action in ("send_private_msg", "send_msg"):
            人物 = params.get("user_id") or params.get("target_id") or params.get("uid")
            原话 = params.get("message")
            # OneBot 11 的 message 既可能是段数组，也可能是一整串字符串，两种都要认
            文字 = 原话 if isinstance(原话, str) else 私信.段们转纯文本(原话)
            文字 = 文字 or str(params.get("text") or "")
            if not str(文字 or "").strip():
                raise ValueError("没给要发的内容（message 或 text）")
            if not 人物:
                raise ValueError("没给 user_id")
            self.重读名片()
            到, 怎么 = self._收件人(人物)
            if not 到:
                return {"status": "failed", "retcode": 1404,
                        "message": "不知道该在页面上点谁：这个人还没有 sec_uid / 昵称。"
                                   "先跑一次 名片.py --账号 %s 刷一遍名片表。" % self.uin,
                        "data": None}
            try:
                答 = 发送.发(self.账号目录, 到, str(文字), 超时=self._发送超时)
            except 发送.桥失败 as e:
                日志控制.打("错误", "发私信没成（%s）：%s" % (e.类别, e))
                return {"status": "failed", "retcode": self._码(e.类别),
                        "message": "发不出去：%s" % e,
                        "data": {"类别": e.类别, "可重试": e.值得重试}}
            键 = "自己:%s:%d" % (私信._整(人物), int(time.time() * 1000))
            self._消息[键] = {"conv": "", "uid": str(人物), "at": int(time.time()),
                              "文字": str(文字), "昵称": self._昵称查(人物), "自己": True}
            self._存消息()
            self._统计["发包"] = self._统计.get("发包", 0) + 1
            return {"status": "ok", "retcode": 0,
                    "data": {"message_id": 键, "到": 答.get("到"),
                             "按": 怎么,
                             "回读": 答.get("回读"),
                             "我发的条数": [答.get("我发的之前"), 答.get("我发的之后")]}}

        if action == "send_group_msg":
            # 2026-11-26 改口：以前这里是**一口回绝**（另一个号上实测回执 7523：自己重新
            # 登录看得见、群里别人没收到）。这号进群后重新对了一遍 —— 同一个接口
            # `/v1/message/send` 回的 protobuf 第 3 字段是 0、后面跟着 "OK"，**不是 7523**。
            # 所以群聊改成「真发，但判据要看回执」：回读只管页面，回执才管服务端。
            群 = str(params.get("group_id") or params.get("群") or params.get("群号") or "")
            原话 = params.get("message")
            # 群里的 @ 是真 @：at 段里的 uid 先换成「他在群里叫什么」，再让浏览器点出来。
            # 换不出来（名册里没有、也没发过私信）就不假装 —— 退回纯文字「@uid」不体面，
            # 那就干脆不 @，把这件事写回 data 里。
            提们, 文字 = self._拆提到(原话)
            文字 = 文字 or str(params.get("text") or "")
            if not str(文字 or "").strip():
                raise ValueError("没给要发的内容（message 或 text）")
            if not 群:
                raise ValueError("没给 group_id（发到哪个群）")
            名, 怎么 = self._群名(群)
            if not 名:
                return {"status": "failed", "retcode": 1404,
                        "message": "认不出这个群在页面上叫什么（%s）。"
                                   "先跑一次 发送.py --列 看看群名，或者群里多聊两句再试。" % 怎么,
                        "data": None}
            提到们, 提不到 = [], []
            if 提们:
                self.重读名片()
                for uid in 提们:
                    叫 = self._群里的名(群, uid)
                    (提到们 if 叫 else 提不到).append(叫 or uid)
                if 提到们:
                    日志控制.打("常规", "群里要 @：%s" % "、".join(提到们))
                if 提不到:
                    日志控制.打("常规", "这几个 @ 不出来（群里没有名字）：%s" % "、".join(提不到))
            try:
                答 = 发送.发(self.账号目录, 名, str(文字), 提到=提到们, 超时=self._发送超时)
            except 发送.桥失败 as e:
                日志控制.打("错误", "发群没成（%s）：%s" % (e.类别, e))
                return {"status": "failed", "retcode": self._码(e.类别),
                        "message": "发不出去：%s" % e,
                        "data": {"类别": e.类别, "可重试": e.值得重试}}
            码 = _回执码(答)
            键 = "自己:%s:%d" % (私信._整(群), int(time.time() * 1000))
            self._消息[键] = {"conv": "", "uid": str(群), "at": int(time.time()),
                              "文字": str(文字), "昵称": 名, "自己": True}
            self._存消息()
            self._统计["发包"] = self._统计.get("发包", 0) + 1
            if not 答.get("回读"):
                return {"status": "failed", "retcode": 1500,
                        "message": "页面回读没看到这条 —— 大概没发出去",
                        "data": {"回执": 码}}
            if 码 not in (None, 0):
                # 回执有码又不是 0：服务端没收（群聊那个 7523 就是这一档）
                return {"status": "failed", "retcode": 1500,
                        "message": "服务端回执 %s：这条没收（群里别人可能看不见）" % 码,
                        "data": {"回执": 码}}
            return {"status": "ok", "retcode": 0,
                    "data": {"message_id": 键, "群": 群, "群名": 名, "按": 怎么,
                             "回执": 码,
                             "提到": 答.get("提到") or None,
                             "提不到": 提不到 or None,
                             "回读": 答.get("回读"),
                             "我发的条数": [答.get("我发的之前"), 答.get("我发的之后")]}}

        # 机器人照 QQ 的习惯会先亮「正在输入」、发表情回应；这里当成功收下什么也不做，
        # 不然每轮对话都刷一条「动作失败」，真出问题反而看不见。
        if action in ("set_input_status", "send_poke", "set_self_longnick",
                      "mark_msg_as_read"):
            return {"status": "ok", "retcode": 0, "data": None}

        if action in ("delete_msg", "recall_msg"):
            # 2026-11-26 实测：抖音**网页版私信没有撤回入口** ——
            # 自己发的消息上悬停不出「更多」、右键也没有菜单、整页找不到一个「撤回」文字节点。
            # 撤回只能手机端长按。所以这里如实拒绝，不让上游以为撤回成功。
            return {"status": "failed", "retcode": 1500,
                    "message": "抖音私信撤回不了：网页版没有撤回入口（悬停/右键都出不来，"
                               "实测整页没有「撤回」控件），只能用手机端长按撤回。",
                    "data": None}

        if action == "can_send_image":
            return {"status": "ok", "retcode": 0, "data": {"yes": False}}
        if action == "can_send_record":
            return {"status": "ok", "retcode": 0, "data": {"yes": False}}

        # -------------------------------------------------- 刷视频 / 评论 / 弹幕
        # 这一族全是「开一次浏览器」的动作：慢（十几到几十秒）、要排队，所以一律显式叫，
        # 不偷偷跑。每一格都带 `回读`：抖音的「发出去了」只有页面回读算数。
        if action in ("douyin_watch", "douyin_watch_state"):
            try:
                作品, 答 = 刷视频.看(self.账号目录, 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            return {"status": "ok", "retcode": 0, "data": dict(作品, 浏览器=答.get("浏览器"))}

        if action in ("douyin_watch_next", "douyin_next_video"):
            次 = int(params.get("count") or params.get("次") or 1)
            try:
                表, 答 = 刷视频.下一条(self.账号目录, 次=次, 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            return {"status": "ok", "retcode": 0,
                    "data": {"翻了": max(0, len(表) - 1), "看到的": 表,
                             "浏览器": 答.get("浏览器")}}

        if action in ("douyin_auto_watch", "douyin_watch_auto"):
            条数 = int(params.get("count") or params.get("条数") or 5)
            最短 = float(params.get("min_seconds") or params.get("最短秒") or 5)
            最长 = float(params.get("max_seconds") or params.get("最长秒") or 20)
            最短 = max(1.0, 最短)
            最长 = max(最短, 最长)
            # 每条最多停「最长秒」，翻页和落页面另算 15 秒；给足，但不无限等
            预算 = int(120 + max(1, 条数) * (最长 + 20))
            try:
                走过 = 刷视频.自动刷(self.账号目录, 条数=条数, 最短秒=最短, 最长秒=最长)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            return {"status": "ok", "retcode": 0,
                    "data": {"条数": len(走过), "预算秒": 预算, "记录": 走过}}

        if action in ("douyin_comment", "douyin_public_comment"):
            文字 = params.get("text") or params.get("message") or params.get("文字") or ""
            文字 = 文字 if isinstance(文字, str) else 私信.段们转纯文本(文字)
            if not str(文字).strip():
                raise ValueError("没给要评论的话（text / message / 文字）")
            作品 = str(params.get("video_id") or params.get("作品") or "")
            有头 = bool(params.get("headful") or params.get("有头"))
            try:
                答 = 刷视频.评论(self.账号目录, str(文字), 作品=作品, 有头=有头,
                                 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            if 答.get("要人验证"):
                # 短信二次验证：人来做，不是重试能解决的事
                # 1502 = 要人验证（短信/扫码）：既不是登录态没了（1401），也不是页面没认（1500），
                # 重试一万次也没用 —— 得让一个人去抖音里验一次。
                return {"status": "failed", "retcode": 1502,
                        "message": 答.get("说明") or "抖音要二次验证",
                        "data": {"要人验证": True, "作品id": 答.get("作品id")}}
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 答.get("作品id"), "回读": 答.get("回读"),
                             "列表条数": 答.get("列表条数"), "说明": 答.get("说明")}}

        if action in ("douyin_frames", "douyin_screenshot", "douyin_storyboard"):
            # 把作品采样成几张画面（JPEG）交给上层视觉模型 —— 「看懂视频」的那一半。
            # 参考 LockyBee/dsh-douyin-agent：采样真实画面，不下载视频、不读音轨。
            作品 = str(params.get("video_id") or params.get("作品") or "")
            if not 作品:
                raise ValueError("没给 video_id（要抽哪条作品的画面）")
            张 = int(params.get("count") or params.get("张") or 4)
            张 = max(2, min(8, 张))
            质量 = int(params.get("quality") or params.get("质量") or 70)
            到 = str(params.get("dir") or params.get("到") or "/tmp")
            try:
                答 = 刷视频.抽帧(self.账号目录, 作品=作品, 张=张, 质量=质量, 到=到,
                                 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 答.get("作品id"), "作者": 答.get("作者"),
                             "文案": 答.get("文案"), "时长": 答.get("时长"),
                             "帧们": 答.get("帧们"), "说明": 答.get("说明")}}

        if action in ("douyin_share_video", "douyin_share"):
            # 把一条作品**当卡片**分享给某个私信会话（走抖音自己的分享面板，
            # 面板里就有「分享给朋友 → 会话列表 → 每行一个『分享』」）。
            作品 = str(params.get("video_id") or params.get("作品") or "")
            到 = str(params.get("to") or params.get("到") or params.get("user_id") or "")
            if not 作品:
                raise ValueError("没给 video_id（要分享哪条作品）")
            if not 到:
                raise ValueError("没给 to（分享给谁：sec_uid 或唯一昵称）")
            try:
                答 = 发送.桥(self.账号目录, "--分享", 到=到, 作品=作品,
                            超时=self._发送超时)
            except 发送.桥失败 as e:
                return {"status": "failed", "retcode": 1500, "message": "%s" % e,
                        "data": {"类别": e.类别, "可重试": e.值得重试}}
            if not 答.get("ok"):
                return {"status": "failed", "retcode": 1500,
                        "message": 答.get("说明") or "分享没成", "data": 答.get("面板")}
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 作品, "到": 答.get("发到"),
                             "面板提示": 答.get("面板提示"), "说明": 答.get("说明")}}

        if action in ("douyin_like", "douyin_digg"):
            取消 = bool(params.get("cancel") or params.get("取消"))
            作品 = str(params.get("video_id") or params.get("作品") or "")
            if not 作品 and not (params.get("current") or params.get("当前")):
                # 写操作**必须点明是哪个作品** —— 不点名就默认为「推荐流当前这条」太危险：
                # 机器人一句话就能给一条随机视频点上赞
                raise ValueError("没给 video_id（要赞哪条作品）。确实要赞推荐流当前这条，加 current: true")
            try:
                答 = 刷视频.点赞(self.账号目录, 开=not 取消, 作品=作品, 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            if not 答.get("ok"):
                # 「网页端取消不了赞」那种：不是重试能解决的，如实回业务失败
                return {"status": "failed", "retcode": 1500,
                        "message": 答.get("说明") or "点赞没成",
                        "data": {"作品id": 答.get("作品id"), "回执": 答.get("回执"),
                                 "落地": 答.get("落地")}}
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 答.get("作品id"), "已赞": not 取消,
                             "回执": 答.get("回执"), "落地": 答.get("落地"), "说明": 答.get("说明")}}

        if action in ("douyin_favorite", "douyin_collect"):
            取消 = bool(params.get("cancel") or params.get("取消"))
            作品 = str(params.get("video_id") or params.get("作品") or "")
            if not 作品 and not (params.get("current") or params.get("当前")):
                raise ValueError("没给 video_id（要收藏哪条作品）。确实要收藏推荐流当前这条，加 current: true")
            try:
                答 = 刷视频.收藏(self.账号目录, 开=not 取消, 作品=作品, 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            if not 答.get("ok"):
                return {"status": "failed", "retcode": 1500,
                        "message": 答.get("说明") or "收藏没成",
                        "data": {"作品id": 答.get("作品id"), "落地": 答.get("落地")}}
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 答.get("作品id"), "已收藏": not 取消,
                             "状态": 答.get("状态"), "落地": 答.get("落地"), "说明": 答.get("说明")}}

        if action in ("douyin_follow", "douyin_unfollow"):
            取消 = action == "douyin_unfollow" or bool(params.get("cancel") or params.get("取消"))
            对象 = str(params.get("sec_uid") or params.get("用户") or "")
            作品0 = str(params.get("video_id") or params.get("作品") or "")
            if not 对象 and not 作品0:
                raise ValueError("没给 sec_uid 或 video_id（要关注谁）：关注是公开动作，不能靠猜")
            try:
                答 = 刷视频.关注(self.账号目录, 开=not 取消,
                                 作品=str(params.get("video_id") or params.get("作品") or ""),
                                 用户=str(params.get("sec_uid") or params.get("用户") or ""),
                                 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            if not 答.get("ok"):
                return {"status": "failed", "retcode": 1500,
                        "message": 答.get("说明") or "关注没成",
                        "data": {"sec_uid": 答.get("sec_uid"), "落地": 答.get("落地")}}
            return {"status": "ok", "retcode": 0,
                    "data": {"sec_uid": 答.get("sec_uid"), "作品id": 答.get("作品id"),
                             "之前": 答.get("之前"), "之后": 答.get("之后"),
                             "落地": 答.get("落地"), "说明": 答.get("说明")}}

        if action in ("douyin_comments", "get_douyin_comments"):
            try:
                表, 答 = 刷视频.评论们(self.账号目录,
                                     作品=str(params.get("video_id") or params.get("作品") or ""),
                                     超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 答.get("作品id"), "条数": len(表), "评论们": 表}}

        if action in ("douyin_delete_comment", "douyin_comment_delete"):
            文字 = params.get("text") or params.get("message") or params.get("文字") or ""
            文字 = 文字 if isinstance(文字, str) else 私信.段们转纯文本(文字)
            if not str(文字).strip():
                raise ValueError("没给要删的那句话（text / message / 文字）")
            try:
                答 = 刷视频.删评论(self.账号目录, str(文字),
                                 作品=str(params.get("video_id") or params.get("作品") or ""),
                                 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 答.get("作品id"), "删了": 答.get("删了"),
                             "滚了几轮": 答.get("滚了几轮"), "说明": 答.get("说明")}}

        if action in ("douyin_danmaku", "douyin_video_danmaku"):
            文字 = params.get("text") or params.get("message") or params.get("文字") or ""
            文字 = 文字 if isinstance(文字, str) else 私信.段们转纯文本(文字)
            if not str(文字).strip():
                raise ValueError("没给弹幕内容（text / message / 文字）")
            try:
                答 = 刷视频.弹幕(self.账号目录, str(文字),
                                 作品=str(params.get("video_id") or params.get("作品") or ""),
                                 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            if not 答.get("ok"):
                return {"status": "failed", "retcode": 1500,
                        "message": 答.get("说明") or "弹幕结果不明",
                        "data": {"回读": 答.get("回读"), "要人验证": 答.get("要人验证")}}
            return {"status": "ok", "retcode": 0,
                    "data": {"作品id": 答.get("作品id"), "回读": 答.get("回读")}}

        if action in ("douyin_live_rooms", "douyin_live_list"):
            try:
                房们, _ = 刷视频.直播间们(self.账号目录, 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            return {"status": "ok", "retcode": 0, "data": {"个数": len(房们), "房间们": 房们}}

        if action in ("douyin_live_danmaku", "douyin_live_comment"):
            房间 = str(params.get("room_id") or params.get("房间") or "")
            文字 = params.get("text") or params.get("message") or params.get("文字") or ""
            文字 = 文字 if isinstance(文字, str) else 私信.段们转纯文本(文字)
            if not str(文字).strip():
                raise ValueError("没给弹幕内容（text / message / 文字）")
            if not 房间:
                raise ValueError("没给 room_id（直播间号，先用 douyin_live_rooms 拿）")
            try:
                答 = 刷视频.直播弹幕(self.账号目录, 房间, str(文字), 超时=self._发送超时)
            except 刷视频.桥失败 as e:
                return self._刷失败(e)
            if not 答.get("ok"):
                return {"status": "failed", "retcode": 1500,
                        "message": 答.get("说明") or "直播弹幕结果不明", "data": None}
            return {"status": "ok", "retcode": 0,
                    "data": {"房间": 房间, "房主": 答.get("房主"), "回读": 答.get("回读")}}

        # -------------------------------------------------- 别装懂
        raise ValueError("抖音连接没实现动作 %s" % action)

    def 停(self):
        self._停.set()


def main():
    a = argparse.ArgumentParser(description="抖音私信 → OneBot 11（收 = 轮询；发 = 无头浏览器）")
    a.add_argument("--账号", required=True, help="账号目录名（uin 或标签）")
    a.add_argument("--补历史", action="store_true",
                   help="首轮把会话里的历史也投一遍（调试用；平时不要）")
    a.add_argument("--日志级别", default="", help="临时压过 日志级别.yaml")
    o = a.parse_args()

    目录 = 层路径.账号目录(o.账号)
    if not 目录:
        print("找不到账号目录：连接/账号/抖音/%s/账号信息.yaml" % o.账号, flush=True)
        return 2
    配置 = _读yaml(os.path.join(目录, "账号信息.yaml"))
    if not 配置:
        print("%s/账号信息.yaml 读不出来" % 目录, flush=True)
        return 2

    日志控制.绑定(str(配置.get("uin") or o.账号))
    if o.日志级别:
        日志控制.强制(o.日志级别)
    日志控制.打("常规", "抖音协议端启动：uin=%s 目录=%s" % (配置.get("uin"), 目录))

    端 = 协议端(目录, 配置)
    if o.补历史:
        端._种子 = True
        日志控制.打("常规", "补历史模式：首轮也会投递（调试用）")
    if not 端.有登录态():
        日志控制.打("错误", "账号信息.yaml 里 cookie.sessionid 是空的 —— 现在只能空转，"
                          "填上登录态才收得到私信")
    else:
        我 = 端.刷新自己()
        日志控制.打("常规", "身份：%s（%s）" % (我.get("昵称") or "?", 我.get("uin") or "?"))

    服务 = 动作服务(端, str(配置.get("主机") or "127.0.0.1"),
                    int(配置.get("端口") or 0), str(配置.get("token") or ""))
    服务.启动()
    日志控制.打("常规", "OneBot HTTP：http://%s:%s（token %s）"
                        % (配置.get("主机") or "127.0.0.1", 配置.get("端口"),
                           "已设" if 配置.get("token") else "没设"))
    # 收和发是两条路，各自能不能用要分开说 —— 别让人看见「能发」就以为收也正常
    _资料 = os.path.isdir(发送.资料目录(目录))
    日志控制.打("常规", "投递 → %s ｜ 轮询 %s 秒 ｜ 发私信：%s"
                        % (端.投递地址 or "（off，只供接口不喂机器人）", 端.轮询秒,
                           "可以（浏览器资料在，发的时候起无头 Chrome）" if _资料
                           else "不行（还没有 浏览器资料/ —— 先跑一次 扫码登录.py）"))
    if not _资料:
        日志控制.打("常规", "收消息不受影响：收只认 cookie，跟浏览器那条路无关")

    threading.Thread(target=端.轮询, daemon=True, name="douyin-poll").start()
    threading.Thread(target=端.心跳, daemon=True, name="douyin-heart").start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        端.停()
        服务.停()
        日志控制.打("常规", "收到中断，退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
