#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""身份补齐 —— 把 uin（QQ 号）和 uid（u_xxx）的对应关系从历史样本里挖出来。

为什么需要：QQ 的群管、点赞、输入状态这些接口收的是 **uid**，不是 QQ 号；
而名单快照里只有 QQ 号。收消息时本来能顺手学到（MsgPush 头里两个都有），
但重启后一轮就空，所以拿抓到的样本离线补一份，协议端启动时加载。

素材：实验/包样本/*.bin 里所有 MsgPush（头 #1: 1=发送者uin, 2=发送者uid）
输出：连接/人格/<人格>/<平台>/<uin>/运行时/uid表.json    {"表": {"100000002": "u_xxx"}}
用法：python3 构建/身份补齐.py            （写入）
      python3 构建/身份补齐.py --看       （只打印，不写）
"""

import glob
import json
import os
import sys

# 目录分了三层：构建/ 在 宿主层/ 下，ROOT 统一指「QQ根」（老脚本的假定）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
ONEBOT = os.path.join(os.path.dirname(ROOT), "OneBot")
sys.path.insert(0, ONEBOT)

import 层路径  # noqa: E402

from 编解码.线格式层 import WireType_LengthDelimited, 线消息  # noqa: E402

BOT = os.path.dirname(ROOT)


def _子(消息, 号):
    for f in 消息.全部字段:
        if f.字段号 == 号 and f.类型 == WireType_LengthDelimited and f.字节:
            return 线消息.decode(f.字节)
    return None


def 扫一份(路径):
    """返回 [(uin, uid), ...]。结构不对就返回空，不猜。"""
    出 = []
    根 = 线消息.decode(open(路径, "rb").read())
    if 根 is None:
        return 出
    for f in 根.全部字段:
        if f.字段号 != 1 or f.类型 != WireType_LengthDelimited or not f.字节:
            continue
        包 = 线消息.decode(f.字节)
        if 包 is None:
            continue
        头 = _子(包, 1)
        if 头 is None:
            continue
        uin = None
        uid = None
        for g in 头.全部字段:
            if g.字段号 == 1 and g.类型 == 0:
                uin = g.整数
            elif g.字段号 == 2 and g.类型 == WireType_LengthDelimited and g.字节:
                try:
                    uid = g.字节.decode("utf-8")
                except UnicodeDecodeError:
                    uid = None
        if uin and uid and uid.startswith("u_"):
            出.append((int(uin), uid))
        # 群消息的头里还有 #8{1:群号, 7:群名}，顺手留给上层核对
    return 出


def 收集():
    表 = {}
    文件数 = 0
    for p in glob.glob(os.path.join(ROOT, "实验", "包样本", "*.bin")):
        try:
            for uin, uid in 扫一份(p):
                表[str(uin)] = uid
            文件数 += 1
        except Exception:      # noqa: BLE001 坏样本跳过，不影响其它
            continue
    return 表, 文件数


def 快照账号():
    """账号目录名就是 QQ 号；只有一个就直接用。"""
    候选 = [号 for _软, 号, _目 in 层路径.账号们() if 号.isdigit()]
    return 候选[0] if len(候选) == 1 else None


def main():
    表, 文件数 = 收集()
    print("[身份] 扫了 %d 个样本，认出 %d 个 uin→uid" % (文件数, len(表)))
    for k in list(表)[:5]:
        print("   %s → %s" % (k, 表[k]))
    if "--看" in sys.argv:
        return 0
    账号 = 快照账号()
    if not 账号:
        print("[身份] 找不到唯一的账号目录，不写文件")
        return 1
    # 写到**这个号自己的**运行时目录：uid 表是协议端的缓存，不是机器人的数据。
    # 以前写进 数据/<账号>/配置/自动维护/ —— 那是她的目录，协议端不该往里写东西。
    目 = 层路径.账号目录(账号)
    if not 目:
        print("[身份] 认不出账号 %s 的目录，不写文件" % 账号)
        return 1
    目录 = os.path.join(目, "运行时")
    os.makedirs(目录, exist_ok=True)
    路 = os.path.join(目录, "uid表.json")
    with open(路, "w", encoding="utf-8") as f:
        json.dump({"说明": "uin→uid，由 构建/身份补齐.py 从包样本里挖出来；"
                           "收消息时协议端也会继续学，学到的以运行时为准",
                   "个数": len(表), "表": 表}, f, ensure_ascii=False, indent=1)
    print("[身份] 写入 %s" % 路)
    return 0


if __name__ == "__main__":
    sys.exit(main())
