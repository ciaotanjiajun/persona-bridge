#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探针.py —— 把「抖音这条路到底通不通」一次问清楚。

    python3 探针.py                 # 没登录态也跑得动：只报「通不通 / 说没登录」
    python3 探针.py --账号 <号>      # 带上 连接/账号/抖音/<号>/账号信息.yaml 里的 cookie
    python3 探针.py --账号 <号> --原始   # 连同会话/消息的原始字段号一起打出来

为什么要有它：协议端只报「拉不到」，而「拉不到」有五种——
没登录、被风控、信封拼错、对面改版、网络不通。这五种的处理办法完全不一样，
所以探针把每一步的**原话**都打出来，别在协议端日志里猜。

`--原始` 是给「昵称」这一格留的：会话包里到底有没有名字，只能把字段号全打出来看。
"""

import argparse
import os
import sys

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "mjs")
协议层 = os.path.join(os.path.dirname(本层), "协议层")
连接根 = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (协议层, os.path.join(连接根, "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 私信            # noqa: E402
import 登录            # noqa: E402


def _读yaml(路径):
    try:
        import yaml
        with open(路径, encoding="utf-8") as f:
            值 = yaml.safe_load(f) or {}
        return 值 if isinstance(值, dict) else {}
    except Exception:                                       # noqa: BLE001
        return {}


def cookie们(账号):
    if not 账号:
        return ""
    目录 = 层路径.账号目录(账号)
    if not 目录:
        print("找不到账号目录：连接/账号/抖音/%s/" % 账号)
        return ""
    值 = _读yaml(os.path.join(目录, "账号信息.yaml"))
    ck = 值.get("cookie") or {}
    if isinstance(ck, str):
        段们 = [x.strip() for x in ck.replace("\n", ";").split(";") if "=" in x]
        return "; ".join(段们)
    return "; ".join("%s=%s" % (k, v) for k, v in dict(ck).items() if v)


def main():
    a = argparse.ArgumentParser(description="抖音私信这条路通不通")
    a.add_argument("--账号", default="", help="连接/账号/抖音/ 下的目录名；不给就不带 cookie")
    a.add_argument("--原始", action="store_true", help="把会话/消息的原始字段号也打出来")
    o = a.parse_args()

    ck = cookie们(o.账号)
    print("cookie：%s" % ("有（%d 字节）" % len(ck) if ck else "没有 —— 只能验「没登录时它怎么答」"))

    print("\n① profile/self：我是不是登录着的")
    try:
        我 = 登录.自己(ck)
        print("   uid=%r 昵称=%r 登录=%s %s"
              % (我.get("uid"), 我.get("昵称"), 我.get("登录"), 我.get("原样")))
    except 私信.失败 as e:
        print("   打不通：", e)

    print("\n② get_message_by_init：会话 + 最近消息")
    try:
        结果 = 私信.会话们(ck)
    except 私信.失败 as e:
        print("   拉不到：", e)
        print("   过期=%s 风控=%s" % (e.是过期, e.是风控))
        return 1
    会话们 = 结果.get("会话们") or []
    print("   我自己=%r 会话=%d 个" % (结果.get("我自己"), len(会话们)))
    for 会话 in 会话们:
        型 = "私聊" if int(会话.get("类型") or 0) == 私信.私聊类型 else "群聊"
        print("   · %s 对端=%s 消息 %d 条  最新：%s"
              % (型, 会话.get("对端uid"), len(会话.get("消息们") or []),
                 ((会话.get("消息们") or [{}])[-1].get("文字") or "")[:40]))

    if o.原始:
        print("\n③ 原始字段（找昵称/更多字段就靠这一段）")
        原 = 私信._请求("/v1/message/get_message_by_init",
                      体=私信.信封(2043, 私信._字节(2043, b"")), cookie=ck)
        外层 = 私信.解(原)
        print("   信封字段号：", sorted(外层.keys()), "| field4 =", 私信.字(私信._一(外层, 4)))
        包 = 私信.解(私信._一(外层, 6) or b"")
        内 = 私信.解(私信._一(包, 2043) or b"")
        for i, 块 in enumerate(私信._块们(内, 1)[:3]):
            会话 = 私信.解(块)
            print("   会话[%d] 字段号：%s" % (i, sorted(会话.keys())))
            核心 = 私信.解(私信._一(会话, 1) or b"")
            print("     core 字段号：%s" % sorted(核心.keys()))
            for j, 原条 in enumerate(私信._块们(会话, 2)[:2]):
                条 = 私信.解(原条)
                print("     消息[%d] 字段号：%s" % (j, sorted(条.keys())))
                for 号, 值们 in sorted(条.items()):
                    for v in 值们[:2]:
                        print("       f%d = %r" % (号, (v[:80] if isinstance(v, bytes) else v)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
