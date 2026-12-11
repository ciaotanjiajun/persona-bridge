#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""库解密器 —— 把 QQ 本地 nt_db 解成能用 sqlite3 直接打开的明文库。

为什么要它：聊天记录、群成员、资料这些本地库全是 SQLCipher 加密的，
`sqlite3 nt_msg.db` 只会回一句「file is not a database」。而「最近的上下文」
「翻旧消息」这类需求靠协议端一条条拉很慢，本地库是现成的。

三层知识，缺一层都打不开：

  1. 库文件头部有 **1024 字节**自有前缀（DAO_QDB_HDR）。
     从偏移 47 开始的 128 个十六进制字符是 **KDF salt 的「申请凭据」**，
     要原样（小写）发给服务端取 dbKey —— Oidb 0xcde_2，请求体 `{2:{1:salt}}`。

  2. 1024 之后才是 SQLCipher 流：第 1 页前 16 字节是真正的 **KDF salt**。

  3. 每页 = AES-256-CBC（IV 在页尾）+ 页尾 HMAC（2026-11 的 QQ 是 **sha1**，
     所以页尾保留区 = ceil((16+20)/16)*16 = 48 字节），
     AES 密钥 = pbkdf2(dbKey, salt, 4000, 32, **sha512**)。
     这三个参数各版本会变，所以本工具**逐库试**（4 种页 HMAC × 3 种 KDF HMAC），
     用「第 1 页解出来像不像 SQLite 头」做判据，不写死。

WAL：QQ 长期挂着 -wal，最新提交只在 wal 里。但**过期的 wal 回放进去会把库写坏**，
所以先回放一份、用 sqlite3 的 quick_check 验，验过才用，验不过就退回主库。
（实测本机这个 wal 就是过期的：它自称 5571 页，主库却有 5785 页。）

用法：
    ./库解密器.py                              # 解 nt_msg.db 并顺手报行数
    ./库解密器.py --库 group_info.db --出 /tmp/群资料.db
    ./库解密器.py --密钥 ';aQQG+h96]Tt(Edg'   # 跳过取密钥（密钥已知时）
"""

import argparse
import hashlib
import json
import math
import os
import sqlite3
import struct
import sys
import urllib.request

# 库解密器 在 宿主层/ 下，ROOT 统一指「QQ根」（老脚本的假定）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # src/QQ
sys.path.insert(0, ROOT)

def _找默认库():
    """在本机 QQ 数据根里找最大的 nt_msg.db · 不写死任何一台机器的路径。"""
    import glob
    候选 = glob.glob(os.path.expanduser("~/.config/QQ/nt_qq_*/nt_db/nt_msg.db"))
    候选 += glob.glob(os.path.join(os.environ.get("XDG_CONFIG_HOME") or "/nonexistent",
                                   "QQ", "nt_qq_*", "nt_db", "nt_msg.db"))
    候选 = [c for c in 候选 if os.path.exists(c)]
    return max(候选, key=os.path.getsize) if 候选 else ""


默认库 = os.environ.get("QH_MSG_DB") or _找默认库()
默认库目录 = os.path.dirname(默认库) if 默认库 else ""
SQLITE_魔数 = b"SQLite format 3\x00"

库头 = 1024          # QQ 自有前缀长度
页大小 = 4096
盐长 = 16
块长 = 16
密钥长 = 32
迭代 = 4000
页hmac候选 = (("none", 0), ("sha1", 20), ("sha256", 32), ("sha512", 64))
kdf候选 = ("sha1", "sha256", "sha512")


def _aes_cbc解(密文, 密钥, iv):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    解 = Cipher(algorithms.AES(密钥), modes.CBC(iv)).decryptor()
    return 解.update(密文) + 解.finalize()


def _留区(digest_len):
    """页尾保留区：IV + HMAC 摘要，向上取整到 AES 块长。"""
    return int(math.ceil((块长 + digest_len) / 16.0)) * 16


def _解页(页, 密钥, 跳过, 留区):
    密文长 = 页大小 - 跳过 - 留区
    if 密文长 <= 0:
        return None
    密文 = 页[跳过:跳过 + 密文长]
    iv = 页[跳过 + 密文长:跳过 + 密文长 + 块长]
    return _aes_cbc解(密文, 密钥, iv)


def _像sqlite头(体):
    if len(体) < 8:
        return False
    页 = struct.unpack(">H", 体[0:2])[0]
    return (页 == 1 or (512 <= 页 <= 65536 and 页 & (页 - 1) == 0)) \
        and 体[5] == 64 and 体[6] == 32 and 体[7] == 32


def 探算法(图, 口令):
    """逐组试参数，返回 (页hmac名, 摘要长度, kdf名, 密钥)。"""
    if len(图) < 库头 + 页大小:
        raise RuntimeError("库文件太短（%d 字节），不像 nt_db" % len(图))
    首页 = 图[库头:库头 + 页大小]
    盐 = 首页[:盐长]
    for 名, 摘要 in 页hmac候选:
        留区 = _留区(摘要)
        for kdf in kdf候选:
            密钥 = hashlib.pbkdf2_hmac(kdf, 口令, 盐, 迭代, 密钥长)
            体 = _解页(首页, 密钥, 盐长, 留区)
            if 体 is not None and _像sqlite头(体):
                return 名, 摘要, kdf, 密钥
    raise RuntimeError("这套口令解不开第 1 页（口令错了，或者库布局不是 QQ NT 的）")


def _写页(图, 页号, 体):
    起 = (页号 - 1) * 页大小
    if 页号 == 1:
        图[0:16] = SQLITE_魔数
        图[16:16 + len(体)] = 体
        图[16:18] = struct.pack(">H", 页大小)
        图[18] = 1
        图[19] = 1
    else:
        图[起:起 + len(体)] = 体


def 解整库(图, 口令):
    """解主库文件，返回 (明文图, 参数说明)。"""
    名, 摘要, kdf, 密钥 = 探算法(图, 口令)
    留区 = _留区(摘要)
    流 = 图[库头:]
    页数 = len(流) // 页大小
    明文 = bytearray(页数 * 页大小)
    for i in range(页数):
        体 = _解页(流[i * 页大小:(i + 1) * 页大小], 密钥, 盐长 if i == 0 else 0, 留区)
        if 体 is None:
            raise RuntimeError("第 %d 页解不出来" % (i + 1))
        _写页(明文, i + 1, 体)
    return 明文, {"页hmac": 名, "kdf": kdf, "页数": 页数}


def 回放wal(图, 密钥, 留区):
    """把 -wal 里**已提交**的帧盖上去。幂等，不改原图。"""
    帧们 = []
    偏移 = 32
    while 偏移 + 24 + 页大小 <= len(图["wal"]):
        头 = 图["wal"][偏移:偏移 + 24]
        页号, 提交页数 = struct.unpack(">II", 头[:8])
        帧们.append((偏移, 页号, 提交页数))
        偏移 += 24 + 页大小
    末 = None
    for i, (_, _, 提交页数) in enumerate(帧们):
        if 提交页数:
            末 = i
    if 末 is None:
        return None, 0
    新 = bytearray(图["明文"])
    # 主库可能只有 1 页（表全在 -wal 里没 checkpoint）—— 2026-11-25 这台机器上的
    # QQ 3.2.35 就是这样：login.db 5120 字节、解出来只够一页，login_table 完全长在
    # -wal 的 19 个帧里。以前这里要求「页号 * 页大小 <= len(新)」，于是第 2 页起
    # 全部被跳过，回放出来的库一张表都没有（面板就一直说「login.db 里对不上是哪个号」）。
    # 回放前先按已提交帧的最大页号把明文图撑够，再让 _写页 按页号落盘。
    需求 = max((页号 for _, 页号, _ in 帧们[:末 + 1] if 页号), default=0) * 页大小
    if len(新) < 需求:
        新.extend(b"\x00" * (需求 - len(新)))
    for 偏移, 页号, _ in 帧们[:末 + 1]:
        if 页号:
            体 = _解页(图["wal"][偏移 + 24:偏移 + 24 + 页大小], 密钥,
                       盐长 if 页号 == 1 else 0, 留区)
            if 体 is not None:
                _写页(新, 页号, 体)
    return 新, 末 + 1


def 能打开(明文图):
    """落临时文件让 sqlite3 自己判 —— 比自己比对页结构靠谱。"""
    import tempfile
    临时 = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    临时.write(明文图)
    临时.close()
    try:
        连 = sqlite3.connect("file:%s?mode=ro" % 临时.name, uri=True)
        结果 = 连.execute("pragma quick_check").fetchone()[0]
        连.close()
        return 结果 == "ok", 结果
    except sqlite3.DatabaseError as e:
        return False, str(e)
    finally:
        os.unlink(临时.name)


def _账号端点():
    """(地址, token)：从**连接侧自己的账号目录**拼出来（账号信息.yaml 的 端口 / token）。

    这里以前读的是机器人的 `数据/网络配置.yaml`，而且路径还拼错了一层
    （`连接/数据/...`，从来就没读到过），所以一直是「3000 + 空 token」硬扛着 ——
    本机 loopback 不校验 token，才没暴露。现在按分工改：连接侧只认自己的账号目录，
    机器人那份网络配置是「她」的，不翻（2026-11-23）。
    """
    import glob
    连接根 = os.path.dirname(os.path.dirname(ROOT))    # ROOT = 连接/源码/QQ → 连接
    候选 = []
    for 路 in sorted(glob.glob(os.path.join(连接根, "人格", "*", "*", "*", "账号信息.yaml"))):
        值 = {}
        try:
            with open(路, encoding="utf-8") as f:
                for 行 in f:
                    行 = 行.split("#")[0].strip()
                    if not 行 or ":" not in 行 or 行[:1] in ("-", " "):
                        continue
                    k, v = 行.split(":", 1)
                    值[k.strip()] = v.strip().strip("'\"")
        except OSError:
            continue
        候选.append((str(值.get("端口") or "").strip(), str(值.get("token") or "").strip(),
                     str(值.get("投递") or "").strip()))
    for 口, 令, _投 in 候选:                            # 先挑默认口那个号（协议端默认就是它）
        if 口 in ("", "3000"):
            return "http://127.0.0.1:%s" % (口 or "3000"), 令
    if 候选:
        return "http://127.0.0.1:%s" % (候选[0][0] or "3000"), 候选[0][1]
    return "http://127.0.0.1:3000", ""


def 取密钥(库路径, token):
    """问协议端要 dbKey（它内部走 Oidb 0xcde_2）。端点和 token 从账号目录读。"""
    地址, 令 = _账号端点()
    令牌 = token or 令
    请求 = urllib.request.Request(
        地址 + "/q_raw_dbkey",
        data=json.dumps({"db_path": 库路径}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + (令牌 or "")})
    with urllib.request.urlopen(请求, timeout=20) as r:
        回 = json.loads(r.read().decode())
    if 回.get("status") != "ok":
        raise RuntimeError("取密钥失败：%s" % 回.get("message"))
    return 回["data"]["db_key"]


def 主函数():
    ap = argparse.ArgumentParser(description="QQ nt_db 解密")
    ap.add_argument("--库", default=默认库, help="要解的 .db（默认 nt_msg.db）")
    ap.add_argument("--出", default="", help="明文输出路径（默认 /tmp 下同名）")
    ap.add_argument("--密钥", default="", help="已知 dbKey 就直接给，省一次请求")
    ap.add_argument("--令牌", default="", help="协议端 token（默认读连接侧账号目录的 账号信息.yaml）")
    ap.add_argument("--不wal", action="store_true", help="忽略 -wal 尾包")
    args = ap.parse_args()

    口令 = (args.密钥 or 取密钥(args.库, args.令牌)).encode()
    图 = open(args.库, "rb").read()
    明文, 参数 = 解整库(图, 口令)

    用了wal = 0
    if not args.不wal and os.path.exists(args.库 + "-wal"):
        留区 = _留区(dict(页hmac候选)[参数["页hmac"]])
        _, _, _, 密钥 = 探算法(图, 口令)
        新, 帧数 = 回放wal({"明文": 明文, "wal": open(args.库 + "-wal", "rb").read()},
                          密钥, 留区)
        if 新 is not None:
            好, 原因 = 能打开(新)
            if 好:
                明文, 用了wal = 新, 帧数
            else:
                print("[库解密] 跳过 -wal（回放 %d 帧后 quick_check=%s，说明它是过期尾包）"
                      % (帧数, 原因))

    出 = args.出 or os.path.join("/tmp", os.path.basename(args.库))
    with open(出, "wb") as f:
        f.write(明文)
    print("[库解密] %s → %s（%d 字节，%d 页，页hmac=%s kdf=%s，wal帧=%d）"
          % (os.path.basename(args.库), 出, len(明文), 参数["页数"],
             参数["页hmac"], 参数["kdf"], 用了wal))
    try:
        连 = sqlite3.connect("file:%s?mode=ro" % 出, uri=True)
        表们 = [r[0] for r in 连.execute(
            "select name from sqlite_master where type='table' order by name")]
        计数 = []
        for 表 in 表们:
            try:
                计数.append("%s=%d" % (表, 连.execute('select count(*) from "%s"' % 表).fetchone()[0]))
            except sqlite3.DatabaseError:
                pass
        连.close()
        print("[库解密] %d 张表：%s" % (len(表们), "，".join(表们[:8])))
        if 计数:
            print("[库解密] 行数：%s" % "，".join(计数[:10]))
    except sqlite3.DatabaseError as e:
        print("[库解密] 解出来打不开：%s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(主函数())
