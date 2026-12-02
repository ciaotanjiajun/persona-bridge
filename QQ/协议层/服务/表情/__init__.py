#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""表情域（收藏表情 / 系统表情）。"""

from . import (收藏表情, 改表情备注, 移动表情, 表情备注,
               系统表情面板, 单个系统表情)

_模块 = (收藏表情, 改表情备注, 移动表情, 表情备注,
         系统表情面板, 单个系统表情)


def 载入():
    结 = {}
    for m in _模块:
        for 名 in ("规格", "拉列表", "删表情", "表情移动指令", "表情移动上传"):
            规 = getattr(m, 名, None)
            if 规 is not None and hasattr(规, "名字"):
                结[规.名字] = 规
    return 结
