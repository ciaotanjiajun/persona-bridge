#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QQ 空间说说 —— 发、删、列。

这一片**不在 oidb 里**，是 h5.qzone.qq.com 上的一组 HTTP CGI，只认 p_skey + g_tk。
凭据见 服务/网页凭据.py。三个端点：

    emotion_cgi_publish_v6   发说说
    emotion_cgi_delete_v6    按 tid 删
    emotion_cgi_msglist_v6   列表

字段名和取值全部照参照物的调用逐字对齐，不是猜的。两个坑先记在这：

  1. **列表有两条路由**。默认 h5 → taotao.qzone.qq.com，会撞 -10000 限流；
     备用 user.qzone.qq.com → **taotao.qq.com**（注意没有 qzone）不受那条限制。
     所以主路由一失败就换备用，别直接报错。
  2. **发布必须回 tid**。没有 tid 的一律当失败 —— 服务端 occasionally 回 code=0
     但不给 feed id，那就是没发出去，不能报成功。
"""

import urllib.parse

from 服务.账号 import 网页凭据

_发布口 = ("https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com"
           "/cgi-bin/emotion_cgi_publish_v6")
_删除口 = ("https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com"
           "/cgi-bin/emotion_cgi_delete_v6")
_列表口_主 = ("https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com"
              "/cgi-bin/emotion_cgi_msglist_v6")
_列表口_备 = ("https://user.qzone.qq.com/proxy/domain/taotao.qq.com"
              "/cgi-bin/emotion_cgi_msglist_v6")

# 查看权限：1 所有人 · 4 好友 · 16 部分好友可见 · 64 仅自己 · 128 部分好友不可见
权限值 = {1, 4, 16, 64, 128}


def _带令牌(口, bkn):
    return "%s?g_tk=%s" % (口, bkn)


_上传口 = "https://up.qzone.qq.com/cgi-bin/upload/cgi_upload_image"


def 上传图(端, 路, 凭据=None):
    """把一张图传到空间相册，回 richval（发说说时塞进 richval）。

    照 SnowLuma 的 uploadQzoneImage：普通表单 POST，图片走 base64（picfile），
    回来 data.data 里的 albumid/lloc/宽高，拼成
    `,albumid,lloc,lloc,type,height,width,,height,width`。
    """
    import base64 as _b64
    import json as _json
    import re as _re
    凭据 = 凭据 or 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 p_skey，空间接口用不了")
    uin = 凭据["uin"]
    with open(路, "rb") as f:
        原 = f.read()
    体 = {
        "filename": "filename", "uin": uin, "skey": 凭据["p_skey"],
        "zzpaneluin": uin, "p_uin": uin, "p_skey": 凭据["p_skey"],
        "uploadtype": "1", "albumtype": "7", "exttype": "0", "refer": "shuoshuo",
        "output_type": "jsonhtml", "charset": "utf-8", "output_charset": "utf-8",
        "upload_hd": "1", "hd_width": "2048", "hd_height": "10000", "hd_quality": "96",
        "base64": "1", "jsonhtml_callback": "callback",
        "picfile": _b64.b64encode(原).decode("ascii"),
        "qzreferrer": "https://user.qzone.qq.com/%s/main" % uin,
    }
    # **这里自己不经过 取网页文本**：它只留前 300 字，而相册的回包是
    # <script>document.domain=…</script>callback({…}) 一大坨，JSON 在后面。
    import requests as _rq
    回2 = _rq.post(_带令牌(_上传口, 凭据["bkn"]), data=体,
                   headers=网页凭据.请求头(凭据, uin,
                                              "https://user.qzone.qq.com/%s/main" % uin),
                   timeout=30)
    if 回2.status_code != 200:
        raise RuntimeError("相册上传被拒：HTTP %s" % 回2.status_code)
    原文 = 回2.text or ""
    # 回包外面裹着 <script>document.domain=…</script>callback({…})，
    # 只抠最外层那对花括号；键名没带引号的再补上引号
    起, 末 = 原文.find("{"), 原文.rfind("}")
    if 起 < 0 or 末 <= 起:
        raise RuntimeError("相册上传回包认不出来：%s" % 原文[:200])
    片段 = 原文[起:末 + 1]
    回 = None
    for 试 in (片段, _re.sub(r'([{,])\s*([A-Za-z_]\w*)\s*:', r'\1"\2":', 片段)):
        try:
            回 = _json.loads(试)
            break
        except ValueError:
            continue
    if 回 is None:
        raise RuntimeError("相册上传回包不是 JSON：%s" % 片段[:200])
    for 键 in ("code", "subcode"):
        值 = 回.get(键)
        if isinstance(值, int) and 值 != 0:
            raise RuntimeError("相册上传被拒：%s=%s %s" % (键, 值, 回.get("message") or ""))
    数 = (回 or {}).get("data") or {}
    if not (数.get("albumid") and 数.get("lloc") and 数.get("url")):
        raise RuntimeError("相册上传失败：回包缺 albumid/lloc/url")
    高, 宽, 型 = int(数.get("height") or 0), int(数.get("width") or 0), int(数.get("type") or 0)
    签 = ",%s,%s,%s,%s,%s,%s,,%s,%s" % (数["albumid"], 数["lloc"], 数["lloc"],
                                       型, 高, 宽, 高, 宽)
    return {"richval": 签, "url": 数.get("url") or ""}


def 发布(端, 内容, 图片=None, 权限=1, 目标=None):
    """发一条说说。返回 {"tid": ..., "time": ...}，失败抛异常。

    带图：先把每张传到空间相册拿 richval，多张用 \t 连起来，richtype 填 1。
    """
    内容 = (内容 or "").strip()
    if not 内容:
        raise ValueError("说说内容不能为空")
    权限 = int(权限 or 1)
    if 权限 not in 权限值:
        raise ValueError("ugc_right 只能是 1 / 4 / 16 / 64 / 128")
    名单 = ""
    if 权限 in (16, 128):
        名单 = "|".join(str(x) for x in (目标 or []) if str(x).isdigit())
        if not 名单:
            raise ValueError("ugc_right=16/128 时必须给 target_uins")

    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 p_skey（0x102a_0 没回东西），空间接口用不了")
    uin = 凭据["uin"]

    签们 = []
    for 一张 in (图片 or []):
        签们.append(上传图(端, 一张, 凭据)["richval"])

    体 = {
        "syn_tweet_verson": "1", "paramstr": "1", "pic_template": "",
        "richtype": "1" if 签们 else "",
        "richval": ("\t".join(签们)) if 签们 else "",
        "special_url": "", "subrichtype": "",
        "con": 内容, "feedversion": "1", "ver": "1",
        "ugc_right": str(权限), "to_sign": "0", "who": "1",
        "hostuin": uin, "code_version": "1", "format": "json",
        "qzreferrer": "https://user.qzone.qq.com/%s" % uin,
    }
    if 名单:
        体["allow_uins"] = 名单

    状态, 回 = 网页凭据.取网页文本(
        _带令牌(_发布口, 凭据["bkn"]), 体,
        网页凭据.请求头(凭据, uin, "https://user.qzone.qq.com/%s" % uin))
    if 状态 != 200:
        raise RuntimeError("发布被拒：HTTP %s" % 状态)
    码 = 回.get("code")
    if isinstance(码, int) and 码 != 0:
        raise RuntimeError("发布被拒：code=%s %s" % (码, 回.get("message") or ""))
    tid = 回.get("t1_tid") or 回.get("tid")
    if not tid:
        raise RuntimeError("发布失败：响应里没有 tid，多半是被内容审核挡了")
    return {"tid": str(tid), "time": int(回.get("t1_time") or 回.get("now") or 0)}


def 删除(端, tid):
    """按 tid 删自己的说说。只删得掉本号发的那条，别人的服务端会拒。"""
    tid = str(tid or "").strip()
    if not tid:
        raise ValueError("tid 不能为空")
    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 p_skey，空间接口用不了")
    uin = 凭据["uin"]
    体 = {
        "hostuin": uin, "tid": tid, "t1_source": "1",
        "code_version": "1", "format": "fs",
        "qzreferrer": "https://user.qzone.qq.com/%s" % uin,
    }
    状态, 回 = 网页凭据.取网页文本(
        _带令牌(_删除口, 凭据["bkn"]), 体, 网页凭据.请求头(凭据, uin))
    if 状态 != 200:
        raise RuntimeError("删除被拒：HTTP %s" % 状态)
    码 = 回.get("code")
    if isinstance(码, int) and 码 not in (0, None):
        raise RuntimeError("删除被拒：code=%s %s" % (码, 回.get("message") or ""))
    return {"tid": tid, "code": 码 or 0}


def 列表(端, 目标uin=None, 起=0, 条数=20):
    """说说列表。返回 (状态, 回包) —— 主路由撞限流会自动换备用路由。"""
    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 p_skey，空间接口用不了")
    uin = str(目标uin or 凭据["uin"])
    条数 = max(1, min(int(条数 or 20), 100))
    公共 = {
        "uin": uin, "ftype": "0", "sort": "0",
        "pos": str(int(起 or 0)), "num": str(条数),
        "g_tk": str(凭据["bkn"]), "code_version": "1",
    }
    # 先走备用路由（user → taotao.qq.com，format=json）：
    # 主路由那条 jsonp 只回外层框架、msglist 是 null，看着"成功"其实没内容。
    备 = dict(公共, format="json", replynum="100", need_private_comment="1")
    状态2, 回2 = 网页凭据.取网页文本(
        "%s?%s" % (_列表口_备, urllib.parse.urlencode(备)), None,
        网页凭据.请求头(凭据, 凭据["uin"],
                        "https://user.qzone.qq.com/%s" % 凭据["uin"]))
    if 状态2 == 200 and not _不可用(回2):
        return 状态2, 回2
    主 = dict(公共, replynum="100", callback="_preloadCallback",
              format="jsonp", need_private_comment="1")
    状态, 回 = 网页凭据.取网页文本(
        "%s?%s" % (_列表口_主, urllib.parse.urlencode(主)), None,
        网页凭据.请求头(凭据, 凭据["uin"]))
    if 状态 == 200 and not _不可用(回):
        return 状态, 回
    return 状态2, 回2


def _不可用(回):
    """这条路由算不算白跑。

    · -10000 是空间的老限流码
    · **msglist 是 null 但 total>0** —— 主路由的 jsonp 只回外层框架、一条动态都不给，
      这种"HTTP 200 + code 0"最坑，光看状态码会当成成功，直接返回空列表。
    """
    if not isinstance(回, dict):
        return True
    for 键 in ("code", "retcode", "subcode"):
        值 = 回.get(键)
        if 值 in (-10000, "-10000"):
            return True
    if 回.get("msglist") is None and int(回.get("total") or 0) > 0:
        return True
    return False


def 摊成说说(回):
    """把 msglist 的原始回包摊成 [{tid, 时间, 正文, 图, 评论数, 赞数}]。"""
    if not isinstance(回, dict):
        return []
    return [{
        "tid": str(条.get("tid") or ""),
        "time": int(条.get("created_time") or 0),
        "content": 条.get("content") or "",
        "images": [(图.get("url1") or 图.get("url2") or 图.get("url3")
                    or 图.get("pic_id") or "") for 图 in (条.get("pic") or [])],
        "comment_count": int(条.get("cmtnum") or 0),
        "like_count": int(条.get("likenum") or 0),
        "is_private": bool(int(条.get("secret") or 0)),
    } for 条 in (回.get("msglist") or [])]


# ---------------------------------------------------------------------------
# 点赞 / 取消赞（internal_dolike_app / internal_unlike_app）
# 抄参照物 packages/protocol/src/web/qzone.ts 的 setQzoneLike。
# unikey 形态是 `http://user.qzone.qq.com/<targetUin>/mood/<tid>` —— http，不带 s。
# appid=311 是「说说」；fupdate=1 让服务端即时刷新计数。
# ---------------------------------------------------------------------------

_点赞口 = "https://h5.qzone.qq.com/proxy/domain/w.qzone.qq.com/cgi-bin/likes"
_赞动作 = {"like": "internal_dolike_app", "unlike": "internal_unlike_app"}


def 点赞(端, 目标uin, tid, 开=True, 发布时间=0):
    """给别人的说说点/取消赞。需要给 abstime（那条说说的发布时间，秒），不知道就 0。"""
    目标uin = str(目标uin or "").strip()
    tid = str(tid or "").strip()
    if not 目标uin or not tid:
        raise ValueError("点赞要 uin 和 tid")
    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 p_skey，空间接口用不了")
    opuin = str(凭据["uin"])
    unikey = "http://user.qzone.qq.com/%s/mood/%s" % (目标uin, tid)
    体 = {
        "qzreferrer": "https://user.qzone.qq.com/%s" % opuin,
        "opuin": opuin, "unikey": unikey, "curkey": unikey,
        "appid": "311", "typeid": "0",
        "abstime": str(int(发布时间 or 0)), "fid": tid,
        "from": "1", "active": "0", "fupdate": "1", "format": "json",
    }
    状态, 回 = 网页凭据.取网页文本(
        "%s/%s?g_tk=%s" % (_点赞口, _赞动作["like" if 开 else "unlike"], 凭据["bkn"]),
        体, 网页凭据.请求头(凭据, opuin))
    if 状态 != 200:
        raise RuntimeError("点赞被拒：HTTP %s" % 状态)
    码 = 回.get("code") if isinstance(回, dict) else None
    if isinstance(码, int) and 码 != 0:
        raise RuntimeError("点赞被拒：code=%s %s" % (码, 回.get("message") or ""))
    副 = 回.get("subcode") if isinstance(回, dict) else None
    if isinstance(副, int) and 副 != 0:
        raise RuntimeError("点赞被拒：subcode=%s %s" % (副, 回.get("message") or ""))
    return {"tid": tid, "op": "like" if 开 else "unlike", "code": 码 or 0}


# ---------------------------------------------------------------------------
# 详情（0x97b1_1 / GetFeedDetail，走 h5 的 http2rpc gotrpc）
# 抄参照物 packages/protocol/src/web/qzone-public.ts 的 getQzoneFeedDetail。
# 不是 trpc 直连 —— 是 h5.qzone.qq.com 的 HTTP JSON 转发：
#   POST https://h5.qzone.qq.com/http2rpc/gotrpc/v1/{service}/{method}
#   x-oidb 头是 JSON 字符串 {"uint32_command":"0x97b1","uint32_service_type":"1"}
# ugc_id 是 protobuf（appId=311, uin, publishTime, tid），然后 base64。
# tid 是 24 位 hex = 12 字节，前 4 字节 LE 是 uin、4-8 字节 LE 是 publishTime。
# ---------------------------------------------------------------------------

_详情口 = "https://h5.qzone.qq.com/http2rpc/gotrpc/v1/GetFeedDetail/GetFeedDetail"


def _编码ugc(tid):
    """24 位 hex tid → base64 protobuf ugc_id。"""
    import base64
    import struct
    try:
        raw = bytes.fromhex(tid)
    except ValueError:
        raise ValueError("tid 必须是 24 位十六进制")
    if len(raw) != 12:
        raise ValueError("tid 必须是 24 位十六进制（12 字节）")
    uin = struct.unpack("<I", raw[0:4])[0]
    时间 = struct.unpack("<I", raw[4:8])[0]
    变长 = lambda n, v: bytes([(n << 3) | 0]) + _变长bytes(v)
    字节 = lambda n, s: bytes([(n << 3) | 2]) + _变长bytes(len(s)) + s
    out = b"".join([
        变长(1, 311), 字节(2, b"") if False else 变长(2, uin),
        变长(3, 时间),
        字节(4, b""), 字节(5, b""), 字节(6, b"0"),
        字节(8, tid.encode("ascii")),
    ])
    return base64.b64encode(out).decode("ascii")


def _变长bytes(v):
    out = b""
    v = int(v)
    while v > 0x7F:
        out += bytes([(v & 0x7F) | 0x80])
        v >>= 7
    return out + bytes([v & 0x7F])


def 详情(端, tid):
    """某条说说的详情（含评论）。tid 必须 24 位 hex。"""
    tid = str(tid or "").strip().lower()
    ugc = _编码ugc(tid)
    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 p_skey，空间接口用不了")
    头 = dict(网页凭据.请求头(凭据, 凭据["uin"],
                          "https://h5.qzone.qq.com/pc-qzone/index.html"))
    头["Content-Type"] = "application/json"
    头["x-web-qua"] = "V1_HT5_QZ_9.9.32_001_IDC_B"
    头["x-oidb"] = '{"uint32_command":"0x97b1","uint32_service_type":"1"}'
    体 = {
        "union_id": {"feed_id": tid, "ugc_id": ugc, "adv_id": None},
        "feed_action_domain_type": 1,
        "from_page": 1,
    }
    import json as _j
    状态, 回 = 网页凭据.取网页文本(
        "%s?g_tk=%s" % (_详情口, 凭据["bkn"]),
        _j.dumps(体), 头)
    if 状态 != 200:
        raise RuntimeError("详情被拒：HTTP %s" % 状态)
    if not isinstance(回, dict) or 回.get("retcode") not in (0, None):
        raise RuntimeError("详情被拒：retcode=%s %s"
                           % (回.get("retcode") if isinstance(回, dict) else "?",
                              回.get("message") if isinstance(回, dict) else ""))
    数据 = (回.get("data") or {})
    动 = (数据.get("feed") or {}).get("feed") or {}
    return {"tid": tid, "raw": 数据, "feed": 动,
            "comments": ((动.get("cell_comment") or {}).get("comments") or [])}


# ---------------------------------------------------------------------------
# 改说说权限（emotion_cgi_msgdetail_v6 + emotion_cgi_update，抄 php-qzone 的 updateRight）
# 两步：
#   1. GET emotion_cgi_msgdetail_v6?tid=... 拿当前说说全文（content / pic / richval …）
#   2. 重建全量 publish-shaped body，覆盖 ugc_right + allow_uins，POST emotion_cgi_update
# 为什么全量：CGI 不做部分 patch（少了 content 或 pic 就把它抹掉）。
# ---------------------------------------------------------------------------

_详情口 = "https://h5.qzone.qq.com/proxy/domain/taotao.qq.com/cgi-bin/emotion_cgi_msgdetail_v6"
_改口 = "https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com/cgi-bin/emotion_cgi_update"


def 改权限(端, tid, ugc_right, 目标=None):
    """改自己的说说的查看权限（1 所有人 / 4 好友 / 16 部分可见 / 64 仅自己 / 128 部分不可见）。"""
    tid = str(tid or "").strip()
    if not tid:
        raise ValueError("缺 tid")
    权 = int(ugc_right or 1)
    if 权 not in 权限值:
        raise ValueError("ugc_right 只能是 1 / 4 / 16 / 64 / 128")
    名单 = ""
    if 权 in (16, 128):
        名单 = "|".join(str(x) for x in (目标 or []) if str(x).isdigit())
        if not 名单:
            raise ValueError("ugc_right=16/128 时必须给 target_uins")

    凭据 = 网页凭据.取凭据(端, "qzone.qq.com")
    if not 凭据:
        raise RuntimeError("拿不到 p_skey，空间接口用不了")
    uin = str(凭据["uin"])

    # 第一步：拿详情（域名是 taotao.qq.com，**不带 qzone**，参照物 fetchQzoneMsgDetail 里写死）
    详情体 = {"tid": tid, "uin": uin, "t1_source": "1",
              "not_trunc_con": "1", "need_right": "1", "not_adapt_outpic": "1",
              "g_tk": str(凭据["bkn"])}
    状态1, 详 = 网页凭据.取网页文本(
        "%s?%s" % (_详情口, urllib.parse.urlencode(详情体)), None,
        网页凭据.请求头(凭据, uin, "https://user.qzone.qq.com/%s" % uin))
    if 状态1 != 200:
        raise RuntimeError("拉详情被拒：HTTP %s" % 状态1)
    码1 = 详.get("code") if isinstance(详, dict) else None
    if isinstance(码1, int) and 码1 != 0:
        raise RuntimeError("拉详情被拒：code=%s %s" % (码1, 详.get("message") or ""))
    内容 = 详.get("conlist") or []
    正文 = "".join(c.get("con") or "" for c in 内容 if isinstance(c, dict))
    图 = 详.get("pic") or []
    签 = []
    for p in 图:
        pid = str(p.get("pic_id") or "")
        if not pid:
            continue
        段 = pid.split(",")
        if len(段) >= 3 and 段[1] and 段[2]:
            签.append(pid)
    图文 = "\t".join(签)

    # 第二步：重建全量 body（对齐参照物 buildQzoneUpdatePayload 的必需字段）
    体 = {
        "syn_tweet_verson": "1", "paramstr": "1",
        "pic_template": str(详.get("pic_template") or ""),
        "richtype": str(详.get("richtype") or (1 if 签 else "")),
        "richval": 图文,
        "special_url": str(详.get("special_url") or ""),
        "subrichtype": str(详.get("subrichtype") or ""),
        "con": 正文, "feedversion": "1", "ver": "1",
        "ugc_right": str(权), "to_sign": "0", "who": "1",
        "hostuin": uin, "code_version": "1", "format": "json",
        "qzreferrer": "https://user.qzone.qq.com/%s" % uin,
        "tid": tid,
    }
    if 名单:
        体["allow_uins"] = 名单
    状态2, 回 = 网页凭据.取网页文本(
        _带令牌(_改口, 凭据["bkn"]), 体,
        网页凭据.请求头(凭据, uin, "https://user.qzone.qq.com/%s" % uin))
    if 状态2 != 200:
        raise RuntimeError("改权限被拒：HTTP %s" % 状态2)
    副 = 回.get("subcode") if isinstance(回, dict) else None
    if isinstance(副, int) and 副 != 0:
        raise RuntimeError("改权限被拒：subcode=%s %s" % (副, 回.get("message") or 回.get("msg") or ""))
    码 = 回.get("code") if isinstance(回, dict) else None
    if isinstance(码, int) and 码 != 0:
        raise RuntimeError("改权限被拒：code=%s %s" % (码, 回.get("message") or 回.get("msg") or ""))
    return {"tid": tid, "ugc_right": int(回.get("ugc_right") or 权)}
