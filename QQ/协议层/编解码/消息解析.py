#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import re
"""消息解析 —— MsgPush 包体 → OneBot v11 事件

结构全部来自实测（样本在 实验/包样本/，解析器 构建/包体探照.py）：

    trpc.msg.olpush.OlPushService.MsgPush 的 body
    根 #1 = 消息包
      #1 消息头 { 1 发送者uin, 2 发送者uid, 3 聊天类型?, 5 peerUin, 6 peerUid }
      #2 元信息 { 1 类型, 4 msgId, 6 时间戳, 9 chatType }
      #3 内容   { 1 { 1 样式(9=字体名), 2 { 1 元素串 } } }

元素串是 QQ 自己的桶格式：`<type 1 字节><len varint><body len 字节>`，
type=10 是文本（`\\n\\x1b自检：编解码探路二` = 10, 27, "自检：编解码探路二" 27 字节）。

不确定的地方一律标在事件的 `_原始` 里，不猜成"看起来对"的值。
"""

from . import 推送类型
from .线格式层 import WireType_LengthDelimited, 线消息

# 元素类型（实测只有文本确认过，其余先按类型号透传）
元素_文本 = 10


def _字段们(消息, 号):
    return [f for f in 消息.全部字段 if f.字段号 == 号]


def _子消息(消息, 号):
    """取第一个同号 LengthDelimited 字段当子消息，解不出返回 None。"""
    for f in _字段们(消息, 号):
        if f.类型 == WireType_LengthDelimited and f.字节:
            m = 线消息.decode(f.字节)
            if m is not None:
                return m
    return None


def _取无符(消息, 号):
    if 消息 is None:
        return None
    v = 消息.取变长(号)
    return v


def _取字节(消息, 号):
    if 消息 is None:
        return None
    for f in _字段们(消息, 号):
        if f.类型 == WireType_LengthDelimited and f.字节:
            return f.字节
    return None


def _取串(消息, 号):
    if 消息 is None:
        return None
    for f in _字段们(消息, 号):
        if f.类型 == WireType_LengthDelimited and f.字节:
            try:
                return f.字节.decode("utf-8")
            except UnicodeDecodeError:
                return None
    return None


def _解变长(数据, 位置):
    """最小的 varint 读取（不依赖线格式层内部实现）。"""
    值 = 0
    移位 = 0
    for _ in range(10):
        if 位置 >= len(数据):
            return None, 位置
        b = 数据[位置]
        位置 += 1
        值 |= (b & 0x7F) << 移位
        if not (b & 0x80):
            return 值, 位置
        移位 += 7
    return None, 位置


def 解元素串(数据):
    """把 QQ 的元素桶拆成 [{"类型": n, "文本": ...}]，认不出的留原始字节。"""
    结果 = []
    位置 = 0
    n = len(数据)
    while 位置 < n:
        类型 = 数据[位置]
        位置 += 1
        长, 位置 = _解变长(数据, 位置)
        if 长 is None or 长 > n - 位置:
            break
        体 = bytes(数据[位置:位置 + 长])
        位置 += 长
        if 类型 == 元素_文本:
            try:
                结果.append({"类型": "文本", "文本": 体.decode("utf-8")})
            except UnicodeDecodeError:
                结果.append({"类型": 类型, "字节": 体})
        else:
            结果.append({"类型": 类型, "字节": 体})
    return 结果


def _走(m, 号列):
    """按字段号一路走 LengthDelimited 子消息，走到头返回那个子消息；断了返回 None。"""
    cur = m
    for 号 in 号列:
        if cur is None:
            return None
        nxt = None
        for f in cur.全部字段:
            if f.字段号 == 号 and f.类型 == WireType_LengthDelimited and f.字节:
                nxt = 线消息.decode(f.字节)
                break
        cur = nxt
    return cur


def _路串(m, 号列):
    """按号列走到一层子消息，再取其中某号字段的字符串。号列最后一号是取串的字段。"""
    父 = _走(m, 号列[:-1])
    return _取串(父, 号列[-1]) if 父 is not None else None


def _路数(m, 号列):
    父 = _走(m, 号列[:-1])
    return _取无符(父, 号列[-1]) if 父 is not None else None


# 下载 rkey 缓存：图片 CDN 直链现在不带 rkey，要拿 0x9067_202 换。
# 协议端拿到后调 设下载rkey() 塞进来，解图片 缺 rkey 时按场景补。
_rkey表 = {}
_当前场景 = "group"


def 设下载rkey(表):
    """协议端调：{"10": (私聊图rkey, ttl), "20": (群图rkey, ttl)} 或 {10: (...)}。"""
    global _rkey表
    _rkey表 = {int(k): v for k, v in (表 or {}).items()}


def 取rkey(场景=None):
    """按场景取一个可用 rkey；没有就空串（不硬拼打不开的链接）。"""
    场景 = 场景 or _当前场景
    首选 = 20 if 场景 == "group" else 10
    for 键 in (首选, 10, 20, 2):
        值 = _rkey表.get(键)
        if 值 and 值[0]:
            return 值[0]
    return ""


def 解图片(体):
    """图片元素 → {类型:图片, url, ...}。

    实测（样本 MsgPush-2482932135）：
        Elem{ 53: { 2: { 1: { 1: { 1: 大小, 2: md5, 3: sha1, 4: 文件名, 6: 宽, 7: 高 },
                               2: fileid },
                        2: { 1: '/download?appid=1406&fileid=…', 3: 'multimedia.nt.qq.com.cn' } },
                     2: { 1: { 11: { 30: '&rkey=…' } } } } } }
    url = https://<域名><路径>&spec=0<rkey>，与 QQ 自己显示的图片地址同构。
    认不出就返回 None，不硬拼一个打不开的链接。
    """
    m = 线消息.decode(体)
    if m is None:
        return None
    域名 = _路串(m, [2, 1, 2, 3])
    路径 = _路串(m, [2, 1, 2, 1])
    rkey = _路串(m, [2, 2, 1, 11, 30]) or 取rkey()
    # **rkey 不再强制**：自己发出去的私聊图，pic 的保留段里可能没带 rkey，
    # 但文件名/尺寸/下载路径都还在 —— 有这些就够机器人记住"这是一张什么图"，
    # 硬要 rkey 会把整条消息判成空（2026-11-20 修）。
    if not (域名 and 路径):
        return None
    if not 路径.startswith("/download"):
        return None
    # extBizInfo.pic 里还有"这是什么图"：bizType 1 是动画表情，其余是普通图。
    # 参照物 ntImageUrlFromMsgInfo 那边不取这个，但它的摘要兜底是
    # `textSummary || (subType === 1 ? "[动画表情]" : "[图片]")` —— 抄过来。
    子类 = _路数(m, [2, 2, 1, 1]) or 0
    摘要 = _路串(m, [2, 2, 1, 2]) or ("[动画表情]" if 子类 == 1 else "[图片]")
    return {
        "类型": "图片",
        "url": ("https://%s%s&spec=0%s" % (域名, 路径, rkey)) if rkey else "",
        "文件名": _路串(m, [2, 1, 1, 1, 4]) or "",
        "宽": _路数(m, [2, 1, 1, 1, 6]) or 0,
        "高": _路数(m, [2, 1, 1, 1, 7]) or 0,
        "大小": _路数(m, [2, 1, 1, 1, 1]) or 0,
        "子类": 子类,
        "摘要": 摘要,
    }


def 解文件(数据):
    """文件元素 → {类型:文件, 文件名, 大小, md5, fileUuid, hash, 过期}。

    结构（2026-11-21 00:0x 抓的私聊真消息，txt / png 两种文件都是一个形状）：

        内容#3#2#1 = 元素 {
            #1 = 0             fileType
            #3 = fileUuid      "0620497ff95b09df4de35ea1c783c368_c04ab17e-e4fb-11f1-…"
            #4 = 16 字节 md5   （原始字节，不是 hex 串）
            #5 = fileName      "《择天记》原著＋续篇完整本.txt"
            #6 = fileSize      字节
            #9 = 1             subcmd
            #50 = 0            dangerEvel
            #55 = expireTime   秒（发出来时是 现在+7 天）
            #57 = fileHash     base64 串
        }
    以前这种消息只落到「兜底文本」，机器人看到的是 `[特殊消息] 文件名`
    —— 知道有个东西，但不知道是文件、多大、md5 多少。
    """
    m = 线消息.decode(数据)
    if m is None:
        return None
    名 = _取串(m, 5) or ""
    md5 = None
    for f in (m.全部字段 or []):
        if f.字段号 == 4 and f.类型 == WireType_LengthDelimited and f.字节 and len(f.字节) == 16:
            md5 = (f.字节 or b"").hex()
            break
    if not 名 or not md5:
        return None
    uuid = _取串(m, 3) or ""
    if not uuid:
        return None
    return {
        "类型": "文件",
        "文件名": 名,
        "大小": _取无符(m, 6) or 0,
        "md5": md5,
        "fileUuid": uuid,
        "hash": _取串(m, 57) or "",
        "过期": _取无符(m, 55) or 0,
    }


def _扫群文件卡(数据, 深=0):
    """在一段字节里递归找「群文件卡」：{1 busId, 2 "/uuid", 4 文件名, 8 16字节 md5}。"""
    from 编解码.线格式层 import 线消息 as _线, WireType_LengthDelimited as _LD
    if 深 > 4 or not 数据:
        return None
    树 = _线.decode(数据)
    if 树 is None or not 树.全部字段:
        return None
    总bus, 文件id, 名, md5 = 0, "", "", ""
    for f in 树.全部字段:
        if f.类型 == _LD:
            if f.字段号 == 2:
                串 = (f.字节 or b"").decode("utf-8", "replace")
                if 串.startswith("/"):
                    文件id = 串
            elif f.字段号 == 4 and not 名:
                名 = (f.字节 or b"").decode("utf-8", "replace")
            elif f.字段号 == 8 and not md5:
                原 = f.字节 or b""
                if len(原) == 16:
                    md5 = 原.hex()
                else:
                    # 实测这里是 32 个 hex 字符的字符串，不是 16 字节原始 md5
                    串 = 原.decode("utf-8", "replace")
                    if len(串) == 32 and all(c in "0123456789abcdefABCDEF" for c in 串):
                        md5 = 串.lower()
        elif f.字段号 == 1 and f.整数:
            总bus = f.整数
    if 文件id and 总bus:
        return {"类型": "文件", "文件名": 名 or "file", "大小": 0, "md5": md5,
                "fileUuid": 文件id, "batch": "", "hash": "", "bus_id": 总bus}
    for f in 树.全部字段:
        if f.类型 == _LD and f.字节:
            卡 = _扫群文件卡(f.字节, 深 + 1)
            if 卡:
                return 卡
    return None


def _找群文件卡(值, 深=0):
    """在 transElem 的值里挖出群文件卡。

    2026-11-22 实测（标标の交流里自己发的 x.txt 气泡，137 字节）：
        值开头有 3 个字节的头（`01 00 86`），真正的结构是
        { 1: 6, 2: "x.txt", 3: "2Byte", 7: { 2: { 1: 102, 2: "/7f3e…",
                                                 4: "x.txt", 8: <16B md5> } } }
    所以**不能按固定层号取**：先按 0~3 字节偏移各试一次，每次都递归找那个
    「#1 是整数、#2 以 / 开头」的子消息。找不到就返回 None（宁可空着，不编假文件名）。
    """
    if not 值:
        return None
    for 偏 in range(0, 4):
        卡 = _扫群文件卡(值[偏:], 深 + (1 if 偏 else 0))
        if 卡:
            return 卡
    return None


def 解一个元素(数据):
    """RichText.elems 里的一项（一个 Elem）→ 片段 dict。

    实测结构是**嵌套 protobuf**，不是桶：
        Elem{ 1: Text{ 1: str } }     ← 文本
        Elem{ 37: {...} }             ← 未知类型，原样透传类型号
    老写法把 elems 当「桶格式 <type 1B><len varint><body>」解 —— 第一个字节
    本来就是 protobuf 的 tag，两者长得像（0x0a 既是 tag 也是「type=10」），
    所以裸文本样本碰巧能过，一旦 Text 里再包一层 { 1: str }，文本就整段丢了。
    2026-11-19 08:15「发指令不回」就是这条路径把正文丢成空、只剩兜底串。
    """
    m = 线消息.decode(数据)
    if m is not None:
        for f in m.全部字段:
            if f.类型 != WireType_LengthDelimited or not f.字节:
                continue
            if f.字段号 == 1:                       # Text
                inner = 线消息.decode(f.字节)
                文 = _取串(inner, 1) if inner is not None else None
                if 文 is None:                      # 老样本：Text 直接是裸串
                    try:
                        文 = f.字节.decode("utf-8")
                    except UnicodeDecodeError:
                        文 = None
                if 文 is not None:
                    # @ 在 Text 的 #12 里：{ 3: atType(=2), 4: uin, 5: ?, 9: uid }
                    # 实测（群 700000001 的「@半只憨批 @Hinata 看看人家」）：
                    #   18 02 | 20 c5c49be407 | 28 00 | 4a 18 u_xxx
                    for g in (inner.全部字段 if inner is not None else []):
                        if g.字段号 != 12 or g.类型 != WireType_LengthDelimited or not g.字节:
                            continue
                        m12 = 线消息.decode(g.字节)
                        if m12 is None:
                            continue
                        if (_取无符(m12, 3) or 0) == 2 and _取无符(m12, 4):
                            return {"类型": "at", "qq": _取无符(m12, 4),
                                    "uid": _取串(m12, 9) or "", "名字": 文}
                    return {"类型": "文本", "文本": 文}
                return {"类型": 1, "字节": f.字节}
            # 图片：认得出就给出可直接下载的 url，认不出才退回类型号
            图 = 解图片(f.字节)
            if 图:
                return 图
            if f.字段号 == 53:
                # commonElem：图片走这里。解不出下载地址时**也要给占位** ——
                # 以前直接落到 "未知类型" 分支，结果自己发的图在自己这边
                # 被解析成一条空消息（2026-11-20 发图打通后发现的）。
                内 = 线消息.decode(f.字节)
                服务 = _取无符(内, 1) or 0 if 内 is not None else 0
                if 服务 == 48:
                    return {"类型": "图片", "url": ""}
            文件 = 解文件(f.字节)
            if 文件:
                return 文件
            if f.字段号 == 2:                       # 表情
                内 = 线消息.decode(f.字节)
                号 = _取无符(内, 1) or 0
                return {"类型": "表情", "id": 号}
            if f.字段号 == 8:                       # customFace（收藏表情）
                内 = 线消息.decode(f.字节 or b"")
                md5 = _取字节(内, 13) or b""
                return {"类型": "自定义表情",
                        "md5": md5.hex() if md5 else "",
                        "url": _取串(内, 15) or _取串(内, 14),
                        "width": _取无符(内, 22) or 0,
                        "height": _取无符(内, 23) or 0,
                        "size": _取无符(内, 25) or 0}
            if f.字段号 == 16:
                # 16 是「发送者卡片块」（{1: uid或昵称, 3: 1, 4: ?, 7: 群名片}），
                # 每条消息都带、不是 @。早先当成 @ 渲染，结果每条消息末尾都多一个
                # [CQ:at,qq=0]。真正的 @ 在 Text 的 #12 里。
                return None
            if f.字段号 == 45:                      # 引用回复
                内 = 线消息.decode(f.字节)
                被引序号 = _取无符(内, 1) or 0
                摘要 = ""
                摘要体 = _走(内, [5, 1])
                if 摘要体 is not None:
                    摘要 = _取串(摘要体, 1) or ""
                return {"类型": "引用", "seq": 被引序号, "摘要": 摘要}
            if f.字段号 == 5:                      # transElem：群文件气泡走这里（elemType 24）
                转 = 线消息.decode(f.字节)
                if 转 is not None and (_取无符(转, 1) or 0) == 24:
                    值 = b""
                    for g in 转.全部字段:
                        if g.字段号 == 2 and g.类型 == WireType_LengthDelimited and g.字节:
                            值 = g.字节
                            break
                    卡 = _找群文件卡(值) if 值 else None
                    if 卡:
                        return 卡
                return {"类型": 5, "字节": f.字节}
            if f.字段号 == 13:                      # 群文件气泡（GroupFileElem，兜底）
                卡 = 线消息.decode(f.字节)
                if 卡 is not None:
                    名 = _取串(卡, 1) or ""
                    大小 = _取无符(卡, 2) or 0
                    号 = _取串(卡, 3) or ""
                    批次 = _取串(卡, 4) or ""
                    if 名 or 号:
                        # 以前不认这个元素，群里发文件气泡在机器人这边就是**一条空消息**
                        return {"类型": "文件", "文件名": 名 or "file", "大小": 大小,
                                "md5": "", "fileUuid": 号, "batch": 批次, "hash": ""}
                return {"类型": 13, "字节": f.字节}
            if f.字段号 == 12:                      # richMsg（卡片；合并转发服务端会归一到这里）
                import re as _re
                import zlib as _zlib
                卡 = 线消息.decode(f.字节)
                服务号 = _取无符(卡, 2) or 0 if 卡 is not None else 0
                模板 = b""
                for g in (卡.全部字段 if 卡 is not None else []):
                    if g.字段号 == 1 and g.类型 == WireType_LengthDelimited and g.字节:
                        模板 = g.字节
                        break
                文本 = ""
                try:
                    if 模板[:1] == b"\x01":
                        文本 = _zlib.decompress(模板[1:]).decode("utf-8", "replace")
                    elif 模板[:2] == b"\x78":
                        文本 = _zlib.decompress(模板).decode("utf-8", "replace")
                except Exception:  # noqa: BLE001  解不开就按普通卡片透传
                    文本 = ""
                找到 = _re.search(r'm_resid="([^"]*)"', 文本) if 文本 else None
                if 找到:
                    return {"类型": "转发", "resid": 找到.group(1), "来源": "", "摘要": "",
                            "预览": _re.findall(r'<title[^>]*>([^<]*)</title>', 文本)[:5]}
                return {"类型": 12, "字节": f.字节, "serviceId": 服务号}
            if f.字段号 == 51:                      # LightApp（小程序 / 合并转发卡片）
                import json as _json
                import zlib as _zlib
                数据 = 线消息.decode(f.字节)
                裸 = b""
                for g in (数据.全部字段 if 数据 is not None else []):
                    if g.字段号 == 1 and g.类型 == WireType_LengthDelimited and g.字节:
                        裸 = g.字节
                        break
                载 = b""
                try:
                    if 裸[:1] == b"\x01":
                        载 = _zlib.decompress(裸[1:])
                except Exception:  # noqa: BLE001  解不开就当普通卡片透传
                    载 = b""
                if 载:
                    try:
                        应用 = _json.loads(载.decode("utf-8", "replace"))
                    except ValueError:
                        应用 = {}
                    细节 = ((应用.get("meta") or {}).get("detail")
                            if isinstance(应用.get("meta"), dict) else None) or {}
                    if 应用.get("app") == "com.tencent.multimsg" or 细节.get("resid"):
                        return {"类型": "转发",
                                "resid": str(细节.get("resid") or ""),
                                "来源": str(细节.get("source") or ""),
                                "摘要": str(细节.get("summary") or ""),
                                "预览": [str((x or {}).get("text") or "")
                                       for x in (细节.get("news") or [])
                                       if isinstance(x, dict)]}
                return {"类型": 51, "字节": f.字节}
            return {"类型": f.字段号, "字节": f.字节}   # 卡片等，先透传
    return 解元素串(数据)                              # 真桶格式的兜底


def 找元素串(数据):
    """只在已知位置取元素桶：内容 #3 → #1 → #2 → #1。

    不递归搜索 —— 试过，会误把「样式子消息」当元素桶（它的字节碰巧能解），
    结果 raw_message 里塞进 `\x08\x00...宋体` 这种垃圾。宁可空着，也不给假文本。
    """
    return 解元素串(数据) if 解元素串(数据) else []


_字体名 = {"宋体", "微软雅黑", "Arial", "SimSun", "Microsoft YaHei"}


def 找文件段(数据, 深度=3):
    """文件消息的元素不在 RichText 那条路上（挂在 内容#3#2#1），
    所以单独按「形状」找一遍：谁解得成文件就当文件段。"""
    if 深度 <= 0:
        return None
    m = 数据 if hasattr(数据, "全部字段") else 线消息.decode(数据)
    if m is None:
        return None
    for f in (m.全部字段 or []):
        if f.类型 != WireType_LengthDelimited or not f.字节:
            continue
        段 = 解文件(f.字节)
        if 段:
            return 段
        段 = 找文件段(f.字节, 深度 - 1)
        if 段:
            return 段
    return None


def 找兜底文本(数据, 深度=3):
    """文本元素认不出时（按钮回传 / 卡片 / 引用），把子树里像内容的短字符串捞出来，
    让上层至少能看到「用户点了什么」。字体名之类的样式串要排掉。"""
    m = 线消息.decode(数据)
    if m is None:
        return []
    结果 = []
    for f in m.全部字段:
        if f.类型 != WireType_LengthDelimited or not f.字节:
            continue
        try:
            文本 = f.字节.decode("utf-8")
        except UnicodeDecodeError:
            文本 = None
        if 文本 and 2 <= len(文本) <= 40 and 文本 not in _字体名 and 文本.isprintable():
            结果.append(文本)
            continue
        if 深度 > 0:
            结果 += 找兜底文本(f.字节, 深度 - 1)
    return 结果


_不是人话 = re.compile(r"[A-Za-z0-9+/=]+")


def _像人话(文本):
    """这句「兜底捞出来的串」到底像不像人打的字。

    MsgPush 这条通道上跑的不只有聊天消息，还有一堆**同信道通知**：
      · 自己其他端的同步（兜底串是 'EP4CGAAgZSgA' 这种 base64）
      · 加好友推荐卡片（兜底串是 'nick_str1 / uin_str1' 这种模板占位）
      · 输入状态 / 已读（'u_xxx'、'对方正在输入...'）
      · 群系统消息（入群、管理变动；发送者那栏填的是**群号**）
    这些以前全被当成「用户发来的消息」，于是机器人一直对着 base64 说
    「你发一堆乱码」——用户明明没发消息（2026-11-19 09:2x 就是这么吵起来的）。
    判据：纯 base64、模板占位、uid、状态词，都不算人话。
    """
    t = str(文本 or "").strip()
    if not t:
        return False
    if t.startswith("u_") or "正在输入" in t or "已读" in t:
        return False
    if "nick_str" in t or "uin_str" in t or "str1" in t or "str2" in t:
        return False
    if t.isdigit() and len(t) >= 5:                  # 光秃秃的 QQ 号
        return False
    if len(t) >= 12 and _不是人话.fullmatch(t):      # 纯 base64
        return False
    return True


def 解消息包(消息):
    """解析单个「消息包」，返回事件 dict；结构不对返回 None。"""
    头 = _子消息(消息, 1)
    元 = _子消息(消息, 2)
    内容 = _子消息(消息, 3)
    if 头 is None:
        return None

    发送者 = _取无符(头, 1)
    发送者uid = _取串(头, 2)        # 群管/点赞/输入状态都要 uid，不是 uin
    peer = _取无符(头, 5)
    聊天类型 = _取无符(头, 3)
    群信息 = _子消息(头, 8)          # 有 #8 就是群消息（实测：#8#1 群号、#8#7 群名）
    群号 = _取无符(群信息, 1) if 群信息 is not None else None
    群名 = _取串(群信息, 7) if 群信息 is not None else None
    # 解片段前先标好场景：图片缺 rkey 时要按群图(20)/私聊图(10) 去缓存里挑
    global _当前场景
    _当前场景 = "group" if 群号 else "private"
    类型号 = _取无符(元, 1)       # 包类型：82 群消息 / 166 私聊消息 / 528 私聊侧通知 …
    子类型号 = _取无符(元, 2)      # 528 下的 290=戳一戳、277=输入状态…
    时间 = _取无符(元, 6)
    msg_id = _取无符(元, 4)
    seq = _取无符(元, 5)          # 消息序号：撤回/引用/去重都靠它（实测相邻消息 +1）
    chat_type = _取无符(元, 9)

    片段 = []
    if 内容 is not None:
        内 = _子消息(内容, 1)          # RichText{ 1 样式, 2 elems(重复), 3 notOnlineFile, 4 ptt }
        if 内 is not None:
            # 语音段走 RichText.ptt（#4），跟 elems 并列 —— 不在 elems 里
            ptt体 = _子消息(内, 4)
            ptt段 = 解Ptt消息(ptt体) if ptt体 is not None else None
            if ptt段:
                片段.append(ptt段)
            # elems 是**重复的 2 号字段**，一条消息几个元素就有几个。
            # 老代码用 _子消息(内,2) 只取第一个，剩下的（往往正是文本）全丢。
            元素们 = [f for f in _字段们(内, 2)
                      if f.类型 == WireType_LengthDelimited and f.字节]
            if 元素们:
                for f in 元素们:
                    x = 解一个元素(f.字节)
                    if x:                       # 认出来但该丢的（如发送者卡片块）返回 None
                        片段.append(x)
            else:                       # 更老的结构：再套一层 #2 → #1
                文本体 = _子消息(内, 2)
                if 文本体 is not None:
                    for f in _字段们(文本体, 1):
                        if f.类型 == WireType_LengthDelimited and f.字节:
                            片段 = 解元素串(f.字节)
                            break
    兜底 = []
    if not 片段:
        # 文件消息：元素挂在 内容#3#2#1，不经过 RichText。先当文件解一遍，
        # 解出来就是一条正常的文件片段，别再走「兜底文本」那条路。
        文件段 = 找文件段(消息)
        if 文件段:
            片段 = [文件段]
    if not 片段:
        for f in _字段们(消息, 3):
            if f.类型 == WireType_LengthDelimited and f.字节:
                兜底 = [x for x in 找兜底文本(f.字节) if x != 群名]
                break
        # 没有 RichText 的推送一律先过「像不像人话」这道闸：
        # 一条人话都没有 → 这不是聊天消息（同步/状态/卡片/系统消息），整条丢掉。
        if not any(_像人话(x) for x in 兜底):
            return None
    return {
        "群号": 群号,
        "群名": 群名,
        "发送者": 发送者,
        "发送者uid": 发送者uid,
        "peer": peer,
        "聊天类型": 聊天类型,
        "chatType": chat_type,
        "类型号": 类型号,
        "子类型号": 子类型号,
        "时间": 时间,
        "msgId": msg_id,
        "seq": seq,
        "片段": 片段,
        "兜底文本": 兜底,
    }


def _好友申请事件(d, 自号):
    """528/35 好友申请 → OneBot request 事件。

    参照 OneBot v11 request 事件格式（机器人侧 好友申请.py 认这个）：
      post_type="request"  request_type="friend"  sub_type="add"
    flag 暂用 msgId/seq（机器侧 审批 用它调 set_friend_add_request）。
    """
    return {
        "post_type": "request",
        "request_type": "friend",
        "sub_type": "add",
        "time": d.get("时间") or 0,
        "self_id": 自号 or 0,
        "user_id": d.get("发送者") or 0,
        "comment": "",
        "flag": str(d.get("msgId") or d.get("seq") or ""),
        "_原始": {"类型号": 528, "子类型号": 35,
                 "发送者uid": d.get("发送者uid")},
    }


def _群申请事件(d, 自号, 类):
    """群邀请/入群申请 → OneBot request 事件。

    类型号：
      84 = 加群申请（别人申请进群）
      85 = 自己入群（自己被拉进群/同意邀请）
      87 = 群邀请（有人邀请自己进群）
      525 = 邀请入群申请（别人邀请自己，要自己同意）

    参照 OneBot v11 request 事件格式（机器人侧 好友申请.py 认这个）：
      post_type="request"  request_type="group"  sub_type="invite"/"add"
    flag（申请凭证）在原始包里，但 解消息包 没解出来——暂用 seq 顶，
    让机器人至少**知道有申请**。真要同意/拒绝还得补 flag 解析
    （NRM 的 group-invite-tracker 显示 flag 是 notice+卡片配对出来的 sequence）。
    """
    申请者 = d.get("发送者") or 0
    群号 = d.get("群号") or 0
    时间 = d.get("时间") or 0
    if 类 in (87, 525):
        sub = "invite"       # 有人邀请我进群
    elif 类 == 84:
        sub = "add"          # 别人申请进群
    else:                    # 85 = 自己入群
        sub = "approve"
    return {
        "post_type": "request",
        "request_type": "group",
        "sub_type": sub,
        "time": 时间,
        "self_id": 自号 or 0,
        "user_id": 申请者,
        "group_id": 群号 or 0,
        "comment": "",
        "flag": str(d.get("seq") or d.get("msgId") or ""),
        "_原始": {"类型号": 类, "群名": d.get("群名")},
    }


def 包成事件(d, 自号=0):
    """一条解好的消息（解消息包 的结果）→ OneBot 事件。MsgPush 和拉历史共用。"""
    类 = d.get("类型号")
    子 = d.get("子类型号")

    if 类 == 528 and 子 == 290:
        # 戳一戳通知（元信息 #1=528）。它以前被当成聊天消息，机器人对着
        # 「nick_str1 | uin_str1 | … | 拍了拍」这种模板字段回「你发一堆乱码」。
        # 头里 #1=戳人者、#5=被戳者（自己），正好对上 handle_poke 要的字段。
        return {
            "post_type": "notice",
            "notice_type": "notify",
            "sub_type": "poke",
            "time": d["时间"] or 0,
            "self_id": 自号 or 0,
            "user_id": d["发送者"] or 0,
            "target_id": d["peer"] or 0,
            "group_id": d.get("群号") or None,
            "sender": {"user_id": d["发送者"] or 0, "uid": d.get("发送者uid") or ""},
        }
    if not 推送类型.是聊天消息(类):
        # 群邀请/入群申请（84/85/87/525）→ 变成 notice 事件投给机器人，
        # 让它能处理（同意/拒绝）。以前这些被当成"群灰条/群成员变动"直接丢掉，
        # 机器人根本不知道有群邀请（2026-11-26 用户：「我刚刚邀请了群，你看看有没有处理」）。
        if 类 in (84, 85, 87, 525):
            return _群申请事件(d, 自号, 类)
        # 528/35 = 好友申请（有人想加我为好友）
        if 类 == 528 and 子 == 35:
            return _好友申请事件(d, 自号)
        # 82/166/141/208/529 之外的都不是聊天消息：输入状态(528/277)、群灰条(732/20)、
        # 群成员变动、好友申请…… 一律不往对话里塞。
        # 以后要把它们变成事件，就在这张表上加分派，别再用「字符串像什么」去猜。
        return None

    if True:

        def _片段转文本(p):
            t = p.get("类型")
            if t == "文本":
                return p.get("文本", "")
            if t == "at":
                return "[CQ:at,qq=%s]" % (p.get("qq") or 0)
            if t == "表情":
                return "[CQ:face,id=%s]" % (p.get("id") or 0)
            if t == "引用":
                return "[CQ:reply,seq=%s]" % (p.get("seq") or 0)
            if t == "图片":
                # url 里的 & 不转义成 &amp;：机器人那边是按 [^,\]]+ 直接抓去下载的，
                # 带 &amp; 会让请求 URL 变形（07:54 那次 HTTP 400 就是这么挂的）
                # sub_type=1 表示动画表情，发给别的端时能原样当表情用；
                # 文件名照旧放真名，机器人那边靠它对本地缓存。
                子类 = p.get("子类") or 0
                前缀 = "[CQ:image,file=%s" % (p.get("文件名") or "image.jpg")
                if 子类:
                    前缀 += ",sub_type=%d" % 子类
                return "%s,url=%s]" % (前缀, p.get("url") or "")
            if t == "文件":
                # 多带 file_id(=fileUuid) 与 file_hash —— get_private_file_url 要用这两个，
                # 私聊文件的下载直链只能按 (fileUuid, fileHash) 去 0xe37_1200 换。
                尾 = ""
                if p.get("fileUuid"):
                    尾 += ",file_id=%s" % p["fileUuid"]
                if p.get("hash"):
                    尾 += ",file_hash=%s" % p["hash"]
                if p.get("batch"):
                    尾 += ",batch_id=%s" % p["batch"]
                return "[CQ:file,file=%s,size=%s,md5=%s%s]" % (
                    p.get("文件名") or "file", p.get("大小") or 0,
                    p.get("md5") or "", 尾)
            if t == "转发":
                return "[CQ:forward,id=%s]" % (p.get("resid") or "")
            if t == "record":
                # 语音段。带元数据（md5/fileUuid/duration/size/format）—— fetch_ptt_text 要用
                尾 = ""
                for 键, CQ in (("md5", "md5"), ("fileUuid", "file_id"),
                               ("duration", "duration"), ("fileSize", "size"),
                               ("voiceFormat", "format"), ("fileId", "file_num"),
                               ("groupFileKey", "group_file_key")):
                    v = p.get(键)
                    if v not in (None, "", 0):
                        尾 += ",%s=%s" % (CQ, v)
                return "[CQ:record,file=%s%s]" % (p.get("fileName") or "voice.silk", 尾)
            return ""

        文本 = "".join(_片段转文本(p) for p in d["片段"])
        其它 = [p for p in d["片段"]
                if p.get("类型") not in ("文本", "at", "图片", "表情", "引用", "文件", "转发", "record")]

        # 群/私聊判定：**有 头#8 就是群**（实测 #8#1=群号、#8#7=群名）。
        # 之前按 peer==发送者 猜是错的：群消息的 peer 也可能是自己。
        是群 = (类 == 82) or (d["群号"] is not None)
        ev = {
            "post_type": "message",
            "message_type": "group" if 是群 else "private",
            "time": d["时间"] or 0,
            "self_id": 自号 or 0,
            "message_id": d["msgId"] or 0,
            "message_seq": d.get("seq") or 0,
            "raw_message": 文本,
            "message": 文本,
            "sender": {"user_id": d["发送者"] or 0, "uid": d.get("发送者uid") or ""},
            "_原始": {
                "聊天类型": d["聊天类型"],
                "chatType": d["chatType"],
                "peer": d["peer"],
                "群号": d["群号"],
                "群名": d["群名"],
                "片段数": len(d["片段"]),
            },
        }
        # 群消息也要顶层 user_id（= 发送者）：OneBot v11 就是这么定的，
        # 机器人在群里认主人、认权限全靠它。早先只在私聊设，群里一直是 null。
        ev["user_id"] = d["发送者"] or d["peer"] or 0
        if 是群:
            ev["group_id"] = d["群号"] or 0
        if not 文本:
            ev["_非文本"] = True
            if d.get("兜底文本"):
                ev["raw_message"] = "[特殊消息] " + " | ".join(d["兜底文本"][:5])
                ev["message"] = ev["raw_message"]
        if 其它:
            # 只留类型号：原始字节挂在事件里会让整条事件没法 JSON 序列化，
            # 投递就会静默失败（2026-11-19 08:24「发菜单没反应」就是这么来的）。
            ev["_未解析片段"] = [p.get("类型") for p in 其它
                                 if isinstance(p.get("类型"), int)]
        # 把 record 段元数据（含 md5/uuid/duration）挂到事件里，
        # _记消息 会把它存进 SQLite 消息历史，fetch_ptt_text 等就能按 message_id 取出来。
        # 只挂 record，别挂图片段（那些有原始字节，会让 JSON 序列化炸）。
        ev["_段"] = [p for p in d["片段"]
                    if isinstance(p, dict) and p.get("类型") == "record"]
        return ev


def 包转事件(数据, 自号=0):
    """MsgPush 包体 → OneBot 事件列表（一个推送里可能有多条）。"""
    根 = 线消息.decode(数据)
    if 根 is None:
        return []
    事件 = []
    for f in _字段们(根, 1):
        if f.类型 != WireType_LengthDelimited or not f.字节:
            continue
        包 = 线消息.decode(f.字节)
        if 包 is None:
            continue
        d = 解消息包(包)
        if not d:
            continue
        ev = 包成事件(d, 自号)
        if ev:
            事件.append(ev)
    return 事件


def 历史转事件(数据, 自号=0):
    """SsoGetGroupMsg 应答 → OneBot 事件列表。

    应答实测（2026-11-19 08:5x 抓到）：
        外层 #3 { 3: 群号, 4: startSeq, 5: endSeq, 6: 消息(重复) }
    #6 的结构和 MsgPush 里那条一模一样，所以直接复用 解消息包。
    """
    根 = 线消息.decode(数据)
    if 根 is None:
        return []
    内 = 根
    if not [f for f in 根.全部字段 if f.字段号 == 1]:
        子 = [f for f in 根.全部字段
              if f.字段号 == 3 and f.类型 == WireType_LengthDelimited and f.字节]
        if 子:
            解 = 线消息.decode(子[0].字节)
            if 解 is not None:
                内 = 解
    事件 = []
    for f in _字段们(内, 6):
        if f.类型 != WireType_LengthDelimited or not f.字节:
            continue
        包 = 线消息.decode(f.字节)
        if 包 is None:
            continue
        d = 解消息包(包)
        if not d:
            continue
        ev = 包成事件(d, 自号)
        if ev:
            事件.append(ev)
    事件.sort(key=lambda e: e.get("message_seq") or 0)
    return 事件


def 解在线设备推送(体):
    """在线设备快照推送 —— Event 0x210(528) / subType 349。

    参照物 msg-push/decoders/event-0x210.ts + proto-defs/notify.ts：
        正文 OnlineDeviceNotify{ 5: devices[]{1 appId, 2 instanceId, 3 clientType,
                                             4 platform, 5 deviceName} }
    clientType 是「打包值」，**只取低字节**再分电脑/手机/平板（高位是终端元信息）。
    返回 None 表示「这条不是在线设备推送」，返回 [] 也可能是真空快照，别混。
    """
    from 编解码.线格式层 import WireType_LengthDelimited as _LD
    根 = 线消息.decode(体 or b"")
    if 根 is None:
        return None
    包 = None
    for f in 根.全部字段:
        if f.字段号 == 1 and f.类型 == _LD and f.字节:
            包 = 线消息.decode(f.字节)
            break
    if 包 is None:
        return None
    内容头 = _子消息(包, 2)
    类 = (_取无符(内容头, 1) or 0) if 内容头 is not None else 0
    子 = (_取无符(内容头, 2) or 0) if 内容头 is not None else 0
    if 类 != 528 or 子 != 349:
        return None
    体树 = _子消息(包, 3)
    if 体树 is None:
        return []
    通知 = 体树
    # 有的版本外面多包一层 #2
    内层 = _子消息(体树, 2)
    if 内层 is not None and _字段们(内层, 5):
        通知 = 内层
    电脑 = {1, 5, 15}
    手机 = {2, 3, 4, 6, 7, 12}
    平板 = {8, 9, 10, 11, 13}
    出, 见过 = [], set()
    for f in _字段们(通知, 5):
        if f.类型 != _LD or not f.字节:
            continue
        项 = 线消息.decode(f.字节)
        if 项 is None:
            continue
        应用 = _取无符(项, 1) or 0
        种类 = (_取无符(项, 3) or 0) & 0xFF
        if 应用 <= 0 or 种类 <= 0:
            continue
        类名 = ("电脑" if 种类 in 电脑 else
                "手机" if 种类 in 手机 else
                "平板" if 种类 in 平板 else "未知")
        if 类名 in 见过:          # 同一类只留第一台（跟 QQ 的 DecodeOnLineDevList 一致）
            continue
        见过.add(类名)
        出.append({"app_id": 应用, "instance_id": _取无符(项, 2) or 0,
                   "client_type": 种类, "platform": _取无符(项, 4) or 0,
                   "device_name": _取串(项, 5) or "", "kind": 类名})
    return 出


def 解转发节点(包, 自号=0):
    """合并转发里的**一个节点** → {user_id, nickname, time, raw_message}。

    为什么不走 包成事件：节点是 msgType=9/subType=4，会被「是不是聊天消息」
    那张表拦掉（所以之前取合并转发永远回 0 条）。节点要单独摊：
        PushMsgBody{ 1 responseHead{1 uin, 7{6 friendName}}, 2 contentHead{6 时间},
                     3 body{1 richText{2 elems}} }
    """
    from 编解码.线格式层 import WireType_LengthDelimited as _LD
    头 = _子消息(包, 1)
    内容头 = _子消息(包, 2)
    体 = _子消息(包, 3)
    uin = (_取无符(头, 1) or 0) if 头 is not None else 0
    名 = ""
    转 = _子消息(头, 7)
    if 转 is not None:
        名 = _取串(转, 6) or ""
    时间 = (_取无符(内容头, 6) or 0) if 内容头 is not None else 0
    富文本 = _子消息(体, 1)
    段们 = []
    if 富文本 is not None:
        for f in 富文本.全部字段:
            if f.字段号 != 2 or f.类型 != _LD or not f.字节:
                continue
            p = 解一个元素(f.字节)
            if not isinstance(p, dict):
                continue
            类 = p.get("类型")
            if 类 == "文本":
                段们.append(p.get("文本") or "")
            elif 类 == "at":
                段们.append("[CQ:at,qq=%s]" % (p.get("qq") or 0))
            elif 类 == "表情":
                段们.append("[CQ:face,id=%s]" % (p.get("id") or 0))
            elif 类 == "图片":
                段们.append("[CQ:image,file=%s]" % (p.get("文件名") or "image.jpg"))
            elif 类 == "转发":
                段们.append("[CQ:forward,id=%s]" % (p.get("resid") or ""))
    文本 = "".join(段们)
    return {"user_id": uin or (自号 if 自号 else 0),
            "nickname": 名 or str(uin or ""),
            "time": 时间, "message_id": 0, "raw_message": 文本}


def 私聊历史转事件(数据, 自号=0):
    """SsoGetRoamMsg 应答 → OneBot 事件列表 + 下一页游标。

    应答（proto-defs/get-c2c-msg.ts）：
        1 result · 2 errorMessage · 3 friendUid · 4 isComplete ·
        5 timestamp(下一页游标) · 6 random(游标) · 7 messages(重复 PushMsgBody)
    #7 每条与 MsgPush 里那条同构，所以照样复用 解消息包 / 包成事件。
    """
    from 编解码.线格式层 import WireType_LengthDelimited as _LD
    根 = 线消息.decode(数据)
    if 根 is None:
        return [], {}
    结果, 说明, 游标时, 游标随, 完了 = 0, "", 0, 0, False
    for f in 根.全部字段:
        if f.类型 == _LD:
            if f.字段号 == 2:
                说明 = (f.字节 or b"").decode("utf-8", "replace")
            continue
        if f.字段号 == 1:
            结果 = f.整数
        elif f.字段号 == 4:
            完了 = bool(f.整数)
        elif f.字段号 == 5:
            游标时 = f.整数
        elif f.字段号 == 6:
            游标随 = f.整数
    事件 = []
    for f in _字段们(根, 7):
        if f.类型 != _LD or not f.字节:
            continue
        包 = 线消息.decode(f.字节)
        if 包 is None:
            continue
        d = 解消息包(包)
        if not d:
            continue
        ev = 包成事件(d, 自号)
        if ev:
            事件.append(ev)
    事件.sort(key=lambda e: e.get("time") or 0)
    return 事件, {"result": 结果, "说明": 说明, "is_complete": 完了,
                  "下一页": {"time": 游标时, "random": 游标随}}


def 解群成员列表(体, 自号=0):
    """FetchGroupMembersResponse → [成员 dict]。

    结构（Lagrange.Core FetchGroupMembers.cs）：
        1: groupUin, 2: members[], 3: count, 5: changeSeq, 6: cardSeq, 15: cookie
        member { 1: {2: uid, 4: uin}, 10: 昵称, 11: {2: 群名片}, 12: {2: 等级},
                 17: 专属头衔, 100: 入群时间, 101: 最后发言, 102: 禁言到期, 107: 权限 }
    """
    根 = 线消息.decode(体 or b"")
    if 根 is None:
        return []
    表 = 根
    if not [f for f in 根.全部字段 if f.字段号 == 2 and f.类型 == WireType_LengthDelimited]:
        内 = _子消息(根, 4)          # OidbBase 的 #4 才是响应体
        if 内 is not None:
            表 = 内
    出 = []
    for f in _字段们(表, 2):
        if f.类型 != WireType_LengthDelimited or not f.字节:
            continue
        m = 线消息.decode(f.字节)
        if m is None:
            continue
        标 = _子消息(m, 1) or 线消息(())
        uin = _取无符(标, 4) or 0
        uid = _取串(标, 2) or ""
        卡 = _子消息(m, 11)
        级 = _子消息(m, 12)
        权 = _取无符(m, 107) or 0
        出.append({
            "user_id": uin,
            "uid": uid,
            "nickname": _取串(m, 10) or "",
            "card": (_取串(卡, 2) if 卡 is not None else "") or "",
            "level": str(_取无符(级, 2) or 0),
            "title": _取串(m, 17) or "",
            "join_time": _取无符(m, 100) or 0,
            "last_sent_time": _取无符(m, 101) or 0,
            "shut_up_timestamp": _取无符(m, 102) or 0,
            # #107：1=群主，2=管理员，缺省/0=普通成员。
            # （2026-11-22 实测群 764364674 全表：群主 107=1、四个管理员 107=2、其余无此字段。
            #   以前写成 {1:member, 2:admin, 3:owner}，结果群主被当成普通成员 ——
            #   我据此误判「机器人在所有群都没权限」，白绕一圈。）
            "role": {1: "owner", 2: "admin"}.get(权, "member"),
            "sex": "unknown", "age": 0,
        })
    return 出


def 转字典(体, 深度=0, 最多层=8):
    """任意 protobuf → 嵌套 dict（字段号 → 值列表）。

    补查询类接口时不用一个个写解析器：先看它长什么样，再决定要不要精细解析。
    嵌套太深就停下（返回 None），不会因为一个畸形字段把整棵树炸掉。

    2026-11-27 修 string→sub-message 误判：先试 UTF-8 解，能解成字符串就当字符串。
    原逻辑无条件递归，`name` 字段（"78物业"这种 UTF-8 字符串）被当成 sub-message
    解出来 `{}`（因为"78物业"的字节没有完整字段，decode 返回空 dict 也算成功）。
    """
    if not 体 or 深度 > 最多层:
        return None
    m = 线消息.decode(体)
    if m is None:
        return None
    出 = {}
    for f in m.全部字段:
        if f.类型 == 0:
            值 = f.整数
        elif f.类型 == WireType_LengthDelimited:
            # 先试 UTF-8（短字符串优先），能当字符串就别递归
            try:
                s = f.字节.decode("utf-8")
                # 空字符串或含可打印字符就当字符串；有控制字符或空就试递归
                if s == "" or all(32 <= ord(c) < 127 or ord(c) >= 160 for c in s):
                    值 = s
                else:
                    子 = 转字典(f.字节, 深度 + 1, 最多层)
                    值 = 子 if 子 is not None else s
            except UnicodeDecodeError:
                子 = 转字典(f.字节, 深度 + 1, 最多层)
                if 子 is not None:
                    值 = 子
                else:
                    值 = f.字节.hex()[:120]
        else:
            值 = None
        出.setdefault(str(f.字段号), []).append(值)
    return 出


def 解Ptt消息(m):
    """已解好的 Ptt 线消息 → 语音段。

    Ptt 的字段号（从 NRM message.ts 读）：
      1 fileType · 2 fileId · 3 fileUuid(bytes) · 4 fileMd5(bytes) · 5 fileName
      6 fileSize · 10 groupFileKey · 19 time(秒) · 29 format
    md5 是 16 字节二进制，要 hex；fileUuid 是 bytes，当 utf8 解。
    """
    if m is None:
        return None
    out = {"类型": "record"}
    for f in m.全部字段:
        if f.类型 == 0:
            if f.字段号 == 2:
                out["fileId"] = f.整数
            elif f.字段号 == 6:
                out["fileSize"] = f.整数
            elif f.字段号 == 19:
                out["duration"] = f.整数
            elif f.字段号 == 29:
                out["voiceFormat"] = f.整数
            elif f.字段号 == 1:
                out["fileType"] = f.整数
        elif f.类型 == WireType_LengthDelimited:
            if f.字段号 == 3:
                out["fileUuid"] = (f.字节 or b"").decode("utf-8", "ignore")
            elif f.字段号 == 4:
                out["md5"] = (f.字节 or b"").hex()
            elif f.字段号 == 5:
                out["fileName"] = (f.字节 or b"").decode("utf-8", "ignore")
            elif f.字段号 == 10:
                out["groupFileKey"] = (f.字节 or b"").decode("utf-8", "ignore")
    if not (out.get("md5") or out.get("fileUuid")):
        return None
    return out


def 解Ptt(体):
    """字节 → 语音段。"""
    if not 体:
        return None
    return 解Ptt消息(线消息.decode(体))
