#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""协议端.py —— 哔哩哔哩「私信」→ OneBot 11（轮询版）

    python3 协议端.py --账号 200000001      # 目录名，跟 QQ 侧同一个习惯
    python3 协议端.py --账号 200000001 --补历史   # 首轮把历史也投一遍（调试用）

为什么是轮询：
    参考实现 PiliPlus 整个仓库没有任何 IM WebSocket（只有直播弹幕的 ws），
    说明 B 站这条通道本来就是「拉」。所以这里是 `get_sessions` 定期扫、
    有未读才 `fetch_session_msgs`，延迟 = `轮询秒`（默认 8 秒）。

为什么没有 载荷层 / 宿主层：
    那两层是给「要注入 QQ 进程、要现场编译 native、要绑本机地址」的平台准备的。
    B 站私信是纯 HTTP + cookie，按 连接/架构说明.md 的分法，正好落在「协议层」——
    换台机器只要能上网就能跑，什么现场构建都不需要。

和 QQ 侧共享的部分（一行都没改）：
    连接/OneBot/服务端.py 的 `OneBot端`（投递）+ `动作服务`（HTTP + token 鉴权）
    连接/OneBot/日志控制.py 的日志级别（按号存 数据/账号/哔哩哔哩/<uin>/日志/）

动作面（都在下面的 `处理动作` 里）：
    收发        send_private_msg / send_group_msg / send_msg（文本 + 图，图先传 bfs）
    查          get_msg · get_msg_history / get_friend_msg_history / get_group_msg_history
    撤          delete_msg（B 站只让撤自己的：msg_type=5，content 就是 msg_key）
    人          get_stranger_info · get_friend_list（可只要互关）· get_group_list / get_group_info
    未读        get_unread_count · mark_msg_as_read
    会话        bili_session_ss · bili_set_top · bili_remove_session · bili_set_dnd · bili_set_push
    视频        bili_video_info · bili_like · bili_coin · bili_triple · bili_fav · bili_fav_list
                bili_share（只按一下分享键）· bili_comment / bili_comment_del
                bili_recommend · bili_popular · bili_search
                bili_playurl（真播放地址 / DASH 分轨）· bili_danmaku（拉弹幕）
                bili_send_danmaku（发弹幕，公开）· bili_recall_danmaku（撤回，有配额）
                bili_send_dynamic（发动态，公开）· bili_del_dynamic（删动态）
                bili_send_video（把视频卡发到某人私信里）
    杂          get_login_info · get_status · get_csrf_token · can_send_image(True)
    如实不做    get_group_member_list（网页端没这张表）、can_send_record、get_cookies（不外流口令）
"""

import argparse
import json
import os
import sys
import threading
import time

本层 = os.path.dirname(os.path.abspath(__file__))            # …/连接/哔哩哔哩/协议层/协议
协议层 = os.path.dirname(本层)                                # …/连接/哔哩哔哩/协议层
平台根 = os.path.dirname(协议层)                              # …/连接/哔哩哔哩
连接根 = os.path.dirname(os.path.dirname(平台根))                              # …/连接
ONEBOT = os.path.join(连接根, "源码", "OneBot")
for _p in (ONEBOT, 本层):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 日志控制        # noqa: E402
import 签名            # noqa: E402
import 私信            # noqa: E402
import 视频            # noqa: E402
import App私信         # noqa: E402
import 平板登录        # noqa: E402
from 服务端 import OneBot端, 动作服务   # noqa: E402
from 轮询骨架 import 轮询骨架          # noqa: E402   ← B站/抖音共用的心跳+轮询循环


def _读yaml(路径):
    try:
        import yaml
        with open(路径, encoding="utf-8") as f:
            值 = yaml.safe_load(f) or {}
        return 值 if isinstance(值, dict) else {}
    except Exception:                                       # noqa: BLE001
        return {}


def _写json(路径, 值):
    os.makedirs(os.path.dirname(路径), exist_ok=True)
    临时 = 路径 + ".tmp"
    with open(临时, "w", encoding="utf-8") as f:
        json.dump(值, f, ensure_ascii=False, indent=1)
    os.replace(临时, 路径)


class 协议端(OneBot端, 轮询骨架):
    """一个 B 站号 = 一个进程 = 一个 OneBot 端点（与 QQ 侧同构）。"""

    # 12 事件的 self.platform 用这个。机器人那边靠它分平台，不能标成 qq。
    平台 = "bilibili"
    # 心跳事件里的「平台」用中文名；轮询骨架的失败类是自家 私信.失败
    平台名 = "哔哩哔哩"
    _轮询失败类 = (私信.失败,)

    def _轮询准备(self):
        """每轮扫之前：账号信息.yaml 变了就重读 cookie。

        以前只在 cookie 为空时才重拼 —— 于是「cookie 填进去了，但进程比文件旧」
        就永远不生效，只能重启协议端（2026-12-06 两个平台同时栽在这儿：登录态
        明明落了盘，协议端还喊 sessionid/SESSDATA 是空的）。改看文件改没改：
        mtime 变了就重新载 配置.cookie 并重拼。一次 stat 而已，轮询本来就是秒级。
        """
        self._配置若变则读()

    def _过期话(self, e):
        return ("cookie 过期了（-101）：把 账号信息.yaml 里的 SESSDATA 换一份。"
                " 这次先每 5 分钟重试一次。")

    def _风控话(self, e, 退避):
        return "%s —— 退避到 %.0f 秒（别硬刷，B 站会罚得更久）" % (e, 退避)

    def __init__(self, 账号目录, 配置):
        self.账号目录 = 账号目录
        self.配置 = 配置
        self.uin = str(配置.get("uin") or os.path.basename(账号目录))
        self.投递地址 = str(配置.get("投递") or "").strip()
        # 事件默认推 OneBot 12；这个号的配置里写 协议版本: 11 就回落成老格式。
        # 跟 QQ 侧同一个开关名，换平台不用另学一套。
        self.协议版本 = str(配置.get("协议版本") or OneBot端.协议版本).strip() or "12"
        self.轮询秒 = max(3.0, float(配置.get("轮询秒") or 8))
        self.自动已读 = bool(配置.get("自动已读", True))
        self._停 = threading.Event()
        self._运行目录 = os.path.join(账号目录, "运行时")
        self._游标路径 = os.path.join(self._运行目录, "私信游标.json")
        self._昵称路径 = os.path.join(self._运行目录, "私信昵称.json")
        self._索引路径 = os.path.join(self._运行目录, "私信消息索引.json")
        self._游标 = _读yaml_json(self._游标路径, {})       # talker → 已读到的 msg_seqno
        self._昵称 = _读yaml_json(self._昵称路径, {})
        # msg_key → {talker, session_type, seqno, time, 自己的, 事件}
        # 为什么要在本地记一份：B 站没有「按 msg_key 查一条消息」的接口，
        # 而 OneBot 的 get_msg / delete_msg（撤回）只给 message_id，
        # 所以我们自己把投递过的消息记下来，靠它反查属于哪个会话。
        self._索引 = _读yaml_json(self._索引路径, {})
        self._索引脏 = False
        self._登录态 = {}
        self.cookie, self._登录态 = 签名.拼cookie(self._登录态源())
        self._app凭据 = None                                # 懒读 运行时/App凭据.json
        self.自己 = {"uin": self.uin, "昵称": ""}
        self._退避 = self.轮询秒
        self._种子 = False                                 # 首轮只记游标、不投递
        # 面板「概览 / 账号」那一排要靠这几个数说话（以前一个都不回，于是那一格永远
        # 停在「通道未上报」—— 那是给「载荷通道」写的词，B 站根本没有通道）：
        #   轮 / 失败 / 事件   给自己看进度；最后成功时间 换算成面板的「上收」多久前；
        #   健康 = 最近一轮轮询成功且没过期，等价于 QQ 侧「载荷还在推包」
        self._统计 = {"轮": 0, "失败": 0, "事件": 0, "投递消息": 0}
        self._最后成功 = 0.0
        self._启动时刻 = time.time()

    # ------------------------------------------------------------ 配置
    def _登录态源(self):
        """cookie 从 账号信息.yaml 的 cookie: 段来（跟 QQ 侧把 token 放这儿一个道理）。"""
        ck = self.配置.get("cookie") or {}
        if isinstance(ck, str):
            登录态 = {}
            for 段 in ck.replace("\n", ";").split(";"):
                if "=" in 段:
                    k, v = 段.split("=", 1)
                    登录态[k.strip()] = v.strip()
            return 登录态
        return dict(ck)

    def 重新拼cookie(self):
        self.cookie, self._登录态 = 签名.拼cookie(self._登录态源())
        return self.cookie

    # ------------------------------------------------------------ 事件
    def 投递事件(self, 事件):
        self._统计["事件"] = self._统计.get("事件", 0) + 1
        self.投递(事件)

    # 心跳/轮询 都在 轮询骨架 里（和抖音共用一份），平台差异走上面的钩子。

    # ------------------------------------------------------------ 轮询
    def _昵称查(self, uid):
        键 = str(uid)
        if self._昵称.get(键):
            return self._昵称[键]
        try:
            卡 = 私信.用户名片(self.cookie, [uid])
            名 = (卡.get(键) or {}).get("昵称") or ""
            if 名:
                self._昵称[键] = 名
                _写json(self._昵称路径, self._昵称)
            return 名
        except Exception:                                   # noqa: BLE001
            return ""

    def _记消息(self, 消息键, talker, session_type, seqno=0, 自己的=False, 事件=None):
        """把一条消息记进本地索引（msg_key → 会话），给 get_msg / delete_msg 反查用。"""
        键 = str(消息键 or "").strip()
        if not 键:
            return
        self._索引[键] = {"talker": str(talker or ""), "session_type": int(session_type or 1),
                       "seqno": int(seqno or 0), "time": int(time.time()),
                       "自己的": bool(自己的), "事件": 事件 or {}}
        if len(self._索引) > 3000:                          # 只留最近三千条，别把盘写满
            旧 = sorted(self._索引.items(), key=lambda kv: int((kv[1] or {}).get("time") or 0))
            for k, _ in 旧[:len(self._索引) - 3000]:
                self._索引.pop(k, None)
        self._索引脏 = True

    def _找消息(self, 消息键):
        记 = self._索引.get(str(消息键 or "").strip())
        if not 记:
            raise ValueError("找不到消息 %s —— 只认本连接自己投递过（或自己发出）的消息，"
                             "重启前的老消息也查不到" % 消息键)
        return 记

    def _存索引(self):
        if getattr(self, "_索引脏", False):
            _写json(self._索引路径, self._索引)
            self._索引脏 = False

    def 扫一轮(self, session_type=1):
        """拉一次会话列表，把有新消息的会话捞出来投递。返回投递了几条。

        **只对「有未读」的会话去拉消息**（2026-11-26 改）。
        以前是每个会话每轮都拉一遍：6 个会话 × 每 10 秒 = 每分钟 40 多次请求，
        B 站当场给你 -509（请求过于频繁），TLS 层也开始丢连接 —— 日志里那一片
        `轮询出错：handshake operation timed out / Connection reset` 就是这么来的，
        一天 1200 多次。会话列表本身只要 1 次请求，撑得住。

        代价：**手机上看过的那条，未读会被清掉**。所以留个兜底 —— 每
        `兜底全拉轮数` 轮，把记得住游标的会话无条件拉一次，漏不掉。
        """
        会话们 = 私信.会话列表(self.cookie, session_type)
        投了 = 0
        self._轮序 = int(getattr(self, "_轮序", 0) or 0) + 1
        兜底 = (self._轮序 % max(1, int(getattr(self, "兜底全拉轮数", 6) or 6)) == 0)
        for 会话 in 会话们:
            talker = str(会话.get("talker_id") or "")
            if not talker:
                continue
            未读 = int(会话.get("unread_count") or 0)
            上一轮 = int(self._游标.get(talker) or 0)
            # 没未读就别去拉消息（省请求）；兜底那一轮例外，防止「在手机上看过了」被漏掉
            if not 未读 and not (兜底 and 上一轮):
                continue
            # 第一次见这个会话（没游标）→ 别把历史灌进机器人：
            # 有未读就只投「未读那几条」（未读的都是最近收到的），其余进游标当种子；
            # 没未读就整段种进游标。原来种子分支的条件 `not 未读 and not 上一轮`
            # 被上面那道「没未读就 continue」挡死，永远走不到 —— 于是一重启、
            # 一冒出带未读的新会话，50 条历史哐哐全投进对话。
            消息们, 数 = 私信.会话消息(self.cookie, talker, session_type,
                                       size=max(20, min(未读 or 20, 50)))
            if not 消息们:
                continue
            最大seq = max(int(x.get("msg_seqno") or 0) for x in 消息们)
            if not 上一轮:
                if not 未读:
                    self._游标[talker] = 最大seq
                    continue
                有序 = sorted(消息们, key=lambda x: int(x.get("msg_seqno") or 0))
                新 = 有序[-未读:] if 未读 < len(有序) else 有序
            else:
                新 = [x for x in 消息们 if int(x.get("msg_seqno") or 0) > 上一轮]
                新.sort(key=lambda x: int(x.get("msg_seqno") or 0))
            if 新 and (上一轮 or self._种子):
                for 消息 in 新:
                    昵称 = self._昵称查(消息.get("sender_uid")) if session_type == 1 else ""
                    事件 = 私信.转事件(消息, self.uin, session_type,
                                     群名=str(会话.get("group_name") or ""), 昵称=昵称)
                    if not 事件:
                        continue
                    self._记消息(消息.get("msg_key"), talker, session_type,
                             消息.get("msg_seqno"), 事件=事件)
                    self.投递事件(事件)
                    投了 += 1
                    if 日志控制.要("详细"):
                        日志控制.打("详细", "投递 %s → %s: %s"
                                          % (消息.get("sender_uid"), talker,
                                             (事件.get("raw_message") or "")[:60]))
                if self.自动已读 and 新:
                    try:
                        私信.标已读(self.cookie, talker, 最大seq, session_type,
                                    self._登录态.get("bili_jct", ""))
                    except Exception:                       # noqa: BLE001
                        pass
            self._游标[talker] = max(上一轮, 最大seq)
        if 投了 or self._游标:
            _写json(self._游标路径, self._游标)
        self._存索引()
        return 投了

    # ------------------------------------------------------------ 动作
    def _csrf(self):
        """bili_jct：写操作（发送 / 已读 / 置顶 / 免打扰）要它。没有就空串，B 站会给 -111。"""
        return self._登录态.get("bili_jct", "")

    def _会话名(self, talker, session_type):
        """群名从会话列表里现查（私聊没有群名这回事）。查不到就空串，别抛。"""
        if session_type != 2:
            return ""
        try:
            for s in 私信.会话列表(self.cookie, 2):
                if str(s.get("talker_id") or "") == str(talker):
                    return str(s.get("group_name") or "")
        except Exception:                                   # noqa: BLE001
            pass
        return ""

    def _buvid(self):
        """cookie 串里的 buvid3。App 通道和 web 通道都要它，别现去接口取一遍。"""
        for 段 in (self.cookie or "").split(";"):
            if 段.strip().startswith("buvid3="):
                return 段.split("=", 1)[1].strip()
        return ""

    # ------------------------------------------------------------ App 身份（access_token）
    def app凭据(self):
        """平板扫码换来的 access_token / refresh_token。

        存 `运行时/App凭据.json`，**不写 账号信息.yaml** —— 两者不是一类东西：
        cookie 是网页身份（人抄进去的、长期不变），token 是 App 身份（扫出来的、
        90 天就过期、过期得拿 refresh_token 续、续完还会换新的）。
        一个是给人看的配置，一个是机器自己滚的状态，混在一份 yaml 里迟早互相覆盖。
        """
        if self._app凭据 is None:
            self._app凭据 = _读yaml_json(os.path.join(self._运行目录, "App凭据.json"), {})
        return self._app凭据

    def _存app凭据(self, 值):
        self._app凭据 = 值 or {}
        _写json(os.path.join(self._运行目录, "App凭据.json"), self._app凭据)
        return self._app凭据

    def _续app凭据(self):
        """拿 refresh_token 换一份新的。**旧 refresh_token 用完即废**，所以拿到就必须落盘。"""
        现 = self.app凭据()
        新 = 平板登录.刷新(str(现.get("access_token") or ""),
                       str(现.get("refresh_token") or ""), buvid=self._buvid(),
                       cookie=self.cookie)
        出 = dict(现)
        出.update(access_token=新.get("access_token") or "",
                  refresh_token=新.get("refresh_token") or "",
                  mid=新.get("mid") or 现.get("mid") or "",
                  过期时刻=int(time.time()) + int(新.get("expires_in") or 0))
        self._存app凭据(出)
        # 续期回包也带一份新 cookie（cookie_info）：顺手写回 账号信息.yaml，
        # 别让它变成「要人再手抄一次」的东西。
        if 新.get("cookie"):
            self._回写cookie(新["cookie"])
        return 出

    def _用app发(self, 对方, 卡):
        """用 App 身份发一张分享卡。token 过期就地续一次再重试，别让调用方管这事。"""
        词 = str(self.app凭据().get("access_token") or "")
        if not 词:
            raise RuntimeError("这个号还没有 access_token（面板「平板扫码」扫一次）")
        try:
            return App私信.发卡片(词, self.uin, 对方, 卡,
                              buvid=self._buvid(), cookie=self.cookie)
        except RuntimeError as e:
            文 = str(e)
            # grpc-status 10/16 或话里带 token/未登录 = 身份没了，续一次；其它错（-400 之类）直接抛
            if not any(标记 in 文 for 标记 in ("=10", "=16", "token", "access", "未登录", "-101")):
                raise
            新 = self._续app凭据()
            return App私信.发卡片(新["access_token"], self.uin, 对方, 卡,
                              buvid=self._buvid(), cookie=self.cookie)

    def _发视频(self, 对方, 对象, 是群=False):
        """分享一个视频到私信，返回 (最后一条 msg_key, 用了哪种方式)。

        **有 access_token 就发真卡片**（gRPC + `msg_type=7` SHARE_V2，App私信.py）；
        没有 / 发失败才退成「封面图 + 文案」。

        web 那条 `web_im/send_msg` 从 2026-11-23 起**不再试卡片**了：
        它对 4/6/7/8/9/11/14 一律回 -400（content 拼得跟手机发来的一模一样也 -400），
        而每试一次就是一次风控失败计入，白挨。卡片的正当走法是 App 通道。
        """
        if not 是群:
            try:
                _型, 载荷 = 视频.视频卡(self.cookie, 对象)
                键, _数 = self._用app发(对方, json.loads(载荷))
                if 键:
                    self._记消息(键, 对方, 1, 0, 自己的=True)
                    self._存索引()
                    return 键, "卡片"
            except Exception as e:                          # noqa: BLE001
                日志控制.打("警告", "分享视频：App 名片没发出去（%s），退封面图" % e)
        return self._发封面加文案(对方, 对象, 是群), "封面图+文案"

    def _发封面加文案(self, 对方, 对象, 是群=False):
        """卡片发不出去时的退路：先发封面图，再发一条「标题 @UP · 时长 · 播放」+ 链接。"""
        v = 视频.详情(self.cookie, 对象)
        键们 = []
        封面 = v.get("封面") or ""
        if 封面:
            try:
                字节, 文件名, 扩 = 私信.取图字节(封面, self.cookie)
                图 = 私信.上传图片(self.cookie, 字节, 文件名, self._csrf())
                图.setdefault("image_type", 扩)
                键, _数 = 私信.发图片(self.cookie, self.uin, 对方, 图,
                                  csrf=self._csrf(), 对方是群=是群)
                if 键:
                    键们.append(键)
            except Exception as e:                              # noqa: BLE001
                日志控制.打("错误", "分享视频：封面没发出去（%s），只发文案" % e)
        秒 = int(v.get("时长") or 0)
        时长 = ("%d:%02d" % (秒 // 60, 秒 % 60)) if 秒 else ""
        播放 = int((v.get("数据") or {}).get("view") or 0)
        文案 = "视频【%s】@%s%s%s" % (
            v.get("标题") or "", v.get("UP") or "",
            (" · " + 时长) if 时长 else "",
            (" · %.1f万播放" % (播放 / 10000.0)) if 播放 >= 10000 else
            ((" · %d播放" % 播放) if 播放 else ""))
        链 = (v.get("链接") or ("https://www.bilibili.com/video/%s" % v.get("bvid"))
             if v.get("bvid") else ("https://www.bilibili.com/video/av%s" % v.get("aid")))
        文案 += " " + 链
        键, _数 = 私信.发消息(self.cookie, self.uin, 对方, 文案,
                          csrf=self._csrf(), 对方是群=是群)
        if 键:
            键们.append(键)
        for k in 键们:
            self._记消息(k, 对方, 2 if 是群 else 1, 0, 自己的=True)
        self._存索引()
        return 键们[-1] if 键们 else ""

    def 处理动作(self, action, params):
        # -------------------------------------------------- 我是谁 / 健康
        if action == "get_login_info":
            self.刷新自己()
            return {"status": "ok", "retcode": 0,
                    "data": {"user_id": int(self.uin), "nickname": self.自己.get("昵称") or ""}}

        if action in ("get_status", "get_version_info", "get_version"):
            # 面板 概览 那几个格（消息源 / 健康 / 收包 / 上收 / 时长）全读这一份。
            # 以前只回 online/good 四个键，面板拿不到「健康」就只能写「通道未上报」——
            # 而 B 站压根没有载荷通道，它是**轮询**：所以「健康」在这儿的意思是
            # 「最近一轮轮询是成功的、而且没过期」，跟 QQ 侧「载荷还在推包」一个口径。
            存活多久 = int(time.time() - self._启动时刻)
            健康 = bool(self._最后成功) and (time.time() - self._最后成功) <= max(self.轮询秒 * 3, 90)
            return {"status": "ok", "retcode": 0,
                    "data": {"online": True, "good": True,
                             "app_name": "qqhook-bili", "app_version": "0.1.0",
                             "账号": self.uin,
                             "消息源": "私信轮询",
                             "uptime": 存活多久,
                             "日志级别": 日志控制.级别(self.uin),
                             "健康": 健康,
                             "最后收包": int(self._最后成功) or None,
                             "计数": {"收包": self._统计.get("轮", 0),
                                      "发包": 0,
                                      "事件": self._统计.get("事件", 0),
                                      "投递消息": self._统计.get("投递消息", 0),
                                      "轮询失败": self._统计.get("失败", 0)}}}

        if action in ("get_csrf_token", "get_csrfToken"):
            # 故意不提供 get_cookies：那等于把 SESSDATA 明文塞进动作回包（还会进日志），
            # 而本机要 cookie 的地方都是直接读账号信息.yaml。csrf 是短命值，可以给。
            return {"status": "ok", "retcode": 0, "data": {"token": self._csrf()}}

        if action in ("set_input_status", "send_poke", "set_self_longnick"):
            # B 站私信没有「正在输入」、没有戳一戳、没有长昵称。
            # 机器人那边是照 QQ 的习惯调的（发消息前先亮「正在输入…」），
            # 这里**当成功收下、什么也不做**：不然每一轮对话都刷一条「动作失败」，
            # 真出问题时反而看不见。
            return {"status": "ok", "retcode": 0, "data": None}

        # -------------------------------------------------- 发送（文本 / 图）
        if action in ("send_private_msg", "send_group_msg", "send_msg"):
            是群 = (params.get("message_type") == "group"
                    or action == "send_group_msg"
                    or (action == "send_msg" and params.get("group_id")))
            对方 = params.get("group_id") if 是群 else params.get("user_id")
            if not 对方:
                raise ValueError("没给 %s" % ("group_id" if 是群 else "user_id"))
            段们 = params.get("message")
            if 段们 is None:
                段们 = [{"type": "text", "data": {"text": params.get("message") or ""}}]
            if isinstance(段们, str):
                段们 = [{"type": "text", "data": {"text": 段们}}]
            # B 站一条消息只装一样东西，所以「文字+图+文字」要拆成三条发（顺序不变）
            件们 = 私信.拆发送(段们)
            if not 件们:
                raise ValueError("要发的内容是空的")
            号们 = []
            发了 = 0
            for 型, 值 in 件们:
                if 型 == "文":
                    if not 值.strip():
                        continue
                    键, _ = 私信.发消息(self.cookie, self.uin, 对方, 值,
                                     csrf=self._csrf(), 对方是群=是群)
                else:
                    字节, 文件名, 扩 = 私信.取图字节(值, self.cookie)
                    图 = 私信.上传图片(self.cookie, 字节, 文件名, self._csrf())
                    图.setdefault("image_type", 扩)
                    键, _ = 私信.发图片(self.cookie, self.uin, 对方, 图,
                                     csrf=self._csrf(), 对方是群=是群)
                发了 += 1
                if not 键:
                    日志控制.打("错误", "发出去了但没拿到 msg_key（对方可能收不到，盯一下）")
                    continue
                号们.append(键)
                # 自己发的也记进索引：delete_msg（撤回）只认这个
                self._记消息(键, 对方, 2 if 是群 else 1, 0, 自己的=True)
            if not 发了:
                raise ValueError("一条都没发出去（内容全是空白？）")
            self._存索引()
            return {"status": "ok", "retcode": 0,
                    "data": {"message_id": 号们[-1] if 号们 else int(time.time() * 1000),
                             "message_ids": 号们}}

        # -------------------------------------------------- 查一条消息
        if action in ("get_msg", "get_message"):
            键 = params.get("message_id") or params.get("msg_id")
            if not 键:
                raise ValueError("没给 message_id")
            记 = self._找消息(键)
            事件 = 记.get("事件") or {}
            出 = {k: 事件[k] for k in ("time", "message_type", "message_id", "user_id",
                                       "message", "raw_message", "sender", "group_id")
                  if 事件.get(k) is not None}
            if not 出:
                出 = {"message_id": str(键), "message": [], "raw_message": "",
                      "time": int(记.get("time") or 0),
                      "sender": {"user_id": int(记.get("talker") or 0), "nickname": ""}}
            return {"status": "ok", "retcode": 0, "data": 出}

        # -------------------------------------------------- 撤回
        if action in ("delete_msg", "recall_msg"):
            键 = params.get("message_id") or params.get("msg_id")
            if not 键:
                raise ValueError("没给 message_id")
            记 = self._找消息(键)
            if not 记.get("自己的"):
                raise NotImplementedError("B 站只能撤回自己发的消息，别人的撤回接口没有")
            私信.撤回(self.cookie, self.uin, 记.get("talker"), 键, csrf=self._csrf(),
                   对方是群=int(记.get("session_type") or 1) == 2)
            self._索引.pop(str(键), None)
            self._存索引()
            return {"status": "ok", "retcode": 0, "data": None}

        # -------------------------------------------------- 历史
        if action in ("get_msg_history", "get_friend_msg_history", "get_group_msg_history"):
            是群 = (action == "get_group_msg_history"
                    or (action == "get_msg_history" and params.get("group_id")))
            对象 = params.get("group_id") if 是群 else params.get("user_id")
            if not 对象:
                raise ValueError("没给 %s" % ("group_id" if 是群 else "user_id"))
            条数 = max(1, min(int(params.get("count") or 20), 50))
            消息们, _ = 私信.会话消息(self.cookie, 对象, 2 if 是群 else 1, size=条数)
            群名 = str(params.get("group_name") or "") or self._会话名(对象, 2 if 是群 else 1)
            出 = []
            # 接口给的是倒序（最新在前），这里翻成时间正序，跟 OneBot 的习惯一致
            for 消息 in sorted(消息们, key=lambda x: int(x.get("msg_seqno") or 0)):
                昵称 = "" if 是群 else self._昵称查(消息.get("sender_uid"))
                事件 = 私信.转事件(消息, self.uin, 2 if 是群 else 1, 群名=群名,
                                 昵称=昵称, 含自己=True)
                if not 事件:
                    continue
                self._记消息(消息.get("msg_key"), 对象, 2 if 是群 else 1,
                         消息.get("msg_seqno"), 自己的=str(消息.get("sender_uid")) == str(self.uin),
                         事件=事件)
                出.append({k: 事件[k] for k in ("time", "message_type", "message_id", "user_id",
                                               "message", "raw_message", "sender", "group_id")
                          if 事件.get(k) is not None})
            self._存索引()
            return {"status": "ok", "retcode": 0, "data": 出,
                    "note": "B 站只能拉这个会话最近的一批（≤50 条）；更早的没有翻页参数被验过"}

        # -------------------------------------------------- 人
        if action in ("get_stranger_info", "get_user_info"):
            号 = params.get("user_id")
            if not 号:
                raise ValueError("没给 user_id")
            卡们 = 私信.用户详情(self.cookie, [号], self._csrf())
            if not 卡们:
                raise ValueError("B 站没返回 %s 的信息" % 号)
            卡 = 卡们[0]
            return {"status": "ok", "retcode": 0,
                    "data": {"user_id": int(号), "nickname": 卡.get("昵称") or "",
                             "sex": "unknown", "age": 0, "qid": "", "level": 0, "remark": "",
                             "签名": 卡.get("签名") or "", "头像": 卡.get("头像") or "",
                             "会员": 卡.get("会员") or "", "认证": 卡.get("认证") or ""}}

        if action == "get_friend_list":
            # B 站没有"好友"：互关最接近。给 互关/mutual 就只要互关的。
            只要互关 = bool(params.get("互关") or params.get("mutual")
                        or params.get("interaction_only"))
            页数 = max(1, min(int(params.get("页数") or params.get("pn") or (3 if 只要互关 else 1)),
                            20))
            return {"status": "ok", "retcode": 0,
                    "data": 私信.关注列表(self.cookie, self.uin, 页数, 50, 只要互关),
                    "note": "哔哩哔哩没有好友关系，这里给的是%s"
                            % ("「互关的人」" if 只要互关 else "「我关注的人」")}

        if action in ("bili_mutual_followings", "bili_friends"):
            return {"status": "ok", "retcode": 0,
                    "data": 私信.互关列表(self.cookie, self.uin),
                    "note": "attribute=6 的才留下（B 站老字段：6 就是互关）"}

        # -------------------------------------------------- 群（粉丝群）
        if action in ("get_group_list", "get_group_info"):
            try:
                会话们 = 私信.会话列表(self.cookie, 2)
            except 私信.失败:
                会话们 = []
            群们 = [{"group_id": int(s.get("talker_id") or 0),
                     "group_name": str(s.get("group_name") or s.get("talker_id") or ""),
                     "member_count": int(s.get("member_count") or 0),
                     "max_member_count": 0} for s in 会话们]
            if action == "get_group_info":
                要 = params.get("group_id")
                if not 要:
                    raise ValueError("没给 group_id")
                群们 = [g for g in 群们 if str(g["group_id"]) == str(要)]
                if not 群们:
                    raise ValueError("这个号不在粉丝群 %s 里（或者不是群主/成员）" % 要)
                return {"status": "ok", "retcode": 0, "data": 群们[0]}
            return {"status": "ok", "retcode": 0, "data": 群们,
                    "note": "这份列表来自 会话列表(session_type=2)，**可能含已经退出的群** ——"
                            "实测这个号的 20 条里一条都发不进去（fetch_session_msgs 回 "
                            "700014「你已不在此同萌中」）。group_name 也常是空的："
                            "网页端不给群资料接口，只给了末条消息。"}

        if action in ("get_group_member_list", "get_group_member_info"):
            # 说实话比瞎猜好：网页端根本没有这张表，app 那边走 gRPC `bilibili.app.im`，
            # 要 app 签名（access_key + appkey + sign），跟 cookie 这条路不是一个体系。
            raise NotImplementedError(
                "粉丝群成员表：B 站网页端没有开放接口（app 走 gRPC，要 app 签名），"
                "这个连接如实不做")

        # -------------------------------------------------- 未读 / 已读
        if action in ("get_unread_count", "bili_unread"):
            数 = 私信.未读数(self.cookie)
            return {"status": "ok", "retcode": 0,
                    "data": dict(数, total=int(数.get("总未读") or 0))}

        if action in ("mark_msg_as_read", "set_msg_read"):
            # 要么给 message_id（走本地索引），要么直接给 user_id/group_id（标整个会话）
            键 = params.get("message_id")
            记 = self._找消息(键) if 键 else {}
            类 = int(记.get("session_type")
                    or (2 if params.get("group_id") else 1))
            talker = 记.get("talker") or params.get("user_id") or params.get("group_id")
            if not talker:
                raise ValueError("要么给 message_id，要么给 user_id / group_id")
            seq = int(记.get("seqno") or 0)
            if not seq:
                消息们, _ = 私信.会话消息(self.cookie, talker, 类, size=20)
                seq = max([int(x.get("msg_seqno") or 0) for x in 消息们] or [0])
            私信.标已读(self.cookie, talker, seq, 类, self._csrf())
            return {"status": "ok", "retcode": 0, "data": None}

        # -------------------------------------------------- 会话本身（B 站扩展动作）
        if action in ("bili_session_ss", "bili_get_session_ss"):
            对方 = params.get("user_id") or params.get("talker_id") or params.get("talker")
            if not 对方:
                raise ValueError("没给 user_id")
            return {"status": "ok", "retcode": 0,
                    "data": 私信.会话设置(self.cookie, 对方, self._csrf())}

        if action in ("bili_set_top", "bili_pin_session"):
            对方 = params.get("user_id") or params.get("talker_id") or params.get("talker")
            if not 对方:
                raise ValueError("没给 user_id")
            开 = params.get("开", params.get("top", True))
            私信.置顶会话(self.cookie, 对方, bool(开), self._csrf())
            return {"status": "ok", "retcode": 0, "data": None,
                    "note": "op_type：1 置顶 / 0 取消（2026-11-23 实测通过）"}

        if action in ("bili_remove_session", "bili_delete_session"):
            对方 = params.get("user_id") or params.get("talker_id") or params.get("talker")
            if not 对方:
                raise ValueError("没给 user_id")
            私信.删除会话(self.cookie, 对方, self._csrf())
            return {"status": "ok", "retcode": 0, "data": None,
                    "note": "只清自己这边的会话列表，对方那边不受影响"}

        if action in ("bili_set_dnd",):
            对方 = params.get("user_id") or params.get("talker_id") or params.get("talker")
            if not 对方:
                raise ValueError("没给 user_id")
            私信.设免打扰(self.cookie, self.uin, 对方,
                       bool(params.get("开", params.get("enable", True))), self._csrf())
            return {"status": "ok", "retcode": 0, "data": None}

        if action in ("bili_set_push",):
            对方 = params.get("user_id") or params.get("talker_id") or params.get("talker")
            if not 对方:
                raise ValueError("没给 user_id")
            私信.设推送(self.cookie, 对方,
                     bool(params.get("开", params.get("enable", True))), self._csrf())
            return {"status": "ok", "retcode": 0, "data": None}

        # -------------------------------------------------- 视频（看 / 赞 / 币 / 藏 / 三连 / 评论）
        # 这一组走 api.bilibili.com 的社区通道（cookie 同一份），参数与实测见 视频.py 的文件头。
        if action in ("bili_video_info", "bili_video"):
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频（视频 / bvid / aid 都行，链接也认）")
            出 = 视频.详情(self.cookie, 对象)
            try:
                # 用详情里已经拿到的 aid 再问一次「我做过什么」，省一次 view
                出["我的"] = 视频.我的互动(self.cookie, 出.get("aid") or 对象)
            except 视频.失败:
                pass
            return {"status": "ok", "retcode": 0, "data": 出}

        if action in ("bili_like", "bili_set_like"):
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            开 = bool(params.get("开", params.get("like", True)))
            视频.点赞(self.cookie, 对象, 开, self._csrf())
            return {"status": "ok", "retcode": 0, "data": {"已点赞": 开}}

        if action == "bili_coin":
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            枚 = max(1, min(int(params.get("枚数") or params.get("multiply") or 1), 2))
            视频.投币(self.cookie, 对象, 枚, bool(params.get("同时点赞")), self._csrf())
            return {"status": "ok", "retcode": 0, "data": {"投了": 枚},
                    "note": "硬币投出去不退，调用方自己克制"}

        if action == "bili_triple":
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            视频.一键三连(self.cookie, 对象, self._csrf())
            return {"status": "ok", "retcode": 0, "data": None,
                    "note": "B 站自己的一键三连：赞 + 币 + 藏 + 分享（币会花掉）"}

        if action in ("bili_fav", "bili_favorite"):
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            取消 = bool(params.get("取消", params.get("del", False)))
            视频.收藏(self.cookie, 对象, params.get("收藏夹") or params.get("media_id") or "",
                   取消, self._csrf())
            return {"status": "ok", "retcode": 0, "data": {"已收藏": not 取消}}

        if action in ("bili_fav_list", "bili_fav_folders"):
            return {"status": "ok", "retcode": 0,
                    "data": 视频.我的收藏夹(self.cookie, self.uin)}

        if action == "bili_share":
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            视频.分享(self.cookie, 对象, self._csrf())
            return {"status": "ok", "retcode": 0, "data": None,
                    "note": "只把 B 站的分享数 +1，不会发给任何人；要发给谁用 bili_send_video"}

        if action in ("bili_comment", "bili_reply"):
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            文本 = params.get("文本") or params.get("message") or params.get("内容") or ""
            出 = 视频.评论(self.cookie, 对象, 文本,
                        str(params.get("根") or params.get("root") or ""),
                        str(params.get("父") or params.get("parent") or ""), self._csrf())
            return {"status": "ok", "retcode": 0, "data": 出}

        if action in ("bili_comment_del", "bili_delete_comment"):
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            号 = params.get("rpid") or params.get("评论id")
            if not 对象 or not 号:
                raise ValueError("要给 视频 和 rpid")
            视频.删评论(self.cookie, 对象, 号, self._csrf())
            return {"status": "ok", "retcode": 0, "data": None}

        if action in ("bili_recommend", "bili_feed"):
            return {"status": "ok", "retcode": 0,
                    "data": 视频.推荐(self.cookie, int(params.get("数量") or params.get("ps") or 6),
                                   int(params.get("页") or params.get("fresh_idx") or 1))}

        if action in ("bili_popular", "bili_hot"):
            return {"status": "ok", "retcode": 0,
                    "data": 视频.热门(self.cookie, int(params.get("数量") or params.get("ps") or 10),
                                   int(params.get("分区") or params.get("rid") or 0))}

        if action == "bili_search":
            词 = params.get("关键词") or params.get("keyword") or params.get("word") or ""
            if not str(词).strip():
                raise ValueError("没给关键词")
            return {"status": "ok", "retcode": 0,
                    "data": 视频.搜索(self.cookie, 词, int(params.get("数量") or 10),
                                   int(params.get("页") or 1))}

        if action in ("bili_playurl", "bili_play"):
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            return {"status": "ok", "retcode": 0,
                    "data": 视频.播放地址(self.cookie, 对象,
                                      int(params.get("清晰度") or params.get("qn") or 80),
                                      int(params.get("分P") or 1))}

        if action in ("bili_send_dynamic", "bili_post_dynamic"):
            # 发动态是**公开**动作（粉丝在 t.bilibili.com 上看得见）。
            文本 = params.get("文本") or params.get("message") or params.get("内容") or ""
            出 = 视频.发动态(self.cookie, 文本, self._csrf(), self.uin,
                          str(params.get("标题") or ""))
            return {"status": "ok", "retcode": 0, "data": 出,
                    "note": "要删就用 bili_del_dynamic + data.dyn_id"}

        if action in ("bili_del_dynamic", "bili_delete_dynamic"):
            dyn = params.get("dyn_id") or params.get("动态id") or params.get("id")
            if not dyn:
                raise ValueError("没给 dyn_id")
            视频.删动态(self.cookie, dyn, self._csrf())
            return {"status": "ok", "retcode": 0, "data": None}

        if action in ("bili_send_danmaku", "bili_dm_send"):
            # 发弹幕是**公开**动作（别人在那条视频上看得见），调用前请想清楚。
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            文本 = params.get("文本") or params.get("message") or params.get("内容") or ""
            if not 对象:
                raise ValueError("没给视频")
            return {"status": "ok", "retcode": 0,
                    "data": 视频.发弹幕(self.cookie, 对象, 文本,
                                     float(params.get("秒") or params.get("progress") or 1),
                                     int(params.get("模式") or params.get("mode") or 1),
                                     int(params.get("颜色") or params.get("color") or 16777215),
                                     int(params.get("字号") or params.get("fontsize") or 25),
                                     int(params.get("分P") or 1), self._csrf()),
                    "note": "dmid 是撤回要用的；撤回有配额（实测剩几次会一起回话）"}

        if action in ("bili_recall_danmaku", "bili_dm_recall"):
            cid = params.get("cid")
            dmid = params.get("dmid") or params.get("弹幕id")
            if not cid or not dmid:
                raise ValueError("要给 cid 和 dmid")
            视频.撤弹幕(self.cookie, cid, dmid, self._csrf())
            return {"status": "ok", "retcode": 0, "data": None}

        if action in ("bili_danmaku", "bili_dm"):
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对象:
                raise ValueError("没给视频")
            return {"status": "ok", "retcode": 0,
                    "data": 视频.弹幕(self.cookie, 对象,
                                   int(params.get("分P") or 1),
                                   int(params.get("最多") or params.get("limit") or 2000))}

        if action in ("bili_send_video", "bili_share_to"):
            # 把视频分享到某人私信里 —— 「分享给她」就是这一条。
            对方 = params.get("user_id") or params.get("群") or params.get("group_id")
            对象 = params.get("视频") or params.get("bvid") or params.get("aid")
            if not 对方 or not 对象:
                raise ValueError("要给 user_id（发给谁）和 视频（哪个视频）")
            是群 = bool(params.get("group_id"))
            键, 方式 = self._发视频(对方, 对象, 是群)
            return {"status": "ok", "retcode": 0,
                    "data": {"message_id": 键, "方式": 方式},
                    "note": "方式=卡片 才是真卡片（App 通道 gRPC msg_type=7，要这个号先有 "
                            "access_token）；方式=封面图+文案 是没 token 或 App 通道失败时的退路。"
                            "详见 哔哩哔哩/接口实测.md 第九节"}

        # -------------------------------------------------- 能力声明
        if action == "can_send_image":
            return {"status": "ok", "retcode": 0, "data": {"yes": True}}

        if action == "can_send_record":
            # 语音发不了：得先有 B 站认可的音频存储和 amr/aac 转码，这一版不做（如实说不）
            return {"status": "ok", "retcode": 0, "data": {"yes": False}}

        raise NotImplementedError("这个连接没实现动作 %s" % action)

    def 刷新自己(self):
        """问一次 nav，把「我是谁」记下来（昵称要用来把自己发的话从样本里排掉）。"""
        try:
            我 = 私信.我的信息(self.cookie)
            if 我.get("登录"):
                self.自己 = {"uin": 我["uin"] or self.uin, "昵称": 我["昵称"]}
                self._回写昵称(self.自己["昵称"])
                return self.自己
        except Exception as e:                              # noqa: BLE001
            日志控制.打("错误", "查自己是谁失败：%s" % e)
        return self.自己

    def _回写cookie(self, 新cookie):
        """扫码/续期拿到的 cookie（SESSDATA/bili_jct…）写回 账号信息.yaml 的 cookie: 段。

        以前这块漏了：平板扫码其实**带回 cookie**（cookie_info.cookies），
        刷新续期也带回，但两处都只落 App凭据.json、没回写 —— 于是 cookie 还是
        「人抄的、掉了要重抄」。接上之后，B 站跟抖音一样：扫一次码，cookie 自己滚，
        不用手抄（2026-12-06 就是 SESSDATA 手抄那份丢了、全盘找不回来才补的）。

        只改 cookie: 段里这几行，别的字节不动 —— 这份 yaml 人也在改（端口、注释）。
        """
        新cookie = dict(新cookie or {})
        要写的 = {k: 新cookie.get(k) for k in ("SESSDATA", "bili_jct")
                  if str(新cookie.get(k) or "").strip()}
        if not 要写的:
            return
        单 = os.path.join(self.账号目录, "账号信息.yaml")
        try:
            with open(单, encoding="utf-8") as f:
                行们 = f.read().splitlines()
        except OSError as e:
            日志控制.打("警告", "cookie 写回：读不到 %s（%s）" % (单, e))
            return
        出 = []
        在cookie段 = False
        改了 = False
        for 行 in 行们:
            if 行.rstrip() == "cookie:":
                在cookie段 = True
                出.append(行)
                continue
            if 在cookie段:
                name = 行.split(":", 1)[0].strip()
                if name in 要写的:
                    if name in 要写的:
                        出.append("  %s: '%s'" % (name, 要写的.pop(name).replace("'", "''")))
                        改了 = True
                    continue
                在cookie段 = False                      # 出 cookie 段了，后面正常
            出.append(行)
        # cookie: 段里还有没写的键（原文件没这几行），补在段末
        for name, v in 要写的.items():
            出.append("  %s: '%s'" % (name, v.replace("'", "''")))
            改了 = True
        if not 改了:
            return
        try:
            临时 = 单 + ".tmp"
            with open(临时, "w", encoding="utf-8") as f:
                f.write("\n".join(出) + "\n")
            os.chmod(临时, 0o600)
            os.replace(临时, 单)
            日志控制.打("常规", "cookie 已写回 账号信息.yaml（%s）" % "、".join(要写的))
        except OSError as e:
            日志控制.打("警告", "cookie 写回失败：%s" % e)

    def _回写昵称(self, 昵称):
        """把「我是谁」的昵称写回 账号信息.yaml 的 `昵称:` 那一行。

        为什么要有这一步：QQ 那边是注入侧 `记账号()` 顺手回写的（`注入.py` 那句
        「昵称＝QQ 自己报的，别称那套人起的外号已经去掉」），B 站没有注入，
        昵称就只活在内存 `self.自己` 里 —— 面板账号页于是永远只显示一串 uid。

        **只逐行替换这一行**，不重新生成整个文件：这份 yaml 人也在改
        （端口、cookie、一整段注释），整体重写会把人写的东西冲掉。
        """
        昵称 = str(昵称 or "").strip()
        if not 昵称:
            return
        单 = os.path.join(self.账号目录, "账号信息.yaml")
        try:
            with open(单, encoding="utf-8") as f:
                行们 = f.read().splitlines()
        except OSError as e:
            日志控制.打("警告", "昵称写回：读不到 %s（%s）" % (单, e))
            return
        新行 = "昵称: '%s'" % 昵称.replace("'", "''")
        找到 = False
        for i, 行 in enumerate(行们):
            if 行.startswith("昵称:"):
                找到 = True
                if 行 == 新行:
                    return                      # 已经一样，不碰盘
                行们[i] = 新行
                break
        if not 找到:
            行们.append(新行)
        try:
            临时 = 单 + ".tmp"
            with open(临时, "w", encoding="utf-8") as f:
                f.write("\n".join(行们) + "\n")
            os.chmod(临时, 0o600)
            os.replace(临时, 单)
            日志控制.打("常规", "昵称已写回 账号信息.yaml：%s" % 昵称)
        except OSError as e:
            日志控制.打("警告", "昵称写回失败：%s" % e)

    def 停(self):
        self._停.set()


def _读yaml_json(路径, 默认):
    """游标/昵称这种小文件用 JSON（yaml 也能读，但 JSON 更省事也不会被误当配置文件）。"""
    try:
        with open(路径, encoding="utf-8") as f:
            值 = json.load(f)
        return 值 if isinstance(值, dict) else dict(默认)
    except Exception:                                       # noqa: BLE001
        return dict(默认)


def main():
    a = argparse.ArgumentParser(description="哔哩哔哩私信 → OneBot 11（轮询）")
    a.add_argument("--账号", required=True, help="账号目录名（uin 或标签），跟 QQ 侧一样")
    a.add_argument("--补历史", action="store_true",
                   help="首轮把会话里的历史也投一遍（调试用；平时不要，机器人会当成真消息）")
    a.add_argument("--日志级别", default="", help="临时压过 日志级别.yaml：静默/错误/常规/详细/追踪")
    o = a.parse_args()

    目录 = 层路径.账号目录(o.账号)
    if not 目录:
        print("找不到账号目录：数据/账号/哔哩哔哩/%s/账号信息.yaml" % o.账号, flush=True)
        return 2
    配置 = _读yaml(os.path.join(目录, "账号信息.yaml"))
    if not 配置:
        print("%s/账号信息.yaml 读不出来" % 目录, flush=True)
        return 2

    日志控制.绑定(str(配置.get("uin") or o.账号))
    if o.日志级别:
        日志控制.强制(o.日志级别)
    日志控制.打("常规", "哔哩哔哩协议端启动：uin=%s 目录=%s"
                        % (配置.get("uin"), 目录))

    端 = 协议端(目录, 配置)
    if o.补历史:
        端._种子 = True
        日志控制.打("常规", "补历史模式：首轮也会投递（调试用）")
    我 = 端.刷新自己()
    if not 我.get("uin"):
        日志控制.打("错误", "cookie 可能失效：nav 没返回 uid")
    日志控制.打("常规", "身份：%s（%s）" % (我.get("昵称") or "?", 我.get("uin") or "?"))

    服务 = 动作服务(端, str(配置.get("主机") or "127.0.0.1"),
                    int(配置.get("端口") or 0), str(配置.get("token") or ""))
    服务.启动()
    日志控制.打("常规", "OneBot HTTP：http://%s:%s（token %s）"
                        % (配置.get("主机") or "127.0.0.1", 配置.get("端口"),
                           "已设" if 配置.get("token") else "没设"))
    日志控制.打("常规", "投递 → %s ｜ 轮询 %s 秒 ｜ 自动已读 %s"
                        % (端.投递地址 or "（off，只供接口不喂机器人）",
                           端.轮询秒, "开" if 端.自动已读 else "关"))

    threading.Thread(target=端.轮询, daemon=True, name="bili-poll").start()
    threading.Thread(target=端.心跳, daemon=True, name="bili-heart").start()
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
