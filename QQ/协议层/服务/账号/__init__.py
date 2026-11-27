#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""账号域（设资料 / 头像 / 解密钥匙）。"""

from . import 设QQ资料, 解密钥匙

_模块 = (设QQ资料, 解密钥匙)


def 载入():
    结 = {}
    for m in _模块:
        规 = getattr(m, "规格", None)
        if 规 is not None:
            结[规.名字] = 规
    return 结
