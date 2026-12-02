#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群文件 域动作 —— 只做三件事：归一参数、调服务、翻成 OneBot 字典。

协议细节全在 `服务/群文件/*`（一个服务一个文件）。
这一层以前混着拼字节和掏字段号，现在没有了 —— 参照物也是这么分的
（`onebot/src/actions/group-file.ts` ↔ `protocol/src/oidb-services/group-file/*`）。
"""

import 服务

from .注册 import 动作
from 服务.规格 import 规格定义
from 编解码 import 消息构造
from 编解码.线格式层 import WireType_LengthDelimited, 线消息


def _备():
    """第一次用的时候把服务层装进注册表（幂等）。"""
    if not 服务.表:
        服务.载入()
    return 服务.表


def _跑(端, 名字, 参数, 超时=8.0):
    _备()
    规格 = 服务.拿(名字)
    if 规格 is None:
        raise NotImplementedError("服务层里没有「%s」" % 名字)
    return 规格定义.执行(端, 规格, 参数, 超时=超时)


def _失败(结果):
    return {"status": "failed", "retcode": int(结果.get("业务码") or 1500) or 1500,
            "message": 结果.get("错误") or "调用失败", "data": None}


@动作("get_group_file_count")
def 群文件数(端, params):
    """群文件数量 / 上限 —— 0x6d8_2。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    结果 = _跑(端, "文件数量", {"group_id": 群号, "bus_id": params.get("bus_id") or 102})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("get_group_file_system_info")
def 群文件空间(端, params):
    """群文件空间 —— 0x6d8_3（总容量 / 已用）。"""
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    结果 = _跑(端, "文件空间", {"group_id": 群号})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("get_group_files_by_folder", "get_group_files", "q_raw_files")
def 群文件列表(端, params):
    """列群文件 —— 0x6d8_1，自动翻页（用服务端给的 #13 游标）。

    参数：group_id、folder（默认 "/" 根目录）、count（每页条数，默认 20）。
    按用户要求不设总条数上限，翻到 is_end 为止。
    """
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    目录 = params.get("folder") or "/"
    每页 = int(params.get("count") or 20)
    起点 = int(params.get("start") or 0)
    文件们 = []
    总数 = 0
    while True:
        结果 = _跑(端, "文件列表", {"group_id": 群号, "folder": 目录,
                                    "count": 每页, "start": 起点})
        if not 结果["ok"]:
            if 文件们:
                return {"status": "ok", "retcode": 0,
                        "data": 文件们, "message": 结果["错误"]}
            return _失败(结果)
        数据 = 结果["数据"]
        总数 = 数据.get("total") or 总数
        本页 = 数据.get("items") or []
        文件们.extend(本页)
        if 数据.get("is_end") or not 本页:
            break
        下一 = 数据.get("next_start") or 0
        起点 = 下一 if 下一 > 起点 else 起点 + len(本页)
    return {"status": "ok", "retcode": 0, "data": 文件们,
            "message": "共 %d 条" % 总数 if 总数 else ""}


@动作("get_group_file_url", "q_raw_file_url")
def 群文件链接(端, params):
    """群文件下载链接 —— 0x6d6_2。

    服务层只回 dns + 路径，这里拼 URL（参照物 composeGroupFileUrl）：
        https://{dns}/ftn_handler/{hex}/?fname={file_id}
    """
    群号 = int(params.get("group_id") or 0)
    文件id = str(params.get("file_id") or "")
    if not 群号 or not 文件id:
        raise NotImplementedError("缺 group_id / file_id（file_id 用群文件列表拿）")
    结果 = _跑(端, "下载链接", {"group_id": 群号, "file_id": 文件id,
                                "bus_id": params.get("bus_id") or 102,
                                "url_type": params.get("url_type") or 0})
    if not 结果["ok"]:
        return _失败(结果)
    数据 = 结果["数据"]
    return {"status": "ok", "retcode": 0, "data": {
        "file_id": 文件id,
        "url": "https://%s/ftn_handler/%s/?fname=%s"
               % (数据["dns"], 数据["path_hex"], 文件id),
        "dns": 数据["dns"],
    }}


@动作("delete_group_file")
def 删群文件(端, params):
    """删群文件 —— 0x6d6_3（要管理员）。"""
    群号 = int(params.get("group_id") or 0)
    文件id = str(params.get("file_id") or "")
    if not 群号 or not 文件id:
        raise NotImplementedError("缺 group_id / file_id")
    结果 = _跑(端, "删除文件", {"group_id": 群号, "file_id": 文件id,
                                "bus_id": params.get("bus_id") or 102})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("rename_group_file")
def 改名群文件(端, params):
    """群文件改名 —— 0x6d6_4（要管理员）。"""
    群号 = int(params.get("group_id") or 0)
    文件id = str(params.get("file_id") or "")
    新名 = str(params.get("new_name") or params.get("name") or "")
    if not (群号 and 文件id and 新名):
        raise NotImplementedError("缺 group_id / file_id / new_name")
    结果 = _跑(端, "文件改名", {"group_id": 群号, "file_id": 文件id, "new_name": 新名,
                                "parent": params.get("parent") or "/",
                                "bus_id": params.get("bus_id") or 102})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("move_group_file")
def 移动群文件(端, params):
    """移动群文件到别的目录 —— 0x6d6_5（要管理员）。"""
    群号 = int(params.get("group_id") or 0)
    文件id = str(params.get("file_id") or "")
    目标 = str(params.get("target") or params.get("folder") or "")
    if not (群号 and 文件id and 目标):
        raise NotImplementedError("缺 group_id / file_id / target（目标目录 id）")
    结果 = _跑(端, "移动文件", {"group_id": 群号, "file_id": 文件id, "target": 目标,
                                "parent": params.get("parent") or "/",
                                "bus_id": params.get("bus_id") or 102})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("create_group_file_folder")
def 建群目录(端, params):
    """新建群文件目录 —— 0x6d7_0（要管理员）。"""
    群号 = int(params.get("group_id") or 0)
    名字 = str(params.get("name") or params.get("folder_name") or "")
    if not (群号 and 名字):
        raise NotImplementedError("缺 group_id / name")
    结果 = _跑(端, "新建目录", {"group_id": 群号, "name": 名字,
                                "parent": params.get("parent") or "/"})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("delete_group_file_folder")
def 删群目录(端, params):
    """删除群文件目录 —— 0x6d7_1（要管理员）。"""
    群号 = int(params.get("group_id") or 0)
    目录 = str(params.get("folder_id") or "")
    if not (群号 and 目录):
        raise NotImplementedError("缺 group_id / folder_id")
    结果 = _跑(端, "删除目录", {"group_id": 群号, "folder_id": 目录})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("rename_group_file_folder")
def 目录改名(端, params):
    """群文件目录改名 —— 0x6d7_2（要管理员）。"""
    群号 = int(params.get("group_id") or 0)
    目录 = str(params.get("folder_id") or "")
    新名 = str(params.get("new_name") or params.get("name") or "")
    if not (群号 and 目录 and 新名):
        raise NotImplementedError("缺 group_id / folder_id / new_name")
    结果 = _跑(端, "目录改名", {"group_id": 群号, "folder_id": 目录, "new_name": 新名})
    if not 结果["ok"]:
        return _失败(结果)
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("upload_group_file")
def 传群文件(端, params):
    """把本地文件传进群文件 —— 0x6d6_0 申请 + highway commandId=71。

    参数：group_id · file（本地路径，也认 file://）· name（可选，改名用）· folder（可选）
    回：{"file_id": ...}（OneBot 侧 upload_group_file 就只回这个）
    """
    import os as _os

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = str(params.get("file") or params.get("path") or "")
    if not (群号 and 路):
        raise NotImplementedError("缺 group_id / file")
    if 路.startswith("file://"):
        路 = 路[7:]
    路 = _os.path.abspath(路)
    if not _os.path.isfile(路):
        raise NotImplementedError("本地找不到这个文件：%s" % 路)
    文件id = 媒体上传.发群文件(端, 群号, 路,
                           文件夹=str(params.get("folder") or params.get("folder_id") or "/"),
                           名字=params.get("name"))
    return {"status": "ok", "retcode": 0, "data": {"file_id": 文件id}}


@动作("q_group_file_apply")
def 试群文件申请(端, params):
    """只跑 0x6d6_0 申请，把回包摊开（不传字节、群文件列表里也还看不见）。

    参数：group_id · file · app_id / entrance / name 可覆盖
    """
    import os as _os

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = str(params.get("file") or "")
    if not (群号 and 路):
        raise NotImplementedError("缺 group_id / file")
    路 = _os.path.abspath(路)
    信息 = 媒体上传.看图(路)
    参 = {
        "group_id": 群号, "name": str(params.get("name") or 信息["name"]),
        "size": 信息["size"], "sha1": 信息["sha1"], "md5": 信息["md5"],
        "folder_id": str(params.get("folder") or "/"),
    }
    if params.get("app_id"):
        参["app_id"] = int(params["app_id"])
    if params.get("entrance") is not None:
        参["entrance"] = int(params["entrance"])
    结果 = _跑(端, "上传文件", 参, 超时=15.0)
    if not 结果["ok"]:
        出 = _失败(结果)
        出["data"] = {"原文": (结果.get("原文") or b"").hex()[:300]}
        return 出
    return {"status": "ok", "retcode": 0, "data": 结果["数据"]}


@动作("q_group_file_up")
def 试群文件传字节(端, params):
    """分析用：申请 → 给每台会话主机各传第一块（commandId 71）→ 摊开应答。

    参数：group_id · file · 块（可选，默认 1024）
    """
    import hashlib as _h
    import os as _os
    import time as _t

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    块长 = int(params.get("块") or 1024)
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    申请 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                "size": 信息["size"], "sha1": 信息["sha1"],
                                "md5": 信息["md5"], "folder_id": "/"})
    if not 申请["ok"]:
        return _失败(申请)
    申 = 申请["数据"]
    会话 = 媒体上传.取高速会话(端)
    扩展 = 媒体上传.组群文件扩展(信息, 申, 端.账号, 群号)
    块 = 数据[:块长]
    目标们 = []
    if 申.get("主机") and 申.get("端口"):
        目标们.append((申["主机"], int(申["端口"])))
    for 址, 口 in (会话 or {}).get("服务器") or []:
        if (址, 口) not in 目标们:
            目标们.append((址, 口))
    结果 = []
    for 址, 口 in 目标们:
        起 = _t.time()
        头 = 媒体上传._组头(端.账号, 媒体上传.群文件上传命令号, len(数据), 0, len(块),
                          _h.md5(块).digest(), 信息["md5"],
                          (会话 or {}).get("sigSession") or b"", 扩展, 0)
        帧 = 媒体上传._打包帧(头, 块)
        try:
            状态, _头段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=10.0)
        except OSError as e:
            结果.append({"主机": "%s:%d" % (址, 口), "错": "%s: %s" % (type(e).__name__, e),
                        "耗时": round(_t.time() - 起, 1)})
            continue
        回头, _ = 媒体上传._解帧(体段)
        根 = 媒体上传.线消息.decode(回头) if 回头 else None
        结果.append({"主机": "%s:%d" % (址, 口), "状态": 状态, "有帧": bool(回头),
                    "错误码": 媒体上传._取数(根, 3) if 根 else None,
                    "段状态": 媒体上传._取数(媒体上传._取子(根, 2), 5) if 根 else None,
                    "回包": (回头 or b"").hex()[:160],
                    "耗时": round(_t.time() - 起, 1)})
    return {"status": "ok", "retcode": 0, "data": {
        "file_id": 申["file_id"], "已存在": 申["已存在"],
        "check_key长度": len(申["check_key"]), "file_key长度": len(申["file_key"]),
        "申请主机": "%s:%d" % (申["主机"], 申["端口"]), "会话": (会话 or {}).get("服务器"),
        "试": 结果}}


@动作("q_group_file_var")
def 试群文件变体(端, params):
    """分析用：对同一份文件挨个试群扩展的编法，看哪一种能让服务端真的收下字节。

    判据：每传完一遍就重新申请一次 0x6d6_0，回包 `已存在=True` 就说明字节落地了。
    参数：group_id · file
    """
    import hashlib as _h
    import os as _os
    import random as _rnd

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    会话 = 媒体上传.取高速会话(端)
    if not 会话:
        return {"status": "failed", "retcode": 1500, "message": "取不到高速会话", "data": None}
    址, 口 = 会话["服务器"][0]
    结果 = []
    for 名, 改 in (("现状", {}), ("unknown200=1", {"unknown200": 1}),
                 ("checkKey=sha1", {"checkKey": 信息["sha1"]}),
                 ("unknown1=102", {"unknown1": 102}),
                 ("带unknown3=0", {"unknown3": 0})):
        申请 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        if not 申请["ok"]:
            结果.append({"变体": 名, "申请失败": 申请.get("错误")})
            continue
        申 = dict(申请["数据"])
        扩展 = 媒体上传.组群文件扩展(信息, 申, 端.账号, 群号, **改)
        头 = 媒体上传._组头(端.账号, 媒体上传.群文件上传命令号, len(数据), 0, len(数据),
                          _h.md5(数据).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
        帧 = 媒体上传._打包帧(头, 数据)
        传 = {}
        for 试址, 试口 in [(址, 口)] + list(会话["服务器"][1:]):
            try:
                状态, _头段, 体段 = 媒体上传._发一帧(试址, 试口, 端.账号, 帧, 超时=8.0)
            except OSError as e:
                传 = {"主机": "%s:%d" % (试址, 试口), "错": str(e)}
                continue
            回头, _ = 媒体上传._解帧(体段)
            根 = 媒体上传.线消息.decode(回头) if 回头 else None
            传 = {"主机": "%s:%d" % (试址, 试口), "状态": 状态,
                  "错误码": 媒体上传._取数(根, 3) if 根 else None,
                  "段状态": 媒体上传._取数(媒体上传._取子(根, 2), 5) if 根 else None}
            if 根 is not None and 传["错误码"] == 0:
                break
        再申 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        已存在 = bool((再申.get("数据") or {}).get("已存在")) if 再申.get("ok") else None
        结果.append({"变体": 名, "传": 传, "再申请说已存在": 已存在})
        if 已存在:
            break
    return {"status": "ok", "retcode": 0, "data": {"结果": 结果}}


def _组头变体(uin, 命令号, 总长, 偏移, 块长, 块md5, 文件md5, 票, 扩展,
              app_id=1600001604, data_flag=16, service_id=0, seq=0):
    """跟 媒体上传._组头 一样，只是把几个可疑字段摊成参数（对群文件上传用）。"""
    from 编解码 import 消息构造
    基 = b"".join([
        消息构造._变长(1, 1),
        消息构造._字节(2, str(uin).encode()),
        消息构造._字节(3, b"PicUp.DataUp"),
        消息构造._变长含零(4, seq),
        消息构造._变长(5, 0),
        消息构造._变长(6, app_id),
        消息构造._变长(7, data_flag),
        消息构造._变长(8, 命令号),
    ])
    段 = b"".join([
        消息构造._变长含零(1, service_id),
        消息构造._变长含零(2, 总长),
        消息构造._变长含零(3, 偏移),
        消息构造._变长含零(4, 块长),
        消息构造._变长(5, 0),
        消息构造._字节(6, 票),
        消息构造._变长(7, 0),
        消息构造._字节(8, 块md5),
        消息构造._字节(9, 文件md5),
        消息构造._变长(10, 0),
        消息构造._变长(13, 0),
    ])
    登录 = 消息构造._变长(1, 8) + 消息构造._变长(3, app_id)
    return b"".join([
        消息构造._字节(1, 基),
        消息构造._字节(2, 段),
        消息构造._字节(3, 扩展),
        消息构造._字节(5, 登录),
    ])


@动作("q_group_file_head")
def 试群文件头变体(端, params):
    """只调帧头/扩展里那几个「拿不准」的字段，看哪一种能让字节真的落地。

    判据还是「传完再申请 → 已存在=True」。参数：group_id · file
    """
    import hashlib as _h
    import os as _os
    import random as _rnd

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    会话 = 媒体上传.取高速会话(端)
    if not 会话:
        return {"status": "failed", "retcode": 1500, "message": "取不到高速会话", "data": None}
    址, 口 = 会话["服务器"][0]
    变体们 = [
        ("现状", {}),
        ("票=checkKey", {"票": "checkKey"}),
        ("票=fileKey", {"票": "fileKey"}),
        ("头appId=4", {"app_id": 4}),
        ("dataFlag=0", {"data_flag": 0}),
        ("serviceId=102", {"service_id": 102}),
        ("checkKey=sha1", {"扩展": {"checkKey": 信息["sha1"]}}),
    ]
    结果 = []
    for 名, 改 in 变体们:
        申请 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        if not 申请["ok"]:
            结果.append({"变体": 名, "申请失败": 申请.get("错误")})
            continue
        申 = dict(申请["数据"])
        票 = {"checkKey": 申.get("check_key"), "fileKey": 申.get("file_key")}.get(
            改.get("票")) or 会话["sigSession"]
        扩展 = 媒体上传.组群文件扩展(信息, 申, 端.账号, 群号, **(改.get("扩展") or {}))
        头 = _组头变体(端.账号, 媒体上传.群文件上传命令号, len(数据), 0, len(数据),
                     _h.md5(数据).digest(), 信息["md5"], 票, 扩展,
                     app_id=改.get("app_id", 1600001604),
                     data_flag=改.get("data_flag", 16),
                     service_id=改.get("service_id", 0))
        帧 = 媒体上传._打包帧(头, 数据)
        传 = {}
        for 试址, 试口 in [(址, 口)] + list(会话["服务器"][1:]):
            try:
                状态, _h段, 体段 = 媒体上传._发一帧(试址, 试口, 端.账号, 帧, 超时=8.0)
            except OSError as e:
                传 = {"错": str(e)}
                continue
            回头, _ = 媒体上传._解帧(体段)
            根 = 媒体上传.线消息.decode(回头) if 回头 else None
            传 = {"主机": "%s:%d" % (试址, 试口), "状态": 状态,
                  "错误码": 媒体上传._取数(根, 3) if 根 else None,
                  "段状态": 媒体上传._取数(媒体上传._取子(根, 2), 5) if 根 else None}
            if 根 is not None and 传["错误码"] == 0:
                break
        再申 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        已 = bool((再申.get("数据") or {}).get("已存在")) if 再申.get("ok") else None
        结果.append({"变体": 名, "传": 传, "已存在": 已})
        if 已:
            break
    return {"status": "ok", "retcode": 0, "data": {"结果": 结果}}


@动作("q_group_file_host")
def 试群文件主机(端, params):
    """按主机一台一台试，每台传完都验一次「已存在」——找那种**真存**的节点。

    参数：group_id · file
    """
    import hashlib as _h
    import os as _os
    import random as _rnd

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    会话 = 媒体上传.取高速会话(端)
    if not 会话:
        return {"status": "failed", "retcode": 1500, "message": "取不到高速会话", "data": None}
    结果 = []
    命中 = None
    for 址, 口 in 会话["服务器"]:
        申请 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        if not 申请["ok"]:
            结果.append({"主机": "%s:%d" % (址, 口), "申请失败": 申请.get("错误")})
            continue
        申 = dict(申请["数据"])
        扩展 = 媒体上传.组群文件扩展(信息, 申, 端.账号, 群号)
        头 = 媒体上传._组头(端.账号, 媒体上传.群文件上传命令号, len(数据), 0, len(数据),
                          _h.md5(数据).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
        try:
            状态, _h段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 媒体上传._打包帧(头, 数据), 超时=8.0)
        except OSError as e:
            结果.append({"主机": "%s:%d" % (址, 口), "错": str(e)})
            continue
        回头, _ = 媒体上传._解帧(体段)
        根 = 媒体上传.线消息.decode(回头) if 回头 else None
        错 = 媒体上传._取数(根, 3) if 根 else None
        再申 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        已 = bool((再申.get("数据") or {}).get("已存在")) if 再申.get("ok") else None
        结果.append({"主机": "%s:%d" % (址, 口), "状态": 状态, "错误码": 错, "已存在": 已})
        if 已:
            命中 = "%s:%d" % (址, 口)
            break
    return {"status": "ok", "retcode": 0, "data": {"命中": 命中, "结果": 结果}}


@动作("q_group_file_cmd")
def 试群文件命令号(端, params):
    """换 highway 的 commandId 试（参照物说群文件是 71，私聊文件是 95）。"""
    import hashlib as _h
    import os as _os
    import random as _rnd

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    会话 = 媒体上传.取高速会话(端)
    if not 会话:
        return {"status": "failed", "retcode": 1500, "message": "取不到高速会话", "data": None}
    结果 = []
    for 命令号 in (71, 95, 91, 1001, 1003):
        申请 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        if not 申请["ok"]:
            结果.append({"命令号": 命令号, "申请失败": 申请.get("错误")})
            continue
        申 = dict(申请["数据"])
        扩展 = 媒体上传.组群文件扩展(信息, 申, 端.账号, 群号)
        头 = 媒体上传._组头(端.账号, 命令号, len(数据), 0, len(数据),
                          _h.md5(数据).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
        帧 = 媒体上传._打包帧(头, 数据)
        传 = {}
        for 址, 口 in 会话["服务器"]:
            try:
                状态, _h段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=6.0)
            except OSError as e:
                传 = {"错": str(e)}
                continue
            回头, _ = 媒体上传._解帧(体段)
            根 = 媒体上传.线消息.decode(回头) if 回头 else None
            传 = {"主机": "%s:%d" % (址, 口), "错误码": 媒体上传._取数(根, 3) if 根 else None}
            if 根 is not None and 传["错误码"] == 0:
                break
        再申 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                    "size": 信息["size"], "sha1": 信息["sha1"],
                                    "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                    "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        已 = bool((再申.get("数据") or {}).get("已存在")) if 再申.get("ok") else None
        结果.append({"命令号": 命令号, "传": 传, "已存在": 已})
        if 已:
            break
    return {"status": "ok", "retcode": 0, "data": {"结果": 结果}}


@动作("q_group_file_pub")
def 试群文件发布(端, params):
    """传字节之后再试发布包的各种写法，看群文件列表里能不能出现。

    参数：group_id · file
    """
    import hashlib as _h
    import os as _os
    import random as _rnd
    import time as _t

    from 编解码 import 消息构造
    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    名 = 信息["name"]

    def 列表里有():
        r = _跑(端, "文件列表", {"group_id": 群号, "folder_id": "/", "条数": 100}, 超时=20.0)
        if not r.get("ok"):
            return None
        文件们 = (r.get("数据") or {}).get("文件们") or (r.get("数据") or {}).get("files") or []
        for f in 文件们:
            if 名 in str(f.get("name") or f.get("file_name") or ""):
                return True
        return False

    会话 = 媒体上传.取高速会话(端)
    申请 = _跑(端, "上传文件", {"group_id": 群号, "name": 名, "size": 信息["size"],
                                "sha1": 信息["sha1"], "md5": 信息["md5"], "folder_id": "/",
                                "path": 路, "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
    if not 申请["ok"]:
        return _失败(申请)
    申 = dict(申请["数据"])
    记录 = {"file_id": 申["file_id"], "已存在": 申.get("已存在")}
    if not 申.get("已存在") and 会话:
        扩展 = 媒体上传.组群文件扩展(信息, 申, 端.账号, 群号)
        头 = 媒体上传._组头(端.账号, 媒体上传.群文件上传命令号, len(数据), 0, len(数据),
                          _h.md5(数据).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
        帧 = 媒体上传._打包帧(头, 数据)
        for 址, 口 in 会话["服务器"]:
            try:
                状态, _h段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=10.0)
            except OSError as e:
                记录["传"] = str(e)
                continue
            回头, _ = 媒体上传._解帧(体段)
            根 = 媒体上传.线消息.decode(回头) if 回头 else None
            记录["传"] = {"主机": "%s:%d" % (址, 口), "状态": 状态,
                          "错误码": 媒体上传._取数(根, 3) if 根 else None}
            if 根 is not None and 媒体上传._取数(根, 3) == 0:
                break
    _t.sleep(1)
    记录["传完列表里有"] = 列表里有()

    发布结果 = {}
    for 型 in (4, 2, 1):
        内 = b"".join([
            消息构造._变长(1, 群号),
            消息构造._变长(2, 型),
            消息构造._字节(3, b"".join([
                消息构造._变长(1, 102),
                消息构造._字节(2, 申["file_id"].encode()),
                消息构造._变长含零(3, _rnd.getrandbits(31)),
                消息构造._字节(4, b"{}"),
                消息构造._变长(5, 1),
            ])),
        ])
        命令, 外壳 = 消息构造.构造Oidb(1753, 4, 消息构造._字节(5, 内), 保留=1)
        起 = _t.time()
        端.钩子.发包(命令, 外壳, 想要回包=False)
        应答 = 端._等应答(命令, 15.0, 起=起)
        裸 = (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""
        码, 正文, 文案 = 规格定义.剥壳(裸 or b"")
        发布结果[型] = {"业务码": 码, "文案": 文案,
                      "原文": (正文 or b"").hex()[:120]}
        _t.sleep(1)
        发布结果[型]["列表里有"] = 列表里有()
    return {"status": "ok", "retcode": 0, "data": {"记录": 记录, "发布": 发布结果}}


@动作("q_group_file_104")
def 试临时群文件(端, params):
    """走「临时群文件」busId=104 那条存储（QQ 永久空间满时会自动降级到它）。

    参数：group_id · file
    """
    import hashlib as _h
    import os as _os
    import random as _rnd

    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    结果 = {}
    for 种 in (102, 104):
        申 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                  "size": 信息["size"], "sha1": 信息["sha1"],
                                  "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                  "bus_id": 种,
                                  "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        记录 = {"申请ok": 申["ok"], "错误": 申.get("错误")}
        if 申["ok"]:
            数 = 申["数据"]
            记录.update({"file_id": 数["file_id"], "回busId": 数.get("bus_id"),
                        "已存在": 数.get("已存在"), "主机": "%s:%d" % (数["主机"], 数["端口"])})
            会话 = 媒体上传.取高速会话(端)
            if 会话 and not 数.get("已存在"):
                扩展 = 媒体上传.组群文件扩展(信息, 数, 端.账号, 群号,
                                           bus_id=数.get("bus_id") or 种)
                头 = 媒体上传._组头(端.账号, 媒体上传.群文件上传命令号, len(数据), 0,
                                  len(数据), _h.md5(数据).digest(), 信息["md5"],
                                  会话["sigSession"], 扩展, 0)
                帧 = 媒体上传._打包帧(头, 数据)
                for 址, 口 in 会话["服务器"]:
                    try:
                        状态, _h段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=8.0)
                    except OSError as e:
                        记录["传"] = str(e)
                        continue
                    回头, _ = 媒体上传._解帧(体段)
                    根 = 媒体上传.线消息.decode(回头) if 回头 else None
                    记录["传"] = {"主机": "%s:%d" % (址, 口), "状态": 状态,
                                "错误码": 媒体上传._取数(根, 3) if 根 else None}
                    if 根 is not None and 媒体上传._取数(根, 3) == 0:
                        break
                验 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"],
                                        "size": 信息["size"], "sha1": 信息["sha1"],
                                        "md5": 信息["md5"], "folder_id": "/", "path": 路,
                                        "bus_id": 种,
                                        "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
                记录["传完已存在"] = bool((验.get("数据") or {}).get("已存在")) if 验.get("ok") else None
        结果[str(种)] = 记录
    return {"status": "ok", "retcode": 0, "data": 结果}


@动作("q_group_file_ext")
def 试群文件扩展瘦身(端, params):
    """扩展到底要带哪几段：QQ 那条上传的帧头比我们小 100 多字节，
    怀疑它没带 clientInfo/host/fileNameInfo 那几段。逐段加回来试。

    参数：group_id · file
    """
    import hashlib as _h
    import os as _os
    import random as _rnd

    from 编解码 import 消息构造
    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    会话 = 媒体上传.取高速会话(端)
    if not 会话:
        return {"status": "failed", "retcode": 1500, "message": "取不到高速会话", "data": None}

    def 组(申, 段们, unknown3=False, unknown200=0):
        业务 = b"".join([
            消息构造._变长(1, 102),
            消息构造._变长(100, int(端.账号)),
            消息构造._变长(200, 群号),
            消息构造._变长(400, 群号),
        ])
        文件项 = b"".join([
            消息构造._变长(100, int(信息["size"])),
            消息构造._字节(200, 信息["md5"]),
            消息构造._字节(300, 申.get("check_key") or b""),
            消息构造._字节(400, 信息["md5"]),
            消息构造._字节(600, 申["file_id"].encode()),
            消息构造._字节(700, 申.get("file_key") or b""),
        ])
        客户端 = b"".join([
            消息构造._变长(100, 3), 消息构造._字节(200, b"100"),
            消息构造._变长(300, 3), 消息构造._字节(400, b"1.1.1"),
            消息构造._变长(600, 4),
        ])
        名 = 消息构造._字节(100, 信息["name"].encode())
        主机 = 消息构造._字节(200, 消息构造._字节(1, b"".join([
            消息构造._变长(1, 1) + 消息构造._字节(2, str(申["主机"]).encode()),
            消息构造._变长(2, int(申["端口"])),
        ])))
        项 = 消息构造._字节(100, 业务) + 消息构造._字节(200, 文件项)
        if "客户端" in 段们: 项 += 消息构造._字节(300, 客户端)
        if "文件名" in 段们: 项 += 消息构造._字节(400, 名)
        if "主机" in 段们: 项 += 消息构造._字节(500, 主机)
        return b"".join([
            消息构造._变长(1, 100),
            消息构造._变长(2, 1),
            消息构造._字节(100, 项),
            消息构造._变长含零(3, 0) if unknown3 else b"",
            消息构造._变长(200, unknown200),
        ])

    变体们 = [
        ("只管业务+文件项", ["无"], False, 0),
        ("+客户端", ["客户端"], False, 0),
        ("+文件名", ["文件名"], False, 0),
        ("+主机", ["主机"], False, 0),
        ("全带(现状)", ["客户端", "文件名", "主机"], False, 0),
        ("全带+unknown3", ["客户端", "文件名", "主机"], True, 0),
    ]
    结果 = []
    for 名, 段们, u3, u200 in 变体们:
        申 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"], "size": 信息["size"],
                                  "sha1": 信息["sha1"], "md5": 信息["md5"], "folder_id": "/",
                                  "path": 路, "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        if not 申["ok"]:
            结果.append({"变体": 名, "申请失败": 申.get("错误")})
            continue
        数 = dict(申["数据"])
        扩展 = 组(数, 段们, u3, u200)
        头 = 媒体上传._组头(端.账号, 媒体上传.群文件上传命令号, len(数据), 0, len(数据),
                          _h.md5(数据).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
        帧 = 媒体上传._打包帧(头, 数据)
        传 = {}
        for 址, 口 in 会话["服务器"]:
            try:
                状态, _h段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=8.0)
            except OSError as e:
                传 = {"错": str(e)}
                continue
            回头, _ = 媒体上传._解帧(体段)
            根 = 媒体上传.线消息.decode(回头) if 回头 else None
            传 = {"主机": "%s:%d" % (址, 口), "错误码": 媒体上传._取数(根, 3) if 根 else None}
            if 根 is not None and 传["错误码"] == 0:
                break
        验 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"], "size": 信息["size"],
                                  "sha1": 信息["sha1"], "md5": 信息["md5"], "folder_id": "/",
                                  "path": 路, "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        已 = bool((验.get("数据") or {}).get("已存在")) if 验.get("ok") else None
        结果.append({"变体": 名, "扩展字节": len(扩展), "帧头": len(头), "传": 传, "已存在": 已})
        if 已:
            break
    return {"status": "ok", "retcode": 0, "data": {"结果": 结果}}


@动作("q_group_file_key")
def 试群文件键位(端, params):
    """fileEntry 里那两个键（#300 checkKey / #700 uploadKey）到底该填什么。"""
    import hashlib as _h
    import os as _os
    import random as _rnd

    from 编解码 import 消息构造
    from 服务.规格 import 媒体上传

    群号 = int(params.get("group_id") or 0)
    路 = _os.path.abspath(str(params.get("file") or ""))
    if not (群号 and _os.path.isfile(路)):
        raise NotImplementedError("缺 group_id / file")
    数据 = open(路, "rb").read()
    信息 = 媒体上传.看图(路)
    会话 = 媒体上传.取高速会话(端)
    if not 会话:
        return {"status": "failed", "retcode": 1500, "message": "取不到高速会话", "data": None}

    def 组(申, 检, 键):
        业务 = b"".join([
            消息构造._变长(1, 102), 消息构造._变长(100, int(端.账号)),
            消息构造._变长(200, 群号), 消息构造._变长(400, 群号),
        ])
        文件项 = b"".join([
            消息构造._变长(100, int(信息["size"])),
            消息构造._字节(200, 信息["md5"]),
            消息构造._字节(300, 检) if 检 else b"",
            消息构造._字节(400, 信息["md5"]),
            消息构造._字节(600, 申["file_id"].encode()),
            消息构造._字节(700, 键) if 键 else b"",
        ])
        客户端 = b"".join([消息构造._变长(100, 3), 消息构造._字节(200, b"100"),
                          消息构造._变长(300, 3), 消息构造._字节(400, b"1.1.1"),
                          消息构造._变长(600, 4)])
        项 = (消息构造._字节(100, 业务) + 消息构造._字节(200, 文件项)
              + 消息构造._字节(300, 客户端)
              + 消息构造._字节(400, 消息构造._字节(100, 信息["name"].encode()))
              + 消息构造._字节(500, 消息构造._字节(200, 消息构造._字节(1, b"".join([
                  消息构造._变长(1, 1) + 消息构造._字节(2, str(申["主机"]).encode()),
                  消息构造._变长(2, int(申["端口"])),
              ])))))
        return b"".join([消息构造._变长(1, 100), 消息构造._变长(2, 1),
                         消息构造._字节(100, 项), 消息构造._变长(200, 0)])

    变体们 = [
        ("现状 checkKey=checkKey uploadKey=fileKey", "checkKey", "fileKey"),
        ("无 uploadKey", "checkKey", None),
        ("uploadKey=checkKey", "checkKey", "checkKey"),
        ("uploadKey=sig", "checkKey", "sig"),
        ("checkKey=sha1", "sha1", "fileKey"),
        ("两个都不带", None, None),
    ]
    结果 = []
    for 名, 检式, 键式 in 变体们:
        申 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"], "size": 信息["size"],
                                  "sha1": 信息["sha1"], "md5": 信息["md5"], "folder_id": "/",
                                  "path": 路, "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        if not 申["ok"]:
            结果.append({"变体": 名, "申请失败": 申.get("错误")})
            continue
        数 = dict(申["数据"])
        键表 = {"checkKey": 数.get("check_key") or b"", "fileKey": 数.get("file_key") or b"",
                "sha1": 信息["sha1"], "sig": 会话["sigSession"][:20]}
        扩展 = 组(数, 键表.get(检式) if 检式 else b"", 键表.get(键式) if 键式 else b"")
        头 = 媒体上传._组头(端.账号, 媒体上传.群文件上传命令号, len(数据), 0, len(数据),
                          _h.md5(数据).digest(), 信息["md5"], 会话["sigSession"], 扩展, 0)
        帧 = 媒体上传._打包帧(头, 数据)
        传 = {}
        for 址, 口 in 会话["服务器"]:
            try:
                状态, _h段, 体段 = 媒体上传._发一帧(址, 口, 端.账号, 帧, 超时=8.0)
            except OSError as e:
                传 = {"错": str(e)}
                continue
            回头, _ = 媒体上传._解帧(体段)
            根 = 媒体上传.线消息.decode(回头) if 回头 else None
            传 = {"主机": "%s:%d" % (址, 口), "错误码": 媒体上传._取数(根, 3) if 根 else None}
            if 根 is not None and 传["错误码"] == 0:
                break
        验 = _跑(端, "上传文件", {"group_id": 群号, "name": 信息["name"], "size": 信息["size"],
                                  "sha1": 信息["sha1"], "md5": 信息["md5"], "folder_id": "/",
                                  "path": 路, "sha3": bytes(_rnd.getrandbits(8) for _ in range(20))})
        已 = bool((验.get("数据") or {}).get("已存在")) if 验.get("ok") else None
        结果.append({"变体": 名, "扩展字节": len(扩展), "传": 传, "已存在": 已})
        if 已:
            break
    return {"status": "ok", "retcode": 0, "data": {"结果": 结果}}


@动作("q_group_file_publish")
def 试发布已知文件(端, params):
    """只发 0x6d9_4 发布包（文件已经在群文件里了），看发布本身通不通。

    参数：group_id · file_id · type（默认 4，QQ 抓包里的值）
    """
    import time as _t

    from 编解码 import 消息构造

    群号 = int(params.get("group_id") or 0)
    文件id = str(params.get("file_id") or "")
    型 = int(params.get("type") or 4)
    if not (群号 and 文件id):
        raise NotImplementedError("缺 group_id / file_id")
    内 = b"".join([
        消息构造._变长(1, 群号),
        消息构造._变长(2, 型),
        消息构造._字节(3, b"".join([
            消息构造._变长(1, 102),
            消息构造._字节(2, 文件id.encode()),
            消息构造._变长含零(3, __import__("random").getrandbits(31)),
            消息构造._字节(4, b"{}"),
            消息构造._变长(5, 1),
        ])),
    ])
    命令, 外壳 = 消息构造.构造Oidb(1753, 4, 消息构造._字节(5, 内), 保留=1)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 15.0, 起=起)
    裸 = (应答[1] if isinstance(应答, tuple) else 应答) if 应答 else b""
    码, 正文, 文案 = 规格定义.剥壳(裸 or b"")
    return {"status": "ok", "retcode": 0, "data": {
        "外层业务码": 码, "外层文案": 文案,
        "回包": (裸 or b"").hex(),
        "正文": (正文 or b"").hex()}}


@动作("send_group_flash", "q_flash_group")
def 发群闪传(端, params):
    """把本地文件当「闪传」发到群聊（群文件那条落不了库，这条是另一套协议）。

    参数：group_id · file（本地路径/ file://）· name（可选）
    """
    import os as _os

    from 服务.闪传 import 分片上传

    群号 = int(params.get("group_id") or 0)
    路 = str(params.get("file") or params.get("path") or "")
    if not (群号 and 路):
        raise NotImplementedError("缺 group_id / file")
    if 路.startswith("file://"):
        路 = 路[7:]
    路 = _os.path.abspath(路)
    if not _os.path.isfile(路):
        raise NotImplementedError("本地找不到这个文件：%s" % 路)
    出 = 分片上传.发闪传文件(端, 群号=群号, 路径=路, 名字=params.get("name"))
    return {"status": "ok", "retcode": 0, "data": 出}


@动作("q_flash_info")
def 查闪传集合(端, params):
    """看一个 fileset 里到底有几个文件、大小对不对（确认字节真上去了）。"""
    from 服务.规格 import 规格定义
    import 服务 as _服务

    集合 = str(params.get("fileset") or "")
    if not 集合:
        raise NotImplementedError("缺 fileset")
    if not _服务.表:
        _服务.载入()
    结 = 规格定义.执行(端, _服务.拿("集合详情"), {"fileset": 集合}, 超时=20.0)
    if not 结.get("ok"):
        return {"status": "failed", "retcode": 1500, "message": 结.get("错误") or "查询失败",
                "data": None}
    return {"status": "ok", "retcode": 0, "data": 结["数据"]}


@动作("q_flash_url")
def 查闪传直链(端, params):
    """拿闪传文件的主文件直链（0x93d4 → 0x12a9_200）。参数：fileset · 序号"""
    from 服务.闪传 import 分片上传

    集合 = str(params.get("fileset") or "")
    if not 集合:
        raise NotImplementedError("缺 fileset")
    url, 条 = 分片上传.取闪传直链(端, 集合, int(params.get("序号") or 1))
    return {"status": "ok", "retcode": 0,
            "data": {"url": url, "name": 条.get("name"), "size": 条.get("size"),
                     "file_uuid": 条.get("file_uuid"), "file_id": 条.get("主文件id")}}


@动作("q_flash_download")
def 下闪传文件(端, params):
    """把闪传文件的主文件下到本地。参数：fileset · 路径（落盘）· 序号"""
    import os as _os

    from 服务.闪传 import 分片上传

    集合 = str(params.get("fileset") or "")
    路 = str(params.get("path") or "")
    if not (集合 and 路):
        raise NotImplementedError("缺 fileset / path")
    出 = 分片上传.下载闪传文件(端, 集合, _os.path.abspath(路), int(params.get("序号") or 1))
    return {"status": "ok", "retcode": 0, "data": 出}


@动作("q_flash_raw")
def 闪传原始回包(端, params):
    """调试用：把 0x93d4 / 0x12a9_200 的原始回包吐出来。参数：fileset"""
    import 服务 as _服务
    from 服务.规格 import 规格定义

    集合 = str(params.get("fileset") or "")
    if not 集合:
        raise NotImplementedError("缺 fileset")
    if not _服务.表:
        _服务.载入()
    出 = {}
    信 = 规格定义.执行(端, _服务.拿("下载信息"), {"fileset": 集合}, 超时=20.0)
    出["下载信息"] = {"ok": 信.get("ok"), "错误": 信.get("错误"),
                    "原文": (信.get("原文") or b"").hex()[:1200]}
    if params.get("file_id"):
        直 = 规格定义.执行(端, _服务.拿("下载直链"),
                        {"fileset": 集合, "file_uuid": params.get("file_uuid") or "",
                         "name": params.get("name") or "", "file_id": params["file_id"]},
                        超时=20.0)
        出["下载直链"] = {"ok": 直.get("ok"), "错误": 直.get("错误"),
                       "原文": (直.get("原文") or b"").hex()[:1200]}
    return {"status": "ok", "retcode": 0, "data": 出}


@动作("q_flash_finish")
def 闪传补收尾(端, params):
    """对已上传的 fileset 再补一次「完成 + 状态=6」（有些下载入口要后置这两步才通）。"""
    from 服务.闪传 import 分片上传

    集合 = str(params.get("fileset") or "")
    if not 集合:
        raise NotImplementedError("缺 fileset")
    出 = {}
    出["完成集合"] = 分片上传._执行(端, "完成集合", {"fileset": 集合})
    出["集合状态"] = 分片上传._执行(端, "集合状态", {"fileset": 集合, "状态": 6})
    return {"status": "ok", "retcode": 0, "data": 出}


# ---------------------------------------------------------------- 发布群文件（把文件发成群里的文件气泡）
# 0x6D9_4 —— 把**已经上传到群文件**的文件，作为一条聊天消息推到群里（那个文件气泡）。
# QQ-NT 服务端会拒掉老式的 TransElem(elemType=24) 发法（result=79），
# 所以发文件气泡只能走这条 OIDB，不是 MessageSvc.PbSendMsg。
# 体（参照物 proto-defs/oidb-actions/group-file.ts + publish-group-file.ts）：
#   5 body{ 1 群号, 2 type=2, 3 info{ 1 busiType(busId, 默认 102), 2 fileId,
#                                    3 field3(31 位随机), 5 field5=true } }
# field5=true 是服务端反序列化时的分支判据，别省。
@动作("oidb_publish_group_file", "publish_group_file")
def 发布群文件(端, params):
    """把群文件发成聊天里的文件气泡。参数：group_id · file_id · bus_id（默认 102）。"""
    import random as _random
    import time as _t

    群号 = int(params.get("group_id") or 0)
    文件id = str(params.get("file_id") or "")
    if not (群号 and 文件id):
        raise NotImplementedError("缺 group_id / file_id（file_id 用 upload_group_file 或群文件列表拿）")
    内 = b"".join([
        消息构造._变长(1, int(params.get("bus_id") or params.get("busi_type") or 102)),
        消息构造._字节(2, 文件id.encode("utf-8")),
        消息构造._变长(3, _random.getrandbits(31)),
        消息构造._变长(5, 1),          # field5 = true，服务端靠它认这条分支
    ])
    体 = 消息构造._字节(5, b"".join([
        消息构造._变长(1, 群号),
        消息构造._变长(2, 2),
        消息构造._字节(3, 内),
    ]))
    命令, 外壳 = 消息构造.构造Oidb(1753, 4, 体, 保留=1)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 10.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0x6d9_4 无应答", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 说明 = 0, ""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
        elif f.字段号 == 2 and f.类型 == WireType_LengthDelimited and f.字节:
            说明 = f.字节.decode("utf-8", "replace")
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "发布群文件被拒：%s（业务码=%s）" % (说明 or "无说明", 码),
                "data": {"group_id": 群号, "file_id": 文件id}}
    return {"status": "ok", "retcode": 0,
            "data": {"group_id": 群号, "file_id": 文件id}}


@动作("oidb_trans_group_file", "trans_group_file")
def 转存群文件(端, params):
    """把群里的**临时文件**转存进群文件（永久）—— 0x6d9_0。

    体：5 之前是 `1 transFile{1 群号, 2 appId=7, 3 busId=102, 4 fileId}`，
    注意这条走的是 `#1 transFile`（不是 publish 那条的 `#5 body`）。
    2026-11-22 实测：机器人在群里**不是管理员**时服务端明确回 `only admin can upload` ——
    命令号与参数都是对的，纯粹权限问题（78物业 里它是群主，能成）。
    """
    import time as _t

    群号 = int(params.get("group_id") or 0)
    文件id = str(params.get("file_id") or "")
    if not (群号 and 文件id):
        raise NotImplementedError("缺 group_id / file_id")
    体 = 消息构造._字节(1, b"".join([
        消息构造._变长(1, 群号),
        消息构造._变长(2, int(params.get("app_id") or 7)),
        消息构造._变长(3, int(params.get("bus_id") or 102)),
        消息构造._字节(4, 文件id.encode("utf-8")),
    ]))
    命令, 外壳 = 消息构造.构造Oidb(1753, 0, 体, 保留=1)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 10.0, 起=起)
    if not 应答:
        return {"status": "failed", "retcode": 1500, "message": "0x6d9_0 无应答", "data": None}
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 说明 = 0, ""
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 != WireType_LengthDelimited:
            continue
        if f.字段号 == 4:
            进 = 线消息.decode(f.字节 or b"")
            for g in (进.全部字段 if 进 is not None else []):
                if g.类型 != WireType_LengthDelimited and g.字段号 == 1:
                    码 = g.整数
                elif g.类型 == WireType_LengthDelimited and g.字段号 == 2:
                    说明 = (g.字节 or b"").decode("utf-8", "replace")
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "转存被拒：%s（业务码=%s）" % (说明 or "无说明", 码),
                "data": {"group_id": 群号, "file_id": 文件id}}
    return {"status": "ok", "retcode": 0, "data": {"group_id": 群号, "file_id": 文件id}}


# ============================================================================
# 2026-11-27 重构：从 编解码/造包/群文件.py 迁来（删掉编解码/造包/ 那层）
# 这 3 个 q_raw_* 是「拿到原始 Oidb 结构」的旁路，给调试/联调用
# ============================================================================

from ._跑 import _发包
from 编解码 import 消息解析 as _解析
from 编解码 import 消息构造 as _构造


@动作("q_raw_share_link", "get_group_share_link")
def 群分享链接(端, params):
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    cmd, body = _构造.构造群分享链接(群号)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群分享链接被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"结构": _解析.转字典(正文 or b"") or {},
                     "字节数": len(正文 or b"")}}


@动作("get_group_tags", "q_raw_tags")
def 群标签(端, params):
    cmd, body = _构造.构造群标签(int(params.get("group_class") or 0))
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群标签被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"结构": _解析.转字典(正文 or b"") or {},
                     "字节数": len(正文 or b"")}}


@动作("get_group_todo_list", "q_raw_todo")
def 群待办(端, params):
    群号 = int(params.get("group_id") or 0)
    if not 群号:
        raise NotImplementedError("缺 group_id")
    cmd, body = _构造.构造群待办(群号)
    try:
        码, 正文, 文 = _发包(端, cmd, body)
    except (RuntimeError, TimeoutError) as e:
        return {"status": "failed", "retcode": 1500, "message": str(e), "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "群待办被拒：%s" % 文, "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"结构": _解析.转字典(正文 or b"") or {},
                     "字节数": len(正文 or b"")}}
