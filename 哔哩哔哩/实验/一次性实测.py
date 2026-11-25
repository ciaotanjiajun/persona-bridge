#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性实测.py —— 把「照参考实现抄的、还没真打过」的接口**一次全打完**。

    python3 连接/哔哩哔哩/实验/一次性实测.py                 # 全跑（含投币/三连，会花币）
    python3 连接/哔哩哔哩/实验/一次性实测.py --不花钱         # 跳过投币 / 一键三连
    python3 连接/哔哩哔哩/实验/一次性实测.py --账号 343650474
    python3 连接/哔哩哔哩/实验/一次性实测.py --不删会话        # 不碰 remove_session

为什么要有这个（用户 2026-11-23 07:2x：「一次性测试完，我后面要换回号了」）：
    未实测的那几条散在 私信.py / 视频.py 里，一条条手点太慢，而且**测完要收拾**：
    置顶要取消、免打扰要关、发出去的文本/图/卡片要撤回、赞和藏要撤掉、评论要删。
    收拾这一步人最容易漏，所以写死在这里 —— 每条写操作后面紧跟它的「反向操作」。

痕迹：
    跑完把结果写成 markdown 到 `实验/实测结果_<时间>.md`，顺手打印一份到屏幕。
    文档归档请照这个抄到 `哔哩哔哩/接口实测.md`。
"""

import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.parse

本层 = os.path.dirname(os.path.abspath(__file__))               # …/哔哩哔哩/实验
协议层 = os.path.join(os.path.dirname(本层), "协议层")
连接根 = os.path.dirname(os.path.dirname(本层))                 # …/连接
for _p in (协议层, os.path.join(连接根, "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径                                                      # noqa: E402
import 签名                                                        # noqa: E402
import 私信                                                        # noqa: E402
import 视频                                                        # noqa: E402

记录 = []          # [(组, 项, 成不成, 备注)]
好数 = 0
坏数 = 0


def 记(组, 项, 成, 备注=""):
    global 好数, 坏数
    记录.append((组, 项, bool(成), str(备注)))
    if 成:
        好数 += 1
    else:
        坏数 += 1
    print("  %s %s%s" % ("✓" if 成 else "✗", 项, ("　→ " + 备注) if 备注 else ""))


def 步(组, 项, 函数, *参, **键):
    """跑一步：成了记 ✓ 并把返回值带回去，挂了记 ✗ 不炸。"""
    try:
        出 = 函数(*参, **键)
        记(组, 项, True, _摘要(出))
        return True, 出
    except Exception as e:                                        # noqa: BLE001
        记(组, 项, False, "%s: %s" % (type(e).__name__, e))
        return False, None


def _摘要(值, 长=90):
    if isinstance(值, dict):
        挑 = {k: 值[k] for k in list(值)[:4]}
    elif isinstance(值, (list, tuple)):
        挑 = "共 %d 条" % len(值)
    else:
        挑 = 值
    文 = json.dumps(挑, ensure_ascii=False, default=str)
    return 文[:长]


def 读账号(名):
    """跟 验接口.py 一样：不给就用第一个哔哩哔哩号。"""
    for 平台, 号, 目 in 层路径.账号们():
        if 平台 != "哔哩哔哩":
            continue
        if 名 and 号 != str(名):
            continue
        路 = os.path.join(目, "账号信息.yaml")
        if not os.path.isfile(路):
            continue
        try:
            import yaml
            值 = yaml.safe_load(open(路, encoding="utf-8")) or {}
        except Exception as e:                                    # noqa: BLE001
            print("读不了 %s：%s" % (路, e))
            continue
        return str(值.get("uin") or 号), 值, 目
    return "", {}, ""


def _小图():
    """造一张 480×360 的真 PNG：发图那条只验「传得上去、发得出去、撤得回来」。

    第一版拿 4×4 的 base64 糊弄，B 站直接回 `4125014 请上传合适尺寸的图片` ——
    太小不算「合适尺寸」。所以这里现算一张：Zlib 压缩的 RGBA 渐变，标准库就够。
    """
    import struct
    import zlib
    宽, 高 = 480, 360
    行们 = []
    for y in range(高):
        行 = bytearray([0])                                  # 每行开头一个 filter 字节
        for x in range(宽):
            行 += bytes(((x * 255) // 宽, (y * 255) // 高, 128, 255))
        行们.append(bytes(行))
    原 = b"".join(行们)

    def 块(类型, 数据):
        return (struct.pack(">I", len(数据)) + 类型 + 数据
                + struct.pack(">I", zlib.crc32(类型 + 数据) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + 块(b"IHDR", struct.pack(">IIBBBBB", 宽, 高, 8, 6, 0, 0, 0))
            + 块(b"IDAT", zlib.compress(原, 6))
            + 块(b"IEND", b""))


def _一号机(目):
    """协议端的 OneBot 口（读 账号信息.yaml 的 端口 / token）。"""
    import yaml
    值 = yaml.safe_load(open(os.path.join(目, "账号信息.yaml"), encoding="utf-8")) or {}
    return "http://127.0.0.1:%s/" % (值.get("端口") or 4000), str(值.get("token") or "")


def _调(基, 词, 动作, 参=None):
    """OneBot 动作。token 走 Authorization: Bearer（塞请求体里不认，回 1403）。"""
    体 = dict({"action": 动作}, **(参 or {}))
    请 = urllib.request.Request(
        基, data=json.dumps(体, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + 词})
    with urllib.request.urlopen(请, timeout=40) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def main():
    a = argparse.ArgumentParser(description="哔哩哔哩未实测接口一次性打完（写操作自带反向动作）")
    a.add_argument("--账号", default="")
    a.add_argument("--不花钱", action="store_true", help="跳过 投币 / 一键三连（会花硬币）")
    a.add_argument("--不删会话", action="store_true", help="不跑 remove_session")
    a.add_argument("--不评论", action="store_true", help="不发公开评论")
    a.add_argument("--跳过视频互动", action="store_true",
                   help="只补测私信/端到端那几组（视频赞藏评论三连不再演一遍）")
    o = a.parse_args()

    uin, 配置, 目 = 读账号(o.账号)
    if not uin:
        print("找不到哔哩哔哩账号（先建号 / 登录）")
        return 2
    cookie, 登录态 = 签名.拼cookie((配置.get("cookie") or {}))
    csrf = 登录态.get("bili_jct", "")
    print("账号 %s ｜目录 %s ｜csrf %s\n" % (uin, 目, "有" if csrf else "没有"))
    if not csrf:
        print("没有 bili_jct：写操作大概率 -111，先换登录态")
        return 2

    # ============================================================ 一、只读
    print("一、只读（一条都不动人家东西）")
    ok, 我 = 步("只读", "nav", 私信.我的信息, cookie)
    if not (我 or {}).get("登录"):
        print("nav 说没登录，后面不用试了")
        return 1
    记("只读", "nav 认人", True, "%s（%s）" % (我.get("昵称"), 我.get("uin")))

    步("只读", "未读数 single_unread", 私信.未读数, cookie)
    ok, 会话们 = 步("只读", "会话列表 session_type=1", 私信.会话列表, cookie, 1)
    步("只读", "会话列表 session_type=2（粉丝群）", 私信.会话列表, cookie, 2)

    talker, 群 = "", ""
    # 挑「真人」会话：第一版按顺序拿了第一个，撞上系统通知
    # （talker_id 844424930131964，msg_type=10），发文本回 `code=2 非法参数` ——
    # 系统会话发不进去是 B 站的设计，不是我们参数错。判据用「im/user_infos 能给回昵称」。
    for x in (会话们 or []):
        号 = str(x.get("talker_id") or "")
        if not 号:
            continue
        if str((x.get("last_msg") or {}).get("msg_type") or "") in ("8", "10"):
            continue                                          # 系统通知 / 撤回提示
        名卡 = {}
        try:
            名卡 = (私信.用户详情(cookie, [号], csrf) or [{}])[0]
        except Exception:                                     # noqa: BLE001
            名卡 = {}
        if str((名卡 or {}).get("昵称") or "").strip():
            talker = 号
            print("  选中的会话：%s（%s）" % (talker, (名卡 or {}).get("昵称")))
            break
    if talker:
        步("只读", "会话消息", 私信.会话消息, cookie, talker, 1, 5)
        步("只读", "用户名片", 私信.用户名片, cookie, [talker])
        步("只读", "用户详情 im/user_infos", 私信.用户详情, cookie, [talker], csrf)
        ok, 设置0 = 步("只读", "会话设置 get_session_ss", 私信.会话设置, cookie, talker, csrf)
    else:
        设置0 = None
        print("  （这个号没有私聊会话：私信那组写操作会跳过，其余照跑）")

    步("只读", "我关注的人", 私信.关注列表, cookie, uin, 1, 20)
    步("只读", "互关的人", 私信.互关列表, cookie, uin, 1, 20)

    ok, 热门 = 步("只读", "热门榜 ranking/v2", 视频.热门, cookie, 6)
    视频甲 = 视频乙 = ""
    条们 = [x for x in (热门 or []) if x.get("bvid")]
    if 条们:
        视频甲 = 条们[0]["bvid"]
    if len(条们) > 1:
        视频乙 = 条们[1]["bvid"]
    if 视频甲:
        ok, 详 = 步("只读", "视频详情 view", 视频.详情, cookie, 视频甲)
        步("只读", "我的互动 archive/relation", 视频.我的互动, cookie, 视频甲)
        步("只读", "我的收藏夹 fav/list-all", 视频.我的收藏夹, cookie, uin)
    步("只读", "首页推荐 rcmd（要 wbi）", 视频.推荐, cookie, 3)
    步("只读", "搜索 search/type（要 wbi）", 视频.搜索, cookie, "伊蕾娜", 3)
    if not 视频甲:
        print("  热门没给视频，互动那组跳过")
        return 1

    # ============================================================ 二、私信写（每条自带反向）
    print("\n二、私信写操作（每条后面紧跟收拾）")
    if talker:
        原推送 = (设置0 or {}).get("推送")
        原关注 = (设置0 or {}).get("关注")

        步("私信", "置顶 set_top=1", 私信.置顶会话, cookie, talker, True, csrf)
        步("私信", "取消置顶 set_top=0（收拾）", 私信.置顶会话, cookie, talker, False, csrf)

        步("私信", "免打扰 set_msg_dnd=1", 私信.设免打扰, cookie, uin, talker, True, csrf)
        步("私信", "关免打扰 set_msg_dnd=0（收拾）", 私信.设免打扰, cookie, uin, talker, False, csrf)

        步("私信", "关推送 set_push_ss=0", 私信.设推送, cookie, talker, False, csrf)
        步("私信", "推送还原 set_push_ss=%s（收拾）"
           % (原推送 if 原推送 is not None else 1),
           私信.设推送, cookie, talker, bool(原推送 if 原推送 is not None else 1), csrf)
        if 原关注 is not None:
            记("私信", "get_session_ss 的原始值（留档）", True,
               "关注=%s 推送=%s" % (原关注, 原推送))

        ok, 回 = 步("私信", "发文本 send_msg", 私信.发消息, cookie, uin, talker,
                   "接口实测（自动撤回）", csrf=csrf)
        键1 = ((回 or ("",))[0] or "") if ok else ""
        if 键1:
            步("私信", "撤回文本 send_msg(5)（收拾）", 私信.撤回, cookie, uin, talker, 键1, csrf)

        ok, 图 = 步("私信", "上传图片 upload_bfs", 私信.上传图片, cookie, _小图(), "t.png", csrf)
        if ok and 图:
            步("私信", "发图 send_msg(2)", 私信.发图片, cookie, uin, talker, 图, csrf=csrf)
            # 发图片不直接回 msg_key，撤回靠「会话消息里最后一条自己发的」
            寻 = 私信.会话消息(cookie, talker, 1, 5)
            消息们 = (寻 or ([], {}))[0] if isinstance(寻, tuple) else (寻 or [])
            图键 = ""
            for m in 消息们:
                if int(m.get("msg_type") or 0) == 2:
                    图键 = str(m.get("msg_key") or "")
                    break
            if 图键:
                步("私信", "撤回图片 send_msg(5)（收拾）", 私信.撤回, cookie, uin, talker, 图键, csrf)
            else:
                记("私信", "撤回图片（收拾）", False, "会话消息里没找到刚才那条图")

        寻 = 私信.会话消息(cookie, talker, 1, 5)
        消息们0 = (寻 or ([], {}))[0] if isinstance(寻, tuple) else (寻 or [])
        最大 = max([int(x.get("msg_seqno") or 0) for x in 消息们0] or [0])
        步("私信", "标已读 update_ack（seqno=%d）" % 最大, 私信.标已读,
           cookie, talker, 最大, 1, csrf)

    # ============================================================ 三、视频互动
    print("\n三、视频互动（%s）" % (视频甲 if not o.跳过视频互动 else "——跳过"))
    if o.跳过视频互动:
        print("  （--跳过视频互动：赞/藏/分享/评论/三连 都不碰）")
    else:
        步("视频", "点赞 like=1", 视频.点赞, cookie, 视频甲, True, csrf)
        ok, 关 = 步("视频", "查 relation：应该已点赞", 视频.我的互动, cookie, 视频甲)
        if ok:
            记("视频", "relation 对得上点赞", bool((关 or {}).get("已点赞")),
               "已点赞=%s" % (关 or {}).get("已点赞"))
        步("视频", "取消赞 like=2（收拾）", 视频.点赞, cookie, 视频甲, False, csrf)

        步("视频", "收藏 fav/resource/deal", 视频.收藏, cookie, 视频甲, "", False, csrf)
        ok, 藏 = 步("视频", "查 relation：应该已收藏", 视频.我的互动, cookie, 视频甲)
        if ok:
            记("视频", "relation 对得上收藏", bool((藏 or {}).get("已收藏")),
               "已收藏=%s" % (藏 or {}).get("已收藏"))
        步("视频", "取消收藏（收拾）", 视频.收藏, cookie, 视频甲, "", True, csrf)

        步("视频", "分享 share/add（分享数 +1，撤不回）", 视频.分享, cookie, 视频甲, csrf)

        if not o.不评论:
            ok, 评 = 步("视频", "发评论 reply/add", 视频.评论, cookie, 视频甲,
                       "接口实测，稍后自动删除", "", "", csrf)
            号 = (评 or {}).get("rpid") or ""
            if 号:
                步("视频", "删评论 reply/del（收拾）", 视频.删评论, cookie, 视频甲, 号, csrf)

        if not o.不花钱:
            ok, 三 = 步("视频", "一键三连 like/triple（%s，花币）" % 视频乙, 视频.一键三连,
                       cookie, 视频乙, csrf)
            ok2, 关2 = 步("视频", "三连后查 relation", 视频.我的互动, cookie, 视频乙)
            if ok2:
                记("视频", "三连后 赞/币/藏 三项", all([(关2 or {}).get("已点赞"),
                                                      (关2 or {}).get("已投币"),
                                                      (关2 or {}).get("已收藏")]),
                   "赞=%s 币=%s 藏=%s" % ((关2 or {}).get("已点赞"), (关2 or {}).get("已投币"),
                                         (关2 or {}).get("已收藏")))
            步("视频", "取消赞（收拾）", 视频.点赞, cookie, 视频乙, False, csrf)
            步("视频", "取消收藏（收拾，币退不了）", 视频.收藏, cookie, 视频乙, "", True, csrf)
        else:
            print("  （--不花钱：投币 / 三连 没碰）")

    # ============================================================ 四、协议端端到端（卡片 + 撤回）
    print("\n四、走 OneBot 口端到端（分享卡 + 撤回）")
    if talker:
        基, 词 = _一号机(目)
        try:
            回 = _调(基, 词, "bili_send_video", {"user_id": int(talker), "视频": 视频甲})
            数据 = (回 or {}).get("data") or {}
            if not 数据.get("message_id"):
                print("    原始回话：%s" % json.dumps(回, ensure_ascii=False)[:300])
            记("端到端", "bili_send_video 发卡片", bool(数据.get("message_id")),
               "方式=%s msg_id=%s" % (数据.get("方式"), 数据.get("message_id")))
            键 = 数据.get("message_id") or ""
            if 键:
                回2 = _调(基, 词, "delete_msg", {"message_id": str(键)})
                记("端到端", "delete_msg 撤回（收拾）",
                   (回2 or {}).get("status") == "ok", _摘要(回2))
        except Exception as e:                                    # noqa: BLE001
            记("端到端", "bili_send_video / delete_msg", False, "%s: %s" % (type(e).__name__, e))
    else:
        print("  （没有私聊会话，端到端那条跳过）")

    # ============================================================ 五、删会话（最后，可选）
    print("\n五、删会话（只清自己这边的列表）")
    if talker and not o.不删会话:
        步("私信", "删会话 remove_session", 私信.删除会话, cookie, talker, csrf)
        记("私信", "想找回来就再发一条消息", True, "talker=%s" % talker)
    elif o.不删会话:
        print("  （--不删会话）")

    # ============================================================ 六、收尾
    print("\n六、收尾复查：赞 / 藏 应该都回到没做过的样子")
    for 名, 号 in (("甲", 视频甲), ("乙", 视频乙)):
        if not 号:
            continue
        ok, 关 = 步("收尾", "%s（%s）我做过什么" % (号, 名), 视频.我的互动, cookie, 号)
        if ok:
            净 = not (关 or {}).get("已点赞") and not (关 or {}).get("已收藏")
            记("收尾", "%s 已还原（币留着不算）" % 号, 净, str(关))

    # ============================================================ 报告
    时 = time.strftime("%Y-%m-%d %H:%M:%S")
    路 = os.path.join(本层, "实测结果_%s.md" % time.strftime("%m%d_%H%M"))
    行 = ["# 一次性实测结果（%s）" % 时, "",
          "账号 %s ｜ %d 过 / %d 挂" % (uin, 好数, 坏数), "",
          "| 组 | 项 | 结果 | 备注 |", "|---|---|---|---|"]
    for 组, 项, 成, 备注 in 记录:
        行.append("| %s | %s | %s | %s |" % (组, 项, "✅" if 成 else "❌",
                                            备注.replace("|", "\\|")[:160]))
    with open(路, "w", encoding="utf-8") as f:
        f.write("\n".join(行) + "\n")
    print("\n%d 过 / %d 挂 ｜ 结果写到 %s" % (好数, 坏数, 路))
    return 0 if 坏数 == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
