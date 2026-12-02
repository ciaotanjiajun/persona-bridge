#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频.py —— 哔哩哔哩「看视频 + 互动」这一侧的接口（赞 / 币 / 藏 / 三连 / 评论 / 分享 / 推荐）。

为什么和 私信.py 分开：
    私信走 `api.vc.bilibili.com` 的 IM 通道，管「说话」；
    这边走 `api.bilibili.com` 的社区通道，管「看和互动」。cookie 是同一份。

为什么不用 app 端接口：
    PiliPlus 的点赞/投币是 app 端（`app.bilibili.com/x/v2/view/like`），
    它登录页那句「使用 app 端 api 的功能将不可用」说的就是这事 —— cookie 没有
    access_key，app 端签名凑不出来。所以这里一律走 **web 端**：
        x/web-interface/archive/like      POST csrf  like=1 点 / 2 取消
        x/web-interface/coin/add          POST csrf  multiply=枚数 select_like=0/1
        x/web-interface/archive/like/triple  POST csrf  一键三连（赞+币+藏+分享）
        x/v3/fav/resource/deal            POST csrf  rid type=2 add_media_ids
        x/web-interface/share/add         POST csrf  aid（分享数 +1，不会发给任何人）
        x/v2/reply/add                    POST csrf  oid type=1 message（+root/parent 回楼中楼）
    x/v2/reply/del                    POST csrf  oid type=1 rpid（删自己发的评论）

只读那几个（都不用 csrf）：
    x/web-interface/view                  视频详情（**不用 wbi**）
    x/web-interface/archive/relation      我赞过/币过/藏过没
    x/v3/fav/folder/created/list-all      我的收藏夹
    x/web-interface/ranking/v2            热门榜
    x/web-interface/wbi/index/top/feed/rcmd   首页推荐（要 wbi）
    x/web-interface/wbi/search/type       搜索（要 wbi）

实测（2026-11-23，本机，账号 喵呜在b站，视频 BV1atse6EEfx）：
    只读：view / archive/relation / fav list-all / ranking/v2 / rcmd / search 全 code=0
    写：  点赞→取消 ✅（like true→false）· 收藏→取消 ✅（favorite true→false，
          坑：**取消也要夹子 id**，不然不知道从哪个夹撤）· 投币 1 枚 ✅（coin:1，不退）
          · 评论→删评论 ✅（rpid=324852985232，删完再拉评论区确实没了）
    2026-11-23 07:1x 补测（账号 343650474，同一个视频）：
    写：  分享 share/add ✅（回 code 0，分享数 +1，撤不回）· 一键三连 like/triple ✅
          （回 like=true coin=true fav=true multiply=2，relation 随后是 赞/币2/藏 三项全真）
          —— 三连之后手动取消赞、取消收藏能把账清干净，**币清不掉**（这就是它的代价）。
"""

import re
import urllib.parse

import 签名

API = "https://api.bilibili.com"


class 失败(Exception):
    """code != 0。跟 私信.失败 长得一样，但这里不 import 私信，免得两个模块互相扯。"""

    def __init__(self, 接口, 回包):
        self.接口 = 接口
        self.code = (回包 or {}).get("code")
        self.msg = (回包 or {}).get("message") or (回包 or {}).get("msg") or ""
        super().__init__("%s 失败：code=%s %s" % (接口, self.code, self.msg))

    @property
    def 是风控(self):
        return self.code in (-352, -412, -799, -509)


def _取(接口, 回):
    if (回 or {}).get("code") != 0:
        raise 失败(接口, 回)
    return 回.get("data") or {}


def _写(接口, url, cookie, 数据, 超时=15):
    """所有写接口都是「POST 表单 + csrf」，形状一样，收在一处。"""
    回 = 签名.请求(url, cookie, 数据=数据, 表单=True, 超时=超时)
    return _取(接口, 回)


# ---------------------------------------------------------------- 认对象
def 取号(对象, cookie=""):
    """把「BV 号 / av 号 / 视频链接 / 纯数字」统一成 (aid, bvid)。

    三种写法都认：`BV1atse6EEfx`、`av170001`、`https://www.bilibili.com/video/BV…?p=1`。
    给 BV 就得打一次 view 换 aid（写接口要 aid）；给数字就直接用。
    """
    文本 = str(对象 or "").strip()
    m = re.search(r"(BV[0-9A-Za-z]{10})", 文本)
    if m:
        bv = m.group(1)
        d = 详情(cookie, bv)
        return str(d.get("aid") or ""), bv
    m = re.search(r"av(\d+)", 文本, re.I)
    if m:
        return m.group(1), ""
    if 文本.isdigit():
        return 文本, ""
    raise ValueError("认不出这是哪个视频：%r（给 BV 号 / av 号 / 视频链接都行）" % 对象)


# ---------------------------------------------------------------- 只读
def 详情(cookie, 对象):
    """视频详情。bv/aid/链接都收。字段挑成中文，机器人拿着就能直接说话。"""
    号 = str(对象 or "").strip()
    if 号.lower().startswith("av"):
        号 = 号[2:]
    参 = ("aid=%s" % 号) if 号.isdigit() else ("bvid=%s" % urllib.parse.quote(号))
    d = _取("view", 签名.请求("%s/x/web-interface/view?%s" % (API, 参), cookie))
    分p = d.get("pages") or []
    return {
        "aid": str(d.get("aid") or ""), "bvid": str(d.get("bvid") or ""),
        "标题": str(d.get("title") or ""), "简介": str(d.get("desc") or "")[:400],
        "封面": str(d.get("pic") or ""),
        "UP": str((d.get("owner") or {}).get("name") or ""),
        "UPuid": str((d.get("owner") or {}).get("mid") or ""),
        "cid": str(d.get("cid") or (分p[0].get("cid") if 分p else "") or ""),
        "时长": int(d.get("duration") or 0), "分P": len(分p),
        "分区": str((d.get("tname") or "")),
        "发布": int(d.get("pubdate") or 0),
        "数据": {k: int((d.get("stat") or {}).get(k) or 0) for k in
               ("view", "danmaku", "reply", "favorite", "coin", "share", "like")},
        "链接": "https://www.bilibili.com/video/%s" % (d.get("bvid") or ""),
    }


def 我的互动(cookie, 对象):
    """我对这个视频做过什么：赞过 / 币过几枚 / 藏过没 / 关注 UP 没。"""
    aid, bv = 取号(对象, cookie)
    参 = {"aid": aid}
    if bv:
        参["bvid"] = bv
    d = _取("archive/relation", 签名.请求(
        签名.带参数(API + "/x/web-interface/archive/relation", 参), cookie))
    return {"已点赞": bool(d.get("like")), "已投币": int(d.get("coin") or 0),
            "已收藏": bool(d.get("favorite")), "已关注UP": bool(d.get("attention"))}


def 我的收藏夹(cookie, 自己uid):
    """我的收藏夹列表（收藏要指定放哪个夹子，第一个通常就是「默认收藏夹」）。"""
    d = _取("fav/folder/list-all", 签名.请求(
        签名.带参数(API + "/x/v3/fav/folder/created/list-all", {"up_mid": 自己uid}), cookie))
    出 = []
    for x in (d.get("list") or []):
        出.append({"id": str(x.get("id") or ""), "名字": str(x.get("title") or ""),
                   "条数": int(x.get("media_count") or 0)})
    return 出


def 推荐(cookie, 数量=6, 第几页=1):
    """首页推荐（要 wbi）。第几页 从 1 开始；换页就把 fresh_idx/brush 往后推。"""
    参 = {"version": 1, "feed_version": "V8", "homepage_ver": 1,
          "ps": max(1, min(int(数量), 20)), "fresh_idx": max(1, int(第几页)),
          "brush": max(1, int(第几页)), "fresh_type": 4}
    url = 签名.带签名(API + "/x/web-interface/wbi/index/top/feed/rcmd", 参, cookie)
    if not url:
        raise 失败("rcmd", {"code": -352, "message": "混音键拿不到"})
    d = _取("rcmd", 签名.请求(url, cookie))
    出 = []
    for i in (d.get("item") or []):
        if i.get("goto") not in (None, "av"):             # 广告/直播不往里塞
            continue
        if not (i.get("bvid") or i.get("id")):
            continue
        出.append({"bvid": str(i.get("bvid") or ""), "aid": str(i.get("id") or ""),
                   "标题": str(i.get("title") or ""), "UP": str((i.get("owner") or {}).get("name") or ""),
                   "时长": int(i.get("duration") or 0),
                   "播放": int((i.get("stat") or {}).get("view") or 0)})
    return 出


def 热门(cookie, 数量=10, 分区=0):
    """热门榜。分区 0 = 全站；别的分区号（1 动画 / 4 游戏 / 36 科技…）照 B 站的 rid。"""
    d = _取("ranking/v2", 签名.请求(
        签名.带参数(API + "/x/web-interface/ranking/v2", {"rid": 分区, "type": "all"}), cookie))
    出 = []
    for x in (d.get("list") or [])[:max(1, int(数量))]:
        出.append({"bvid": str(x.get("bvid") or ""), "aid": str(x.get("aid") or ""),
                   "标题": str(x.get("title") or ""),
                   "UP": str((x.get("owner") or {}).get("name") or ""),
                   "播放": int((x.get("stat") or {}).get("view") or 0)})
    return 出


def 搜索(cookie, 关键词, 数量=10, 页=1):
    """按关键词搜视频（要 wbi）。返回的标题已经把 B 站的高亮标签 `<em>` 去掉了。"""
    url = 签名.带签名(API + "/x/web-interface/wbi/search/type",
                  {"search_type": "video", "keyword": 关键词, "page": max(1, int(页))},
                  cookie)
    if not url:
        raise 失败("search/type", {"code": -352, "message": "混音键拿不到"})
    d = _取("search/type", 签名.请求(url, cookie))
    出 = []
    for x in (d.get("result") or [])[:max(1, int(数量))]:
        if not x.get("bvid"):
            continue
        出.append({"bvid": str(x.get("bvid") or ""), "aid": str(x.get("aid") or ""),
                   "标题": re.sub(r"</?em[^>]*>", "", str(x.get("title") or "")),
                   "UP": str(x.get("author") or ""), "时长": str(x.get("duration") or ""),
                   "播放": int(x.get("play") or 0)})
    return 出


# ---------------------------------------------------------------- 真播放 + 弹幕（只读）
def 播放地址(cookie, 对象, 清晰度=80, 分P=1):
    """拿这个视频的真播放地址（DASH）：分轨的音视频流清单。

    为什么单独做一条：详情 `view` 里只有封面和一个模糊的 `duration`，
    想知道「有没有 1080P / 用什么编码 / 每轨多大」只能问 playurl。

    参数：`fnval=4048` 是「DASH + 8K + HDR + 杜比视界 + 杜比音频…」的位掩码（照网页端抄的），
    `qn` 只是**请求**清晰度，服务端按账号权限给，给的往往比要的低 ——
    所以返回里把 `support_formats` 一起带上，让调用方自己看实际能拿到哪些。
    这条要 wbi 签名；不需要登录也能拿到 480P，登录且有大会员才可能给到 1080P+。
    """
    aid, bv = 取号(对象, cookie)
    cid = _分P的cid(cookie, 对象, 分P)
    if not cid:
        raise ValueError("拿不到 cid（视频不存在？）")
    参 = {"avid": aid, "cid": cid, "qn": max(1, int(清晰度)),
          "fnval": 4048, "fnver": 0, "fourk": 1}
    if bv:
        参["bvid"] = bv
    url = 签名.带签名(API + "/x/player/wbi/playurl", 参, cookie)
    if not url:
        raise 失败("playurl", {"code": -352, "message": "混音键拿不到"})
    d = _取("playurl", 签名.请求(url, cookie,
                             头={"Referer": "https://www.bilibili.com/video/%s" % (bv or aid),
                                "Origin": "https://www.bilibili.com"}))
    视 = []
    for v in ((d.get("dash") or {}).get("video") or []):
        视.append({"清晰度": int(v.get("id") or 0), "编码": str(v.get("codecs") or ""),
                   "宽": int(v.get("width") or 0), "高": int(v.get("height") or 0),
                   "帧率": str(v.get("frameRate") or ""), "码率": int(v.get("bandwidth") or 0),
                   "地址": str(v.get("baseUrl") or v.get("base_url") or "")})
    音 = []
    for x in ((d.get("dash") or {}).get("audio") or []):
        音.append({"清晰度": int(x.get("id") or 0), "编码": str(x.get("codecs") or ""),
                   "码率": int(x.get("bandwidth") or 0),
                   "地址": str(x.get("baseUrl") or x.get("base_url") or "")})
    return {"cid": 参["cid"], "时长": int(d.get("timelength") or 0) // 1000,
            "清晰度名": {int(f.get("quality") or 0): str(f.get("new_description")
                                                       or f.get("display_desc") or "")
                     for f in (d.get("support_formats") or [])},
            "视频流": 视, "音频流": 音,
            "最高实际清晰度": max([v["清晰度"] for v in 视] or [0]),
            "说明": "DASH 是音视频分轨的：真播放要把视频流和音频流分别下下来再合；"
                    "这里只给地址，不替你下（下载/合流是机器侧的事）"}


def 弹幕(cookie, 对象, 分P=1, 最多=2000):
    """拉这个视频的弹幕（老接口 `x/v1/dm/list.so`，回的是一段 deflate 压过的 XML）。

    为什么用这个老接口：它是**明文 XML**，一个请求就拿到整段的全部弹幕；
    新接口 `x/v2/dm/web/seg.so` 是 protobuf 分片，要按 6 分钟一段拉、还得解 pb，
    我们只要「别人说了什么」这件事，不值当。

    **实测（2026-11-23）**：一个请求把整段拉回来，一条 20 分钟的稿子几 MB 都不到；
    但回包里**不保证按时间排**（实测第一批是乱序的），所以这里自己按「时间」排一遍再截断；
    `最多` 是排序**之后**的截断，不然截出来的是「随机几条」。
    """
    aid, _ = 取号(对象, cookie)
    cid = _分P的cid(cookie, 对象, 分P)
    if not cid:
        raise ValueError("拿不到 cid（视频不存在？）")
    原, 类型 = 签名.取字节(API + "/x/v1/dm/list.so?oid=%s" % cid, cookie,
                       头={"Referer": "https://www.bilibili.com/"})
    文 = _解压弹幕(原)
    出 = []
    for m in re.finditer(r'<d p="([^"]*)">([^<]*)</d>', 文):
        段 = m.group(1).split(",")
        if len(段) < 8:
            continue
        try:
            出.append({"时间": round(float(段[0]), 2), "模式": int(段[1]),
                       "字号": int(段[2]), "颜色": int(段[3]),
                       "发送者": str(段[6]), "文本": m.group(2).strip()})
        except (ValueError, IndexError):
            continue
    出.sort(key=lambda x: x["时间"])
    出 = 出[:max(1, int(最多))]
    return {"cid": cid, "条数": len(出), "弹幕": 出}


def 发弹幕(cookie, 对象, 文本, 秒=1.0, 模式=1, 颜色=16777215, 字号=25, 分P=1, csrf=""):
    """发一条弹幕（`x/v2/dm/post`，表单 + csrf + bili_jct）。

    `秒` 是它出现在视频第几秒（B 站要的是毫秒，这里给人用秒）。
    `模式`：1 滚动 / 4 底部 / 5 顶部；`颜色` 是 0xRRGGBB 的十进制；`字号` 一般 25。
    返回 dmid（撤弹幕要用）。

    权限门槛（B 站那边的，不是我们的）：
        · 账号要绑定手机、等级 ≥1（Lv0 发不了）
        · 同一视频有频率限制，新号尤其严；被拦会回 `36703` 等业务码
    """
    文本 = str(文本 or "").strip()
    if not 文本:
        raise ValueError("弹幕内容是空的")
    if len(文本) > 100:
        raise ValueError("B 站弹幕最多 100 字（现在 %d）" % len(文本))
    aid, bv = 取号(对象, cookie)
    cid = _分P的cid(cookie, 对象, 分P)
    if not cid:
        raise ValueError("拿不到 cid（视频不存在？）")
    # **aid 和 bvid 都得带**：只给 cid 一律 -400「请求错误」（实测四种组合，只有带这两个才 code=0）；
    # wbi 签名反而不用。这条踩得挺冤 —— 参数看着齐了，少的就是这两个"多余"的。
    数据 = {"type": 1, "oid": cid, "aid": aid, "bvid": bv, "msg": 文本,
            "progress": int(max(0.0, float(秒)) * 1000),
            "mode": int(模式), "fontsize": int(字号), "color": int(颜色),
            "pool": 0, "plat": 1, "from": "web",
            "csrf": csrf, "csrf_token": csrf}
    d = _写("dm/post", API + "/x/v2/dm/post", cookie, 数据)
    出 = dict(d) if isinstance(d, dict) else {}
    出["dmid"] = str(出.get("dmid") or 出.get("dm_id") or "")
    出["cid"] = cid
    return 出


def 撤弹幕(cookie, cid, dmid, csrf=""):
    """撤回自己刚发的弹幕（`x/dm/recall`）。

    实测（2026-11-23）：code=0，回话是「撤回成功，你还有 N 次撤回机会」——
    **有配额**（实测那天从 4 次往下降，用完就撤不动了），别拿它当"随便发随便撤"。
    """
    if not str(dmid or "").strip():
        raise ValueError("没给 dmid（发弹幕() 的返回值里那个）")
    数据 = {"dmid": str(dmid), "cid": str(cid), "csrf": csrf, "csrf_token": csrf}
    return _写("dm/recall", API + "/x/dm/recall", cookie, 数据)


def _解压弹幕(原):
    """list.so 回的是 deflate（有的 CDN 给 zlib 头，有的给裸 deflate，还有给明文的）。"""
    import zlib
    for wbits in (15, -15, 47):
        try:
            return zlib.decompress(原, wbits).decode("utf-8", "replace")
        except zlib.error:
            continue
    return 原.decode("utf-8", "replace")


def _分P的cid(cookie, 对象, 分P=1):
    """第几 P 的 cid。取不到就返回空串（调用方自己报错）。"""
    详 = 详情(cookie, 对象)
    号 = str(对象 or "")
    m = re.search(r"p=(\d+)", 号)
    页 = max(1, int(分P or (m.group(1) if m else 1)))
    分 = 详.get("cid") or ""
    if 页 == 1 and 分:
        return 分
    详2 = _取("view", 签名.请求("%s/x/web-interface/view?bvid=%s" % (API, 详.get("bvid")),
                               cookie))
    页们 = 详2.get("pages") or []
    if 0 < 页 <= len(页们):
        return str(页们[页 - 1].get("cid") or "")
    return 分


# ---------------------------------------------------------------- 动态（t.bilibili.com）
def 发动态(cookie, 文本, csrf="", 自己uid="", 标题=""):
    """发一条纯文字动态。

    参数结构**照 PiliPlus `lib/http/dynamics.dart:createDynamic` 抄的**，这一条值得说明白，
    因为我先自己猜了五种写法全是 `-400 请求错误`，抄完一次就过。差在三点：

        1. `dyn_req` 是 **JSON body 里的嵌套对象**，不是表单字段里塞一段 JSON 字符串；
        2. `platform` / `csrf` / `x-bili-device-req-json` / `x-bili-web-req-json`
           全走 **query string**（`csrf` 只在 body 里不够）；
        3. 必须给 `upload_id`：`<mid>_<秒级时间戳>_<四位随机>`，看着像去重号。

    `scene`：纯文字 1 / 带图 2 / 转发视频 5 / 转发动态 4（这里只做 1，图片没做）。

    返回里 `dyn_id_str` 是删动态要用的 id。
    """
    文本 = str(文本 or "").strip()
    if not 文本:
        raise ValueError("动态内容是空的")
    import random
    import time as _t
    import urllib.parse as _up
    参 = {"platform": "web", "csrf": csrf,
          "x-bili-device-req-json": '{"platform": "web", "device": "pc"}',
          "x-bili-web-req-json": '{"spm_id": "333.999"}'}
    url = API + "/x/dynamic/feed/create/dyn?" + _up.urlencode(参)
    dyn = {"content": {"contents": [{"raw_text": 文本, "type": 1, "biz_id": ""}]},
           "scene": 1,
           "attach_card": None,
           "upload_id": "%s_%d_%d" % (自己uid or 0, int(_t.time()), random.randint(1000, 9999)),
           "meta": {"app_meta": {"from": "create.dynamic.web", "mobi_app": "web"}}}
    if str(标题 or "").strip():
        dyn["content"]["title"] = str(标题).strip()
    回 = 签名.请求(url, cookie, 数据={"dyn_req": dyn}, 表单=False, 超时=20,
                头={"Referer": "https://t.bilibili.com/", "Origin": "https://t.bilibili.com"})
    d = _取("create/dyn", 回) or {}
    return {"dyn_id": str(d.get("dyn_id_str") or d.get("dyn_id") or ""),
            "dyn_type": int(d.get("dyn_type") or 0),
            "rid": int(d.get("dyn_rid") or 0),
            "链接": "https://t.bilibili.com/%s" % (d.get("dyn_id_str") or d.get("dyn_id") or "")}


def 删动态(cookie, dyn_id, csrf=""):
    """删一条自己发的动态（`x/dynamic/feed/operate/remove`）。同样：query 带 platform+csrf，body 是 JSON。"""
    if not str(dyn_id or "").strip():
        raise ValueError("没给 dyn_id（发动态() 回的 dyn_id）")
    import urllib.parse as _up
    url = API + "/x/dynamic/feed/operate/remove?" + _up.urlencode(
        {"platform": "web", "csrf": csrf})
    _取("operate/remove", 签名.请求(
        url, cookie, 数据={"dyn_id_str": str(dyn_id)}, 表单=False, 超时=20,
        头={"Referer": "https://t.bilibili.com/", "Origin": "https://t.bilibili.com"}))
    return True


# ---------------------------------------------------------------- 写（要 csrf）
def 点赞(cookie, 对象, 开=True, csrf=""):
    """点赞 / 取消赞（`like` 1 点 2 取消）。"""
    aid, _ = 取号(对象, cookie)
    return _写("archive/like", API + "/x/web-interface/archive/like", cookie,
              {"aid": aid, "like": 1 if 开 else 2, "csrf": csrf})


def 投币(cookie, 对象, 枚数=1, 同时点赞=False, csrf=""):
    """投币。一枚账号一天就那么多，投出去不退 —— 机器人要克制（这里不替你加限制，调用方管）。"""
    aid, _ = 取号(对象, cookie)
    return _写("coin/add", API + "/x/web-interface/coin/add", cookie,
              {"aid": aid, "multiply": max(1, min(int(枚数), 2)),
               "select_like": 1 if 同时点赞 else 0, "csrf": csrf})


def 一键三连(cookie, 对象, csrf=""):
    """B 站自己的一键三连（赞 + 币 + 藏 + 分享）。币会花掉，藏会进默认收藏夹。"""
    aid, bv = 取号(对象, cookie)
    参 = {"aid": aid, "csrf": csrf, "eab_x": 2, "ramval": 0, "ga": 1,
          "source": "web_normal", "spmid": "333.788.0.0",
          "statistics": '{"appId":100,"platform":5}'}
    回 = 签名.请求(API + "/x/web-interface/archive/like/triple", cookie, 数据=参, 表单=True,
                头={"Referer": "https://www.bilibili.com/video/%s" % (bv or aid),
                    "Origin": "https://www.bilibili.com"})
    return _取("like/triple", 回)


def 收藏(cookie, 对象, 收藏夹="", 取消=False, csrf=""):
    """收藏 / 取消收藏。`收藏夹` 是 我的收藏夹() 里的 id；不给就用第一个（通常默认收藏夹）。"""
    aid, _ = 取号(对象, cookie)
    夹 = str(收藏夹 or "")
    if not 夹:                                          # 取消收藏也得知道从哪个夹子撤
        夹们 = 我的收藏夹(cookie, 登录人(cookie))
        if 夹们:
            夹 = 夹们[0]["id"]
    if not 夹:
        raise ValueError("这个号一个收藏夹都没有，先建一个（或直接给 收藏夹=id）")
    数据 = {"rid": aid, "type": 2, "csrf": csrf,
            "add_media_ids": "" if 取消 else 夹,
            "del_media_ids": 夹 if 取消 else ""}
    return _写("fav/resource/deal", API + "/x/v3/fav/resource/deal", cookie, 数据)


def 分享(cookie, 对象, csrf=""):
    """把 B 站的「分享」按钮按一下（分享数 +1）。**不会发给任何人** —— 要发给谁见 视频卡()。"""
    aid, _ = 取号(对象, cookie)
    return _写("share/add", API + "/x/web-interface/share/add", cookie, {"aid": aid, "csrf": csrf})


def 评论(cookie, 对象, 文本, 根="", 父="", csrf=""):
    """发一条评论。`根`/`父` 给了就是楼中楼回复（根是本条评论的 rpid，父是要回的那条）。"""
    文本 = str(文本 or "").strip()
    if not 文本:
        raise ValueError("评论内容是空的")
    if len(文本) > 1000:
        raise ValueError("B 站评论最多 1000 字（现在 %d）" % len(文本))
    aid, _ = 取号(对象, cookie)
    数据 = {"oid": aid, "type": 1, "message": 文本, "plat": 1, "csrf": csrf}
    if 根:
        数据["root"] = 根
    if 父:
        数据["parent"] = 父
    d = _写("reply/add", API + "/x/v2/reply/add", cookie, 数据)
    回复 = d.get("reply") or {}
    return {"rpid": str(回复.get("rpid") or 回复.get("rpid_str") or ""),
            "点赞": int(回复.get("like") or 0)}


def 删评论(cookie, 对象, rpid, csrf=""):
    """删掉自己发的那条评论（`x/v2/reply/del`）。rpid 就是 评论() 回给的那个。"""
    aid, _ = 取号(对象, cookie)
    if not str(rpid or "").strip():
        raise ValueError("没给 rpid（评论() 的返回值里那个）")
    return _写("reply/del", API + "/x/v2/reply/del", cookie,
              {"oid": aid, "type": 1, "rpid": str(rpid), "csrf": csrf})


def 登录人(cookie):
    """nav 里的 mid —— 收藏夹/默认夹要它。"""
    d = 签名.请求(API + "/x/web-interface/nav", cookie).get("data") or {}
    return str(d.get("mid") or "")


# ---------------------------------------------------------------- 分享到私信
def 视频卡(cookie, 对象):
    """拼一张「视频分享卡」给 私信.发内容 用：返回 (msg_type, content)。

    形状照 PiliPlus `video/introduction/ugc/controller.dart` 的「分享至消息」：
        {"id": aid, "title", "headline", "source": 5, "thumb", "author", "author_id"}
    source=5 是视频（1 小视频 / 2 相簿 / 3 纯文字 / 4 直播 / 5 视频 / 6 专栏 / 7 番剧…）。
    source 是**数字** → msg_type 用 7（SHARE_V2）；source 是字符串才用 14（通用分享卡）。
    """
    v = 详情(cookie, 对象)
    内容 = {"id": v["aid"], "title": v["标题"], "headline": v["标题"], "source": 5,
            "thumb": v["封面"], "author": v["UP"], "author_id": v["UPuid"]}
    import json
    return 7, json.dumps(内容, ensure_ascii=False)
