#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接口层的公共助手：发一个 OIDB 包 → 等应答 → 剥 OidbBase → 给 (业务码, 正文, 文案)。

为什么要有：接口/ 下手写「起时间 → 发包 → 等应答 → 线消息.decode → 找 #3 业务码
/#4 正文」的每个动作都得抄一遍，抄错过好几次。`_发包` 把这段封一次。

用法（一个手写 protobuf 的动作）：

    from ._跑 import _发包

    @动作("get_xxx")
    def 取xxx(端, params):
        cmd, body = 消息构造.构造Xxx(...)
        try:
            码, 正文, 文案 = _发包(端, cmd, body)
        except (RuntimeError, TimeoutError) as e:
            return {"status": "failed", "retcode": 1500,
                    "message": str(e), "data": None}
        if 码:
            return {"status": "failed", "retcode": int(码),
                    "message": "xxx 被拒：%s" % 文案, "data": None}
        return {"status": "ok", "retcode": 0,
                "data": 消息解析.转字典(正文 or b"") or {}}

注意：`_失败` / `_ok` 各域文件**自己定义**，签名不一样（有的接 dict、有的接
扁平参数）—— 所以 `_跑.py` 只导出 `_发包`，别的一律不放，免得命名撞车。
"""

import time as _t

from 编解码.线格式层 import WireType_LengthDelimited, 线消息


def _发包(端, cmd, body, 超时=8.0, 裸=False):
    """发一个包、等应答、剥 OidbBase 外壳。

    返回 (业务码, 正文, 文案)。业务码 = 0 是成功，非 0 是腾讯拒了；
    文案是 #5 的提示（可能空串）。
    发包失败 / 超时拿不到应答 → 抛 RuntimeError / TimeoutError（调用方自己 try）。

    裸=True 时**不**剥 OidbBase 外壳（Faceroam.OpReq 这类不是 Oidb 协议，
    响应就是它自己的 protobuf，没有 OidbBase 的 #3/#4/#5 那层）。
    """
    起 = _t.time()
    结果 = 端.钩子.发包(cmd, body, 想要回包=False)
    if 结果.get("error"):
        raise RuntimeError("发包失败：%s" % (结果.get("message") or 结果["error"]))
    应答 = 端._等应答(cmd, 超时, 起=起)
    if 应答 is None:
        raise TimeoutError("%s 发出去了但 %.1f 秒没等到应答" % (cmd, 超时))
    体 = 应答[1] if isinstance(应答, tuple) else 应答
    # 注意：应答[2] 是 **MSF ack 的 error**，不是服务端业务错。
    # Faceroam.OpReq 这类非 OIDB 服务一直回 1，但明文体解得开、retCode=0 ——
    # 也就是说 error=1 是 ack 状态位，不是失败。所以**不**在这里判错，
    # 真正的业务码要看 OidbBase #3 / 服务自己的 retCode（调用方负责）。
    if 裸:
        return 0, (体 or b""), ""
    根 = 线消息.decode(体 or b"")
    业务码, 正文, 文案 = 0, b"", ""
    for f in (根.全部字段 if 根 is not None else []):
        if f.类型 == WireType_LengthDelimited:
            if f.字段号 == 4:
                正文 = f.字节 or b""
            elif f.字段号 == 5:
                try:
                    文案 = (f.字节 or b"").decode("utf-8", "ignore")
                except Exception:  # noqa: BLE001
                    文案 = ""
        elif f.字段号 == 3:
            业务码 = f.整数
    return 业务码, 正文, 文案
