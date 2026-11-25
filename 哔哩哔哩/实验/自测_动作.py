#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自测动作.py —— 离线把 协议端.处理动作 全过一遍（**一个网络包都不发**）。

    python3 连接/哔哩哔哩/实验/自测_动作.py

为什么要有这个：
    B 站这套动作里有好几个是「照参考实现的参数抄的、还没实测」的（发图 / 撤回 / 置顶…）。
    那不测就不能验，但**分派逻辑**（哪个 action 走哪条路、段怎么拆、撤回只认自己的）
    是可以完全离线验的 —— 把它验掉，以后真测时只剩「B 站认不认」，不会混着低级错误一起排查。

做法：
    · 把 签名.拼cookie / 签名.请求 / 私信.* 全换成假的（记下被调用的参数，回固定值）
    · 真跑 协议端.处理动作 与 私信.转段 / 转事件 / 拆发送
    · 一条一条打 ✓ / ✗，有 ✗ 就返回非 0
"""

import os
import sys
import tempfile

本层 = os.path.dirname(os.path.abspath(__file__))              # …/哔哩哔哩/实验
协议层 = os.path.join(os.path.dirname(本层), "协议层")           # …/哔哩哔哩/协议层
if 协议层 not in sys.path:
    sys.path.insert(0, 协议层)

import hashlib                                                     # noqa: E402
import struct                                                      # noqa: E402

import 签名                                                        # noqa: E402
import 私信                                                        # noqa: E402
import 视频                                                        # noqa: E402
import App私信                                                     # noqa: E402
import 平板登录                                                    # noqa: E402
import 协议端 as 端模块                                            # noqa: E402

过 = 0
挂 = 0
调用记录 = []                                                      # [(函数名, 参数…)]


def 记(名, *参, **键):
    调用记录.append((名, 参, 键))


def 打(标题, 对, 细节=""):
    global 过, 挂
    if 对:
        过 += 1
        print("✓ %s%s" % (标题, ("  " + 细节) if 细节 else ""))
    else:
        挂 += 1
        print("✗ %s%s" % (标题, ("  " + 细节) if 细节 else ""))


# ---------------------------------------------------------------- 假网络
def _假拼cookie(登录态, 超时=10):
    有 = dict(登录态 or {})
    有.setdefault("bili_jct", "CSRF")
    return "; ".join("%s=%s" % (k, v) for k, v in 有.items()), 有


def _假请求(url, cookie="", 数据=None, 表单=False, 超时=15, 头=None):
    记("请求", url, 数据)
    return {"code": 0, "data": {}, "message": "假"}


签名.拼cookie = _假拼cookie
签名.请求 = _假请求
签名.混音键 = lambda *a, **k: "KEY"
签名.签名 = lambda 参数, cookie="", 超时=15: dict(
    {k: str(v) for k, v in (参数 or {}).items()}, wts="1", w_rid="RID")
签名.签名串 = lambda 参数, cookie="", 超时=15: "wts=1&w_rid=RID"
签名.上传 = lambda url, cookie="", 字段=None, 文件名="", 文件字节=b"", 超时=120: (
    记("上传", url, 字段, 文件名, 文件字节) or {"code": 0, "data": {"image_url": "U"}})

# 视频.py 也全换假的（真实现走 api.bilibili.com，离线不许发）
视频.详情 = lambda cookie, 对象: (记("视频详情", 对象) or {
    "aid": "170001", "bvid": "BV1xx411c7mD", "标题": "测试视频", "UP": "某人",
    "UPuid": "123", "封面": "https://i0.hdslb.com/cover.jpg", "时长": 61})
视频.我的互动 = lambda cookie, 对象: (记("我的互动", 对象) or {"已点赞": False, "已投币": 0})
视频.点赞 = lambda cookie, 对象, 开=True, csrf="": (记("点赞", 对象, 开) or {})
视频.投币 = lambda cookie, 对象, 枚数=1, 同时点赞=False, csrf="": (记("投币", 对象, 枚数) or {})
视频.一键三连 = lambda cookie, 对象, csrf="": (记("三连", 对象) or {})
视频.收藏 = lambda cookie, 对象, 收藏夹="", 取消=False, csrf="": (记("收藏", 对象, 取消) or {})
视频.分享 = lambda cookie, 对象, csrf="": (记("分享", 对象) or {})
视频.评论 = lambda cookie, 对象, 文本, 根="", 父="", csrf="": (记("评论", 对象, 文本) or {"rpid": "9"})
视频.删评论 = lambda cookie, 对象, 号, csrf="": (记("删评论", 对象, 号) or {})
视频.推荐 = lambda cookie, 数量=6, 页=1: (记("推荐", 数量, 页) or [{"bvid": "BVa", "标题": "推"}])
视频.热门 = lambda cookie, 数量=10, 分区=0: (记("热门", 数量, 分区) or [{"bvid": "BVb", "标题": "热"}])
视频.搜索 = lambda cookie, 词, 数量=10, 页=1: (记("搜索", 词, 数量) or [{"bvid": "BVc"}])
视频.我的收藏夹 = lambda cookie, 自己uid: (记("收藏夹", 自己uid) or [{"id": "4362679993", "名字": "默认收藏夹"}])
视频.视频卡 = lambda cookie, 对象: (记("视频卡", 对象) or (
    7, '{"id": "170001", "source": 5, "title": "测试视频"}'))

# 私信 里的真函数要先存下来 —— 下面为了跑分派会把它们换成假的
真写 = 视频._写
真 = {名: getattr(私信, 名) for 名 in
      ("未读数", "用户详情", "会话设置", "置顶会话", "删除会话", "上传图片",
       "发图片", "发内容", "撤回", "关注列表", "取图字节")}

私信.发消息 = lambda *a, **k: (记("发消息", *a, **k) or ("9001", {}))
私信.发图片 = lambda *a, **k: (记("发图片", *a, **k) or ("9002", {}))
私信.上传图片 = lambda *a, **k: (记("上传图片", *a, **k)
                             or {"image_url": "https://i0.hdslb.com/x.png",
                                 "image_width": 10, "image_height": 20, "img_size": 30})
私信.取图字节 = lambda *a, **k: (记("取图字节", *a, **k) or (b"PNG", "im.png", "png"))
私信.撤回 = lambda *a, **k: (记("撤回", *a, **k) or True)
私信.未读数 = lambda *a, **k: (记("未读数", *a, **k)
                           or {"follow_unread": 3, "unfollow_unread": 2, "总未读": 5})
私信.用户详情 = lambda *a, **k: (记("用户详情", *a, **k)
                            or [{"用户": "123", "昵称": "某人", "头像": "h", "签名": "s",
                                 "会员": "大会员", "认证": "UP主"}])
私信.关注列表 = lambda *a, **k: (记("关注列表", *a, **k)
                            or [{"user_id": 1, "nickname": "甲", "remark": ""}])
私信.互关列表 = lambda *a, **k: (记("互关列表", *a, **k)
                            or [{"user_id": 2, "nickname": "乙", "remark": ""}])
私信.会话设置 = lambda *a, **k: (记("会话设置", *a, **k) or {"关注": 6, "推送": 1, "能改推送": True})
私信.置顶会话 = lambda *a, **k: (记("置顶会话", *a, **k) or True)
私信.删除会话 = lambda *a, **k: (记("删除会话", *a, **k) or True)
私信.设免打扰 = lambda *a, **k: (记("设免打扰", *a, **k) or True)
私信.设推送 = lambda *a, **k: (记("设推送", *a, **k) or True)
私信.标已读 = lambda *a, **k: (记("标已读", *a, **k) or {})
私信.会话列表 = lambda cookie, session_type=1, 超时=15: (记("会话列表", session_type) or (
    [{"talker_id": 555, "session_type": 2, "group_name": "喵呜的粉丝群", "member_count": 7}]
    if session_type == 2 else
    [{"talker_id": 777, "session_type": 1, "unread_count": 2}]))
私信.会话消息 = lambda cookie, talker, session_type=1, size=20, 超时=15: (
    记("会话消息", talker, session_type, size) or
    ([{"sender_uid": 777, "receiver_type": 1, "receiver_id": 999, "msg_type": 1,
       "content": "{\"content\": \"喂\"}", "msg_seqno": 101, "timestamp": 1700000000,
       "msg_key": "K-101"},
      {"sender_uid": 999, "receiver_type": 1, "receiver_id": 777, "msg_type": 1,
       "content": "{\"content\": \"自己回的一句\"}", "msg_seqno": 102, "timestamp": 1700000001,
       "msg_key": "K-102"},
      {"sender_uid": 777, "receiver_type": 1, "receiver_id": 999, "msg_type": 1,
       "content": "{\"content\": \"还在吗\"}", "msg_seqno": 103, "timestamp": 1700000002,
       "msg_key": "K-103"}], {}))


def _本地图():
    路 = os.path.join(tempfile.mkdtemp(prefix="bili-图-"), "a.png")
    with open(路, "wb") as f:
        f.write(b"LOCAL")
    return 真["取图字节"](路)[0]


def 建端():
    目录 = tempfile.mkdtemp(prefix="bili-自测-")
    配置 = {"uin": "999", "投递": "off", "端口": 0, "token": "",
            "cookie": {"SESSDATA": "x", "bili_jct": "CSRF"}}
    端 = 端模块.协议端(目录, 配置)
    端.自己 = {"uin": "999", "昵称": "喵呜"}
    return 端


def 跑(端, 动作, 参数=None):
    """照 动作服务 的规矩兜错：NotImplementedError → 1404，其余 → 1500。"""
    try:
        return 端.处理动作(动作, 参数 or {})
    except NotImplementedError as e:
        return {"status": "failed", "retcode": 1404, "message": str(e)}
    except Exception as e:                                         # noqa: BLE001
        return {"status": "failed", "retcode": 1500,
                "message": "%s: %s" % (type(e).__name__, e)}


def 找(名):
    """最近一次「名」的调用记录。"""
    for x in reversed(调用记录):
        if x[0] == 名:
            return x
    return None


# ---------------------------------------------------------------- 跑
def main():
    端 = 建端()

    # —— 基础 ——
    r = 跑(端, "get_status", {})
    打("get_status", r["status"] == "ok" and r["data"]["app_name"] == "qqhook-bili")
    r = 跑(端, "get_csrf_token", {})
    打("get_csrf_token 给的是 bili_jct", r["data"]["token"] == "CSRF")
    r = 跑(端, "can_send_image", {})
    打("can_send_image = True（图现在能发了）", r["data"]["yes"] is True)
    r = 跑(端, "can_send_record", {})
    打("can_send_record = False（语音如实不做）", r["data"]["yes"] is False)

    # —— 发送：文本 + 图 + 文本 要拆成三条 ——
    调用记录.clear()
    r = 跑(端, "send_private_msg", {"user_id": 777, "message": [
        {"type": "text", "data": {"text": "看图"}},
        {"type": "image", "data": {"file": "https://example.com/a.png"}},
        {"type": "text", "data": {"text": "怎么样"}}]})
    打("发「文字+图+文字」拆成 3 条",
       len(r["data"]["message_ids"]) == 3
       and len([x for x in 调用记录 if x[0] == "发消息"]) == 2
       and len([x for x in 调用记录 if x[0] == "发图片"]) == 1,
       "message_ids=%s" % r["data"]["message_ids"])
    打("图先过 bfs 上传再发",
       找("上传图片") is not None and 找("发图片") is not None)
    打("发出去的 msg_key 记进了索引（撤回要用）",
       "9001" in 端._索引 and 端._索引["9001"]["自己的"] is True)

    调用记录.clear()
    r = 跑(端, "send_group_msg", {"group_id": 555, "message": "群里说句话"})
    打("send_group_msg 走 receiver_type=2",
       找("发消息") is not None and 找("发消息")[2].get("对方是群") is True,
       "message_id=%s" % r["data"]["message_id"])

    r = 跑(端, "send_private_msg", {"user_id": 777, "message": []})
    打("空消息要报错，别发空包", isinstance(r, dict) and r["retcode"] == 1500)

    # —— 索引：get_msg ——
    r = 跑(端, "get_msg", {"message_id": "9001"})
    打("get_msg 能按 msg_key 找回自己发的那条",
       r["status"] == "ok" and r["data"]["message_id"] == "9001")
    r = 跑(端, "get_msg", {"message_id": "根本没有"})
    打("get_msg 查不到要报错", r["retcode"] == 1500 and "找不到消息" in r["message"])

    # —— 撤回：只认自己的 ——
    调用记录.clear()
    r = 跑(端, "delete_msg", {"message_id": "9001"})
    打("delete_msg 撤回自己发的 → 调了 私信.撤回",
       找("撤回") is not None and r["status"] == "ok")
    # 别人的消息：先塞一条进索引
    端._索引["K-101"] = {"talker": "777", "session_type": 1, "seqno": 101,
                        "time": 0, "自己的": False, "事件": {}}
    r = 跑(端, "delete_msg", {"message_id": "K-101"})
    打("别人的消息不许撤回（B 站只让撤自己的）",
       r["retcode"] == 1404 and "只能撤回自己" in r["message"])

    # —— 历史 ——
    r = 跑(端, "get_friend_msg_history", {"user_id": 777, "count": 20})
    打("get_friend_msg_history 时间正序、含自己发的那条",
       len(r["data"]) == 3 and r["data"][0]["message_id"] == "K-101"
       and r["data"][1]["user_id"] == 999, "条=%d" % len(r["data"]))

    # —— 人 ——
    r = 跑(端, "get_stranger_info", {"user_id": 123})
    打("get_stranger_info 带签名/会员/认证",
       r["data"]["nickname"] == "某人" and r["data"]["签名"] == "s")
    调用记录.clear()
    r = 跑(端, "get_friend_list", {"互关": True, "页数": 2})
    打("get_friend_list 要互关时走 关注列表(只要互关=True)",
       找("关注列表") is not None and 找("关注列表")[1][4] is True)
    打("get_friend_list 带 note 说清「不是好友」", "好友" in r["note"])

    # —— 群 ——
    r = 跑(端, "get_group_list", {})
    打("get_group_list 用 session_type=2 的会话",
       len(r["data"]) == 1 and r["data"][0]["group_id"] == 555)
    r = 跑(端, "get_group_info", {"group_id": 555})
    打("get_group_info 能挑出那一个群", r["data"]["group_name"] == "喵呜的粉丝群")
    r = 跑(端, "get_group_member_list", {"group_id": 555})
    打("群成员表如实不做（网页端没这张表）", r["retcode"] == 1404)

    # —— 未读 / 已读 ——
    r = 跑(端, "get_unread_count", {})
    打("get_unread_count 把关注/陌生人两桶加成一个 total",
       r["data"]["total"] == 5 and r["data"]["follow_unread"] == 3)
    调用记录.clear()
    r = 跑(端, "mark_msg_as_read", {"user_id": 777})
    打("mark_msg_as_read 不给 message_id 也能标整个会话",
       找("标已读") is not None and r["status"] == "ok")

    # —— 会话本身 ——
    for 动作, 期望 in (("bili_session_ss", "会话设置"), ("bili_set_top", "置顶会话"),
                     ("bili_remove_session", "删除会话"), ("bili_set_dnd", "设免打扰"),
                     ("bili_set_push", "设推送"), ("bili_mutual_followings", "互关列表")):
        调用记录.clear()
        r = 跑(端, 动作, {"user_id": 123})
        打("%s → %s" % (动作, 期望), 找(期望) is not None and r["status"] == "ok")

    # —— 发送里的「文」段小工具 ——
    打("拆发送：相邻文本并成一条",
       [x[0] for x in 私信.拆发送([{"type": "text", "data": {"text": "a"}},
                             {"type": "text", "data": {"text": "b"}},
                             {"type": "image", "data": {"file": "u"}}])] == ["文", "图"])

    # —— msg_type 枚举（这张表错一次，机器人就会收到怪消息）——
    样例 = [({2: {"url": "u", "width": 1, "height": 2}}, "image", "[图片]"),
            ({6: {"url": "u"}}, "image", "[表情]"),
            ({3: {"duration": 4}}, "text", "[语音4秒]"),
            ({11: {"title": "视频标题", "jump_url": "j"}}, "text", None),
            ({5: "999"}, None, None),
            ({8: {}}, None, None),
            ({10: {"title": "系统"}}, None, None)]
    for i, (表, 型, _) in enumerate(样例):
        (型号, 内容), = 表.items()
        段们, 文 = 私信.转段({"msg_type": 型号, "content": 内容})
        if 型 is None:
            打("msg_type=%s 不投递" % 型号, 段们 == [] and 文 == "")
        else:
            打("msg_type=%s → %s" % (型号, 型), bool(段们) and 段们[0]["type"] == 型,
               (文 or "")[:20])

    # —— 轮询：只投新消息、自己发的不投 ——
    端._游标 = {"777": 101}
    端._种子 = True
    投的 = []
    端.投递事件 = lambda 事件: 投的.append(事件)
    n = 端.扫一轮(1)
    打("扫一轮：只投 seqno>游标 的，且跳过自己发的",
       n == 1 and 投的[0]["raw_message"] == "还在吗", "n=%d" % n)
    打("被投出去的消息进了索引", "K-103" in 端._索引)

    # —— 索引要能落盘、下次起来还在 ——
    端._存索引()
    打("消息索引落盘", os.path.exists(端._索引路径)
       and "9002" in open(端._索引路径, encoding="utf-8").read())

    # ---------------------------------------------------------------- 视频那一组
    r = 跑(端, "bili_video_info", {"bvid": "BV1xx411c7mD"})
    打("bili_video_info 带「我做过什么」", r["data"]["标题"] == "测试视频"
       and r["data"]["我的"]["已点赞"] is False)
    打("bili_video_info 用详情里的 aid 再问互动（不多打一次 view）",
       找("我的互动")[1][0] == "170001")

    跑(端, "bili_like", {"视频": "BV1xx411c7mD"})
    打("bili_like 默认点赞", 找("点赞")[1][1] is True)
    跑(端, "bili_like", {"视频": "BV1xx411c7mD", "开": False})
    打("bili_like 能给「取消赞」", 找("点赞")[1][1] is False)

    跑(端, "bili_coin", {"视频": "BV1xx411c7mD", "枚数": 2})
    打("bili_coin 传了 2 枚", 找("投币")[1][1] == 2)
    跑(端, "bili_coin", {"视频": "BV1xx411c7mD", "枚数": 9})
    打("bili_coin 最多只给 2 枚（B 站上限）", 找("投币")[1][1] == 2)

    跑(端, "bili_triple", {"视频": "BV1xx411c7mD"})
    打("bili_triple 打到一键三连", 找("三连") is not None)
    跑(端, "bili_fav", {"视频": "BV1xx411c7mD"})
    打("bili_fav 收藏", 找("收藏")[1][1] is False)
    跑(端, "bili_fav", {"视频": "BV1xx411c7mD", "取消": True})
    打("bili_fav 能取消收藏", 找("收藏")[1][1] is True)

    跑(端, "bili_comment", {"视频": "BV1xx411c7mD", "文本": "好看"})
    打("bili_comment 把文本传下去", 找("评论")[1][1] == "好看")

    跑(端, "bili_comment_del", {"视频": "BV1xx411c7mD", "rpid": "9"})
    打("bili_comment_del 能把刚发的评论删掉（评论可回收）",
       找("删评论") is not None and 找("删评论")[1][1] == "9")
    打("bili_comment_del 缺 rpid 要报错",
       跑(端, "bili_comment_del", {"视频": "BV"})["retcode"] == 1500)

    r = 跑(端, "bili_recommend", {"数量": 5})
    打("bili_recommend 默认一页推 5 条", 找("推荐")[1][0] == 5 and r["status"] == "ok")
    r = 跑(端, "bili_popular", {"数量": 3, "分区": 4})
    打("bili_popular 能指分区", 找("热门")[1][1] == 4)
    r = 跑(端, "bili_search", {"关键词": "爱情公寓"})
    打("bili_search 打了关键词", 找("搜索")[1][0] == "爱情公寓")
    r = 跑(端, "bili_search", {"关键词": "  "})
    打("bili_search 空关键词要报错", r["retcode"] == 1500)
    r = 跑(端, "bili_fav_list", {})
    打("bili_fav_list 列出收藏夹", r["data"][0]["名字"] == "默认收藏夹")

    # 分享视频到私信：这是「让她把视频发给我」的那件事。
    # 2026-11-23 起分工变了：**有 access_token 走 App 通道发真卡**（gRPC），
    # 没有才退「封面图 + 文案」；而且**不再往 web 撞卡片**了 ——
    # web 的 send_msg 对 msg_type=7 一律 -400，每撞一次记一次风控失败，白挨。
    端._app凭据 = {}                                   # 这个号还没扫过平板码
    调用记录.clear()
    r = 跑(端, "bili_send_video", {"user_id": 343650474, "视频": "BV1xx411c7mD"})
    打("没有 access_token 时直接退成「封面图 + 文案」", r["data"]["方式"] == "封面图+文案",
       "方式=%s" % r["data"]["方式"])
    打("退路不再往 web 撞卡片（一次 msg_type=7 都没有）",
       not [x for x in 调用记录 if x[0] == "请求" and isinstance(x[1][1], dict)
            and x[1][1].get("msg[msg_type]") not in (None, "1", "2", "5")])
    发过 = [x for x in 调用记录 if x[0] in ("发图片", "发消息")]
    打("退路两条都发了（图 + 文案）", len(发过) == 2, "发了 %d 条" % len(发过))
    文案 = [x for x in 调用记录 if x[0] == "发消息"][0][1][3]
    打("文案里有标题、UP 和链接",
       "测试视频" in 文案 and "https://www.bilibili.com/video/" in 文案, 文案[:60])

    # —— 有 token：走 gRPC 真卡 ——
    真发卡 = App私信.发卡片
    真续 = 端._续app凭据
    端._app凭据 = {"access_token": "TOK", "refresh_token": "REF"}
    App私信.发卡片 = lambda *a, **k: (记("app发卡", *a, **k) or ("K-卡", {}))
    调用记录.clear()
    r = 跑(端, "bili_send_video", {"user_id": 343650474, "视频": "BV1xx411c7mD"})
    打("有 access_token 时走 App 通道，方式=卡片", r["data"]["方式"] == "卡片",
       "方式=%s" % r["data"]["方式"])
    打("走 App 时不碰 web 的 send_msg", not [x for x in 调用记录 if x[0] == "发内容"])
    卡 = 找("app发卡")
    打("塞进 content 的是 source:5 那张卡（不是文本）",
       卡 is not None and 卡[1][3].get("source") == 5 and 卡[1][3].get("id") == "170001")
    打("App 通道拿到的 msg_key 也进索引（撤回要用）", "K-卡" in 端._索引)

    # token 过期（grpc-status 16）要自己续一次再发，不能直接退封面图
    次 = {"n": 0}

    def _先挂后续(*a, **k):
        次["n"] += 1
        if 次["n"] == 1:
            raise RuntimeError("App私信 grpc-status=16 UNAUTHENTICATED")
        return "K-续", {}

    App私信.发卡片 = _先挂后续
    续过 = {"n": 0}
    端._续app凭据 = lambda: (续过.__setitem__("n", 续过["n"] + 1) or {"access_token": "NEW"})
    调用记录.clear()
    r = 跑(端, "bili_send_video", {"user_id": 343650474, "视频": "BV1xx411c7mD"})
    打("token 过期自动续一次再发", 续过["n"] == 1 and r["data"]["方式"] == "卡片",
       "续了 %d 次，方式=%s" % (续过["n"], r["data"]["方式"]))

    # 非鉴权类错误（grpc-status 13）不该去续 token —— 续了也是白续
    def _参数错(*a, **k):
        raise RuntimeError("App私信 grpc-status=13 参数错")

    App私信.发卡片 = _参数错
    续过["n"] = 0
    r = 跑(端, "bili_send_video", {"user_id": 343650474, "视频": "BV1xx411c7mD"})
    打("非鉴权类错误不续 token，直接退封面图",
       续过["n"] == 0 and r["data"]["方式"] == "封面图+文案",
       "续了 %d 次" % 续过["n"])
    App私信.发卡片 = 真发卡
    端._续app凭据 = 真续
    端._app凭据 = {}
    打("bili_send_video 缺参数要报错",
       跑(端, "bili_send_video", {"视频": "BV"})["retcode"] == 1500)

    # ---------------------------------------------------------------- App 通道（离线只验字节）
    # 平板扫码的签名：期望值是照 PiliPlus `app_sign.dart` 的规则在外面算死的常量，
    # 这里不调 平板登录.签名 去对（那等于自己验自己），而是自己照规则重算一遍。
    p = {"local_id": "0", "platform": "android", "mobi_app": "android_hd",
         "appkey": 平板登录.APPKEY, "ts": "1763800000"}
    q = 平板登录._排序串(p)
    打("平板扫码的查询串：按 key 排序、值走 quote",
       q == ("appkey=dfca71928277209b&local_id=0&mobi_app=android_hd"
             "&platform=android&ts=1763800000"), q)
    打("appkey/appsec 是 android_hd 那一对",
       平板登录.APPKEY == "dfca71928277209b"
       and 平板登录.APPSEC == "b5475a8825547a4fc26c7d518eaaa02e")
    打("别再用会拒号的云视听 TV 那对",
       平板登录.APPKEY != "4409e2ce8ffd12b8")

    m = (App私信._整数(1, 343650474) + App私信._整数(2, 1)
         + App私信._整数(3, 200000001) + App私信._整数(4, 1763800000123)
         + App私信._整数(5, 7) + App私信._串(6, '{"id":"170001","source":5}')
         + App私信._整数(8, 1763800000) + App私信._整数(12, 0) + App私信._整数(16, 1))
    打("protobuf 编出来的 Msg 跟官方库逐字节一致（期望值固化）",
       m.hex() == ("08aae1eea301100118899d80cbec8cd40620fbccb0d5aa33280732"
                   "1a7b226964223a22313730303031222c22736f75726365223a357d"
                   "40c0e785c906800101"), m.hex()[:32])
    打("varint 负数按 64 位补码写满 10 字节",
       App私信._变长(-1).hex() == "f" * 18 + "01")
    打("字段值为 0 时整个字段不写（protobuf 省略规则）",
       App私信._整数(12, 0) == b"" and App私信._串(6, "") == b"")
    打("gRPC 帧头是 1 字节标志 + **大端** 32 位长度",
       (b"\x00" + struct.pack(">I", len(m))).hex()[:8] == "00000000"
       and struct.unpack(">I", (b"\x00" + struct.pack(">I", len(m)))[1:5])[0] == len(m))
    解 = App私信._解包(b"\x08\x01\x1a\x03abc")
    打("回包解析：msg_key 与 msg_content 都取得出",
       App私信._数字(解, 1) == 1 and App私信._文本(解, 3) == "abc")
    # 轮询码的中间态：86039 实测出现过（没扫过的码），必须当「还没成」而不是失败
    真查码请求 = 平板登录._请求
    for 码, 期望 in ((86039, "待扫"), (86101, "待扫"), (86090, "已扫未确认"),
                   (86038, "已失效"), (99001, "待扫")):
        平板登录._请求 = lambda *a, **k: {"code": 码, "message": "随便"}
        try:
            态 = 平板登录.查码("K")["状态"]
        except Exception as e:                              # noqa: BLE001
            raise AssertionError("码 %s 不该抛：%s" % (码, e))
        打("poll 码 %s 当「%s」" % (码, 期望), 态 == 期望, "实际=%s" % 态)
    平板登录._请求 = 真查码请求

    # ---------------------------------------------------------------- 接口拼法（真函数 + 假网络）
    # 这一段验的是「URL / 表单长什么样」，因为参数抄错时 B 站只会回一句 -352，很难看出来。
    调用记录.clear()
    真["未读数"]("cookie")
    打("single_unread 的 URL 对",
       找("请求") is not None and "session_svr/v1/session_svr/single_unread" in 找("请求")[1][0],
       (找("请求") or ("", (("", None),)))[1][0][:80])

    调用记录.clear()
    真["用户详情"]("cookie", [1, 2])
    打("im/user_infos 把 uid 逗号连起来",
       "/x/im/user_infos" in 找("请求")[1][0] and "uids=1%2C2" in 找("请求")[1][0],
       (找("请求") or ("", (("", None),)))[1][0][:80])

    调用记录.clear()
    真["置顶会话"]("cookie", 555, True)
    打("set_top 是 POST 表单 + 带 w_rid", 找("请求")[1][1]
       and 找("请求")[1][1].get("w_rid") == "RID" and str(找("请求")[1][1].get("op_type")) == "1")

    调用记录.clear()
    真["会话设置"]("cookie", 555)
    打("get_session_ss 的 URL 对",
       "link_setting/v1/link_setting/get_session_ss" in 找("请求")[1][0])

    调用记录.clear()
    真["上传图片"]("cookie", b"PNG", "im.png", "CSRF")
    打("upload_bfs 走 file_up + biz=im + csrf",
       找("上传") is not None and 找("上传")[1][1].get("biz") == "im"
       and 找("上传")[1][1].get("csrf") == "CSRF" and 找("上传")[1][2] == "im.png")

    调用记录.clear()
    真["撤回"]("cookie", 999, 777, "K-1")
    体 = 找("请求")[1][1] or {}
    打("撤回：msg_type=5 且 content 就是 msg_key",
       体.get("msg[msg_type]") == "5" and 体.get("msg[content]") == "K-1",
       "msg[content]=%r" % 体.get("msg[content]"))

    调用记录.clear()
    真["发图片"]("cookie", 999, 777, {"image_url": "https://i0.hdslb.com/a.png",
                                   "image_width": 3, "image_height": 4, "img_size": 5})
    体 = 找("请求")[1][1] or {}
    打("发图：msg_type=2，content 里有 url/宽/高",
       体.get("msg[msg_type]") == "2" and "i0.hdslb.com" in (体.get("msg[content]") or ""))

    调用记录.clear()
    真["关注列表"]("cookie", 999, 1, 50, True)
    打("关注列表走 x/relation/followings（只读、不用签名）",
       "x/relation/followings" in 找("请求")[1][0])

    # 各种图源都要认（data: / http / 本地文件）
    打("图源认 data:base64",
       真["取图字节"]("data:image/png;base64," + "iVBORw0KGgo=")[0][:4] == b"\x89PNG")
    打("图源认本地文件", _本地图() == b"LOCAL")

    # 外链图**不能**带 cookie：图源可能是任意人给的外链，SESSDATA 送出去等于送号
    签名.取字节 = lambda url, cookie="", 超时=60, 头=None: (
        记("取字节", url, cookie) or (b"REMOTE", "image/png"))
    调用记录.clear()
    真["取图字节"]("https://evil.example.com/a.png", "SESSDATA=x")
    打("外链图不带 cookie", 找("取字节")[1][1] == "")
    调用记录.clear()
    真["取图字节"]("https://i0.hdslb.com/bfs/a.png", "SESSDATA=x")
    打("B 站域名才带 cookie", 找("取字节")[1][1] == "SESSDATA=x")

    # 昵称回写：QQ 那边是注入侧顺手写的，B 站没有注进程 —— 昵称只能协议端自己写回，
    # 不然面板账号页永远只有一串 uid（用户 2026-11-23 07:1x 问的就是这个）。
    目 = tempfile.mkdtemp(prefix="bili-昵称-")
    单 = os.path.join(目, "账号信息.yaml")
    with open(单, "w", encoding="utf-8") as f:
        f.write("# 注释要留着\n标签: '999'\nuin: '999'\n昵称: ''\n端口: 4000\n"
                "cookie:\n  SESSDATA: 'x'\n")
    os.chmod(单, 0o600)
    端2 = 端模块.协议端(目, {"uin": "999", "投递": "off", "端口": 0, "token": "",
                            "cookie": {"SESSDATA": "x"}})
    端2._回写昵称("漓凪Rinagi")
    文 = open(单, encoding="utf-8").read()
    打("昵称写回：把 昵称: '' 换成真的", "昵称: '漓凪Rinagi'" in 文)
    打("昵称写回：注释和 cookie 段原样留着（不整体重写）",
       "# 注释要留着" in 文 and "cookie:" in 文 and "SESSDATA: 'x'" in 文)
    打("昵称写回：文件还是 600", (os.stat(单).st_mode & 0o777) == 0o600)
    前 = os.stat(单).st_mtime_ns
    端2._回写昵称("漓凪Rinagi")
    打("昵称写回：一样就不碰盘", os.stat(单).st_mtime_ns == 前)
    端2._回写昵称("")
    打("昵称写回：空昵称不动它", open(单, encoding="utf-8").read() == 文)
    端2._回写昵称("a'b")
    打("昵称写回：单引号转成两个（不然 yaml 会断）",
       "昵称: 'a''b'" in open(单, encoding="utf-8").read())

    # —— 真播放（DASH）与弹幕：只验「搬数据 / 解压解析」，一个包都不发 ——
    真详情 = 视频.详情
    真请求 = 签名.请求
    真取字节 = 签名.取字节
    视频.详情 = lambda cookie, 对象: {"aid": "170001", "bvid": "BV1atse6EEfx",
                                    "cid": "43750131546", "标题": "t"}
    签名.请求 = lambda url, cookie="", **k: (
        {"code": 0, "data": {
            "timelength": 1265000,
            "dash": {"video": [
                {"id": 80, "codecs": "avc1.640033", "width": 1920, "height": 1080,
                 "frameRate": "30.000", "bandwidth": 1697681, "baseUrl": "https://v/1080"},
                {"id": 32, "codecs": "avc1.64001f", "width": 852, "height": 480,
                 "frameRate": "30.000", "bandwidth": 400000, "baseUrl": "https://v/480"}],
                "audio": [{"id": 30280, "codecs": "mp4a.40.2", "bandwidth": 179454,
                           "baseUrl": "https://a/30280"}]},
            "support_formats": [{"quality": 80, "new_description": "1080P 高清"}]}}
        if "playurl" in url else {"code": 0, "data": {}})
    播 = 视频.播放地址("cookie", "BV1atse6EEfx")
    打("真播放：视频流按清晰度搬出来", [v["清晰度"] for v in 播["视频流"]] == [80, 32])
    打("真播放：音频流单独一列", bool(播["音频流"]) and 播["音频流"][0]["码率"] == 179454)
    打("真播放：最高实际清晰度取最大的", 播["最高实际清晰度"] == 80)
    打("真播放：时长按秒给（毫秒 / 1000）", 播["时长"] == 1265)
    打("真播放：明说只给地址、不替人下", "不替你下" in 播["说明"])

    # 弹幕：deflate 压过的 XML，而且**回包不按时间排** —— 要自己排完再截断
    import zlib
    xml = ('<?xml version="1.0"?><i>'
           '<d p="62.43,1,25,16777215,1,0,aaa,1">第三条</d>'
           '<d p="29.42,1,25,16777215,1,0,bbb,2">第二条</d>'
           '<d p="5.00,1,25,16777215,1,0,ccc,3">第一条</d></i>').encode()
    签名.取字节 = lambda *a, **k: (zlib.compress(xml, 6), "text/xml")
    弹 = 视频.弹幕("cookie", "BV1atse6EEfx", 1, 2)
    打("弹幕：解压后按时间排好、再截断",
       [x["文本"] for x in 弹["弹幕"]] == ["第一条", "第二条"] and 弹["条数"] == 2)
    打("弹幕：发送者取 p 的第 7 段", 弹["弹幕"][0]["发送者"] == "ccc")
    压 = zlib.compressobj(6, zlib.DEFLATED, -15)
    裸 = 压.compress(xml) + 压.flush()
    签名.取字节 = lambda *a, **k: (裸, "text/xml")
    打("弹幕：裸 deflate 也认（CDN 两种都给过）",
       视频.弹幕("cookie", "BV1atse6EEfx", 1, 1)["条数"] == 1)
    签名.取字节 = 真取字节
    签名.请求 = 真请求
    视频.详情 = 真详情

    # 发弹幕：参数里**必须**同时有 aid 和 bvid（实测少一个就 -400「请求错误」，
    # 而且看代码完全看不出少什么）—— 这条判据就是防止哪天被"精简"掉
    真发弹幕 = 视频.发弹幕
    视频.详情 = lambda cookie, 对象: {"aid": "170001", "bvid": "BV1atse6EEfx",
                                    "cid": "43750131546", "标题": "t"}
    调用记录.clear()

    def 假发弹幕(接口, url, cookie="", 数据=None, 超时=15):
        记("发弹幕", url, dict(数据 or {}))
        return {"dmid": "2250652716613676544",
                "cid": str((数据 or {}).get("oid") or "")}

    视频._写 = 假发弹幕
    视 = 视频.发弹幕("cookie", "BV1atse6EEfx", "测试", 秒=3, csrf="CSRF")
    参数 = (找("发弹幕")[1][1] if 找("发弹幕") else {})
    打("发弹幕：aid 和 bvid 都在参数里（少一个就 -400）",
       bool(参数.get("aid")) and 参数.get("bvid") == "BV1atse6EEfx")
    打("发弹幕：秒 → 毫秒", 参数.get("progress") == 3000)
    打("发弹幕：csrf 两处都带（csrf / csrf_token）",
       参数.get("csrf") == "CSRF" and 参数.get("csrf_token") == "CSRF")
    打("发弹幕：dmid 取回来了（撤回要用）", 视.get("dmid") == "2250652716613676544")
    try:
        真发弹幕("cookie", "BV1atse6EEfx", "字" * 101, 0, 1, 1, 25, 1, "CSRF")
        太长被拒 = False
    except ValueError:
        太长被拒 = True
    打("发弹幕：超 100 字直接拒（B 站的限制，别等它回错）", 太长被拒)
    调用记录.clear()
    视频.撤弹幕("cookie", "43750131546", "2250652716613676544", "CSRF")
    最近 = 找("发弹幕")
    撤参 = (最近[1][1] if 最近 and len(最近[1]) > 1 else {}) or {}
    打("撤弹幕：走 x/dm/recall 且带 dmid/cid",
       bool(最近) and "dm/recall" in 最近[1][0]
       and 撤参.get("dmid") == "2250652716613676544" and 撤参.get("cid") == "43750131546")
    视频._写 = 真写

    # 分派：两个新动作要把参数翻译对（发弹幕是公开动作，参数错了就是发错地方）
    真发2 = 视频.发弹幕
    真撤2 = 视频.撤弹幕
    视频.发弹幕 = lambda cookie, 对象, 文本, 秒, 模式, 颜色, 字号, 分P, csrf: (
        记("发弹幕", 对象, 文本, 秒, 模式, 颜色, 字号, 分P, csrf)
        or {"dmid": "D1", "cid": "C1"})
    视频.撤弹幕 = lambda cookie, cid, dmid, csrf: (记("撤弹幕", cid, dmid, csrf) or True)
    r = 跑(端, "bili_send_danmaku", {"视频": "BV1atse6EEfx", "文本": "hi", "秒": 2.5,
                                     "模式": 5, "颜色": 255, "字号": 18})
    参 = (找("发弹幕") or (None, ()))[1]
    打("bili_send_danmaku 把 秒/模式/颜色/字号 传下去",
       r.get("status") == "ok" and 参[2:6] == (2.5, 5, 255, 18))
    跑(端, "bili_recall_danmaku", {"cid": "C1", "dmid": "D1"})
    打("bili_recall_danmaku 认 cid + dmid",
       (找("撤弹幕") or (None, ()))[1][:2] == ("C1", "D1"))
    视频.发弹幕 = 真发2
    视频.撤弹幕 = 真撤2

    # 发动态：**错一次就全是 -400** 的三件事，逐条钉住
    #   ① dyn_req 是 JSON body 里的嵌套对象（不是表单里的一段 JSON 字符串）
    #   ② platform/csrf/x-bili-*-req-json 走 query
    #   ③ upload_id = <mid>_<秒>_<四位随机>
    真请求2 = 签名.请求
    调用记录.clear()

    def 假动态请求(url, cookie="", 数据=None, 表单=False, 超时=15, 头=None):
        记("动态请求", url, 数据, 表单, 头)
        if "create/dyn" in url:
            return {"code": 0, "data": {"dyn_id": 1, "dyn_id_str": "1273680076464979969",
                                        "dyn_type": 2, "dyn_rid": 416463988}}
        return {"code": 0, "data": {}}

    签名.请求 = 假动态请求
    动 = 视频.发动态("cookie", "今天天气不错", "CSRF", "343650474")
    网, 体, 表单, 头 = 找("动态请求")[1]
    打("发动态：走 JSON body（不是表单）", 表单 is False)
    打("发动态：dyn_req 是嵌套对象，raw_text/type/biz_id 齐",
       isinstance(体.get("dyn_req"), dict)
       and 体["dyn_req"]["content"]["contents"][0] ==
       {"raw_text": "今天天气不错", "type": 1, "biz_id": ""})
    打("发动态：platform / csrf / device-json 在 query 上",
       "platform=web" in 网 and "csrf=CSRF" in 网
       and "x-bili-device-req-json" in 网 and "x-bili-web-req-json" in 网)
    打("发动态：upload_id 是 mid_秒_四位随机",
       __import__("re").match(r"^343650474_\d{10}_\d{4}$", 体["dyn_req"]["upload_id"]) is not None)
    打("发动态：scene=1（纯文字）、Referer 指 t.bilibili.com",
       体["dyn_req"]["scene"] == 1 and "t.bilibili.com" in (头 or {}).get("Referer", ""))
    打("发动态：dyn_id 与链接都取回来了",
       动.get("dyn_id") == "1273680076464979969"
       and 动.get("链接") == "https://t.bilibili.com/1273680076464979969")
    调用记录.clear()
    视频.删动态("cookie", "1273680076464979969", "CSRF")
    网2, 体2, 表单2, _头2 = 找("动态请求")[1]
    打("删动态：operate/remove + JSON body 带 dyn_id_str",
       "operate/remove" in 网2 and 表单2 is False
       and 体2.get("dyn_id_str") == "1273680076464979969")
    签名.请求 = 真请求2

    print("\n%d 过 / %d 挂" % (过, 挂))
    return 0 if 挂 == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
