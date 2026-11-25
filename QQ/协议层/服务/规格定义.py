#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""服务层骨架 —— 抄参照物 `protocol/src/oidb-services/*` 的形状，用 Python 落一遍。

为什么要有这一层（以前只有一个 765 行的 消息构造.py + 散落各处的回包解析）：

    参照物把一个接口切成两半：

        服务层（协议怎么发）   command / subCommand / serialize / deserialize / 保留位
        动作层（OneBot 长啥样） @动作("xxx") → 归一参数 → 调服务 → 翻字典

    我们之前两半混在一起：`构造Xxx()` 只做了 serialize 的前半截，
    回包靠 action 里手写 `for f in 根.全部字段` 一个个掏字段号。
    同一件事（发→剥壳→解→翻译）在好几个文件里各写了一遍，
    字段号抄错一次就要查半天（0x8a7 拿外层 #3 当 uinRemain 就是这么来的）。

这一层只做四件事，多一件都不做：

    1. 组包：serialize 出正文 → 套 OidbBase 外壳（含 #12 保留位）
    2. 发包：交给 端.钩子，等应答
    3. 剥壳：取外层 #3（业务码）与 #4（正文）
    4. 解包：反序列化交给服务自己，这里只把关

用法（服务文件）：

    from ..规格定义 import 服务

    规格 = 服务("文件列表", 1752, 1, 序列化=_序列化, 反序列化=_反序列化, 保留=1)

用法（动作文件）：

    结果 = 规格定义.执行(端, 规格, {"group_id": 123})
    if not 结果["ok"]: ...

命名：`服务/` 下一层是域目录（群文件、好友、闪传文件…），
域目录里**一个服务一个文件**，文件名四个字。
"""

import time as _t

from 编解码 import 消息构造
from 编解码.线格式层 import WireType_LengthDelimited, 线消息


class 规格:
    """一个 OIDB 服务的自述。字段对齐参照物那份 spec。"""

    __slots__ = ("名字", "命令号", "子命令", "序列化", "反序列化", "保留", "通道")

    def __init__(self, 名字, 命令号, 子命令, 序列化, 反序列化,
                 保留=0, 通道=""):
        self.名字 = 名字
        self.命令号 = 命令号
        self.子命令 = 子命令
        self.序列化 = 序列化          # 参数 dict → 正文字节
        self.反序列化 = 反序列化      # 正文字节 → 业务对象
        # 保留 = OidbBase #12。参照物里叫 uinForm / reserved，
        # 真义是「UIN 形态」：为 1 时服务端按 uin 解读 #1；uid 形态别带。
        self.保留 = 保留
        # 通道：留空就是标准 OidbSvcTrpcTcp.<cmd>_<sub>；
        # 个别老服务名不一样（如 0xe17_0 是 MQUpdateSvc_...OidbSvc.0xe17_0），在这里写死。
        self.通道 = 通道

    @property
    def 命令名(self):
        if self.通道:
            return self.通道
        return "%s0x%x_%d" % (消息构造._OIDB_CMD_前缀, self.命令号, self.子命令)

    def 组包(self, 参数):
        return 消息构造.构造Oidb(self.命令号, self.子命令,
                                self.序列化(参数), 保留=self.保留)

    def __repr__(self):
        return "<服务 %s %s 保留=%d>" % (self.名字, self.命令名, self.保留)


def 服务(名字, 命令号, 子命令, 序列化, 反序列化, 保留=0, 通道=""):
    return 规格(名字, 命令号, 子命令, 序列化, 反序列化, 保留=保留, 通道=通道)


def 剥壳(裸包):
    """外层 OidbBase → (业务码 #3, 正文 #4, 文案 #5)。"""
    业务码, 正文, 文案 = 0, b"", ""
    根 = 线消息.decode(裸包 or b"")
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 == WireType_LengthDelimited:
            if f.字段号 == 4:
                正文 = f.字节 or b""
            elif f.字段号 == 5:
                文案 = (f.字节 or b"").decode("utf-8", "ignore")
        elif f.字段号 == 3:
            业务码 = f.整数
    return 业务码, 正文, 文案


def 执行(端, 规格对象, 参数, 超时=8.0):
    """跑一个服务：组包 → 发包 → 等应答 → 剥壳 → 反序列化。

    返回永远是一个 dict，不抛异常：

        {"ok": bool, "业务码": int, "数据": 任意, "原文": bytes, "错误": str}
    """
    if not getattr(端, "钩子", None):
        return {"ok": False, "业务码": -1, "数据": None, "原文": b"",
                "错误": "control 通道没连上"}
    命令, 整包 = 规格对象.组包(参数)
    起 = _t.time()
    try:
        端.钩子.发包(命令, 整包, 想要回包=False)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "业务码": -1, "数据": None, "原文": b"",
                "错误": "发包失败：%s" % e}
    应答 = 端._等应答(命令, 超时, 起=起)
    if not 应答:
        return {"ok": False, "业务码": -1, "数据": None, "原文": b"",
                "错误": "%s 无应答" % 命令}
    裸 = 应答[1] if isinstance(应答, tuple) else 应答
    业务码, 正文, 文案 = 剥壳(裸)
    if 业务码:
        return {"ok": False, "业务码": int(业务码), "数据": None, "原文": 正文,
                "错误": "服务端业务码=%s%s" % (业务码, ("（%s）" % 文案) if 文案 else "")}
    try:
        数据 = 规格对象.反序列化(正文)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "业务码": 0, "数据": None, "原文": 正文,
                "错误": "回包解析失败：%s" % e}
    return {"ok": True, "业务码": 0, "数据": 数据, "原文": 正文, "错误": ""}


def 取变长(根, 号, 默认=0):
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 号 and f.类型 != WireType_LengthDelimited:
            return f.整数
    return 默认


def 取字节(根, 号, 默认=b""):
    for f in (根.全部字段 if 根 is not None else []):
        if f.字段号 == 号 and f.类型 == WireType_LengthDelimited:
            return f.字节 or 默认
    return 默认


def 取文本(根, 号):
    return 取字节(根, 号).decode("utf-8", "ignore")
