#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""刷视频.py —— 抖音的「刷」和「评论/弹幕」这一层。

    python3 刷视频.py --账号 <号> --看
    python3 刷视频.py --账号 <号> --下一条 --次 5
    python3 刷视频.py --账号 <号> --评论 --文字 "说得对"
    python3 刷视频.py --账号 <号> --弹幕 --文字 "哈哈"
    python3 刷视频.py --账号 <号> --直播间们
    python3 刷视频.py --账号 <号> --直播弹幕 --房间 763742395868 --文字 "在的"
    python3 刷视频.py --账号 <号> --自动刷 --条数 10 [--最短秒 5] [--最长秒 20]

为什么单独一层
-------------------------------------------------------------------------------
`浏览器桥.mjs` 是私信的（会话列表/读/发），这一份是推荐流和公开表达的。
两者共用同一份浏览器资料 —— **一份 profile 同时只能一个浏览器用**，
所以排队锁跟 `发送.py` 是同一个（同一个 lock 文件），谁先来谁先跑。

这一层只干三件脏活：
  ① 找齐 node / puppeteer / 资料目录（跟 扫码登录.py 同一套找法，不另抄）
  ② 排队（撞上了说「被占用」，不让人等一个注定的超时）
  ③ 把桥吐的 JSON 翻成人话；「回读不到」一律算**结果不明**，不让上层当成功去重发

「自动刷」是个纯本地的循环（不进浏览器反复启停，省得每次都冷启动）：
看一眼 → 停一会儿 → 翻下一条，记进 `运行时/观看记录.json`。
它只刷、不乱说话；要说话得显式调 `--评论` / `--弹幕`。
"""

import argparse
import json
import os
import subprocess
import sys
import threading
import time

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "浏览器")
协议层 = os.path.dirname(本层)                    # …/连接/抖音/协议层
平台根 = os.path.dirname(协议层)                  # …/连接/抖音
连接根 = os.path.dirname(os.path.dirname(平台根))                  # …/连接
for _p in (本层, os.path.join(连接根, "源码", "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 扫码登录        # noqa: E402   ← 找 node / 找 puppeteer 用它那一份
import 浏览器登录态    # noqa: E402   ← cookie 临时文件（两个桥共用一份实现）

脚本 = os.path.join(mjs层, "刷视频.mjs")
_进程内锁 = threading.Lock()


class 桥失败(Exception):
    没登录 = "没登录"
    被占用 = "被占用"
    没发出去 = "没发出去"
    起不来 = "起不来"

    def __init__(self, 说明, 类别="没发出去", 原=None):
        super().__init__(说明)
        self.类别 = 类别
        self.原 = 原 or {}

    @property
    def 值得重试(self):
        return self.类别 in (self.被占用, self.没发出去, self.起不来)


def 资料目录(账号目录):
    return os.path.join(账号目录, "浏览器资料")


try:
    import fcntl
except Exception:                                             # noqa: BLE001
    fcntl = None


def _开锁文件(账号目录):
    """跟 发送.py 用**同一个** lock 文件：一份 profile 只能一个浏览器。"""
    if not fcntl:
        return None
    路 = os.path.join(账号目录, "运行时", "浏览器桥.lock")
    os.makedirs(os.path.dirname(路), exist_ok=True)
    try:
        return open(路, "a+")
    except OSError:
        return None


def 桥(账号目录, 模式, 文字="", 作品="", 房间="", 次=1, 条数=0, 用户="",
      最短秒=0, 最长秒=0, 有头=False, 超时=240, 截图="",
      张=0, 质量=0, 到=""):
    """调一次桥，返回它那格 JSON。这是唯一进出的地方。"""
    资料 = 资料目录(账号目录)
    if not os.path.isdir(资料):
        raise 桥失败("这个号还没有浏览器资料目录（%s）—— 先跑一次 扫码登录.py" % 资料,
                   类别=桥失败.没登录)
    node = 扫码登录.找node()
    if not node:
        raise 桥失败("没找到 node（刷视频要走 puppeteer）", 类别=桥失败.起不来)
    puppeteer = 扫码登录.找puppeteer()
    if not puppeteer:
        raise 桥失败("没找到 puppeteer（它只是驱动；浏览器用的是系统那份）", 类别=桥失败.起不来)

    命令 = [node, 脚本, "--profile", 资料, 模式]
    if 文字:
        命令 += ["--文字", str(文字)]
    if 作品:
        命令 += ["--作品", str(作品)]
    if 用户:
        命令 += ["--用户", str(用户)]
    if 房间:
        命令 += ["--房间", str(房间)]
    if 次 and 次 != 1:
        命令 += ["--次", str(int(次))]
    if 条数:
        命令 += ["--条数", str(int(条数))]
    if 最短秒:
        命令 += ["--最短秒", str(float(最短秒))]
    if 最长秒:
        命令 += ["--最长秒", str(float(最长秒))]
    if 有头:
        命令 += ["--有头"]
    if 张:
        命令 += ["--张", str(int(张))]
    if 质量:
        命令 += ["--质量", str(int(质量))]
    if 到:
        命令 += ["--到", str(到)]
    if 截图:
        命令 += ["--截图", 截图]
    环境 = dict(os.environ, DOUYIN_PUPPETEER=puppeteer)

    # 登录态：把 yaml 里那份 cookie 交给桥，**每次起浏览器都注一遍**。
    # 为什么不靠 profile 的 cookie 库：sessionid 是会话 cookie，浏览器一关库里就没了
    # （2026-11-26 实测），而下一次进来时「游客点赞」的表现是「前端变蓝、接口回
    # is_digg=1、服务端不算数」—— 看不出来，只能白查。
    cookie柄 = 浏览器登录态.cookie临时文件(账号目录)

    柄 = _开锁文件(账号目录)
    开抢 = time.time()
    有了 = _进程内锁.acquire(timeout=max(1, 超时))
    if not 有了:
        if cookie柄:
            try:
                cookie柄.close()
                os.unlink(cookie柄.name)
            except OSError:
                pass
        raise 桥失败("这个号的浏览器正被本进程的另一件事用着，等了 %d 秒没等到" % 超时,
                   类别=桥失败.被占用)
    try:
        if 柄:
            while True:
                try:
                    fcntl.flock(柄, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.time() - 开抢 > 超时:
                        raise 桥失败("这个号的浏览器资料正被另一个进程占着（扫码/发私信那个），"
                                   "等了 %d 秒没等到" % 超时, 类别=桥失败.被占用) from None
                    time.sleep(1)
        if cookie柄:
            命令 += ["--cookie", cookie柄.name]
        结果 = subprocess.run(命令, capture_output=True,
                            timeout=max(90, min(超时, 300) + 120), env=环境)
    except subprocess.TimeoutExpired:
        raise 桥失败("桥超时（%d 秒没回话）—— 页面卡住或被风控" % 超时, 类别=桥失败.没发出去) from None
    finally:
        if cookie柄:
            try:
                cookie柄.close()
                os.unlink(cookie柄.name)
            except OSError:
                pass
        if 柄:
            try:
                fcntl.flock(柄, fcntl.LOCK_UN)
                柄.close()
            except OSError:
                pass
        if 有了:
            _进程内锁.release()

    原 = 结果.stdout.decode("utf-8", "replace")
    if "{" not in 原:
        raise 桥失败("桥没回话：%s" % (结果.stderr.decode("utf-8", "replace")[-300:] or "（两边都空）"),
                   类别=桥失败.起不来)
    try:
        答 = json.loads(原[原.find("{"):])
    except Exception:                                        # noqa: BLE001
        raise 桥失败("桥回的不是 JSON：%s" % 原[:200], 类别=桥失败.起不来) from None
    if 答.get("占用"):
        raise 桥失败(答.get("说明") or "浏览器资料被占用", 类别=桥失败.被占用, 原=答)
    return 答


# ---------------------------------------------------------------- 动作
def 看(账号目录, **kw):
    """推荐流里当前在放的那条：{作品id, 作者, 文案, 时长, 进度, 暂停, 评论数}。"""
    答 = 桥(账号目录, "--看", **kw)
    if not 答.get("ok"):
        raise 桥失败(答.get("说明") or "看不到当前作品", 类别=桥失败.没登录, 原=答)
    return 答.get("作品") or {}, 答


def 下一条(账号目录, 次=1, **kw):
    """往下翻 N 条。返回翻到的作品列表（含翻之前那条）。"""
    答 = 桥(账号目录, "--下一条", 次=次, **kw)
    if not 答.get("ok"):
        raise 桥失败(答.get("说明") or "翻不过去", 类别=桥失败.没发出去, 原=答)
    return 答.get("看到的") or [], 答


def 评论(账号目录, 文字, 作品="", **kw):
    """发一条公开评论。成功判据是**评论列表回读到这句**。

    「要人验证」（抖音的短信二次验证）**不当成普通失败**：它不是重试能解决的，
    所以原样返回，让调用方/人看见 `要人验证: true` 和那句说明。
    """
    答 = 桥(账号目录, "--评论", 文字=文字, 作品=作品, **kw)
    if 答.get("ok") and 答.get("发出"):
        return 答
    if 答.get("要人验证"):
        return 答
    raise 桥失败(答.get("说明") or "没发出去", 类别=桥失败.没发出去, 原=答)


def 删评论(账号目录, 文字, 作品="", **kw):
    """删掉自己发的一条评论（按文字找）。回读：这句从列表里消失才算删掉了。

    删评论要先把列表**滚到那一条**（抖音按热度排，刚发的 0 赞评论在很后面），
    所以它比发还慢；滚不到就如实说「滚了 N 屏也没找到」。
    """
    答 = 桥(账号目录, "--删评论", 文字=文字, 作品=作品, **kw)
    if 答.get("ok") and 答.get("删了"):
        return 答
    raise 桥失败(答.get("说明") or "没删掉", 类别=桥失败.没发出去, 原=答)


def 抽帧(账号目录, 作品="", 张=4, 质量=70, 到="/tmp", **kw):
    """把作品采样成几张画面（JPEG），给视觉模型看。

    参考 LockyBee/dsh-douyin-agent：**采样真实画面**，不下载视频、不读音轨。
    返回 {ok, 作者, 文案, 时长, 帧们:[{路, 秒, 宽, 高}]}。
    """
    if not str(作品 or "").strip():
        raise 桥失败("抽帧要给作品 id：一条视频抽哪一条，不能猜")
    答 = 桥(账号目录, "--抽帧", 作品=作品, 张=张, 质量=质量, 到=到, **kw)
    if not 答.get("ok"):
        raise 桥失败(答.get("说明") or "抽帧没成", 类别=桥失败.没发出去, 原=答)
    return 答


def 点赞(账号目录, 开=True, 作品="", **kw):
    """给作品点赞 / 取消赞。

    判据是**接口回执**（`commit/item/digg` 的 `is_digg`），不是按钮颜色 ——
    这个版式按钮的初值不可信（实测点完显示已赞，重开又是没赞）。
    ⚠️ 网页端那颗按钮**只发 type=1**，所以「取消赞」在网页端是断的：
    回的是 `ok: false` + 一句实话，不假装取消成功。
    """
    答 = 桥(账号目录, "--点赞" if 开 else "--取消赞", 作品=作品, **kw)
    return 答


def 收藏(账号目录, 开=True, 作品="", **kw):
    """收藏 / 取消收藏（`aweme/collect` 的 action=1/0，这个是真能开关的）。"""
    return 桥(账号目录, "--收藏" if 开 else "--取消收藏", 作品=作品, **kw)


def 关注(账号目录, 开=True, 作品="", 用户="", **kw):
    """关注 / 取关。判据 `commit/follow/user` 的 `follow_status`。

    对象：`用户` 给 sec_uid 就用它；否则从 `作品`（或推荐流当前这条）找作者。
    """
    答 = 桥(账号目录, "--关注" if 开 else "--取关", 作品=作品, 用户=用户, **kw)
    # 「接口回了但没落地」也是一种答案（抖音静默风控），交给上层如实报，不当异常抛
    return 答


def 评论们(账号目录, 作品="", **kw):
    """读一条作品的评论（给机器人当「大家在说什么」的上下文）。"""
    答 = 桥(账号目录, "--评论们", 作品=作品, **kw)
    if not 答.get("ok"):
        raise 桥失败(答.get("说明") or "评论读不到", 类别=桥失败.没登录, 原=答)
    return 答.get("评论们") or [], 答


def 弹幕(账号目录, 文字, 作品="", **kw):
    """发一条视频弹幕。回读不到时如实标「结果不明」。"""
    答 = 桥(账号目录, "--弹幕", 文字=文字, 作品=作品, **kw)
    return 答                                               # 结果不明也是答案，交给调用方看 说明


def 直播间们(账号目录, **kw):
    答 = 桥(账号目录, "--直播间们", **kw)
    if not 答.get("ok"):
        raise 桥失败(答.get("说明") or "拿不到直播间列表", 类别=桥失败.没登录, 原=答)
    return 答.get("房间们") or [], 答


def 直播弹幕(账号目录, 房间, 文字, **kw):
    """进直播间发一条弹幕。判据：聊天列表回读到这句。"""
    答 = 桥(账号目录, "--直播弹幕", 房间=str(房间), 文字=文字, **kw)
    return 答


# ---------------------------------------------------------------- 观看记录
def _记录路(账号目录):
    return os.path.join(账号目录, "运行时", "观看记录.json")


def _本地(iso):
    """桥万一给的是 UTC 的 ISO（带 Z），翻成本地时间；给不出就当空。"""
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except Exception:                                        # noqa: BLE001
        return ""


def 读观看记录(账号目录, 上限=500):
    try:
        with open(_记录路(账号目录), encoding="utf-8") as f:
            值 = json.load(f)
        return 值 if isinstance(值, list) else []
    except Exception:                                        # noqa: BLE001
        return []


def 记一条(账号目录, 作品, 停留秒, 时刻=""):
    记录 = 读观看记录(账号目录)
    记录.append({
        # 桥那边给了「看完时刻」就用它 —— 一次刷好几条时，人想看的是「哪条几点看的」，
        # 不是「一口气落盘的那一秒」。
        "时间": 时刻 or time.strftime("%Y-%m-%d %H:%M:%S"),
        "作品id": 作品.get("作品id") or "",
        "作者": 作品.get("作者") or "",
        "文案": (作品.get("文案") or "")[:200],
        "时长": 作品.get("时长") or 0,
        "停留秒": round(停留秒, 1),
    })
    记录 = 记录[-500:]
    路 = _记录路(账号目录)
    os.makedirs(os.path.dirname(路), exist_ok=True)
    临时 = 路 + ".tmp"
    with open(临时, "w", encoding="utf-8") as f:
        json.dump(记录, f, ensure_ascii=False, indent=1)
    os.replace(临时, 路)
    return 记录[-1]


def 自动刷(账号目录, 条数=10, 最短秒=5.0, 最长秒=20.0, 回调=None):
    """一条一条刷下去：看 → 随机停一会儿 → 翻下一条，记进 `运行时/观看记录.json`。

    **全程只开一个浏览器**（反复启停每次都要十几秒冷启动，刷 10 条就成了十分钟）。
    停留时长是随机的（默认 5–20 秒），不做匀速机器人的样子；
    不点赞、不关注、不说话 —— 说话是 `评论` / `弹幕` 两个动作，得显式叫。
    """
    答 = 桥(账号目录, "--自动刷", 条数=条数, 最短秒=最短秒, 最长秒=最长秒,
           超时=int(90 + 条数 * (最长秒 + 20)))
    if not (答.get("ok") or 答.get("看到的")):
        raise 桥失败(答.get("说明") or "自动刷没跑起来", 类别=桥失败.没发出去, 原=答)
    走过 = []
    for 作品 in 答.get("看到的") or []:
        走过.append(记一条(账号目录, 作品, 作品.get("停留秒") or 0,
                           (作品.get("看完时刻") or "").replace("T", " ")[:19]
                           if 作品.get("看完时刻") and not 作品.get("看完时刻").endswith("Z")
                           else _本地(作品.get("看完时刻"))))
        if 回调:
            回调(作品)
    return 走过


def main():
    a = argparse.ArgumentParser(description="抖音：刷推荐流 / 发评论 / 发弹幕（走无头浏览器）")
    a.add_argument("--账号", required=True, help="账号目录名（uin 或标签）")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--看", action="store_true", help="看推荐流当前这条")
    g.add_argument("--下一条", action="store_true", help="往下翻")
    g.add_argument("--抽帧", action="store_true", help="把作品采样成几张画面（给模型看）")
    a.add_argument("--张", type=int, default=4, help="抽几帧（2-8）")
    a.add_argument("--质量", type=int, default=70, help="JPEG 质量（40-90）")
    a.add_argument("--到", default="/tmp", help="帧存到哪个目录")
    g.add_argument("--点赞", action="store_true", help="给作品点赞（回执 is_digg）")
    g.add_argument("--取消赞", action="store_true", help="取消赞（网页端做不到，会如实报）")
    g.add_argument("--收藏", action="store_true", help="收藏")
    g.add_argument("--取消收藏", action="store_true", help="取消收藏")
    g.add_argument("--关注", action="store_true", help="关注作者 / 指定用户")
    g.add_argument("--取关", action="store_true", help="取关")
    g.add_argument("--评论们", action="store_true", help="读一条作品的评论")
    g.add_argument("--评论", action="store_true", help="发一条公开评论")
    g.add_argument("--删评论", action="store_true", help="删掉自己发的一条评论（按文字找）")
    g.add_argument("--弹幕", action="store_true", help="发一条视频弹幕")
    g.add_argument("--直播间们", action="store_true", help="列出直播首页的房间")
    g.add_argument("--直播弹幕", action="store_true", help="进直播间发一条弹幕")
    g.add_argument("--自动刷", action="store_true", help="自动往下刷 N 条并记观看记录")
    a.add_argument("--文字", default="")
    a.add_argument("--作品", default="", help="作品 id（不给就用当前推荐流那条）")
    a.add_argument("--用户", default="", help="用户 sec_uid（关注/取关 用；不给就从作品找作者）")
    a.add_argument("--房间", default="", help="直播间号")
    a.add_argument("--次", type=int, default=1, help="下一条翻几次")
    a.add_argument("--条数", type=int, default=10, help="自动刷几条")
    a.add_argument("--最短秒", type=float, default=5.0)
    a.add_argument("--最长秒", type=float, default=20.0)
    a.add_argument("--有头", action="store_true",
                   help="开一个能看见的窗口（抖音要短信验证时用；平时无头）")
    a.add_argument("--截图", default="")
    a.add_argument("--超时", type=int, default=240)
    o = a.parse_args()

    目录 = 层路径.账号目录(o.账号)
    if not 目录:
        print("找不到账号目录：数据/账号/抖音/%s/账号信息.yaml" % o.账号)
        return 2
    kw = dict(超时=o.超时, 截图=o.截图, 有头=o.有头)
    try:
        if o.看:
            作品, _ = 看(目录, **kw)
            print("%s ｜ %s" % (作品.get("作者") or "（没读出作者）",
                               (作品.get("文案") or "（没读出文案）")[:60]))
            print("时长 %ss 进度 %ss 暂停=%s 评论 %s ｜ id %s"
                  % (作品.get("时长"), 作品.get("进度"), 作品.get("暂停"),
                     作品.get("评论数") or "-", 作品.get("作品id")))
        elif o.下一条:
            表, _ = 下一条(目录, 次=o.次, **kw)
            for i, w in enumerate(表):
                print("%d. %s ｜ %ss ｜ %s ｜ id %s"
                      % (i, w.get("作者") or "?", w.get("时长"), (w.get("文案") or "")[:44],
                         w.get("作品id")))
        elif o.抽帧:
            答 = 抽帧(目录, 作品=o.作品, 张=o.张, 质量=o.质量, 到=o.到, **kw)
            print("抽了 %d 帧 ｜ %s ｜ %s ｜ 时长 %ss"
                  % (len(答.get("帧们") or []), 答.get("作者") or "?",
                     (答.get("文案") or "")[:40], 答.get("时长")))
            for f in 答.get("帧们") or []:
                print("  %ss  %s" % (f.get("秒"), f.get("路")))
        elif o.点赞 or o.取消赞 or o.收藏 or o.取消收藏:
            模 = ("--点赞" if o.点赞 else "--取消赞" if o.取消赞 else "--收藏" if o.收藏 else "--取消收藏")
            答 = 桥(目录, 模, 作品=o.作品, **kw)
            print("%s：%s" % (模.lstrip('-'), 答.get("说明")))
        elif o.关注 or o.取关:
            模 = "--关注" if o.关注 else "--取关"
            答 = 关注(目录, 开=o.关注, 作品=o.作品, 用户=o.用户, **kw)
            print("%s：%s（%s → %s）" % (模.lstrip('-'), 答.get("说明"), 答.get("之前"), 答.get("之后")))
        elif o.评论们:
            表, 答 = 评论们(目录, 作品=o.作品, **kw)
            for i, 行 in enumerate(表):
                print("%d. %s" % (i, 行[:90]))
        elif o.评论:
            答 = 评论(目录, o.文字, 作品=o.作品, **kw)
            print("评论：%s（回读 %s，输入框剩余 %s）" % (答.get("说明"), 答.get("回读"), 答.get("输入框剩余")))
        elif o.删评论:
            答 = 删评论(目录, o.文字, 作品=o.作品, **kw)
            print("删评论：%s（滚了 %s 屏）" % (答.get("说明"), 答.get("滚了几轮")))
        elif o.弹幕:
            答 = 弹幕(目录, o.文字, 作品=o.作品, **kw)
            print("弹幕：%s（回读 %s）" % (答.get("说明"), 答.get("回读")))
        elif o.直播间们:
            房们, _ = 直播间们(目录, **kw)
            for r in 房们[:30]:
                print("%-14s %s" % (r.get("房间"), (r.get("卡片文字") or "")[:60]))
        elif o.直播弹幕:
            答 = 直播弹幕(目录, o.房间, o.文字, **kw)
            print("直播弹幕：%s" % 答.get("说明"))
        else:
            def 报(作品):
                print("停 %ss ｜ %s ｜ %s ｜ id %s"
                      % (作品.get("停留秒"), 作品.get("作者") or "?",
                         (作品.get("文案") or "")[:40], 作品.get("作品id")))
            走过 = 自动刷(目录, 条数=o.条数, 最短秒=o.最短秒, 最长秒=o.最长秒, 回调=报)
            print("刷了 %d 条，记在 %s" % (len(走过), _记录路(目录)))
    except 桥失败 as e:
        print("没成（%s）：%s" % (e.类别, e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
