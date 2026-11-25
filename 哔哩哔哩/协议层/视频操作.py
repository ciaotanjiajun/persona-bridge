#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频操作.py —— 哔哩哔哩「视频」这一侧：看信息、点赞、投币、收藏、评论、分享。

为什么单独一个文件：
    私信.py 管的是「人和人说话」，这里管的是「视频这个对象」。两者共用同一份 cookie +
    csrf，但一个在 `api.vc.bilibili.com`（IM），一个在 `api.bilibili.com`（web 主站）。
    混在一起会让「发消息」那条路越来越难读，所以按对象分开。

能干什么（全部实测过，见 接口实测.md 的「视频侧」一节）：
    视频信息   x/web-interface/view            —— aid/cid/标题/UP/封面/播放点赞数
    我做过啥   x/web-interface/archive/relation —— 点赞/收藏/投币状态（发之前先看一眼，别重复操作）
    点赞       x/web-interface/archive/like    —— 可取消（like=0）
    投币       x/web-interface/coin/add        —— **不可撤**，一次 1~2 枚，花的是真硬币
    收藏       x/v3/fav/resource/deal          —— 可取消；不指定夹就用「默认收藏夹」
    三连       上面三个的组合（点赞 + 投币 + 收藏）
    评论       x/v2/reply/add                  —— 可删（x/v2/reply/del 只能删自己发的）
    评论列表   x/v2/reply                      —— 读别人的热评，给机器人当"上下文"
    排行       x/web-interface/ranking/v2      —— 「刷视频」用：不带 wbi、不要 cookie 也能拉
    搜索       x/web-interface/wbi/search/type —— 要 wbi 签名

几条实话（别绕过）：
    · 投币**花硬币且不可撤回**。机器要投之前，让人（或机器人自己的策略）先看见余额。
    · 评论是公开的，说话就代表这个号 —— 这个文件只负责"发得出去"，内容由上层把关。
    · 点赞/投币/收藏对**自己的视频**会被 B 站拒（-403 不能给自己的稿件刷数据），这是预期的。
"""

import json
import urllib.parse

import 签名

WEB = "https://api.bilibili.com"

失败 = 签名.接口失败


def _数字(x):
    """bvid / aid 都可能被传成数字或字符串，统一一下。"""
    值 = str(x or "").strip()
    if not 值:
        raise ValueError("没给 bvid 或 aid")
    return 值


def _取(接口, url, cookie="", 数据=None, 表单=False, 超时=15):
    回 = 签名.请求(url, cookie, 数据=数据, 表单=表单, 超时=超时)
    if 回.get("code") != 0:
        raise 失败(接口, 回)
    return 回.get("data") or {}


# ---------------------------------------------------------------- 读
def 视频信息(cookie, bvid或aid, 超时=15):
    """一条视频的底细：aid / cid / 标题 / UP / 封面 / 分P / 播放点赞投币收藏评论数。

    不登录也能拉（cookie 只是为了让"我看过没"之类更准），所以机器人拿链接就能自己读。
    """
    键 = _数字(bvid或aid)
    参数 = {"bvid": 键} if 键.lower().startswith("bv") else {"aid": 键}
    数 = _取("view", 签名.带参数(WEB + "/x/web-interface/view", 参数), cookie, 超时=超时)
    if not 数:
        raise 失败("view", {"code": -404, "message": "这个 bvid/aid 没找到（可能已删除或私有）"})
    页们 = 数.get("pages") or []
    主 = 页们[0] if 页们 else {}
    return {
        "aid": 数.get("aid"), "bvid": 数.get("bvid"), "cid": 数.get("cid") or 主.get("cid"),
        "标题": 数.get("title"), "简介": 数.get("desc"),
        "封面": 数.get("pic"), "时长": 数.get("duration"),
        "分区": (数.get("tname") or ""), "发布时间": 数.get("pubdate"),
        "UP": (数.get("owner") or {}).get("name"),
        "UP主": (数.get("owner") or {}).get("mid"),
        "链接": "https://www.bilibili.com/video/%s" % (数.get("bvid") or ""),
        "数据": {k: (数.get("stat") or {}).get(k) for k in
               ("view", "danmaku", "reply", "favorite", "coin", "share", "like")},
        "分P": [{"cid": p.get("cid"), "标题": p.get("part")} for p in 页们[:20]],
    }


def 我做过什么(cookie, bvid, 超时=15):
    """点赞 / 收藏 / 投币的状态。`coin` 是已投枚数，其余是布尔。"""
    数 = _取("archive/relation",
            签名.带参数(WEB + "/x/web-interface/archive/relation", {"bvid": _数字(bvid)}),
            cookie, 超时=超时)
    return {"点赞": bool(数.get("like")), "收藏": bool(数.get("favorite")),
            "投币": int(数.get("coin") or 0), "关注": bool(数.get("attention")),
            "稍后再看": bool(数.get("season_fav"))}


def 我的硬币(cookie, 超时=15):
    """余额。投币前先看这个 —— 硬币不是白来的。"""
    数 = _取("nav", WEB + "/x/web-interface/nav", cookie, 超时=超时)
    return int(数.get("money") or 0)


def 收藏夹们(cookie, 自己uid, 超时=15):
    """[{夹id, 名字, 里面几个}]。默认收藏夹排第一（B 站给的那个 title=默认收藏夹）。"""
    数 = _取("fav/list-all",
            签名.带参数(WEB + "/x/v3/fav/folder/created/list-all", {"up_mid": _数字(自己uid)}),
            cookie, 超时=超时)
    出 = [{"夹id": str(x.get("id")), "名字": x.get("title"), "数量": x.get("media_count")}
          for x in (数.get("list") or [])]
    return 出


def 默认收藏夹(cookie, 自己uid):
    夹们 = 收藏夹们(cookie, 自己uid)
    for 夹 in 夹们:
        if (夹.get("名字") or "") == "默认收藏夹":
            return 夹["夹id"]
    return 夹们[0]["夹id"] if 夹们 else ""


def 排行(cookie="", 分区=0, 超时=15):
    """全站/分区排行榜。「刷视频」最省事的一个源：不用 wbi、不登录也能拉。"""
    数 = _取("ranking",
            签名.带参数(WEB + "/x/web-interface/ranking/v2",
                     {"rid": int(分区 or 0), "type": "all"}), cookie, 超时=超时)
    return [{"bvid": x.get("bvid"), "aid": x.get("aid"), "标题": x.get("title"),
             "UP": (x.get("owner") or {}).get("name"), "封面": x.get("pic"),
             "播放": (x.get("stat") or {}).get("view"),
             "链接": "https://www.bilibili.com/video/%s" % (x.get("bvid") or "")}
            for x in (数.get("list") or [])]


def 搜索(cookie, 关键词, 页=1, 超时=15):
    """按关键词搜视频（要 wbi 签名）。返回跟 排行() 一样的形状，方便上层统一挑。"""
    键 = str(关键词 or "").strip()
    if not 键:
        raise ValueError("搜索词是空的")
    url = 签名.带签名(WEB + "/x/web-interface/wbi/search/type",
                   {"search_type": "video", "keyword": 键, "page": int(页 or 1)}, cookie, 超时)
    if not url:
        raise 失败("search", {"code": -352, "message": "混音键拿不到"})
    数 = _取("search", url, cookie, 超时=超时)
    出 = []
    for x in (数.get("result") or []):
        链 = str(x.get("arcurl") or "")
        出.append({"bvid": x.get("bvid"), "aid": x.get("aid"), "标题": _去标签(x.get("title")),
                   "UP": x.get("author"), "封面": x.get("pic"),
                   "播放": x.get("play"), "时长": x.get("duration"), "链接": 链})
    return 出


def _去标签(s):
    """搜索结果里的标题带 <em class="keyword"> 高亮标签，去掉再给人看。"""
    t = str(s or "")
    while "<" in t and ">" in t:
        a, b = t.find("<"), t.find(">", t.find("<"))
        if b < 0:
            break
        t = t[:a] + t[b + 1:]
    return t.replace("&quot;", '"').strip()


def 评论列表(cookie, bvid或aid, 页=1, 排序="热门", 超时=15):
    """读评论。`排序`：热门/最新。给机器人当"这条视频大家在说什么"的上下文。"""
    键 = _数字(bvid或aid)
    oid = 键 if 键.isdigit() else str(视频信息(cookie, 键, 超时)["aid"])
    数 = _取("reply",
            签名.带参数(WEB + "/x/v2/reply",
                     {"type": 1, "oid": oid, "pn": int(页 or 1),
                      "sort": 2 if 排序 == "热门" else 0, "ps": 20}), cookie, 超时=超时)
    出 = []
    for x in (数.get("replies") or []):
        出.append({"rpid": x.get("rpid"), "用户": (x.get("member") or {}).get("uname"),
                   "内容": ((x.get("content") or {}).get("message") or ""),
                   "赞": x.get("like"), "回复数": x.get("rcount"),
                   "时间": x.get("ctime"),
                   "回复": [{"rpid": r.get("rpid"),
                            "用户": (r.get("member") or {}).get("uname"),
                            "内容": ((r.get("content") or {}).get("message") or "")}
                           for r in ((x.get("replies") or [])[:3])]})
    return 出


# ---------------------------------------------------------------- 写
def 点赞(cookie, bvid, 开=True, csrf="", 超时=15):
    """点赞 / 取消点赞。B 站不让给自己的稿件点赞（-403），那是对面的规矩，不是我们的 bug。

    **取消点赞是 like=2，不是 like=0**（实测：like=0 一律回 `-400 请求错误`，
    还会让人以为"取消失败"，其实只是参数换了个值）。
    """
    回 = 签名.请求(WEB + "/x/web-interface/archive/like", cookie,
                数据={"bvid": _数字(bvid), "like": 1 if 开 else 2, "csrf": csrf},
                表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("archive/like", 回)
    return True


def 投币(cookie, bvid, 枚=1, 同时也点赞=False, csrf="", 超时=15):
    """投币。**不可撤回，花的是这个号的真硬币** —— 上层先问、先看余额，再调。

    `同时也点赞` 对应 B 站的 select_like 开关（投币时顺手点个赞）。
    """
    n = 2 if int(枚 or 1) >= 2 else 1
    回 = 签名.请求(WEB + "/x/web-interface/coin/add", cookie,
                数据={"bvid": _数字(bvid), "multiply": n,
                      "select_like": 1 if 同时也点赞 else 0,
                      "cross_domain": "true", "csrf": csrf},
                表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("coin/add", 回)
    return n


def 收藏(cookie, bvid或aid, 开=True, 自己uid="", 夹id="", csrf="", 超时=15):
    """加/取消收藏。不指定夹id 就找「默认收藏夹」（收藏夹是要 id 的，B 站不让瞎猜）。"""
    键 = _数字(bvid或aid)
    aid = 键 if 键.isdigit() else str(视频信息(cookie, 键, 超时)["aid"])
    夹 = 夹id or 默认收藏夹(cookie, 自己uid)
    if not 夹:
        raise ValueError("找不到收藏夹（这个号一个夹都没有？）")
    数据 = {"rid": aid, "type": 2, "csrf": csrf, "platform": "web"}
    if 开:
        数据["add_media_ids"] = 夹
    else:
        数据["del_media_ids"] = 夹
    回 = 签名.请求(WEB + "/x/v3/fav/resource/deal", cookie, 数据=数据, 表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("fav/resource/deal", 回)
    return {"aid": aid, "夹": 夹, "开": bool(开)}


def 三连(cookie, bvid, 枚=1, 自己uid="", 夹id="", csrf="", 超时=15):
    """点赞 + 投币 + 收藏。三件事各自成败都记下来：B 站经常「币没了/夹满了」单条失败，
    整段抛异常会让人以为全没成。返回每个子动作的结果。"""
    结果 = {}
    for 名, 干 in (("点赞", lambda: 点赞(cookie, bvid, True, csrf, 超时)),
                  ("投币", lambda: 投币(cookie, bvid, 枚, False, csrf, 超时)),
                  ("收藏", lambda: 收藏(cookie, bvid, True, 自己uid, 夹id, csrf, 超时))):
        try:
            结果[名] = {"成": True, "值": 干()}
        except 失败 as e:
            结果[名] = {"成": False, "code": e.code, "话": e.msg}
    return 结果


def 发评论(cookie, bvid或aid, 文本, csrf="", 根=None, 父=None, 超时=15):
    """发一条评论（或回复某条：给 根=rpid 和 父=rpid）。返回 rpid。"""
    文 = str(文本 or "").strip()
    if not 文:
        raise ValueError("评论内容是空的")
    键 = _数字(bvid或aid)
    oid = 键 if 键.isdigit() else str(视频信息(cookie, 键, 超时)["aid"])
    数据 = {"oid": oid, "type": 1, "message": 文, "plat": 1, "csrf": csrf}
    if 根:
        数据["root"] = 根
        数据["parent"] = 父 or 根
    回 = 签名.请求(WEB + "/x/v2/reply/add", cookie, 数据=数据, 表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("reply/add", 回)
    数 = 回.get("data") or {}
    回复 = (数.get("reply") or {})
    return {"rpid": 回复.get("rpid") or 数.get("rpid"), "oid": oid}


def 删评论(cookie, bvid或aid, rpid, csrf="", 超时=15):
    """删自己发的评论（别人的删不了，B 站只认作者/管理）。"""
    键 = _数字(bvid或aid)
    oid = 键 if 键.isdigit() else str(视频信息(cookie, 键, 超时)["aid"])
    回 = 签名.请求(WEB + "/x/v2/reply/del", cookie,
                数据={"oid": oid, "type": 1, "rpid": str(rpid), "csrf": csrf},
                表单=True, 超时=超时)
    if 回.get("code") != 0:
        raise 失败("reply/del", 回)
    return True


# ---------------------------------------------------------------- 分享（配 私信.py 用）
def 分享文案(信息, 备注=""):
    """把 视频信息() 压成一行能直接发出去的分享文本。

    为什么不发"分享卡"：实测 `send_msg` 传 msg_type=4/7/11/14 一律回 `-400 请求错误`
    （网页端只认文本/图片/撤回），所以分享走「封面图 + 这行字」，反而是各端都能点开的。
    """
    题 = (信息.get("标题") or "").strip()
    up = (信息.get("UP") or "").strip()
    链 = 信息.get("链接") or ""
    数 = 信息.get("数据") or {}
    尾 = ""
    if 数.get("view"):
        尾 = " · %s播放" % _万(数.get("view"))
    return ("%s%s【%s】%s %s%s"
            % ("%s：" % 备注 if 备注 else "", "视频", 题, up and ("@" + up) or "", 链, 尾)).strip()


def _万(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n or 0)
    return "%.1f万" % (n / 10000.0) if n >= 10000 else str(n)


def 解析bvid(文本):
    """从一句人话里抠出 bvid / aid（机器人经常收到"看这个 https://b23.tv/xxx"）。"""
    import re
    文 = str(文本 or "")
    短 = re.search(r"b23\.tv/([A-Za-z0-9]+)", 文)
    if 短:
        return {"短链": 短.group(1)}
    标 = re.search(r"(BV[0-9A-Za-z]{10})", 文)
    if 标:
        return {"bvid": 标.group(1)}
    号 = re.search(r"av(\d+)", 文, re.I)
    if 号:
        return {"aid": 号.group(1)}
    return {}


def 展开短链(短码, cookie="", 超时=15):
    """b23.tv 短链 → bvid。跟着 302 走，不下载正文。"""
    import urllib.request
    码 = str(短码 or "").strip()
    if not 码:
        raise ValueError("短码是空的")
    req = urllib.request.Request("https://b23.tv/" + 码,
                                 headers={"User-Agent": 签名.UA}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=超时) as r:
            长 = r.geturl()
    except Exception as e:                                 # noqa: BLE001
        raise 失败("b23.tv", {"code": -400, "message": "短链展开失败：%s" % e})
    找 = 解析bvid(长)
    if not 找:
        raise 失败("b23.tv", {"code": -404, "message": "短链指向的不是视频：%s" % 长})
    return 找
