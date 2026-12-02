#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""消息 域动作 —— 发消息（文本/段/带图/带文件）。

这块最复杂。能力分三路：
  · 纯文本 → `消息构造.构造请求(文, 群号=... | 用户号=...)`
  · 带图/语音 → `服务/媒体上传.请求上传 + 传字节 + 组图片元素` → `构造请求多段`
  · 文件（群走 闪传 / 私聊走 媒体上传.发私聊文件）

2026-11-27 重构：从 `编解码/造包/消息.py` 迁来（删掉编解码/造包/ 那层），
动作名保持 send_msg / send_group_msg / send_private_msg 三个都注册。
"""

import os
import urllib.parse

from .注册 import 动作
from ._跑 import _发包
from 编解码 import 消息构造
from 编解码 import 消息解析 as _解析
from 服务.规格 import 媒体上传
from 服务 import 闪传
import 日志控制  # noqa: E402  协议层顶层模块（由 协议端.py 的 sys.path 挂好）


@动作("send_msg", "send_group_msg", "send_private_msg")
def 发消息(端, params):
    """OneBot 消息 → 发出去。段的来源三种：段数组、纯文本、CQ 码（CQ 暂不支持）。"""
    编 = getattr(端, "编解码", None)
    if 编 is None:
        raise NotImplementedError("协议端没绑编解码器")
    动作名 = params.get("_action") or "send_msg"
    文本 = params.get("message") or params.get("raw_message")
    段们 = []
    if isinstance(文本, list):
        for 段 in 文本:
            if not isinstance(段, dict):
                raise NotImplementedError("消息段不是字典：%r" % (段,))
            _收段(段们, 段)
    elif isinstance(文本, str):
        段们.append(("text", 文本))
    if not 段们:
        raise NotImplementedError("消息是空的")

    群号 = params.get("group_id")
    # send_msg 不一定带 message_type：**给了 group_id 又没给 user_id 就当群**。
    # 以前只认 message_type=="group"，于是「带 group_id 的 send_msg」被判成私聊、
    # 报"私聊消息缺 user_id"（2026-11-20 用 base64 图片自测时撞到的）。
    是群 = (动作名 == "send_group_msg"
            or (动作名 == "send_msg"
                and (params.get("message_type") == "group"
                     or (params.get("group_id") and not params.get("user_id")))))
    if 是群:
        if not 群号:
            raise NotImplementedError("群消息缺 group_id")
        目标 = {"群号": int(群号)}
    else:
        用户号 = params.get("user_id")
        if not 用户号:
            raise NotImplementedError("私聊消息缺 user_id")
        目标 = {"用户号": int(用户号)}

    # ---- 私聊/群 文件：单独一条路（MessageBody 用 msgContent，不是 richText）----
    if any(类 == "file" for 类, _ in 段们):
        文件们 = [值 for 类, 值 in 段们 if 类 == "file"]
        路 = _图片段本地路径(文件们[0])
        if not 路:
            raise NotImplementedError("文件段缺本地文件路径：%r" % (文件们[0],))
        if 是群:
            # 群文件那条 highway 落不了库（见逆向笔记），群里发文件走「闪传」：
            # 0x93cf 建集合 → 0x93d0/0x93db → 0x12a9 + HTTPS sliceupload → 0x93d7 发到群。
            出 = 闪传.发闪传文件(端, 群号=int(目标.get("群号") or 0), 路径=路)
            日志控制.打("常规", "闪传 %s（%d 字节）→ 群 %s"
                        % (出["名称"], 出["字节"], 目标.get("群号")))
            # QQ Linux 客户端不认闪传卡片（它自己弹的就是那句"Linux、鸿蒙暂不支持"），
            # 所以群里还是发一条正常文本，把分享链接摆出来 —— 手机端点开能直接下。
            大小 = 出["字节"]
            可读 = ("%.1f KB" % (大小 / 1024.0)) if 大小 >= 1024 else ("%d 字节" % 大小)
            文 = "📎 %s（%s）\n%s" % (出["名称"], 可读, 出.get("分享链接") or "")
            body = 消息构造.构造请求(文, **目标)
            命令 = 消息构造.命令名
            return _发(端, 命令, body)
        对方uid = 编.取uid(int(目标.get("用户号") or 0)) or ""
        if not 对方uid:
            raise NotImplementedError("私聊发文件要先知道对方 uid（先让 TA 发条消息）")
        元素 = 媒体上传.发私聊文件(端, 目标.get("用户号"), 对方uid, 路)
        日志控制.打("常规", "发文件 %s" % os.path.basename(路))
        body = 消息构造.构造文件请求(
            元素, 用户号=目标.get("用户号"), 对方uid=对方uid)
        命令 = 消息构造.命令名
        return _发(端, 命令, body)

    # ---- 纯文本：快路 ----
    if not any(类 in ("image", "record", "face", "custom_face") for 类, _ in 段们):
        文 = "".join(值 for 类, 值 in 段们 if 类 == "text")
        if not 文:
            raise NotImplementedError("只支持非空文本消息")
        body = 消息构造.构造请求(文, **目标)
        return _发(端, 消息构造.命令名, body)

    # ---- 带图/语音/表情：逐段造元素 ----
    对方uid = ""
    if not 是群:
        对方uid = 编.取uid(目标.get("用户号")) or ""
        if not 对方uid:
            raise NotImplementedError("私聊发图要先知道对方 uid（先让 TA 发条消息）")
    元素们 = []
    for 类, 值 in 段们:
        if 类 == "text":
            if 值:
                元素们.append(消息构造.文本元素(值))
            continue
        if 类 == "face":
            # QQ 系统表情
            元素们.append(消息构造.表情元素(int(值 or 0)))
            continue
        if 类 == "custom_face":
            # 收藏表情：emoji_id 形如 `<uin>_0_0_0_<MD5HEX>_0_0`，取 MD5 段
            md5_hex = str(值.get("md5") or "")
            if not md5_hex and 值.get("emoji_id"):
                parts = str(值["emoji_id"]).split("_")
                if len(parts) >= 5:
                    md5_hex = parts[4]
            if not md5_hex or len(md5_hex) != 32:
                raise NotImplementedError("custom_face 段缺 md5 或 emoji_id：%r" % (值,))
            元素们.append(消息构造.自定义表情元素(
                bytes.fromhex(md5_hex),
                缩略图url=值.get("url") or "",
            ))
            continue
        路 = _图片段本地路径(值)
        if not 路:
            raise NotImplementedError("%s段缺本地文件路径：%r"
                                      % ("语音" if 类 == "record" else "图片", 值))
        种类 = "语音" if 类 == "record" else "图片"
        信息 = 媒体上传.看语音(路) if 种类 == "语音" else 媒体上传.看图(路)
        # 先问一句"服务端有没有同一份 md5"（tryFastUploadCompleted=1）。
        #   命中：回包里没有 uKey，图片元素（含 rkey）现成，发出去就能显示；
        #   没命中：回包给 uKey + 上传主机，得按 uKey 把字节 PUT 上去 ——
        #           那一步（highway）已经接上（媒体上传.传字节）。
        码, _树, 正文 = 媒体上传.请求上传(
            端, 信息, 群号=目标.get("群号", 0), 对方uid=对方uid,
            秒传=True, 种类=种类)
        if 码 is None:
            raise NotImplementedError("图片申请上传没等到应答：%s" % os.path.basename(路))
        if 码 != 0:
            raise NotImplementedError("图片申请上传被拒（业务码 %s）：%s"
                                      % (码, os.path.basename(路)))
        解析 = 媒体上传.解析上传回包(正文) or {}
        if not 解析.get("秒传命中"):
            说明 = 媒体上传.传字节(端, 信息, 解析, 群号=目标.get("群号", 0),
                                 种类=种类)
            日志控制.打("常规", "发%s上传 %s | %s"
                        % ("语音" if 种类 == "语音" else "图",
                           os.path.basename(路), 说明))
        元素们.append(媒体上传.组图片元素(正文, 目标.get("群号", 0), 种类=种类))
        if 信息.get("临时"):                  # 现场转出来的 silk，用完就删
            try:
                os.unlink(信息["临时"])
            except OSError:
                pass
    body = 消息构造.构造请求多段(
        元素们, 对方uid=对方uid, **目标)
    return _发(端, 消息构造.命令名, body)


def _发(端, cmd, body):
    """发消息类：cmd/body 已经造好，发出去 + 等应答 + 给回 message_id。"""
    import time as _t
    起 = _t.time()
    结果 = 端.钩子.发包(cmd, body, 想要回包=False)
    if 结果.get("error"):
        return {"status": "failed", "retcode": 1500,
                "message": "发包失败：%s" % (结果.get("message") or 结果["error"]),
                "data": None}
    应答 = 端._等应答(cmd, 8.0, 起=起)
    if 应答 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "发出去了但 8 秒没等到应答", "data": None}
    码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "发送被拒（errorCode=%s）" % 码, "data": None}
    # 发出去的那条消息的「客户端序号 / 随机 / 时间」要当场记下来（私聊撤回要）
    发信 = (消息构造.取发送参数(body) if cmd == 消息构造.命令名 else {})
    端._发信参数 = 发信
    # 真 message_id 在**应答**里：result=0、群/私聊序号（#11/#14）
    体 = 应答[1] if isinstance(应答, tuple) else 应答
    回执 = 消息构造.解发送回包(体) if cmd == 消息构造.命令名 else {}
    if 回执.get("result"):
        return {"status": "failed", "retcode": int(回执["result"]),
                "message": "发送被拒（result=%d）%s"
                           % (回执["result"], 回执.get("errMsg") or ""),
                "data": None}
    序号 = int(回执.get("群序号") or 回执.get("私聊序号") or 0)
    mid = int(发信.get("随机") or 0) & 0x7FFFFFFF or 序号
    # 记进消息索引：撤回 / 引用要用
    if mid and hasattr(端, "_记消息"):
        记 = {"群号": None, "序号": 序号,
              "发送者": int(端.取自己账号() or 0),
              "时间": int(回执.get("时间") or 发信.get("时间") or 0),
              "私聊": False,
              "随机": int(发信.get("随机") or 0),
              "客户端序号": int(发信.get("客户端序号") or 0),
              "用户号": None}
        # 索引塞进 _消息索引（和 _查消息 对得上）
        try:
            with 端._索引锁:
                端._消息索引[int(mid)] = 记
        except Exception:  # noqa: BLE001
            pass
    return {"status": "ok", "retcode": 0,
            "data": {"message_id": mid, "message_seq": 序号,
                     "sent": True}}


def _收段(段们, 段):
    """把一个 OneBot 消息段收进来。不认识的段如实报，别静默丢。"""
    类 = 段.get("type")
    数据 = 段.get("data") or {}
    if 类 == "text":
        段们.append(("text", 数据.get("text") or 段.get("text") or ""))
    elif 类 in ("image", "record", "file"):
        段们.append((类, 数据))
    elif 类 == "face":
        # QQ 系统表情（id 是数字）
        段们.append(("face", 数据.get("id")))
    elif 类 == "custom_face":
        # 收藏表情（emoji_id 或 md5）
        段们.append(("custom_face", 数据))
    else:
        raise NotImplementedError("还不支持 %s 段" % 类)


def _图片段本地路径(数据):
    """从图片段里找出本地文件路径。

    支持 file / path / url 三个键，file:// 前缀，以及 **base64://**。
    最后那个是必须的：机器人自己配图时走的就是 `{"file": "base64://…"}`，
    以前这里只认磁盘路径，于是"配图"永远报"图片段缺本地文件路径"。
    """
    for 键 in ("file", "path", "url"):
        值 = str((数据 or {}).get(键) or "")
        if not 值:
            continue
        if 值.startswith("base64://"):
            return 消息构造._落盘base64(值[9:])
        if 值.startswith("file://"):
            值 = urllib.parse.unquote(值[7:])
        if os.path.isfile(值):
            return 值
    return None


# ============================================================================
# 收藏表情 / 系统表情 独立动作
# ============================================================================

@动作("send_custom_face")
def 发收藏表情(端, params):
    """发一条只含收藏表情的消息（emoji_id 或 md5）。"""
    emoji_id = params.get("emoji_id") or ""
    md5_hex = str(params.get("md5") or "")
    if not md5_hex and emoji_id:
        parts = str(emoji_id).split("_")
        if len(parts) >= 5:
            md5_hex = parts[4]
    if not md5_hex or len(md5_hex) != 32:
        raise NotImplementedError("custom_face 缺 md5 或 emoji_id")
    元素 = 消息构造.自定义表情元素(bytes.fromhex(md5_hex))
    群号 = params.get("group_id")
    用户号 = params.get("user_id")
    编 = getattr(端, "编解码", None)
    对方uid = ""
    if 用户号 and 编:
        对方uid = 编.取uid(int(用户号)) or ""
    if 群号:
        body = 消息构造.构造请求多段([元素], 群号=int(群号))
    else:
        body = 消息构造.构造请求多段([元素], 用户号=int(用户号 or 0), 对方uid=对方uid)
    return _发(端, 消息构造.命令名, body)


@动作("fetch_sys_faces", "search_sys_faces")
def 拉系统表情(端, params):
    """拉 QQ 系统表情面板。"""
    模式 = params.get("mode") or "panel"
    if 模式 == "single":
        cmd, body = 消息构造.构造Oidb(0x9155, 1,
                                       消息构造._字节(1, str(params.get("face_id")).encode()))
    else:
        cmd, body = 消息构造.构造Oidb(
            0x9154, 1,
            b"".join([
                消息构造._变长(1, 1), 消息构造._变长(2, 1),
                消息构造._变长(3, 1), 消息构造._字节(4, 消息构造._字节(1, b"")),
            ]))
    码, 正文, _ = _发包(端, cmd, body)
    if 码:
        return {"status": "failed", "retcode": int(码), "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}


@动作("fetch_face_entity")
def 查单个表情(端, params):
    """查单个系统表情元数据（0x9155_1）。"""
    cmd, body = 消息构造.构造Oidb(0x9155, 1,
                                   消息构造._字节(1, str(params.get("face_id") or params.get("qsid")).encode()))
    码, 正文, _ = _发包(端, cmd, body)
    if 码:
        return {"status": "failed", "retcode": int(码), "data": None}
    return {"status": "ok", "retcode": 0,
            "data": _解析.转字典(正文 or b"") or {}}
