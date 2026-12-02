#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收藏表情（custom-face / 自定义表情）—— Faceroam.OpReq 一族。

对照 NRM 的 `protocol/src/oidb-services/custom-face/`（7 个服务）：
  · fetch-custom-face-list   Faceroam.OpReq opType=1  拿自己的收藏表情 id 列表
  · fetch-custom-face-detail 0x902e_1 opType=2        拿 {emojiId, md5} 的备注
  · modify-custom-face       0x902e_1 opType=3        改备注
  · delete-custom-face       Faceroam.OpReq opType=4  删
  · add-custom-face          ImgStore.BDHExpressionRoam + highway 上传
  · move-custom-face         0x902f                   移位置
  · order-custom-face        0x902f                   改顺序

目前先接 **3 个不用 highway 的**（fetch-list / fetch-detail / delete），
add/move/order 等真机跑通了再补。
"""

from .注册 import 动作
from ._跑 import _发包
from 编解码 import 消息构造
from 编解码 import 消息解析 as _解析
from 编解码.线格式层 import WireType_LengthDelimited as _LD, 线消息 as _线
from 编解码 import 消息构造 as _构造

FACEROAM_SERVICE = "Faceroam.OpReq"
CLIENT_VERSION = "10.0.26200"                  # NRM 硬编码抓包值
LIST_QQ_VERSION = "9.9.28-46928"               # 列表 inner 要带的 qqVersion


def _构造inner(带qq版=True):
    """Faceroam inner（field1=1, osVersion, [qqVersion]）。

    注意：列表（fetch-list）**带** qqVersion，删除（delete）**不带**。
    这不是随手写的，是 NRM 说 wire dump 里两者 inner 长度差 14 字节的直接来源。
    """
    内 = _构造._变长(1, 1) + _构造._字节(2, CLIENT_VERSION.encode("utf-8"))
    if 带qq版:
        内 += _构造._字节(3, LIST_QQ_VERSION.encode("utf-8"))
    return 内


def _FaceroamResp(正文):
    """FaceroamOpResp：{1: retCode, 2: message, 3: field3, 4: item{1: category, 2: totalCount, ...}}

    2026-11-27 真机观察（oidb_dump 裸发 Faceroam.OpReq opType=1）：
    hex 08 00 12 0c「操作成功」 18 01 22 12 1a 0d "qq_expression" 20 f4 03
    解出来：
        #1=0  retCode
        #2="操作成功"  message
        #3=1  field3
        #4={ #1: "qq_expression", #2: 500 }   ← item
    也就是说 category / totalCount 在 **item 内 #1 / #2**（不是 NRM 写的 #3/#4）。
    faceIds 不在这条响应里（可能要分页 / 另一条），先按"未接"如实报。
    """
    根 = _线.decode(正文 or b"")
    码, 消息 = 0, ""
    项 = {"faceIds": [], "category": "", "totalCount": 0}
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 == _LD:
            if f.字段号 == 2:
                消息 = (f.字节 or b"").decode("utf-8", "ignore")
            elif f.字段号 == 4:
                内 = _线.decode(f.字节 or b"")
                # 2026-11-27 真机（oidb_dump 裸发 Faceroam.OpReq opType=1）：
                # item = { 1: [faceIds...](repeated str), 3: category(str), 4: totalCount(int) }
                # NRM 的 proto-def 是对的（我之前手解把 0x1a 误读成顶层 #3）。
                for g in (内.全部字段 if 内 is not None else []):
                    if g.类型 == _LD:
                        if g.字段号 == 1:
                            项["faceIds"].append((g.字节 or b"").decode("utf-8", "ignore"))
                        elif g.字段号 == 3:
                            项["category"] = (g.字节 or b"").decode("utf-8", "ignore")
                    else:
                        if g.字段号 == 4:
                            项["totalCount"] = g.整数
        else:
            if f.字段号 == 1:
                码 = f.整数
    return 码, 消息, 项


@动作("get_favorite_stickers", "fetch_custom_face_list", "oidb_fetch_custom_face_list")
def 拉收藏表情列表(端, params):
    """拿当前账号的收藏表情 id 列表（Faceroam.OpReq opType=1）。"""
    自己 = int(端.取自己账号() or 0)
    if not 自己:
        raise NotImplementedError("还不知道自己的账号")
    体 = b"".join([
        _构造._字节(1, _构造inner(带qq版=True)),
        _构造._变长(2, 自己),
        _构造._变长(3, 1),           # opType=1
        _构造._变长(6, 1),
    ])
    try:
        码, 正文, 文 = _发包(端, FACEROAM_SERVICE, 体, 裸=True)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "拉收藏表情被拒：%s" % 文, "data": None}
    码2, 消息, 项 = _FaceroamResp(正文 or b"")
    if 码2:
        return {"status": "failed", "retcode": int(码2),
                "message": "拉收藏表情失败：%s" % (消息 or "无说明"),
                "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"face_ids": 项["faceIds"], "category": 项["category"],
                     "total_count": 项["totalCount"] or len(项["faceIds"])}}


@动作("delete_favorite_sticker", "delete_custom_face", "oidb_delete_custom_face")
def 删收藏表情(端, params):
    """删一个收藏表情（Faceroam.OpReq opType=4）。

    注意：delete 的 inner **不带 qqVersion**（只 field1=1 + osVersion）。
    """
    自己 = int(端.取自己账号() or 0)
    表情id = params.get("emoji_id") or params.get("face_id") or ""
    if not 表情id:
        raise NotImplementedError("删收藏表情缺 emoji_id")
    if not 自己:
        raise NotImplementedError("还不知道自己的账号")
    体 = b"".join([
        _构造._字节(1, _构造inner(带qq版=False)),
        _构造._变长(2, 自己),
        _构造._变长(3, 4),           # opType=4
        _构造._字节(5, _构造._字节(1, str(表情id).encode("utf-8"))),
    ])
    try:
        码, 正文, 文 = _发包(端, FACEROAM_SERVICE, 体, 裸=True)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "删收藏表情被拒：%s" % 文, "data": None}
    码2, 消息, _ = _FaceroamResp(正文 or b"")
    if 码2:
        return {"status": "failed", "retcode": int(码2),
                "message": "删收藏表情失败：%s" % (消息 or "无说明"),
                "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"deleted": True, "emoji_id": 表情id}}


@动作("add_favorite_sticker")
def 收藏表情(端, params):
    """把图片加进 QQ 收藏表情。

    参数：
      file / path   本地图片路径（机器侧 参数叫 file）
      image_bytes   直接给二进制（base64），跟 file 二选一
    """
    from 服务.表情 import 表情收藏
    路 = str(params.get("file") or params.get("path") or "").strip()
    if not 路:
        return {"status": "failed", "retcode": 1400,
                "message": "收藏表情要 file（本地图片路径）", "data": None}
    try:
        结果 = 表情收藏.收藏(端, 路)
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}


# ============================================================================
# 2026-11-27 补：表情回应（NRM 的 0x9082/3/4）
# ============================================================================

@动作("set_group_reaction")
def 设表情回应(端, params):
    """给群消息加表情回应（0x9082_1）。

    参数：group_id, message_seq, code（表情码，1-3 位数字=QQ 表情，更长=unicode）
    """
    取 = params.get
    code = str(取("code") or "1")
    类型 = 2 if len(code) > 3 else 1
    body = b"".join([
        消息构造._变长(2, int(取("group_id"))),
        消息构造._变长(3, int(取("message_seq") or 取("sequence"))),
        消息构造._字节(4, code.encode()),
        消息构造._变长(5, 类型),
    ])
    cmd, oidb = 消息构造.构造Oidb(0x9082, 1, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"表情回应被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"group_id": 取("group_id"),
                     "message_seq": 取("message_seq") or 取("sequence"),
                     "code": code, "emoji_type": 类型}}


@动作("delete_group_reaction", "unset_group_reaction")
def 撤表情回应(端, params):
    """撤回表情回应（0x9082_2）。"""
    取 = params.get
    code = str(取("code") or "1")
    类型 = 2 if len(code) > 3 else 1
    body = b"".join([
        消息构造._变长(2, int(取("group_id"))),
        消息构造._变长(3, int(取("message_seq") or 取("sequence"))),
        消息构造._字节(4, code.encode()),
        消息构造._变长(5, 类型),
    ])
    cmd, oidb = 消息构造.构造Oidb(0x9082, 2, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"撤表情回应被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"group_id": 取("group_id"),
                     "message_seq": 取("message_seq") or 取("sequence"),
                     "code": code}}


@动作("get_emoji_likes", "fetch_emoji_like", "get_msg_emoji_likes")
def 看表情回应者(端, params):
    """看谁对消息加了表情（0x9083_1）。"""
    取 = params.get
    body = b"".join([
        消息构造._变长(2, int(取("group_id"))),
        消息构造._变长(3, int(取("message_seq") or 取("sequence"))),
        消息构造._变长(4, int(取("emoji_type", 1))),
        消息构造._字节(5, str(取("emoji_id") or "1").encode()),
    ])
    if 取("cookie"):
        body += 消息构造._字节(6, str(取("cookie")).encode())
    body += 消息构造._变长(8, int(取("count", 20)))
    cmd, oidb = 消息构造.构造Oidb(0x9083, 1, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"查表情回应者被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


@动作("fetch_reaction_summary")
def 表情回应汇总(端, params):
    """消息的表情统计（0x9084_1）。"""
    取 = params.get
    body = b"".join([
        消息构造._变长(2, int(取("group_id"))),
        消息构造._变长(3, int(取("message_seq") or 取("sequence"))),
        消息构造._字节(4, str(取("emoji_id") or "").encode()),
        消息构造._变长(5, int(取("emoji_type", 0))),
        消息构造._变长(8, int(取("count", 20))),
        消息构造._变长(12, 12),
    ])
    cmd, oidb = 消息构造.构造Oidb(0x9084, 1, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"查表情汇总被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


# ============================================================================
# 2026-11-27 补：modify / fetch-detail / order / move
# ============================================================================

@动作("modify_custom_face")
def 改表情备注(端, params):
    """改收藏表情备注（0x902e_1 opType=3）。参数：emoji_id, md5, desc。"""
    取 = params.get
    entry = 消息构造._字节(1, 消息构造._字节(1, str(取("emoji_id")).encode()) +
                              消息构造._字节(2, str(取("md5")).encode())) + \
            消息构造._字节(2, str(取("desc") or "").encode())
    body = b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, b""),
        消息构造._变长(3, 3),
        消息构造._字节(5, entry),
        消息构造._变长(12, 1),
    ])
    cmd, oidb = 消息构造.构造Oidb(0x902e, 1, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"改备注被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"emoji_id": 取("emoji_id"), "desc": 取("desc")}}


@动作("fetch_custom_face_detail")
def 拉表情备注(端, params):
    """拉收藏表情备注（0x902e_1 opType=2）。参数：emoji_list=[{emoji_id, md5},...]。"""
    列表 = params.get("emoji_list") or []
    body = b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, b""),
        消息构造._变长(3, 2),
    ])
    for e in 列表:
        条 = 消息构造._字节(1, 消息构造._字节(1, str(e.get("emoji_id")).encode()) +
                              消息构造._字节(2, str(e.get("md5")).encode()))
        body += 消息构造._字节(4, 条)
    cmd, oidb = 消息构造.构造Oidb(0x902e, 1, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"查备注被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


@动作("order_custom_face")
def 表情移动指令(端, params):
    """发移动指令（0x902f_1，两步第一步）。参数：emoji_id, position。"""
    取 = params.get
    环境 = b"".join([
        消息构造._变长(1, 1024),
        消息构造._字节(2, b""),
        消息构造._字节(3, b"9.9.26"),
    ])
    body = b"".join([
        消息构造._字节(1, 环境),
        消息构造._字节(2, str(取("emoji_id")).encode()),
        消息构造._变长(3, int(取("position", 1))),
    ])
    cmd, oidb = 消息构造.构造Oidb(0x902f, 1, body)
    码, 正文, 文 = _发包(端, cmd, oidb)
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"移动指令被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"emoji_id": 取("emoji_id"), "position": 取("position", 1)}}


@动作("move_custom_face_to_front", "move_custom_face")
def 表情移动到最前(端, params):
    """完整两步流程：发指令（0x902f_1）→ 上传新顺序（0x902e_1 opType=2）。

    参数：emoji_id, emoji_list（完整列表，第一个会被移到最前）。
    """
    取 = params.get
    emoji_id = str(取("emoji_id"))
    emoji_list = 取("emoji_list") or []
    # 第1步
    环境 = b"".join([
        消息构造._变长(1, 1024),
        消息构造._字节(2, b""),
        消息构造._字节(3, b"9.9.26"),
    ])
    step1 = b"".join([
        消息构造._字节(1, 环境),
        消息构造._字节(2, emoji_id.encode()),
        消息构造._变长(3, 1),  # position=1
    ])
    cmd1, oidb1 = 消息构造.构造Oidb(0x902f, 1, step1)
    码1, _, _ = _发包(端, cmd1, oidb1)
    if 码1:
        return {"status": "failed", "retcode": int(码1),
                "message": f"第1步移动指令被拒：{码1}", "data": None}
    # 第2步
    body = b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, b""),
        消息构造._变长(3, 2),
    ])
    for e in emoji_list:
        条 = 消息构造._字节(1, str(e.get("emoji_id")).encode()) + \
             消息构造._字节(2, str(e.get("md5")).encode())
        body += 消息构造._字节(4, 条)
    cmd2, oidb2 = 消息构造.构造Oidb(0x902e, 1, body)
    码2, _, 文2 = _发包(端, cmd2, oidb2)
    if 码2:
        return {"status": "failed", "retcode": int(码2),
                "message": f"第2步上传被拒：{文2}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"emoji_id": emoji_id, "moved": True}}
