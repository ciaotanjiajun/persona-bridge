#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""私信.py —— 哔哩哔哩私信（bili IM）到 OneBot 的翻译层。

只干三件事：
    1. 打那几个 `api.vc.bilibili.com` 接口（会话 / 消息 / 已读 / 发送 / 用户名片）
    2. 把 B 站的消息对象翻成 OneBot 11 的「一段一段」
    3. 把 OneBot 的段翻回 B 站发送要的 `content` JSON

顺带把「同一个 cookie 就能干」的邻居接口也收在这一个文件里（见「接口」那一段）：
    未读数 · 用户详情 · 会话设置/免打扰 · 置顶/删除会话 · 上传图片 · 撤回
它们全是 `api.bilibili.com` / `api.vc.bilibili.com` 的普通 HTTP，没有一个要 app 签名。

为什么不做推送：参考实现 PiliPlus 整个仓库没有任何 IM WebSocket（只有直播弹幕的 ws），
说明这条通道**本来就得拉**。所以这里是轮询式的，延迟 = 轮询间隔，别指望毫秒级。

对应关系（实测 2026-11-23）：
    session_type=1  用户私聊 → OneBot message_type=private，user_id = talker_id
    session_type=2  粉丝群   → OneBot message_type=group，  group_id = talker_id（P3 才开）
    msg_key                  → OneBot message_id
    msg_seqno                → 我们自己用来判「读到哪儿了」的游标

msg_type 用 B 站自己的枚举（`PiliPlus/lib/grpc/bilibili/im/type.pbenum.dart` 的 `MsgType`，
比网页上散着的数字表靠谱）：
    1 文本 · 2 图片 · 3 语音 · 4 分享 · 5 撤回 · 6 自定表情 · 7 分享 v2 · 8 系统撤回提示 ·
    10 系统通知 · 11 视频卡 · 12 专栏卡 · 13 图文卡 · 14 通用分享卡 · 15 文本分享 ·
    18 提示条 · 19 GPT 消息 · 101–107 群变动（成员/状态/公告/角色…）
没见过的值不猜：整条丢掉并记一行日志，免得机器人收到一堆「空消息」。
（旧的表把 5 当分享卡、7 当表情包、12 当语音，都是错的；照枚举改过来。）
"""

import base64
import json
import time
import urllib.parse

import 签名

SV = "https://api.vc.bilibili.com"


# 失败 / 是风控 / 是过期 都住在 签名.py（视频操作.py 也要用同一套判断，别抄两份）
失败 = 签名.接口失败


def _取(接口, url, cookie):
    回 = 签名.请求(url, cookie)
    码 = 回.get("code")
    if 码 != 0:
        raise 失败(接口, 回)
    return 回.get("data") or {}


# ---------------------------------------------------------------- 接口
def 我的信息(cookie):
    """nav：uid / 昵称 / 是否登录 / 头像。顺带能拿混音键，等于一次顺手。"""
    d = 签名.请求("https://api.bilibili.com/x/web-interface/nav", cookie).get("data") or {}
    return {"uin": str(d.get("mid") or ""), "昵称": str(d.get("uname") or ""),
            "头像": str(d.get("face") or ""), "登录": bool(d.get("isLogin"))}


def 会话列表(cookie, session_type=1, 超时=15):
    url = 签名.带签名(SV + "/session_svr/v1/session_svr/get_sessions",
                    {"session_type": session_type, "group_fold": 1, "unfold_fold": 0,
                     "unfollow_fold": 0, "sort_rule": 2, "build": 0, "mobi_app": "web"},
                    cookie, 超时)
    if not url:
        raise 失败("get_sessions", {"code": -352, "message": "混音键拿不到"})
    return _取("get_sessions", url, cookie).get("session_list") or []


def 会话消息(cookie, talker, session_type=1, size=20, 超时=15):
    url = 签名.带签名(SV + "/svr_sync/v1/svr_sync/fetch_session_msgs",
                    {"talker_id": talker, "session_type": session_type, "size": size,
                     "sender_device_id": 1, "build": 0, "mobi_app": "web",
                     "web_location": 333.1296}, cookie, 超时)
    if not url:
        raise 失败("fetch_session_msgs", {"code": -352, "message": "混音键拿不到"})
    数 = _取("fetch_session_msgs", url, cookie)
    return 数.get("messages") or [], 数


def 标已读(cookie, talker, ack_seqno, session_type=1, csrf=""):
    """实测：csrf 给空串也能过（B 站对 vc 这组接口没硬校验），但填上更稳。"""
    url = 签名.带签名(SV + "/session_svr/v1/session_svr/update_ack",
                    {"talker_id": talker, "session_type": session_type,
                     "ack_seqno": ack_seqno, "build": 0, "mobi_app": "web",
                     "csrf_token": csrf, "csrf": csrf}, cookie)
    return _取("update_ack", url, cookie)


def 用户名片(cookie, uids):
    """一批 uid → {uid: {昵称, 头像}}。会话里不带昵称，只能现查。"""
    号们 = ",".join(str(x) for x in uids if str(x).strip())
    if not 号们:
        return {}
    url = SV + "/account/v1/user/cards?uids=%s&build=0&mobi_app=web" % urllib.parse.quote(号们)
    原 = 签名.请求(url, cookie).get("data") or {}
    # 两种形状都见过：{uid: {card}} 和 [{uid, name, face}]（后者是现在的 web 版）
    卡们 = 原.values() if isinstance(原, dict) else 原
    出 = {}
    for 卡 in 卡们 or []:
        if not isinstance(卡, dict):
            continue
        号 = str(卡.get("uid") or 卡.get("mid") or "")
        if 号:
            出[号] = {"昵称": str(卡.get("name") or 卡.get("uname") or ""),
                     "头像": str(卡.get("face") or "")}
    return 出


def 发内容(cookie, 自己uid, 对方id, 载荷, msg_type=1, csrf="", 对方是群=False,
          dev_id="", 超时=15):
    """发一条私信/群消息。返回 (message_id, 原始 data)。

    `载荷` 是**已经拼好的 content 字符串** —— B 站这条通道的 content 随 msg_type 变形状
    （文本是 {"content"}，图是 {"url","width","height",…}，撤回干脆就是一个 msg_key），
    所以这里不猜形状，由调用方给。msg_type 见文件头那张枚举表。

    要三样东西同时对：`msg[...]` 前缀的表单体、csrf、路径上的 w_* 签名。
    实测过的是「文本 + 空 csrf」和「文本 + bili_jct」（code=0，拿到 msg_key）；
    图（2）与撤回（5）2026-11-23 也实测通了（发封面图、撤回自己发的三条，都 code=0）。
    **分享卡（7）发不出去**：`web_im/send_msg` 对它一律回 -400，换成安卓的 mobi_app 也一样 ——
    卡片是 App 那套通道的东西，web 这条只认 1 / 2 / 5。
    """
    if not dev_id:
        # dev_id 是设备号，随便给但**同一台机器要稳定**，换来换去容易被当异常设备
        dev_id = "bili-onebot-" + str(自己uid)
    体 = {"msg[sender_uid]": str(自己uid),
          "msg[receiver_id]": str(对方id),
          "msg[receiver_type]": "2" if 对方是群 else "1",
          "msg[msg_type]": str(int(msg_type)),
          "msg[msg_status]": "0",
          "msg[dev_id]": dev_id,
          "msg[timestamp]": str(int(time.time())),
          "msg[new_face_version]": "1",
          "msg[content]": 载荷 if isinstance(载荷, str) else json.dumps(载荷, ensure_ascii=False),
          "from_firework": "0", "build": "0", "mobi_app": "web",
          "csrf_token": csrf, "csrf": csrf}
    查 = 签名.签名串(体, cookie, 超时)
    if not 查:
        raise 失败("send_msg", {"code": -352, "message": "混音键拿不到"})
    路径 = ("/web_im/v1/web_im/send_msg?w_sender_uid=%s&w_receiver_id=%s&w_dev_id=%s&%s"
            % (urllib.parse.quote(str(自己uid)), urllib.parse.quote(str(对方id)),
               urllib.parse.quote(dev_id), 查))
    回 = 签名.请求(SV + 路径, cookie, 数据=体, 表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("send_msg", 回)
    数 = 回.get("data") or {}
    return str(数.get("msg_key") or 数.get("msgKey") or ""), 数


def 发消息(cookie, 自己uid, 对方id, 文本, csrf="", 对方是群=False, dev_id="", 超时=15):
    """发一条文本（最常见的那个，包一层省得每次拼 content）。"""
    return 发内容(cookie, 自己uid, 对方id,
                json.dumps({"content": 文本}, ensure_ascii=False),
                1, csrf, 对方是群, dev_id, 超时)


def 撤回(cookie, 自己uid, 对方id, 消息键, csrf="", 对方是群=False, dev_id="", 超时=15):
    """撤回自己发的一条消息：msg_type=5（DRAW_BACK），content **就是 msg_key 本身**。

    形状照 PiliPlus `whisper_detail/view.dart` 抄的（它 gRPC 版 sendMsg 传
    `message: '${item.msgKey}'` + `msgType: DRAW_BACK`）。只能撤自己的，撤别人的 B 站直接拒。
    """
    return 发内容(cookie, 自己uid, 对方id, str(消息键), 5, csrf, 对方是群, dev_id, 超时)


def 上传图片(cookie, 图字节, 文件名="im.png", csrf="", biz="im", 超时=120):
    """把一张图传到 B 站（`x/dynamic/feed/draw/upload_bfs`），拿回一个能直接发出去的 url。

    参数照 PiliPlus `MsgHttp.uploadBfs`：表单 `file_up` + `biz`（私信固定 im）+ `csrf`
    —— 它家私信页面调用时也没给 category，所以这里也不给（多给参数只会多一个被拒的理由）。
    回来是 data：{image_url, image_width, image_height, img_size}，正好就是发图要的 content 字段。
    已实测（2026-11-23 07:1x，账号 343650474）：上传回 image_url/宽/高，发出去对端收得到，
    msg_type=2 撤回也通。
    **坑**：B 站有最小尺寸限制，4×4 的图回 `4125014 请上传合适尺寸的图片` —— 别拿 1px 图糊弄。
    """
    回 = 签名.上传("https://api.bilibili.com/x/dynamic/feed/draw/upload_bfs", cookie,
                 {"biz": biz, "csrf": csrf},
                 文件名, 图字节, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("upload_bfs", 回)
    return 回.get("data") or {}


def 发图片(cookie, 自己uid, 对方id, 图, csrf="", 对方是群=False, dev_id="", 超时=60):
    """发一张图：先传 bfs，再按 msg_type=2 发出去。`图` 是 上传图片() 的返回值。"""
    url = str(图.get("image_url") or 图.get("url") or "")
    if not url:
        raise 失败("send_msg", {"code": -400, "message": "上传没给回 url"})
    载荷 = {"url": url,
            "width": int(图.get("image_width") or 图.get("width") or 0),
            "height": int(图.get("image_height") or 图.get("height") or 0),
            "imageType": str(图.get("image_type") or 图.get("imageType") or "png"),
            "original": 1,
            "size": int(图.get("img_size") or 图.get("size") or 0)}
    return 发内容(cookie, 自己uid, 对方id, json.dumps(载荷, ensure_ascii=False),
                2, csrf, 对方是群, dev_id, 超时)


def 未读数(cookie, 超时=15):
    """未读汇总（`session_svr/single_unread`）：自己的红点还剩多少。

    返回原始 data 之外补一个 `总未读`，因为 B 站把它拆成「关注的人 / 陌生人」两桶，
    机器人只想知道「有没有人找我」。
    """
    url = 签名.带参数(SV + "/session_svr/v1/session_svr/single_unread",
                  {"unread_type": 0, "show_unfollow_list": 0, "show_folder_list": 0,
                   "build": 0, "mobi_app": "web", "web_location": 333.1365})
    数 = _取("single_unread", url, cookie) or {}
    总 = 0
    for k in ("follow_unread", "unfollow_unread", "group_unread", "dustbin_unread"):
        try:
            总 += int(数.get(k) or 0)
        except (TypeError, ValueError):
            pass
    出 = dict(数)
    出["总未读"] = 总
    return 出


def 用户详情(cookie, uids, csrf="", 超时=15):
    """`x/im/user_infos`：私信侧的账号卡（昵称/签名/头像/会员/认证）。

    会话里只带 uid，想知道"这人是谁"用这个；比 `用户名片` 多签名和认证。
    """
    号们 = ",".join(str(x) for x in ([uids] if not isinstance(uids, (list, tuple, set)) else uids)
                   if str(x).strip())
    if not 号们:
        return []
    url = 签名.带参数(SV + "/x/im/user_infos",
                  {"uids": 号们, "build": 0, "mobi_app": "web",
                   "csrf_token": csrf, "csrf": csrf})
    原 = 签名.请求(url, cookie, 超时=超时)
    if 原.get("code") != 0:
        raise 失败("im/user_infos", 原)
    数 = 原.get("data") or []
    if isinstance(数, dict):
        数 = list(数.values())
    出 = []
    for 卡 in 数 or []:
        if not isinstance(卡, dict):
            continue
        出.append({"用户": str(卡.get("mid") or ""),
                   "昵称": str(卡.get("name") or ""),
                   "头像": str(卡.get("face") or ""),
                   "签名": str(卡.get("sign") or ""),
                   "会员": (卡.get("vip") or {}).get("label", {}).get("text", "")
                   if isinstance(卡.get("vip"), dict) else "",
                   "认证": str((卡.get("official") or {}).get("title") or "")
                   if isinstance(卡.get("official"), dict) else ""})
    return 出


def 会话设置(cookie, talker, csrf="", 超时=15):
    """`link_setting/get_session_ss`：这个会话的「关注状态 / 推送设置」。

    follow_status：0 未关注 · 2 已关注 · 6 互关（B 站那套 attribute 老规矩）；
    push_setting：是否接收这个人的推送。
    """
    url = 签名.带参数(SV + "/link_setting/v1/link_setting/get_session_ss",
                  {"talker_uid": talker, "build": 0, "mobi_app": "web",
                   "csrf_token": csrf, "csrf": csrf})
    数 = _取("get_session_ss", url, cookie) or {}
    return {"关注": int(数.get("follow_status") or 0),
            "推送": int(数.get("push_setting") or 0),
            "能改推送": bool(数.get("show_push_setting"))}


def 设推送(cookie, talker, 开=True, csrf="", 超时=15):
    """`link_setting/set_push_ss`：这个人的消息还推不推。setting 1 开 / 0 关。

    实测（2026-11-23）：关→开都回 code=0；`get_session_ss` 的 `push_setting` 跟着变。
    """
    url = SV + "/link_setting/v1/link_setting/set_push_ss"
    回 = 签名.请求(url, cookie,
                数据={"setting": 1 if 开 else 0, "talker_uid": str(talker),
                      "build": 0, "mobi_app": "web",
                      "csrf_token": csrf, "csrf": csrf}, 表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("set_push_ss", 回)
    return True


def 设免打扰(cookie, 自己uid, 对方, 开=True, csrf="", 超时=15):
    """`link_setting/set_msg_dnd`：消息免打扰。setting 1 开 / 0 关。

    实测（2026-11-23）：开→关都回 code=0（会话列表里的 `is_dnd` 跟着变）。
    """
    url = SV + "/link_setting/v1/link_setting/set_msg_dnd"
    回 = 签名.请求(url, cookie,
                数据={"uid": str(自己uid), "setting": 1 if 开 else 0, "dnd_uid": str(对方),
                      "build": 0, "mobi_app": "web",
                      "csrf_token": csrf, "csrf": csrf}, 表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("set_msg_dnd", 回)
    return True


def 置顶会话(cookie, talker, 开=True, csrf="", 超时=15):
    """`session_svr/set_top`：会话置顶。op_type 1 置顶 / 0 取消。

    实测（2026-11-23）：置顶→取消都回 true；这条要 w_rid 签名（跟单聊查询那组一样）。
    """
    体 = {"talker_id": str(talker), "session_type": 1,
          "op_type": 1 if 开 else 0, "build": 0, "mobi_app": "web",
          "csrf_token": csrf, "csrf": csrf}
    查 = 签名.签名(体, cookie, 超时)
    if not 查:
        raise 失败("set_top", {"code": -352, "message": "混音键拿不到"})
    体.update(查)                                          # wts / w_rid 跟表单一齐 POST
    回 = 签名.请求(SV + "/session_svr/v1/session_svr/set_top", cookie, 数据=体, 表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("set_top", 回)
    return True


def 删除会话(cookie, talker, csrf="", 超时=15):
    """`session_svr/remove_session`：从会话列表里删掉（对方那边不受影响，就是清列表）。"""
    体 = {"talker_id": str(talker), "session_type": 1,
          "build": 0, "mobi_app": "web", "csrf_token": csrf, "csrf": csrf}
    查 = 签名.签名(体, cookie, 超时)
    if not 查:
        raise 失败("remove_session", {"code": -352, "message": "混音键拿不到"})
    体.update(查)
    回 = 签名.请求(SV + "/session_svr/v1/session_svr/remove_session", cookie,
                数据=体, 表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("remove_session", 回)
    return True


def 关注列表(cookie, 自己uid, 页数=1, 每页=50, 只要互关=False):
    """我关注的人（B 站没有"好友"，互关最接近）。

    机器人拿这个当 get_friend_list：它只用来"挑个人搭话"，不需要精确语义。
    `attribute`：0 未关注 · 2 已关注 · 6 互关 · 128 黑名单 —— 只要互关就筛 6。
    """
    出 = []
    for 页 in range(1, max(1, int(页数)) + 1):
        url = ("https://api.bilibili.com/x/relation/followings?vmid=%s&pn=%d&ps=%d"
               "&order=desc&order_type=" % (urllib.parse.quote(str(自己uid)), 页, 每页))
        回 = 签名.请求(url, cookie)
        if 回.get("code") != 0:
            break
        批 = (回.get("data") or {}).get("list") or []
        for x in 批:
            if 只要互关 and int(x.get("attribute") or 0) != 6:
                continue
            出.append({"user_id": int(x.get("mid") or 0),
                       "nickname": str(x.get("uname") or ""), "remark": ""})
        if len(批) < 每页:                                  # 这批不满一页 → 到底了
            break
    return 出


def 互关列表(cookie, 自己uid, 页数=3, 每页=50):
    return 关注列表(cookie, 自己uid, 页数, 每页, 只要互关=True)


# ---------------------------------------------------------------- 消息 → OneBot 段
# msg_type 用 B 站自己的枚举（PiliPlus `lib/grpc/bilibili/im/type.pbenum.dart` 的 MsgType）。
# 没列的一律当"不认识"，丢掉而不是瞎猜。
类型名 = {
    0: "无效", 1: "文本", 2: "图片", 3: "语音", 4: "分享", 5: "撤回",
    6: "自定表情", 7: "分享v2", 8: "系统撤回提示", 9: "小程序", 10: "系统通知",
    11: "视频卡", 12: "专栏卡", 13: "图文卡", 14: "通用分享卡", 15: "文本分享",
    18: "提示条", 19: "GPT消息", 50: "业务消息", 51: "修改消息",
    101: "群成员变动", 102: "群状态变动", 103: "群动态变动", 104: "群列表变动",
    105: "好友列表变动", 106: "群资料变动", 107: "群角色变动", 118: "免打扰提醒",
}

# 这些是"通知/提示"，不是某人说的话 —— 一律不投递给机器人（投了它也会以为有人在跟它聊）
不投递类型 = {0, 5, 8, 9, 10, 18, 50, 51, 101, 102, 103, 104, 105, 106, 107, 118}


def _内容对象(内容):
    if isinstance(内容, dict):
        return 内容
    try:
        return json.loads(内容) if 内容 else {}
    except Exception:                                      # noqa: BLE001
        return {}


def 卡链接(文):
    """分享卡里「点一下能跳到哪」的链接。

    B 站卡片有两种来源：网页版给 `jump_url`（现成），客户端（手机/分享面板）只给
    `{id, source}` —— 靠 source 猜出该拼哪种地址。实测收到的那张视频卡就是后者：

        {"id":"117453883446727","title":"…","headline":"…","source":5,
         "thumb":"http://i0.hdslb.com/bfs/archive/….jpg","author":"ulu秋名山","author_id":"351170066"}
    """
    链 = str(文.get("jump_url") or 文.get("url") or 文.get("jump") or "")
    if 链.startswith("http"):
        return 链
    bv = str(文.get("bvid") or "")
    if bv.startswith("BV"):
        return "https://www.bilibili.com/video/" + bv
    号 = str(文.get("id") or 文.get("aid") or 文.get("oid") or "").strip()
    if not 号.isdigit():
        return ""
    源 = str(文.get("source") or 5)
    if 源 in ("1", "5", "9"):                              # 小视频 / 视频 / 国创（av 号）
        return "https://www.bilibili.com/video/av" + 号
    if 源 == "6":                                          # 专栏
        return "https://www.bilibili.com/read/cv" + 号
    if 源 == "11":                                         # 动态
        return "https://t.bilibili.com/" + 号
    if 源 == "7":                                          # 番剧（season）
        return "https://www.bilibili.com/bangumi/play/ss" + 号
    if 源 in ("16", "17"):                                 # 番剧（ep）
        return "https://www.bilibili.com/bangumi/play/ep" + 号
    return ""


def 转段(消息):
    """一条 B 站消息 → (OneBot 段列表, 纯文本)。看不懂的返回 ([], "") 由调用方丢。"""
    型 = 消息.get("msg_type")
    文 = _内容对象(消息.get("content"))
    if 型 == 1:                                            # 文本
        值 = 文.get("content") or 文.get("text") or ""
        值 = str(值)
        if not 值:
            return [], ""
        return [{"type": "text", "data": {"text": 值}}], 值
    if 型 == 2:                                            # 图片
        url = str(文.get("url") or 文.get("origin_url") or "")
        if not url:
            return [], ""
        段 = {"type": "image", "data": {"file": url, "url": url,
                                        "sub_type": "0", "summary": "[图片]"}}
        return [段], "[图片]"
    if 型 == 6:                                            # 自定表情（B 站的"表情包"）
        url = str(文.get("url") or 文.get("origin_url") or "")
        if not url:
            return [], ""
        段 = {"type": "image", "data": {"file": url, "url": url,
                                        "sub_type": "1", "summary": "[动画表情]"}}
        return [段], "[表情]"
    if 型 == 3:                                            # 语音（只有链接，转不了码，先说一声）
        秒 = 文.get("duration") or 文.get("voice_time") or 0
        值 = "[语音%s秒]" % 秒 if 秒 else "[语音]"
        return [{"type": "text", "data": {"text": 值}}], 值
    if 型 in (4, 7, 11, 12, 13, 14, 15):                   # 各种分享卡
        标题 = str(文.get("title") or 文.get("headline") or 文.get("skim_title")
                 or 文.get("desc") or 文.get("content") or "").strip()
        链 = 卡链接(文)
        谁 = str(文.get("author") or 文.get("uname") or "").strip()
        # source 比 msg_type 更细：7（SHARE_V2）既能是视频也能是专栏/动态，靠 source 认
        名 = {"1": "[小视频]", "2": "[相簿]", "3": "[动态]", "4": "[直播]", "5": "[视频]",
             "6": "[专栏]", "7": "[番剧]", "9": "[视频]", "11": "[动态]",
             "16": "[番剧]", "17": "[番剧]"}.get(str(文.get("source") or "")) or \
            {"4": "[分享]", "7": "[视频]", "11": "[视频]", "12": "[专栏]",
             "13": "[图文]", "14": "[分享]", "15": "[分享]"}.get(str(型), "[分享]")
        值 = ("%s %s %s%s" % (名, 标题, ("@" + 谁 + " ") if 谁 else "", 链)).strip()
        return [{"type": "text", "data": {"text": 值}}], 值
    if 型 == 19:                                           # B 站自己的 AI 回复，当普通文本看
        值 = str(文.get("content") or 文.get("text") or "")
        return ([{"type": "text", "data": {"text": 值}}], 值) if 值 else ([], "")
    return [], ""


def 转事件(消息, 自己uid, session_type=1, 群名="", 昵称="", 时间戳=None, 含自己=False):
    """一条 B 站消息 → 一条 OneBot 11 消息事件；不值得投递的返回 None。

    判定要不要投：
      · 自己发的（包括手机端发的）→ 不投（机器人不需要自己的回声）
        —— 例外：`含自己=True`（拿历史用，历史里得有自己说的话）
      · 系统通知 / 撤回提示 / 群变动（见 不投递类型）→ 不投，它们不是某人说的话
      · 段翻不出来的 → 不投
    """
    发件人 = str(消息.get("sender_uid") or "")
    if not 发件人 or (发件人 == str(自己uid) and not 含自己):
        return None
    if 消息.get("msg_type") in 不投递类型:
        return None
    段们, 纯文本 = 转段(消息)
    if not 段们:
        return None
    talker = str(消息.get("receiver_id") or "")
    事件 = {
        "time": int(时间戳 or 消息.get("timestamp") or time.time()),
        "self_id": int(自己uid),
        "post_type": "message",
        "message_type": "group" if session_type == 2 else "private",
        "sub_type": "normal" if session_type == 2 else "friend",
        "message_id": str(消息.get("msg_key") or 消息.get("msg_seqno") or ""),
        "user_id": int(发件人),
        "message": 段们,
        "raw_message": 纯文本,
        "font": 0,
        "sender": {"user_id": int(发件人), "nickname": 昵称 or 发件人,
                   "card": 昵称 or 发件人, "role": "member", "sex": "unknown", "age": 0},
    }
    if session_type == 2:
        事件["group_id"] = int(talker or 0)
        事件["group_name"] = 群名 or str(talker)
    else:
        事件["target_id"] = int(talker or 0)
    # 快捷回复用的原始结构，方便以后补字段（机器人不读它，只是留证据）
    事件["哔哩"] = {"talker": talker, "session_type": session_type,
                    "msg_type": 消息.get("msg_type"), "msg_seqno": 消息.get("msg_seqno")}
    return 事件


def 段们转纯文本(段们):
    """OneBot 段 → 纯文本（发送时用；B 站一次只能发文本，图要先上传，见 P2）。"""
    出 = []
    for 段 in 段们 or []:
        if not isinstance(段, dict):
            continue
        型 = 段.get("type")
        数 = 段.get("data") or {}
        if 型 == "text":
            出.append(str(数.get("text") or ""))
        elif 型 == "image":
            出.append("[图片]")
        elif 型 == "face":
            出.append("[表情]")
        elif 型 == "at":
            出.append("@" + str(数.get("qq") or ""))
        elif 型 == "reply":
            continue
    return "".join(出)


def 是图片(段们):
    """这次发送里有没有图。"""
    return any(isinstance(x, dict) and x.get("type") == "image" for x in (段们 or []))


def 拆发送(段们):
    """OneBot 段 → 按顺序要发的几件事：[("文", 文本), ("图", 图源), …]。

    B 站一条消息只能装一样东西（一段文本，或者一张图），所以要拆：
    相邻的文本并成一条，每张图单发一条。这样「文字+图+文字」不会被压成一句话。
    """
    出 = []
    for 段 in 段们 or []:
        if not isinstance(段, dict):
            continue
        型 = 段.get("type")
        数 = 段.get("data") or {}
        if 型 == "text":
            值 = str(数.get("text") or "")
            if not 值:
                continue
            if 出 and 出[-1][0] == "文":
                出[-1] = ("文", 出[-1][1] + 值)
            else:
                出.append(("文", 值))
        elif 型 == "image":
            源 = str(数.get("file") or 数.get("url") or 数.get("path") or "")
            if 源:
                出.append(("图", 源))
        elif 型 == "face":
            值 = "[表情]"
            if 出 and 出[-1][0] == "文":
                出[-1] = ("文", 出[-1][1] + 值)
            else:
                出.append(("文", 值))
        elif 型 == "at":
            值 = "@" + str(数.get("qq") or 数.get("user_id") or "")
            if 出 and 出[-1][0] == "文":
                出[-1] = ("文", 出[-1][1] + 值)
            else:
                出.append(("文", 值))
        # reply / record / video / file 这些都发不出去，安静跳过（调用方已经 can_send_* 说过不行）
    return 出


def 取图字节(源, cookie="", 超时=60):
    """把各种"图源"变成 (字节, 文件名, 猜测的扩展名)。三种都认：

        data:image/png;base64,…   ← 面板/机器人最爱用这种，不用落地成文件
        http(s)://…                ← 下载下来（B 站要求图在它自己的域名下，必须重传）
        /home/…  或 file:///home/… ← 本地文件
    """
    源 = (源 or "").strip()
    if not 源:
        raise ValueError("图源是空的")
    if 源.startswith("data:"):
        头, _, 体 = 源.partition(",")
        扩 = (头.split("/")[-1].split(";")[0] or "png").strip().lower()
        return base64.b64decode(体), "im." + 扩, 扩
    if 源.startswith(("http://", "https://")):
        # 只在 B 站自己的域名上带 cookie —— 图源可能是任意人给的外链，
        # 把 SESSDATA 送给别人的服务器等于直接把号交出去。
        域 = (urllib.parse.urlsplit(源).hostname or "").lower()
        带 = cookie if any(域 == d or 域.endswith("." + d) for d in
                          ("bilibili.com", "hdslb.com", "bilivideo.com", "biliimg.com")) else ""
        体, 类型 = 签名.取字节(源, 带, 超时=超时)
        扩 = (类型.split("/")[-1] if 类型.startswith("image/") else "").strip().lower() or "png"
        return 体, "im." + 扩, 扩
    路 = 源[len("file://"):] if 源.startswith("file://") else 源
    with open(路, "rb") as f:
        体 = f.read()
    扩 = (路.rsplit(".", 1)[-1] if "." in 路 else "png").strip().lower()
    return 体, "im." + 扩, 扩
