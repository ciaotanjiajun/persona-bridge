#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验接口.py —— 把「照参考实现抄的、还没实测」的那几个接口真打一遍。

    python3 连接/哔哩哔哩/实验层/验接口.py                    # 只读那批（默认全跑，不动人家东西）
    python3 连接/哔哩哔哩/实验层/验接口.py --账号 200000001
    python3 连接/哔哩哔哩/实验层/验接口.py --发 123456 "测试"  # 真发（要有 bili_jct，最好发自己小号）
    python3 连接/哔哩哔哩/实验层/验接口.py --发图 123456 /tmp/a.png
    python3 连接/哔哩哔哩/实验层/验接口.py --撤回 123456 7711079138522107781
    python3 连接/哔哩哔哩/实验层/验接口.py --置顶 123456      # --取消置顶 同理
    python3 连接/哔哩哔哩/实验层/验接口.py --免打扰 123456    # --取消免打扰
    python3 连接/哔哩哔哩/实验层/验接口.py --删会话 123456

和 探针.py 的分工：
    探针.py   自带一份独立的 wbi 实现 —— 用来**交叉验证签名算法**（它跟 签名.py 是两份写的）
    验接口.py 直接用 协议层 的 签名.py / 私信.py —— 用来**验接口本身**（参数抄错时只有这里看得见）

和 自测_动作.py 的分工：那个完全离线（一个包都不发），这个专门发真包。

只读那批会顺手打印「第一个会话」的 talker，方便把 uid 抄到写操作那几条上。
"""

import argparse
import os
import sys

本层 = os.path.dirname(os.path.abspath(__file__))              # …/哔哩哔哩/实验
协议层 = os.path.join(os.path.dirname(本层), "协议层")
连接根 = os.path.dirname(os.path.dirname(本层))                # …/连接
for _p in (协议层, os.path.join(连接根, "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径                                                      # noqa: E402
import 签名                                                        # noqa: E402
import 私信                                                        # noqa: E402

失败提示 = {
    -101: "cookie 过期了 —— 换一份 SESSDATA（面板 → 账号 → 登录）",
    -111: "缺 csrf —— 账号信息.yaml 里要有 bili_jct",
    -352: "签名/参数不对 —— 混音键或某个参数抄错了",
    -412: "被风控拦了 —— 退避一阵再说，别硬刷",
    -509: "太频繁 —— 等一下",
}


def 步(名, 函数, *参, **键):
    """跑一个接口，把结果压成一行 ✓/✗。返回 (成功, 值)。"""
    try:
        值 = 函数(*参, **键)
    except 私信.失败 as e:
        提示 = 失败提示.get(e.code, "")
        print("✗ %-22s code=%s %s%s" % (名, e.code, e.msg, ("  ← " + 提示) if 提示 else ""))
        return False, None
    except Exception as e:                                         # noqa: BLE001
        print("✗ %-22s %s: %s" % (名, type(e).__name__, e))
        return False, None
    print("✓ %-22s %s" % (名, _摘要(值)))
    return True, 值


def _摘要(值):
    if isinstance(值, list):
        if not 值:
            return "[] （空）"
        return "%d 条，第一条：%s" % (len(值), str(值[0])[:120])
    if isinstance(值, dict):
        return str(值)[:200]
    return str(值)[:200]


def 读账号(名):
    """从 连接/人格/<人格>/哔哩哔哩/<uin>/账号信息.yaml 读 uin + cookie。"""
    目录 = 层路径.账号目录(名)
    if not 目录:
        for 软, 号, 目 in 层路径.账号们():
            if 软 == "哔哩哔哩" and (not 名 or 名 == 号):
                目录 = 目
                break
    if not 目录:
        print("找不到账号：%s（看 连接/人格/<人格>/哔哩哔哩/<uin>/账号信息.yaml）" % (名 or "任意"))
        return None, None
    import yaml
    配置 = yaml.safe_load(open(os.path.join(目录, "账号信息.yaml"), encoding="utf-8")) or {}
    ck = 配置.get("cookie") or {}
    if isinstance(ck, str):
        字典 = {}
        for 段 in ck.replace("\n", ";").split(";"):
            if "=" in 段:
                k, v = 段.split("=", 1)
                字典[k.strip()] = v.strip()
        ck = 字典
    return str(配置.get("uin") or ""), dict(ck)


def main():
    a = argparse.ArgumentParser(description="哔哩哔哩新接口实测（默认只读）")
    a.add_argument("--账号", default="", help="账号目录名；不给就用第一个哔哩哔哩号")
    a.add_argument("--发", nargs=2, metavar=("UID", "文本"), help="真发一条文本私信")
    a.add_argument("--发图", nargs=2, metavar=("UID", "路径"), help="真发一张图（先传 bfs）")
    a.add_argument("--撤回", nargs=2, metavar=("UID", "MSG_KEY"), help="撤回某条自己发的消息")
    a.add_argument("--置顶", default="", help="置顶这个 talker 的会话")
    a.add_argument("--取消置顶", default="", help="取消置顶")
    a.add_argument("--免打扰", default="", help="对这个 uid 开消息免打扰")
    a.add_argument("--取消免打扰", default="", help="关掉免打扰")
    a.add_argument("--删会话", default="", help="把这个 talker 的会话从列表里删掉")
    a.add_argument("--标已读", default="", help="把这个 talker 的会话标已读（会动手机端红点）")
    a.add_argument("--只看只读", action="store_true", help="一条写操作都不碰")
    o = a.parse_args()

    uin, 登录态 = 读账号(o.账号)
    if not uin:
        return 2
    cookie, 登录态 = 签名.拼cookie(登录态)
    csrf = 登录态.get("bili_jct", "")
    print("账号 %s ｜ cookie %d 段 ｜ csrf %s\n" % (uin, len(登录态), "有" if csrf else "没有"))

    # ---------------------------------------------------------- 只读
    好 = {}
    好["nav"], 我 = 步("nav", 私信.我的信息, cookie)
    if not (我 or {}).get("登录"):
        print("\nnav 说没登录，后面不用试了：先换 cookie。")
        return 1
    print("   我是谁：%s（%s）\n" % (我.get("昵称"), 我.get("uin")))

    步("未读数 single_unread", 私信.未读数, cookie)
    好["会话"], 会话们 = 步("会话列表", 私信.会话列表, cookie, 1)
    步("会话列表(粉丝群)", 私信.会话列表, cookie, 2)
    talker = ""
    if 会话们:
        talker = str((会话们[0] or {}).get("talker_id") or "")
    if talker:
        好["消息"], 结果 = 步("会话消息", 私信.会话消息, cookie, talker, 1, 5)
        消息们 = (结果 or ([], {}))[0] if isinstance(结果, tuple) else (结果 or [])
        if 消息们:
            步("用户名片", 私信.用户名片, cookie, [talker])
            步("用户详情 im/user_infos", 私信.用户详情, cookie, [talker], csrf)
        步("会话设置 get_session_ss", 私信.会话设置, cookie, talker, csrf)
    步("我关注的人", 私信.关注列表, cookie, uin, 1, 20)
    步("互关的人", 私信.互关列表, cookie, uin, 1, 20)
    if not talker:
        print("   （这个号目前没有私聊会话，写操作那几条没法自动挑 uid，得手给）")

    if o.只看只读:
        print("\n只读跑完（--只看只读，写的一个没碰）")
        return 0 if all(好.values()) else 1

    # ---------------------------------------------------------- 写（要人点名）
    动过 = False
    if o.发:
        uid, 文本 = o.发
        动过 = True
        ok, 回 = 步("发私信", 私信.发消息, cookie, uin, uid, 文本, csrf)
        键 = ((回 or ("",))[0] if isinstance(回, tuple) else "") if ok else ""
        if 键:
            print("   msg_key = %s（撤回就用它：--撤回 %s %s）" % (键, uid, 键))
    if o.发图:
        uid, 路 = o.发图
        动过 = True
        字节, 名, 扩 = 私信.取图字节(路)
        好["传图"], 图 = 步("上传 upload_bfs", 私信.上传图片, cookie, 字节, 名, csrf)
        if 图:
            print("   image_url = %s" % 图.get("image_url"))
            ok, 回 = 步("发图 send_msg", 私信.发图片, cookie, uin, uid, 图, csrf)
            if ok:
                print("   msg_key = %s" % ((回 or ("",))[0] if isinstance(回, tuple) else "?"))
    if o.撤回:
        uid, 键 = o.撤回
        动过 = True
        步("撤回 send_msg(5)", 私信.撤回, cookie, uin, uid, 键, csrf)
    for 值, 开 in ((o.置顶, True), (o.取消置顶, False)):
        if 值:
            动过 = True
            步("置顶 set_top=%s" % ("开" if 开 else "关"), 私信.置顶会话, cookie, 值, 开, csrf)
    for 值, 开 in ((o.免打扰, True), (o.取消免打扰, False)):
        if 值:
            动过 = True
            步("免打扰 dnd=%s" % ("开" if 开 else "关"), 私信.设免打扰, cookie, uin, 值, 开, csrf)
    if o.删会话:
        动过 = True
        步("删会话 remove_session", 私信.删除会话, cookie, o.删会话, csrf)
    if o.标已读:
        动过 = True
        消息们, _ = 私信.会话消息(cookie, o.标已读, 1, 20)
        最大 = max([int(x.get("msg_seqno") or 0) for x in 消息们] or [0])
        步("标已读 update_ack", 私信.标已读, cookie, o.标已读, 最大, 1, csrf)

    if not 动过:
        print("\n写操作没点名，一个没碰。要试就加 --发 / --发图 / --撤回 / --置顶 …")
    print("\n结论：%d 个接口通了" % sum(1 for v in 好.values() if v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
