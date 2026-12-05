#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""媒体类接口 —— 现在是「图片上传第一步」的探针。

为什么先做这一段：发图/发语音/发文件都卡在同一个前置上 ——
要先向服务端申请上传，拿到 uKey 和上传主机，才谈得上把字节传上去。
这一段通了，后面 highway PUT 与「消息里带 MsgInfo」才有地方挂。
"""

import os

from .注册 import 动作
from 服务.规格 import 媒体上传
from 编解码 import 消息构造


@动作("q_raw_image_apply")

def _整(值):
    """能当 int 就当 int，不能就 0（params 里可能塞 '123abc' 这种）。"""
    try:
        return int(str(值 or "0").strip() or 0)
    except (TypeError, ValueError):
        return 0

def 图片申请上传(端, params):
    """申请一次图片上传 · 群用 0x11c4_100，私聊用 0x11c5_100。

    参数：
      path       本地图片路径
      group_id   群号 · 与 user_uid 二选一
      user_uid   私聊对方的 uid · u_xxx
      秒传       是否先问服务端"有没有同一份" · 缺省 True
    """
    路 = str(params.get("path") or "")
    if not 路:
        raise NotImplementedError("缺 path")
    信息 = 媒体上传.看图(路)
    群号 = int(params.get("group_id") or 0)
    对方 = str(params.get("user_uid") or "")
    if not 群号 and not 对方:
        raise NotImplementedError("缺 group_id 或 user_uid")

    秒传 = bool(params.get("秒传", True))
    码, 树, 原始 = 媒体上传.请求上传(端, 信息, 群号=群号, 对方uid=对方, 秒传=秒传)
    if 码 is None:
        return {"status": "failed", "retcode": 1500, "message": "没等到应答", "data": None}
    解析 = 媒体上传.解析上传回包(原始)
    # 命中秒传就顺手把消息元素组一遍（只组不发）—— 确认这条路真能走到 sendMsg
    if 解析.get("秒传命中"):
        try:
            元素 = 媒体上传.组图片元素(原始, 群号)
            解析["元素字节"] = len(元素)
        except Exception as e:  # noqa: BLE001
            解析["元素字节"] = "组元素失败：%s: %s" % (type(e).__name__, e)
    else:
        解析["元素字节"] = "秒传没命中 · 得先传字节"
    return {
        "status": "ok" if 码 == 0 else "failed",
        "retcode": 0 if 码 == 0 else int(码 or 0),
        "data": {
            "业务码": 码,
            "图片": {k: (v.hex() if isinstance(v, bytes) else v) for k, v in 信息.items()},
            "回包字节": len(原始),
            "回包十六进制": 原始.hex(),
            "解析": 解析,
        },
    }


@动作("q_highway_session")
def 高速会话(端, params):
    """只问一次 HttpConn.0x6ff_501，把会话和原始回包摊开看。"""
    import time as _t

    from 编解码.线格式层 import 线消息
    命令 = 媒体上传.高速命令名
    外壳 = 媒体上传.组会话请求()
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 12.0, 起=起)
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""
    内 = 线消息.decode(裸) if 裸 else None
    段们 = []
    if 内 is not None:
        包 = None
        for f in (内.全部字段 or []):
            if f.字段号 == 1281 and f.类型 == 2:
                包 = 线消息.decode(f.字节 or b"")
        if 包 is not None:
            for f in (包.全部字段 or []):
                段们.append({"号": f.字段号, "长度": len(f.字节) if f.类型 == 2 else f.整数})
    return {"status": "ok", "retcode": 0, "data": {
        "回包字节": len(裸),
        "回包十六进制": 裸.hex(),
        "外层字段": 段们,
    }}


@动作("q_highway_try")
def 试传一帧(端, params):
    """只传**第一块**，把每台上传主机的应答都摊开 —— 找对端口用。"""
    import hashlib as _h

    路 = str(params.get("path") or "")
    群号 = int(params.get("group_id") or 0)
    对方 = str(params.get("user_uid") or "")
    if not 路:
        raise NotImplementedError("缺 path")
    信息 = 媒体上传.看图(路)
    if params.get("clientSeq"):
        信息["clientSeq"] = _整(params["clientSeq"])
    if params.get("noNeedCompat"):
        信息["noNeedCompat"] = 1
    if params.get("requestId"):
        信息["requestId"] = _整(params["requestId"])
    码, _树, 正文 = 媒体上传.请求上传(端, 信息, 群号=群号, 对方uid=对方,
                                   request_id=int(params.get("requestId") or 1))
    解析 = 媒体上传.解析上传回包(正文) or {}
    种类 = params.get("服务种类")
    会话 = 媒体上传.取高速会话(端, 全服务=bool(params.get("全服务")),
                              服务种类=tuple(int(x) for x in 种类) if 种类 else None)
    if not 会话:
        return {"status": "failed", "retcode": 1500, "message": "没拿到会话", "data": None}
    解析["fileSha1"] = 信息.get("sha1") or b""
    扩展 = 媒体上传._组扩展(解析, 变体=str(params.get("变体") or ""))
    # 一份文件读两遍（一遍全量算 md5、一遍取首块）—— 大视频纯浪费 IO
    全量 = open(路, "rb").read()
    数据 = 全量[:媒体上传.高速块大小]
    文件md5 = _h.md5(全量).digest()
    命令号 = 媒体上传.群图命令号 if 群号 else 媒体上传.私聊图命令号
    if params.get("命令号"):
        命令号 = _整(params["命令号"])
    结果 = []
    目标们 = [(x[0], x[1]) for x in 会话["服务器"]]
    if params.get("用申请主机"):
        目标们 = [(媒体上传.小端点分(h["原始"]), h["port"])
                 for h in (解析.get("上传主机") or []) if h.get("子文件序号") == 100]
    for 址, 口 in 目标们:
        import time as _时
        票 = 会话["sigSession"]
        if params.get("变体") == "用sessionKey":
            票 = 会话.get("sessionKey") or 票
        elif params.get("变体") == "空票":
            票 = b""
        头 = 媒体上传._组头(端.账号, 命令号, os.path.getsize(路), 0, len(数据),
                           _h.md5(数据).digest(), 文件md5, 票, 扩展, int(_时.time()) % 1000,
                           变体=str(params.get("变体") or "").replace("用sessionKey", "").replace("空票", ""))
        帧 = 媒体上传._打包帧(头, 数据)
        try:
            状态, _头, 体 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=8.0)
        except OSError as e:
            结果.append({"址": "%s:%d" % (址, 口), "错": "%s: %s" % (type(e).__name__, e)})
            continue
        回, _ = 媒体上传._解帧(体)
        错误码 = None
        全头 = {}
        if 回:
            from 编解码.线格式层 import 线消息 as _线
            树 = _线.decode(回)
            for f in (树.全部字段 or []):
                if f.字段号 == 3 and f.类型 != 2:
                    错误码 = f.整数
                elif f.类型 == 2:
                    全头["#%d" % f.字段号] = (f.字节 or b"").hex()
                else:
                    全头["#%d" % f.字段号] = f.整数
        结果.append({"址": "%s:%d" % (址, 口), "状态": 状态,
                    "帧": bool(回), "errorCode": 错误码,
                    "头字段": 全头})
    return {"status": "ok", "retcode": 0, "data": {"会话": {"sig": len(会话["sigSession"]),
                                                          "服务器": len(会话["服务器"])},
                                                   "扩展": 扩展.hex(),
                                                   "试": 结果}}


@动作("q_file_apply")
def 试文件申请(端, params):
    """只跑 0xe37_1700 申请，把回包摊开 —— 对字段用（不传字节、不发消息）。

    直接走生产用的 `媒体上传.组文件申请`，免得探针跟正式代码各写一份、
    最后对出来的是探针那份的字段。参数：path · uid · 尾巴（hex，可选）
    """
    import time as _t

    路 = str(params.get("path") or "")
    if not 路:
        raise NotImplementedError("缺 path")
    对方 = str(params.get("uid") or "")
    if not 对方:
        raise NotImplementedError("缺 uid")
    自己 = 端.编解码.取uid(int(端.账号)) or ""
    信息 = 媒体上传.看图(路)
    尾 = None
    if params.get("尾巴"):
        尾 = bytes.fromhex(str(params["尾巴"]))

    内 = 媒体上传.组文件申请(自己, 对方, 信息, 尾巴=尾)
    命令, 外壳 = 消息构造.构造Oidb(3639, 1700, 内, 保留=0)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 15.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "无应答", "data": None}
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) or b""
    return {"status": "ok", "retcode": 0, "data": {
        "自己uid": 自己, "文件字节": 信息["size"],
        "请求体": 内.hex(),
        "回包字节": len(裸),
        "回包": 裸.hex(),
        "解": 媒体上传.解析文件申请(裸),
    }}


@动作("q_file_up")
def 试传文件块(端, params):
    """申请 + 拿第一块去撞每台主机 × 每种 uploadKey 写法，把应答摊开。

    参数：path · uid · 块（可选，默认 1024 字节）
    """
    import base64 as _b64
    import hashlib as _h
    import time as _t

    路 = str(params.get("path") or "")
    对方 = str(params.get("uid") or "")
    块长 = int(params.get("块") or 1024)
    if not 路 or not 对方:
        raise NotImplementedError("缺 path / uid")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    自己uid = 端.编解码.取uid(int(端.账号)) or ""
    命令, 外壳 = 消息构造.构造Oidb(3639, 1700,
                                  媒体上传.组文件申请(自己uid, 对方, 信息))
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 15.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0xe37_1700 无应答", "data": None}
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) or b""
    申请 = 媒体上传.解析文件申请(裸)
    if not 申请:
        return {"status": "failed", "retcode": 1501, "message": "回包解不出 upload 段",
                "data": {"回包": 裸.hex()[:400]}}
    种类 = params.get("服务种类")
    会话 = 媒体上传.取高速会话(端, 全服务=bool(params.get("全服务")),
                              服务种类=tuple(int(x) for x in 种类) if 种类 else None)
    块 = 数据[:块长]
    全md5 = _h.md5(数据).digest()
    键们 = [("220原文", 申请["平台键"]), ("200原文", 申请["fileAddon"].encode()), ("空", b"")]
    try:
        键们.append(("200解码", _b64.b64decode(申请["fileAddon"] + "=" * (-len(申请["fileAddon"]) % 4))))
    except Exception as e:  # noqa: BLE001
        键们.append(("200解码", b""))
        键们[-1] = ("200解码失败%s" % e, b"")
    # 文件回包给的主机 + 图片那条高速会话的主机：拿图片主机当对照，
    # 它们刚才对 1003 是 200，如果对 95 也 200 就说明「文件主机是另一套服务」，
    # 要是也 400 就说明「我们这个文件扩展本身编错了」。
    目集 = []
    for 址, 口 in 申请["主机们"] + list((会话 or {}).get("服务器") or []):
        if (址, 口) not in 目集:
            目集.append((址, 口))
    目标们 = 目集
    结果 = []
    for 键名, 键 in 键们:
        扩展 = 媒体上传.组文件扩展(信息, 申请, 端.账号, 键=键)
        for 址, 口 in 目标们:
            头 = 媒体上传._组头(端.账号, 媒体上传.文件上传命令号, len(数据), 0, len(块),
                              _h.md5(块).digest(), 全md5,
                              (会话 or {}).get("sigSession") or b"", 扩展, 0)
            帧 = 媒体上传._打包帧(头, 块)
            try:
                状态, _头段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=8.0)
            except OSError as e:
                结果.append({"键": 键名, "主机": "%s:%d" % (址, 口),
                            "错": "%s: %s" % (type(e).__name__, e)})
                continue
            回头, _ = 媒体上传._解帧(体段)
            根 = 媒体上传.线消息.decode(回头) if 回头 else None
            结果.append({"键": 键名, "主机": "%s:%d" % (址, 口), "状态": 状态,
                        "有帧": bool(回头),
                        "错误码": 媒体上传._取数(根, 3) if 根 else None,
                        "段状态": 媒体上传._取数(媒体上传._取子(根, 2), 5) if 根 else None,
                        "回包": (回头 or b"").hex()[:120]})
    return {"status": "ok", "retcode": 0, "data": {
        "fileId": 申请["fileId"], "已存在": 申请["已存在"],
        "fileAddon长度": len(申请["fileAddon"]), "平台键字节": len(申请["平台键"]),
        "主机们": 申请["主机们"], "有会话": bool(会话), "试": 结果}}


# ---------------------------------------------------------------- 私聊文件下载直链
# OIDB 0xE37_1200 —— 把 (fileUuid, fileHash) 换成 http://<server>:<port><url>。
# 字段号取自参照物 proto-defs/oidb-actions/media.ts 的 OidbPrivateFileDownloadReq：
#   体 { 1 subCommand=1200, 2:1, 14 body{10 receiverUid, 20 fileUuid, 30 type=2,
#        60 fileHash, 601 t2}, 101:3, 102:103, 200:1,
#        99999: 4 字节魔数 c0 85 2c 01 }   ← 服务端反序列化要这个魔数，别丢
# 应答 { 14 body{ 20 state, 30 result{ 20 server, 40 port, 50 url } } }
_私聊直链魔数 = bytes([0xC0, 0x85, 0x2C, 0x01])


@动作("get_private_file_url", "oidb_get_private_file_url")
def 私聊文件直链(端, params):
    """私聊文件下载链接。参数：file_id（=fileUuid）、file_hash（可选但通常必要）。

    发文件那条消息的 CQ 串里现在带 `file_id=` 和 `file_hash=`，直接拿来用。
    """
    import time as _t

    from 编解码 import 消息构造
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited as _LD

    文件id = str(params.get("file_id") or params.get("file") or "").strip()
    哈希 = str(params.get("file_hash") or params.get("hash") or "").strip()
    if not 文件id:
        raise NotImplementedError("缺 file_id（私聊文件消息里的 fileUuid）")
    自己 = 端.编解码.取uid(int(端.账号)) or ""
    if not 自己:
        raise NotImplementedError("还不知道自己的 uid")
    内 = b"".join([
        消息构造._字节(10, 自己.encode("utf-8")),
        消息构造._字节(20, 文件id.encode("utf-8")),
        消息构造._变长(30, 2),
        消息构造._字节(60, 哈希.encode("utf-8")) if 哈希 else b"",
        消息构造._变长(601, 0),
    ])
    体 = b"".join([
        消息构造._变长(1, 1200),
        消息构造._变长(2, 1),
        消息构造._字节(14, 内),
        消息构造._变长(101, 3),
        消息构造._变长(102, 103),
        消息构造._变长(200, 1),
        消息构造._字节(99999, _私聊直链魔数),
    ])
    命令, 外壳 = 消息构造.构造Oidb(3639, 1200, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 8.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "0xe37_1200 无应答（可能被限流，隔几秒再试）", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != _LD:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == _LD:
            正文 = f.字节 or b""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "私聊直链被拒（业务码=%s）" % 码, "data": None}
    外层 = 线消息.decode(正文)
    里 = None
    for f in (外层.全部字段 if 外层 is not None else []):
        if f.字段号 == 14 and f.类型 == _LD:
            里 = 线消息.decode(f.字节 or b"")
    if 里 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "回包里没有 body（%d 字节）" % len(正文 or b""), "data": None}
    结果 = None
    for f in 里.全部字段:
        if f.字段号 == 30 and f.类型 == _LD:
            结果 = 线消息.decode(f.字节 or b"")
    if 结果 is None:
        return {"status": "failed", "retcode": 1500,
                "message": "回包里没有 result（可能没有下载路由）", "data": None}
    服务端, 端口, 路径 = "", 0, ""
    for f in 结果.全部字段:
        if f.类型 == _LD:
            if f.字段号 == 20:
                服务端 = (f.字节 or b"").decode("utf-8", "replace")
            elif f.字段号 == 50:
                路径 = (f.字节 or b"").decode("utf-8", "replace")
        elif f.字段号 == 40:
            端口 = f.整数
    if not (服务端 and 端口 and 路径):
        return {"status": "failed", "retcode": 1500,
                "message": "回包缺 server/port/url：%r %r %r" % (服务端, 端口, 路径[:40]),
                "data": None}
    链接 = "http://%s:%d%s&isthumb=0" % (服务端, 端口, 路径)
    return {"status": "ok", "retcode": 0, "data": {"url": 链接}}


# ---------------------------------------------------------------- 图片 OCR（0xE07_0）
# 服务端自己去下载图片做 OCR，所以只要给一个它能拉的 URL（群里收到的图片 CQ 段里就有）。
# 字段号取自参照物 proto-defs/oidb-actions/ocr.ts：
#   req { 1 version=1, 2 client=0, 3 entrance=1,
#         10 ocrReqBody{ 1 imageUrl, 10 originMd5, 11/12/13/14 压缩后信息, 15 isCut } }
#   rsp { 1 retCode, 2 errMsg, 3 wording, 10 ocrRspBody{ 1 textDetections[]{1 文本, 2 置信度, 3 多边形}, 2 语言 } }
# 注意 uinForm 是 **false**（参照物注释里专门写了 NapCat 那边 cmd 写成 0xEB7 是笔误）。
@动作("oidb_image_ocr")
def 图片OCR(端, params):
    """对一张图做文字识别。参数：url（图片直链，群里收到的图片 CQ 段里那个 url）。

    回：texts[{text, confidence, coordinates}] + language；服务端拒了会给出它的说明。
    """
    import time as _t

    from 编解码 import 消息构造
    from 编解码.线格式层 import 线消息, WireType_LengthDelimited as _LD

    址 = str(params.get("url") or params.get("image_url") or params.get("file") or "").strip()
    if not 址.startswith("http"):
        raise NotImplementedError("缺 url（要服务端能下载的图片直链，http(s):// 开头）")
    内 = b"".join([
        消息构造._字节(1, 址.encode("utf-8")),
        消息构造._字节(10, b""),          # originMd5
        消息构造._字节(11, b""),
        消息构造._字节(12, b""),
        消息构造._字节(13, b""),
        消息构造._字节(14, b""),
        消息构造._变长(15, 0),            # isCut = false
    ])
    体 = b"".join([
        消息构造._变长(1, 1),             # version
        消息构造._变长(2, 0),             # client
        消息构造._变长(3, 1),             # entrance
        消息构造._字节(10, 内),
    ])
    命令, 外壳 = 消息构造.构造Oidb(3591, 0, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 20.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500,
                "message": "0xe07_0 无应答（OCR 是大请求，可能要等十几秒）", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != _LD:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == _LD:
            正文 = f.字节 or b""
    外层 = 线消息.decode(正文)
    业务码, 说明, 正文2 = 0, "", b""
    for f in (外层.全部字段 if 外层 is not None else []):
        if f.类型 == _LD:
            if f.字段号 == 2:
                说明 = (f.字节 or b"").decode("utf-8", "replace")
            elif f.字段号 == 3 and not 说明:
                说明 = (f.字节 or b"").decode("utf-8", "replace")
            elif f.字段号 == 10:
                正文2 = f.字节 or b""
        elif f.字段号 == 1:
            业务码 = f.整数
    if 码 or 业务码:
        return {"status": "failed", "retcode": int(码 or 业务码),
                "message": "OCR 被拒：%s" % (说明 or "服务端没给说明"),
                "data": {"msf": int(码), "业务码": int(业务码)}}
    结果 = 线消息.decode(正文2)
    条们, 语言 = [], ""
    for f in (结果.全部字段 if 结果 is not None else []):
        if f.类型 == _LD and f.字段号 == 1:
            条 = 线消息.decode(f.字节 or b"")
            if 条 is None:
                continue
            文本, 置信 = "", 0
            点们 = []
            for g in 条.全部字段:
                if g.类型 == _LD:
                    if g.字段号 == 1:
                        文本 = (g.字节 or b"").decode("utf-8", "replace")
                    elif g.字段号 == 3:
                        多 = 线消息.decode(g.字节 or b"")
                        for h in (多.全部字段 if 多 is not None else []):
                            if h.类型 == _LD and h.字段号 == 1:
                                点 = 线消息.decode(h.字节 or b"")
                                x = y = 0
                                for k in (点.全部字段 if 点 is not None else []):
                                    if k.类型 == _LD:
                                        continue
                                    if k.字段号 == 1:
                                        x = k.整数
                                    elif k.字段号 == 2:
                                        y = k.整数
                                点们.append({"x": x, "y": y})
                elif g.字段号 == 2:
                    置信 = g.整数
            条们.append({"text": 文本, "confidence": 置信, "coordinates": 点们})
        elif f.类型 == _LD and f.字段号 == 2:
            语言 = (f.字节 or b"").decode("utf-8", "replace")
    return {"status": "ok", "retcode": 0,
            "data": {"texts": 条们, "language": 语言,
                     "全文": "\n".join(x["text"] for x in 条们 if x["text"])}}
