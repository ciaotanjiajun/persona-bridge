#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传：把字节真正送上去 —— sliceupload（HTTPS，不是 highway）+ 整套编排。

为什么这条能绕开群文件那条死路：闪传的字节走
`POST https://multimedia.qfile.qq.com/sliceupload`（普通 HTTPS + protobuf），
不碰 highway 那套帧，也不用 FTN 的二进制头。

流程（照参照物 `bridge/apis/flash-transfer.ts` 的 createFlashTask）：
    0x93cf_1 申请集合 → 0x93d0_1 提交文件 → 0x93db_1 完成集合
    → 每个文件：0x12a9_100 拿 rkey → 0x12a9_103 登记 fileId → 逐片 sliceupload
    → 0x93d1_1 集合状态 → 0x93d7_1 发给群/人

两个坑，都是服务端较真出来的：
  1. `sha1StateV` 要的是「**从文件开头到该片末尾**的 SHA1 中间态（不 finalize，小端 20 字节）」，
     最后一片放整文件标准 SHA1。传每片自己的 SHA1 会被拒（file range data sha1 not match）。
  2. fileId 是客户端拼的 protobuf（base64url），appid 主文件固定 **14901**；
     sliceupload 请求体里的 appid 却是 **14901**、下载链接的 appid 是 14902 —— 不能混。
"""

import base64
import http.client
import os
import struct
import time

from 编解码 import 消息构造

切片大小 = 1024 * 1024
_压缩 = {"zip", "rar", "tar", "bz2", "xz", "tgz", "gz", "7z"}
_图片 = {"png", "jpg", "jpeg", "gif", "bmp", "webp", "heic", "avif", "tif", "tiff"}
_音频 = {"mp3", "flac", "wav", "aac", "m4a", "ogg", "opus", "wma", "amr", "aiff"}
_视频 = {"mp4", "mkv", "avi", "mov", "flv", "wmv", "webm", "m4v", "ts", "mpg", "mpeg"}


def 类型码(文件名):
    """→ (0x93cf 的粗类码, 0x93d0/0x12a9 的格式码)。"""
    扩 = os.path.splitext(文件名)[1].lstrip(".").lower()
    粗 = 6 if 扩 == "zip" else (2 if 扩 in _压缩 else 7)
    if 扩 in _图片:
        细 = 26
    elif 扩 in _音频:
        细 = 1
    elif 扩 in _视频:
        细 = 2
    elif 扩 in ("doc", "docx"):
        细 = 3
    elif 扩 in _压缩:
        细 = 4
    else:
        细 = 11
    return 粗, 细


class 自己SHA1:
    """按 1 MiB 边界快照的 SHA1（要喂的块都是 1 MiB 的整数倍，所以不会出现半个块）。"""

    def __init__(self):
        self.态 = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
        self.缓 = b""
        self.总长 = 0

    @staticmethod
    def _rot(v, n):
        return ((v << n) | (v >> (32 - n))) & 0xFFFFFFFF

    def _块(self, b):
        w = list(struct.unpack(">16I", b))
        for i in range(16, 80):
            w.append(self._rot(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1))
        a, bb, c, d, e = self.态
        for i in range(80):
            if i < 20:
                f = (bb & c) | (~bb & d)
                k = 0x5A827999
            elif i < 40:
                f = bb ^ c ^ d
                k = 0x6ED9EBA1
            elif i < 60:
                f = (bb & c) | (bb & d) | (c & d)
                k = 0x8F1BBCDC
            else:
                f = bb ^ c ^ d
                k = 0xCA62C1D6
            临 = (self._rot(a, 5) + (f & 0xFFFFFFFF) + e + k + w[i]) & 0xFFFFFFFF
            e, d, c, bb, a = d, c, self._rot(bb, 30), a, 临
        self.态 = [(x + y) & 0xFFFFFFFF for x, y in zip(self.态, (a, bb, c, d, e))]

    def 喂(self, 数据):
        self.总长 += len(数据)
        self.缓 += 数据
        while len(self.缓) >= 64:
            self._块(self.缓[:64])
            self.缓 = self.缓[64:]

    def 快照小端(self):
        if self.缓:
            补 = self.缓 + b"\x80" + b"\x00" * ((55 - len(self.缓)) % 64) + \
                struct.pack(">Q", self.总长 * 8)
            备份 = list(self.态)
            for i in range(0, len(补), 64):
                self._块(补[i:i + 64])
            出 = struct.pack("<5I", *self.态)
            self.态 = 备份
            return 出
        return struct.pack("<5I", *self.态)

    def 摘要(self):
        备份 = (list(self.态), self.缓, self.总长)
        补 = self.缓 + b"\x80" + b"\x00" * ((55 - len(self.缓)) % 64) + \
            struct.pack(">Q", self.总长 * 8)
        for i in range(0, len(补), 64):
            self._块(补[i:i + 64])
        出 = struct.pack(">5I", *self.态)
        self.态, self.缓, self.总长 = 备份
        return 出


def 算状态(数据):
    """→ (每片一个小端中间态 + 最后一片整文件 SHA1, 切片数, 整文件 sha1 字节)"""
    片数 = max(1, (len(数据) + 切片大小 - 1) // 切片大小)
    sha = 自己SHA1()
    态们 = []
    for i in range(片数):
        块 = 数据[i * 切片大小:(i + 1) * 切片大小]
        sha.喂(块)
        态们.append(sha.快照小端() if i < 片数 - 1 else sha.摘要())
    return 态们, 片数, 态们[-1]


def 组文件id(sha1字节, 大小, appid=14901):
    """客户端拼的 fileId（base64url）。appid 主文件 14901。"""
    内 = b"".join([
        消息构造._字节(2, sha1字节),
        消息构造._变长含零(3, int(大小)),
        消息构造._变长(4, appid),
        消息构造._变长(5, int(time.time() * 1000000)),
        消息构造._字节(6, b"prod"),
        消息构造._变长(10, 1209600),
        消息构造._字节(11, os.urandom(16)),
        消息构造._字节(15, os.urandom(3)),
        消息构造._字节(16, b"gz"),
    ])
    串 = base64.urlsafe_b64encode(内).decode()
    return 串.rstrip("=")


def 传一片(rkey, 数据, 态们, 起点, 块, appid=14901):
    """POST 一片。返回 True/False（服务端业务体 f5 必须是 "success"）。"""
    import hashlib as _h
    负载 = b"".join([
        消息构造._文本含空(1, b""),
        消息构造._字节(2, rkey.encode()),
        消息构造._变长含零(3, 起点),
        消息构造._变长含零(4, 起点 + len(块) - 1),
        消息构造._字节(5, _h.sha1(块).digest()),
        消息构造._字节(6, b"".join(消息构造._字节(1, x) for x in 态们)),
        消息构造._字节(7, 块),
    ])
    体 = b"".join([
        消息构造._变长含零(1, 0),
        消息构造._变长(2, int(appid)),
        消息构造._变长含零(3, 2),
        消息构造._字节(107, 负载),
    ])
    套 = http.client.HTTPSConnection("multimedia.qfile.qq.com", 443, timeout=40)
    try:
        套.request("POST", "/sliceupload", body=体, headers={
            "Accept": "*/*",
            "Connection": "Keep-Alive",
            "User-Agent": "Mozilla/5.0 (compatible; MSIE 10.0; Windows NT 6.2)",
            "Pragma": "no-cache",
            "Cache-Control": "no-cache",
            "Content-Length": str(len(体)),
            "X-Retried-Times": "1",
        })
        回 = 套.getresponse()
        裸 = 回.read()
    finally:
        try:
            套.close()
        except OSError:
            pass
    from 编解码.线格式层 import 线消息
    根 = 线消息.decode(裸 or b"")
    状态 = ""
    for f in (根.全部字段 or []) if 根 is not None else []:
        if f.字段号 == 5 and f.类型 == 2:
            状态 = (f.字节 or b"").decode("utf-8", "replace")
    return 状态 == "success", 状态, 裸


def _执行(端, 名, 参, 超时=25.0):
    """跑一个闪传服务：拿规格 → 执行 → 出错就抛（不给上层留半截状态）。"""
    import 服务 as _服务
    from 服务.规格 import 规格定义

    if not _服务.表:
        _服务.载入()
    结 = 规格定义.执行(端, _服务.拿(名), 参, 超时=超时)
    if not 结.get("ok"):
        raise RuntimeError("闪传 %s 失败：%s" % (名, 结.get("错误") or 结))
    return 结["数据"]


def 取闪传直链(端, 集合, 序号=1):
    """拿 fileset 里某个文件的主文件直链（0x93d4 取 fileId → 0x12a9_200 换 URL）。"""
    信息 = _执行(端, "下载信息", {"fileset": 集合})
    文件们 = 信息.get("文件们") or []
    if not 文件们:
        raise RuntimeError("fileset 里没有文件：%s" % 集合)
    选 = None
    for 条 in 文件们:
        if int(条.get("序号") or 0) == int(序号):
            选 = 条
            break
    选 = 选 or 文件们[0]
    if not 选.get("主文件id"):
        raise RuntimeError("这条文件没有主文件 fileId（缩略图补齐了吗？）：%r" % (选,))
    直 = _执行(端, "下载直链", {"fileset": 集合, "file_uuid": 选.get("file_uuid") or "",
                              "name": 选.get("name") or "", "file_id": 选["主文件id"]})
    return 直["url"], 选


def 下载闪传文件(端, 集合, 落盘路, 序号=1):
    """按 fileset 把主文件下到本地。回 {路径, 字节, 名称, sha1}。"""
    import hashlib as _h
    import urllib.request

    url, 条 = 取闪传直链(端, 集合, 序号)
    要求 = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; MSIE 10.0; Windows NT 6.2)",
        "Accept": "*/*"})
    数据 = b""
    with urllib.request.urlopen(要求, timeout=120) as 回:
        数据 = 回.read()
    if not 数据:
        raise RuntimeError("下载回来是空的：%s" % url)
    目录 = os.path.dirname(os.path.abspath(落盘路))
    if 目录:
        os.makedirs(目录, exist_ok=True)
    with open(落盘路, "wb") as f:
        f.write(数据)
    期望 = int(条.get("size") or 0)
    return {"路径": os.path.abspath(落盘路), "字节": len(数据), "名称": 条.get("name") or "",
            "大小对得上": (len(数据) == 期望) if 期望 else None,
            "sha1": _h.sha1(数据).hexdigest()}


def 造缩略图(宽=526, 高=360):
    """生成一张随机纯色 PNG（QQ 客户端缩略图就是 526x360；1x1 会被服务端 400 拒掉）。
    每次随机颜色，SHA1 不同，避免被秒传命中。"""
    import zlib
    r, g, b = (os.urandom(1)[0] for _ in range(3))
    行 = bytes([0]) + bytes((r, g, b)) * 宽
    原 = 行 * 高

    def 块(型, 数据):
        return (struct.pack(">I", len(数据)) + 型 + 数据
                + struct.pack(">I", zlib.crc32(型 + 数据) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", 宽, 高, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + 块(b"IHDR", ihdr)
            + 块(b"IDAT", zlib.compress(原, 6)) + 块(b"IEND", b""))


def _传一个文件(端, 集合, 数据, 名, 序号, 格式码, appid=14901, 缩略=None, 宽=0, 高=0,
               file_uuid=None):
    """prepare → apply(登记 fileId) → sliceupload。回 fileUuid。

    **file_uuid 必须跟 0x93d0 commit 里那条一模一样** —— 不一致的话服务端不把文件
    计进 fileset（表现：0x93d4 的 f14 主文件入口是空的，永远拿不到下载直链）。
    """
    import hashlib as _h
    import uuid as _uuid
    from 服务.规格 import 规格定义
    import 服务 as _服务

    def 执行(名_, 参):
        结 = 规格定义.执行(端, _服务.拿(名_), 参, 超时=25.0)
        if not 结.get("ok"):
            raise RuntimeError("闪传 %s 失败：%s" % (名_, 结.get("错误") or 结))
        return 结["数据"]

    文件uuid = str(file_uuid or _uuid.uuid4())
    态们, 片数, 整sha1 = 算状态(数据)
    md5 = _h.md5(数据)
    参 = {"fileset": 集合, "file_uuid": 文件uuid, "name": 名, "size": len(数据),
         "sha1hex": 整sha1.hex(), "md5hex": md5.hexdigest(), "序号": 序号,
         "格式码": 格式码, "缩略": 缩略, "宽": 宽, "高": 高}
    准备 = 执行("准备上传", 参)
    执行("登记文件", dict(参, file_id=组文件id(整sha1, len(数据), appid=appid)))
    if 准备.get("秒传"):
        return 文件uuid
    rkey = 准备["rkey"]
    for i in range(片数):
        起 = i * 切片大小
        块 = 数据[起:起 + 切片大小]
        好, 状态, 裸 = 传一片(rkey, 数据, 态们, 起, 块, appid=appid)
        if not 好:
            raise RuntimeError("切片 %d/%d 上传失败（%s）：状态=%r"
                               % (i + 1, 片数, 名, 状态))
    return 文件uuid


def 发闪传文件(端, 群号=0, uid="", 路径=None, 名字=None):
    """把本地文件作为「闪传」发给群/人。回 {fileset, 名称, 字节}。

    群里发文件就走这条（群文件那条 highway 落不了库，这条是另一套协议）。
    """
    import hashlib as _h
    import 服务 as _服务

    if not _服务.表:
        _服务.载入()
    from 服务.规格 import 规格定义
    def 执行(名, 参, 超时=20.0):
        规 = _服务.拿(名)
        结 = 规格定义.执行(端, 规, 参, 超时=超时)
        if not 结.get("ok"):
            raise RuntimeError("闪传 %s 失败：%s" % (名, 结.get("错误") or 结))
        return 结["数据"]

    数据 = open(路径, "rb").read()
    if not 数据:
        raise ValueError("文件是空的")
    名 = str(名字 or os.path.basename(路径))
    粗, 细 = 类型码(名)
    自己uid = 端.编解码.取uid(int(端.账号)) or ""
    自己昵称 = ""
    try:
        自己昵称 = 端.取昵称(int(端.账号)) or ""
    except Exception:  # noqa: BLE001
        pass
    开 = 执行("申请集合", {"name": 名, "orig": 名, "size": len(数据), "type_code": 粗,
                        "自己uin": str(端.账号), "自己uid": 自己uid, "昵称": 自己昵称})
    集合 = 开["fileset"]
    链接 = 开.get("分享链接") or ""
    import uuid as _uuid
    文件uuid = str(_uuid.uuid4())
    执行("提交文件", {"fileset": 集合, "文件们": [{
        "file_uuid": 文件uuid, "name": 名, "orig": 名, "size": len(数据),
        "序号": 1, "格式码": 细}]})
    执行("完成集合", {"fileset": 集合})

    _传一个文件(端, 集合, 数据, 名, 1, 细, file_uuid=文件uuid)

    # 两张缩略图（QQ 卡片/下载入口要靠它们关联，缺了主文件在服务端就没有下载入口）
    缩 = 造缩略图()
    缩md5 = _h.md5(缩).hexdigest()
    _传一个文件(端, 集合, 缩, "%s_one.png" % 文件uuid[:8], 2, 26,
              appid=14903, 缩略="png", 宽=526, 高=360)
    # jpg 缩略图**用主文件的 fileUuid**（服务端据此把缩略图挂到主文件上）
    _传一个文件(端, 集合, 缩, "%s.jpg" % 缩md5, 3, 2,
              appid=14902, 缩略="jpg", 宽=526, 高=360, file_uuid=文件uuid)

    执行("集合状态", {"fileset": 集合, "状态": 6})
    执行("发送闪传", {"fileset": 集合, "group_id": int(群号 or 0), "uid": uid or ""})
    return {"fileset": 集合, "名称": 名, "字节": len(数据), "分享链接": 链接}
