#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""联系人 / 私聊域 —— 0xcd4 / 0x10c8 等。

一个服务一个文件。
"""

from . import 输入状态, 处理进群申请

_模块 = (输入状态, 处理进群申请)


def 载入():
    return {m.规格.名字: m.规格 for m in _模块}
