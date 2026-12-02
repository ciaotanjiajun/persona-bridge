#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""空间 域接口 —— 说说发/删/列。

这一片**不走 trpc**，走的是 h5.qzone 的 HTTP CGI（见 服务/空间说说.py）。
接口目录里那条 `post_qzone_feed` 早就写着「走 Qzone 网页接口，不经过 NT 注入，
也不需要 JS 桥」，今天把它证了：0x102a_1 + 0x102a_0 拿到 p_skey，
剩下全是普通表单 POST。
"""

from .注册 import 动作
from 服务.空间 import 空间说说


@动作("send_qzone_msg", "post_qzone_feed")
def 发说说(端, params):
    """发表说说。

    参数：
      content      正文
      ugc_right    1 所有人 · 4 好友 · 16 部分可见 · 64 仅自己 · 128 部分不可见
      target_uins  16/128 时的名单
      images       本地图片路径列表（会先传到空间相册换 richval，2026-11-21 已接上）
    """
    try:
        结果 = 空间说说.发布(
            端,
            params.get("content") or params.get("text") or "",
            图片=params.get("images") or params.get("pics") or [],
            权限=int(params.get("ugc_right") or 1),
            目标=params.get("target_uins") or [],
        )
    except NotImplementedError as e:
        return {"status": "failed", "retcode": 1404, "message": str(e), "data": None}
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("delete_qzone_msg")
def 删说说(端, params):
    """按 tid 删说说。只删得掉本号自己发的。"""
    try:
        结果 = 空间说说.删除(端, params.get("tid") or "")
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


# 说说列表与好友动态都在 协议端.py 的内建分支里（那边参数更全、还带 legacy 路由）。
# 这两个名字**不要再在注册表里重复实现** —— 分发先命中内建，注册表这份永远不执行，
# 只会让人以为"改了没生效"。同一件事一份实现就够了。


@动作("like_qzone", "unlike_qzone")
def 赞说说(端, params):
    """给别人（或自己）的说说点/取消赞。

    参数：
      user_id / target_uin   说说主人的 uin
      tid                    说说 id（get_qzone_feeds / get_qzone_msg_list 回来有）
      abstime / created_time 那条说说的发布时间（秒，不知道就 0）
    """
    目标 = str(params.get("user_id") or params.get("target_uin") or "").strip()
    tid = str(params.get("tid") or params.get("id") or "").strip()
    if not 目标 or not tid:
        return {"status": "failed", "retcode": 1400,
                "message": "赞说说要 user_id（说说主人）和 tid", "data": None}
    开 = params.get("_action") != "unlike_qzone"
    try:
        结果 = 空间说说.点赞(
            端, 目标, tid, 开=开,
            发布时间=int(params.get("abstime") or params.get("created_time") or 0),
        )
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("get_qzone_detail")
def 看说说详情(端, params):
    """某条说说的详情（含评论）。tid 必须是 24 位十六进制。"""
    tid = str(params.get("tid") or params.get("id") or "").strip()
    if not tid:
        return {"status": "failed", "retcode": 1400,
                "message": "看详情要 tid", "data": None}
    try:
        结果 = 空间说说.详情(端, tid)
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("set_qzone_right")
def 改说说权限(端, params):
    """改说说的查看权限（1/4/16/64/128）。ugc_right=16/128 时要 target_uins。"""
    tid = str(params.get("tid") or params.get("id") or "").strip()
    if not tid:
        return {"status": "failed", "retcode": 1400,
                "message": "改权限要 tid", "data": None}
    try:
        结果 = 空间说说.改权限(
            端, tid,
            int(params.get("ugc_right") or 1),
            目标=params.get("target_uins") or params.get("allow_uins") or [],
        )
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}
