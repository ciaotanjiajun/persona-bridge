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
    from 服务 import 表情收藏
    路 = str(params.get("file") or params.get("path") or "").strip()
    if not 路:
        return {"status": "failed", "retcode": 1400,
                "message": "收藏表情要 file（本地图片路径）", "data": None}
    try:
        结果 = 表情收藏.收藏(端, 路)
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    return {"status": "ok", "retcode": 0, "data": 结果}
