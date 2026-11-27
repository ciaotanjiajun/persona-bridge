#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""别名 / 顺手补 OneBot v11 标准动作 —— 一个动作十几行，别为它单起一套实现。

这些接口看起来「没做」，其实能力早就在了，只是 OneBot 那边叫另一个名字：

    get_version_info          → get_version
    get_group_at_all_remain   → get_at_all_remain
    get_group_root_files      → get_group_files_by_folder（folder 固定 "/"）
    upload_private_file       → send_private_msg 带 file 段（走 0xe37_1700 + highway 95）
    can_send_image / _record  → 恒 true（能力确实有，发图/发语音都实测过）

约定：别名**不复制实现**，直接转调 端.处理动作(目标, 参数)。这样以后改真身，
别名自动跟着变 —— 复制一份的话迟早两边跑偏（群文件那套就吃过这个亏）。
"""

from .注册 import 动作


def _转(端, 目标, 参数):
    """把请求原样转给另一个动作。"""
    return 端.处理动作(目标, dict(参数 or {}))


@动作("get_version_info")
def 版本信息(端, params):
    """= get_version（app_name / app_version / protocol_version）。"""
    return _转(端, "get_version", params)


@动作("get_group_at_all_remain")
def 群艾特全体剩余(端, params):
    """= get_at_all_remain。"""
    return _转(端, "get_at_all_remain", params)


@动作("get_group_root_files")
def 群根目录文件(端, params):
    """= get_group_files_by_folder，folder 固定根目录 "/"。

    ⚠ 坑：根目录必须传 "/"，传空串只回总数、entries 空（老账，见 服务/群文件/文件列表.py）。
    """
    参数 = dict(params or {})
    参数["folder"] = "/"
    参数.pop("folder_id", None)
    结果 = _转(端, "get_group_files_by_folder", 参数)
    # OneBot 的根目录接口把两类分开给：files / folders
    if 结果.get("status") == "ok" and isinstance(结果.get("data"), list):
        条们 = 结果["data"]
        结果 = dict(结果)
        结果["data"] = {"files": [x for x in 条们 if x.get("type") == 1],
                        "folders": [x for x in 条们 if x.get("type") != 1]}
    return 结果


@动作("upload_private_file")
def 私聊传文件(端, params):
    """= 私聊发文件。参数：user_id · file（本地路径）· name（可选，只用于展示）。

    真正的上传在 服务/媒体上传.py（0xe37_1700 申请 → highway commandId 95 → FileExtra），
    2026-11-22 实测通过（99 B 与 300 KB 各一次）。
    """
    用户号 = params.get("user_id")
    路 = params.get("file") or params.get("path") or ""
    if not 用户号:
        raise NotImplementedError("缺 user_id")
    if not 路:
        raise NotImplementedError("缺 file（本地路径）")
    return _转(端, "send_private_msg", {
        "user_id": 用户号,
        "message": [{"type": "file", "data": {"file": 路}}],
    })


@动作("can_send_image")
def 能发图(端, params):
    """恒 true —— 发图（新图 highway 真上传 + 秒传）已实测。"""
    return {"status": "ok", "retcode": 0, "data": {"yes": True}}


@动作("can_send_record")
def 能发语音(端, params):
    """恒 true —— 语音 PTT 已实测（commandId 群 1008 私聊 1007）。"""
    return {"status": "ok", "retcode": 0, "data": {"yes": True}}


@动作("get_web_credentials")
def 网页凭据(端, params):
    """NRM 那边叫 get_web_credentials，我们叫 get_cookies —— 名字不一样能力一样。

    platform: qzone / qun / default（NRM 的 Nrm-web-credentials 的参数）
    我们的 _网页凭据(端, 域名) 直接按域名取，这里做映射。
    """
    平台 = str(params.get("platform") or params.get("domain") or "default").lower()
    域名 = {"qzone": "qzone.qq.com", "qun": "qun.qq.com"}.get(平台, "qun.qq.com")
    return _转(端, "get_cookies", {"domain": 域名})


@动作("get_qzone_feed")
def 空间说说列表(端, params):
    """NRM 的 qzone_list / get_qzone_feed，= get_qzone_feeds（列表，不是详情）。"""
    return _转(端, "get_qzone_feeds", params)


@动作("get_group_requests")
def 加群请求列表(端, params):
    """机器侧 `get_group_requests`（数据/伊蕾娜/自定义动作/请求审批.py）。

    两路合并：
      1. SQLite 请求表（OneBot request 事件到达时 _记请求 记的）—— 简单稳
      2. OIDB 0x10c0（主收件箱 / 低优先级）—— 服务端兜底，没事件也能拉到
    """
    转 = []
    持 = getattr(端, "持久", None)
    if 持:
        for r in 持.查请求(kind="group", 状态="pending",
                          条数=int(params.get("count") or 50)):
            转.append({
                "flag": r.get("flag") or "",
                "user_id": r.get("user_id") or 0,
                "nickname": r.get("comment") or "",
                "group_id": r.get("group_id") or 0,
                "sub_type": r.get("sub_type") or "add",
                "time": r.get("time") or 0,
            })
    if 转:
        return {"status": "ok", "retcode": 0, "data": 转, "来源": "请求表"}
    # 走 OIDB 兜底（service get_group_system_msg）
    r = _转(端, "get_group_system_msg", params)
    if r.get("status") != "ok":
        return r
    原 = r.get("data") or {}
    # 转字典是通用 protobuf→dict，#1 重复 → {1: [...], 2: cursor, ...}
    # #1 是 requests 数组，每个 item #4 群 / #5 目标 / #6 邀请人
    转 = []
    请求 = []
    if isinstance(原, dict):
        for k, v in 原.items():
            if k in ("1", 1) and isinstance(v, list):
                请求 = v
    elif isinstance(原, list):
        请求 = 原
    for 条 in 请求:
        if not isinstance(条, dict):
            continue
        取 = lambda d, k: ((d.get(k) or [None])[0] if isinstance(d, dict) else None)
        群 = 取(条, "4") or {}
        目标 = 取(条, "5") or {}
        邀 = 取(条, "6") or {}
        # 目标 #1 是 uid（u_xxx），机器侧期望 user_id 是 uin —— 用 编解码.取uin 映射
        目标uid = 取(目标, "1")
        目标uin = 目标uid
        编 = getattr(端, "编解码", None)
        if 编 and isinstance(目标uid, str) and 目标uid.startswith("u_"):
            目标uin = 编.取uin(目标uid) or 目标uid
        转.append({
            "sequence": 取(条, "1"),
            "event_type": 取(条, "2"),
            "group_id": 取(群, "1"),
            "group_name": 取(群, "2"),
            "user_id": 目标uin,
            "uid": 目标uid,
            "nickname": 取(目标, "2"),
            "invitor_id": 取(邀, "1"),
            "invitor_nickname": 取(邀, "2"),
            "comment": 取(条, "10"),
        })
        # 顺手记 uid 映射，方便后续 set_group_add_request 能用
        编 = getattr(端, "编解码", None)
        if 编 and isinstance(目标uid, str) and 目标uid.startswith("u_"):
            编.记uid(目标uin if isinstance(目标uin, int) else 0, 目标uid)
    return {"status": "ok", "retcode": 0, "data": 转, "raw": 原}


@动作("get_friend_requests")
def 好友申请列表(端, params):
    """从 SQLite 请求表拉 pending 的 friend request（OneBot request 事件到达时记的）。

    参照物 NRM **没有主动拉的 OIDB**（QQ 只在 friend_request 事件到达时推）。
    我们就把事件记到 请求表（528/35 好友申请 → _好友申请事件 → _记请求），
    这里再读出来。没数据就空列表 —— 不假装有。
    """
    持 = getattr(端, "持久", None)
    if not 持:
        return {"status": "failed", "retcode": 1500,
                "message": "持久化没起来（协议端.db 没建）", "data": []}
    行 = 持.查请求(kind="friend", 状态="pending",
                  条数=int(params.get("count") or 50))
    # 机器侧 期望的 data 是 [{nickname, user_id, flag}, ...]
    out = []
    for r in 行:
        out.append({
            "flag": r.get("flag") or "",
            "user_id": r.get("user_id") or 0,
            "nickname": r.get("comment") or "",
            "comment": r.get("comment") or "",
            "sub_type": r.get("sub_type") or "add",
            "time": r.get("time") or 0,
        })
    return {"status": "ok", "retcode": 0, "data": out}
