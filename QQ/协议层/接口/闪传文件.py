#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传文件 域接口 —— QQ 的「文件中转站」（手机↔电脑互传那套）。

和群文件是两套东西：群文件走 0x6d6/0x6d7/0x6d8（bus_id=102），
闪传走 0x93d2 / 0x93d3 / 0x93d4，标识用 `filesetUuid`（一串 hex）而不是 fileId。

这一族以前全被记成「响应加密」，其实只是空体 —— 空体当然什么都不给。
现在按参照物的最小字段发，`#3=0` 有正文即算通。
"""

import time as _t

from .注册 import 动作
from 编解码 import 消息构造
from 编解码.线格式层 import WireType_LengthDelimited, 线消息
from 编解码.消息解析 import 转字典


def _发(端, cmd号, sub, 体, 超时=8.0):
    """回 (业务码, 正文字节)。"""
    命令, 外壳 = 消息构造.构造Oidb(cmd号, sub, 体)
    起 = _t.time()
    端.钩子.发包(命令, 外壳, 想要回包=False)
    应答 = 端._等应答(命令, 超时, 起=起)
    if not 应答:
        return None, b""
    根 = 线消息.decode((应答[1] if isinstance(应答, tuple) else 应答) or b"")
    码, 正文 = 0, b""
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
            码 = f.整数
        elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
            正文 = f.字节 or b""
    return 码, 正文


@动作("list_filesets", "oidb_list_filesets")
def 闪传列表(端, params):
    """文件集列表 —— ListFilesets 0x93d2_1

    参照物 serialize：`field1 ?? 3`、`field2""`、`field3 ?? 10`。
    ※ 空体也回 0，但正文是 `{#3:1,#6:""}`（等于"没有"）；
      按参照物带上 field1/field3 才是正经查询。
    """
    体 = b"".join([
        消息构造._变长(1, int(params.get("field1") or 3)),
        消息构造._字节(2, str(params.get("field2") or "").encode()),
        消息构造._变长(3, int(params.get("field3") or 10)),
    ])
    码, 正文 = _发(端, 37842, 1, 体)
    if 码 is None:
        return {"status": "failed", "retcode": 1500, "message": "0x93d2_1 无应答", "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "闪传列表被拒（业务码=%s）" % 码, "data": None}
    根 = 线消息.decode(正文)
    条目 = []
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 1 and f.类型 == WireType_LengthDelimited:
            条目.append(转字典(f.字节 or b"") or {})
    return {"status": "ok", "retcode": 0,
            "data": {"entries": 条目, "原始": 转字典(正文) or {}}}


@动作("get_fileset_detail", "oidb_get_fileset_detail", "get_fileset_info")
def 闪传详情(端, params):
    """文件集详情 —— GetFilesetDetail 0x93d3_1，请求 `{#1 filesetUuid, #2 field2}`。"""
    uuid = str(params.get("fileset_uuid") or params.get("uuid") or "")
    if not uuid:
        raise NotImplementedError("缺 fileset_uuid（先用 list_filesets 拿）")
    体 = 消息构造._字节(1, uuid.encode()) + 消息构造._变长(2, int(params.get("field2") or 0))
    码, 正文 = _发(端, 37843, 1, 体)
    if 码 is None:
        return {"status": "failed", "retcode": 1500, "message": "0x93d3_1 无应答", "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "闪传详情被拒（业务码=%s）" % 码, "data": None}
    return {"status": "ok", "retcode": 0, "data": 转字典(正文) or {}}


@动作("oidb_get_download_url", "get_flash_download_url")
def 闪传下载链接(端, params):
    """文件集下载链接 —— 0x93d4_1，请求 `{#1 filesetUuid, #2 inner}`。

    目前只按最小形态发（带 uuid）；`inner` 里那几个字段决定要哪个子文件的链接，
    等有真文件集样本再补 —— 不猜，宁可少给一个字段也不乱塞。
    """
    uuid = str(params.get("fileset_uuid") or params.get("uuid") or "")
    if not uuid:
        raise NotImplementedError("缺 fileset_uuid（先用 list_filesets 拿）")
    体 = 消息构造._字节(1, uuid.encode())
    内 = str(params.get("inner") or "")
    if 内:
        try:
            体 += 消息构造._字节(2, bytes.fromhex(内))
        except ValueError:
            raise NotImplementedError("inner 不是合法 hex") from None
    码, 正文 = _发(端, 37844, 1, 体)
    if 码 is None:
        return {"status": "failed", "retcode": 1500, "message": "0x93d4_1 无应答", "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "闪传下载链接被拒（业务码=%s）" % 码, "data": None}
    return {"status": "ok", "retcode": 0, "data": 转字典(正文) or {}}


# ---------------------------------------------------------------- 文件集下载地址（0x93d4_1）
# 参照物 flash-transfer/get-download-url.ts：
#   req { 1 filesetUuid, 2 inner{1 "", 2:1, 3:18, 4 "", 5{1:0}, 6{1:0,2:0}}, 3:7, 4:1 }
#   rsp 1[]{ 2 序号, 3 fileInfo[]{1 filesetUuid, 2 fileUuid, 5 序号, 11 大小, ...} }
# **inner 那几个字段不能省**：只发 uuid 时服务端回空结构（2026-11-22 实测）。
@动作("oidb_get_download_url", "get_download_url")
def 文件集下载信息(端, params):
    """文件集里每个文件的元信息（fileUuid / 序号 / 大小）。参数：fileset_uuid。"""
    uuid = str(params.get("fileset_uuid") or params.get("uuid") or "")
    if not uuid:
        raise NotImplementedError("缺 fileset_uuid（先用 list_filesets 拿）")
    内 = b"".join([
        消息构造._字节(1, b""),
        消息构造._变长(2, 1),
        消息构造._变长(3, 18),
        消息构造._字节(4, b""),
        消息构造._字节(5, 消息构造._变长(1, 0)),
        消息构造._字节(6, 消息构造._变长(1, 0) + 消息构造._变长(2, 0)),
    ])
    体 = b"".join([
        消息构造._字节(1, uuid.encode()),
        消息构造._字节(2, 内),
        消息构造._变长(3, 7),
        消息构造._变长(4, 1),
    ])
    码, 正文 = _发(端, 37844, 1, 体)      # 0x93d4
    if 码 is None:
        return {"status": "failed", "retcode": 1500, "message": "0x93d4_1 无应答", "data": None}
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": "取下载信息被拒（业务码=%s）" % 码, "data": None}
    return {"status": "ok", "retcode": 0, "data": _摊下载信息(正文)}


def _摊下载信息(正文):
    """把 0x93d4 的应答摊成 [{fileset_uuid, file_uuid, index, size, ...}]。"""
    from 编解码.消息解析 import 转字典
    树 = 转字典(正文 or b"") or {}
    出 = []
    for 组 in (树.get("1") or []):
        for 信息 in ((组 or {}).get("3") or []):
            if not isinstance(信息, dict):
                continue

            def 首(k):
                值 = 信息.get(k)
                return 值[0] if isinstance(值, list) and 值 else None

            出.append({"fileset_uuid": 首("1") or "", "file_uuid": 首("2") or "",
                       "index": 首("5") or 0, "size": 首("11") or 0,
                       "原始": 信息})
    return {"files": 出, "条数": len(出), "结构": 树}


# ============================================================================
# 2026-11-27 补：闪传文件 删 / 改名
# ============================================================================

@动作("delete_flash_file")
def 删闪传文件(端, params):
    """删闪传文件（0x9407_1）。参数：fileset_uuid。"""
    uuid = str(params.get("fileset_uuid") or "")
    if not uuid:
        return {"status": "failed", "retcode": 1400,
                "message": "delete_flash_file 要 fileset_uuid", "data": None}
    body = b"".join([
        消息构造._字节(1, uuid.encode()),
        消息构造._字节(2, b""),
        消息构造._变长(3, 7),
    ])
    码, 正文 = _发(端, 0x9407, 1, body)
    文 = ""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"删闪传文件被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0, "data": {"fileset_uuid": uuid, "deleted": True}}


@动作("rename_flash_file")
def 改闪传文件(端, params):
    """改闪传文件名（0x9427_0）。参数：fileset_uuid, new_name。"""
    uuid = str(params.get("fileset_uuid") or "")
    新名 = str(params.get("new_name") or params.get("newName") or "")
    if not uuid or not 新名:
        return {"status": "failed", "retcode": 1400,
                "message": "rename_flash_file 要 fileset_uuid 和 new_name", "data": None}
    name = 消息构造._字节(1, 新名.encode()) + 消息构造._字节(2, 新名.encode())
    body = b"".join([
        消息构造._字节(1, uuid.encode()),
        消息构造._字节(2, name),
        消息构造._字节(3, 消息构造._变长(1, 0)),
    ])
    码, 正文 = _发(端, 0x9427, 0, body)
    文 = ""
    if 码:
        return {"status": "failed", "retcode": int(码),
                "message": f"改闪传文件被拒：{文}", "data": None}
    return {"status": "ok", "retcode": 0,
            "data": {"fileset_uuid": uuid, "new_name": 新名}}
