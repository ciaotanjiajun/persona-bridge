#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交互域（表情回应 / 内联按钮）。"""

from . import 表情回应, 表情回应者, 表情回应汇总, 点内联按钮

_模块 = (表情回应, 表情回应者, 表情回应汇总, 点内联按钮)


def 载入():
    结 = {}
    for m in _模块:
        for 名 in dir(m):
            规 = getattr(m, 名, None)
            if 规 is not None and hasattr(规, "名字") and hasattr(规, "命令"):
                结[规.名字] = 规
    return 结
