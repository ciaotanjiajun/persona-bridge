#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群会话探针：私信接口里那条**群**会话，到底带不带群名？

为什么要有这个：机器人要往抖音群里发话，得先知道「页面上那一行叫什么」。
私信的会话接口给的是 `对端uid`（一串 19 位数字），浏览器会话项的 React props 里
只有 sec_uid（群是空的）和一个 sortOrder 时间戳 —— **两边都没有群名**。
如果会话 blob 里其实带了名字，就不用绕这一圈；这个探针就是去确认这一件事。

用法：python3 实验/群会话探针.py --账号 3911427406435783
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "协议层"))

import yaml      # noqa: E402
import 私信      # noqa: E402


def 走(表, 深=0, 前缀="", 出=None, 上限=6):
    """把一层 protobuf 里所有像文字的字段挑出来（只到几层深）。

    私信.解 给的是 {字段号: [值, …]}，字符串字段藏在列表里（bytes），
    变长整数（类型/时间戳）就是 int —— 两种都要看，不然群号那种「裸数字」字段会漏。
    """
    if 出 is None:
        出 = []
    if 深 > 上限 or not isinstance(表, dict):
        return 出
    for 号, 值们 in 表.items():
        for i, 值 in enumerate(值们 if isinstance(值们, list) else [值们]):
            标 = "%s%d%s" % (前缀, 号, ("[%d]" % i) if len(值们 or []) > 1 else "")
            if isinstance(值, int):
                出.append("%s = %d" % (标, 值))
                continue
            if not isinstance(值, bytes):
                continue
            文 = None
            try:
                文 = 值.decode("utf-8")
            except Exception:                        # noqa: BLE001
                文 = None
            if 文 and 文.isprintable() and len(文) >= 2:
                出.append("%s = %r" % (标, 文[:80]))
            子 = 私信.解(值)
            if isinstance(子, dict) and 子:
                走(子, 深 + 1, 标 + ".", 出, 上限)
    return 出


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--账号", required=True, help="账号目录（uin）或账号目录的完整路径")
    o = a.parse_args()
    账号 = str(o.账号)
    if not os.path.isdir(账号):
        账号 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "账号", "抖音", 账号)
    信息 = yaml.safe_load(open(os.path.join(账号, "账号信息.yaml"), encoding="utf-8")) or {}
    ck = 信息.get("cookie") or {}
    if isinstance(ck, str):
        表 = {}
        for 段 in ck.replace("\n", ";").split(";"):
            if "=" in 段:
                k, v = 段.split("=", 1)
                表[k.strip()] = v.strip()
        ck = 表
    cookie = "; ".join("%s=%s" % (k, v) for k, v in dict(ck).items() if v)
    if "sessionid=" not in cookie:
        print("这个号没有登录态（先扫码）")
        return 1
    原 = 私信._请求("/v1/message/get_message_by_init",
                    体=私信.信封(2043, 私信._字节(2043, b"")), cookie=cookie, 超时=20)
    外层 = 私信.解(原)
    包 = 私信.解(私信._一(外层, 6) or b"")
    内 = 私信.解(私信._一(包, 2043) or b"")
    我 = 私信.自己号(cookie)
    print("我自己 = %s" % 我)
    for 块 in 私信._块们(内, 1):
        会话 = 私信.解(块)
        核心 = 私信.解(私信._一(会话, 1) or b"")
        conv_id = 私信.字(私信._一(核心, 1))
        类型 = int(私信._一(核心, 3) or 0)
        对端 = 私信.对端uid(conv_id, 我)
        print("---- 会话 %s 类型=%s 对端=%s" % (conv_id, 类型, 对端))
        if int(类型 or 0) == 私信.私聊类型:
            print("     （私聊，跳过）")
            continue
        for 行 in 走(会话)[:60]:
            print("    " + 行)
    return 0


if __name__ == "__main__":
    sys.exit(main())
