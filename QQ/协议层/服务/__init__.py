#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""服务层 —— 一个 OIDB 服务一个文件，只管"协议怎么发、回包怎么解"。

对照参照物 `protocol/src/oidb-services/<域>/<服务>.ts`。
域目录用四个字以内的中文（群文件、好友、闪传文件…），
域里每个文件导出 `规格`，由各域 `__init__.py` 的 `载入()` 汇总。
"""

from .规格 import 规格定义

# pyflakes 不认 noqa，用 __all__ 说明「这个 re-export 是有意的」
__all__ = ("规格定义", "表", "载入", "拿", "全部")

表 = {}


def 载入():
    """把所有域 import 进来，收齐它们的 规格。"""
    from . import (群管 as _群管, 群文件 as _群文件, 闪传 as _闪传,
                   联系 as _联系,
                   表情 as _表情, 翻译 as _翻译, 空间 as _空间,
                   账号 as _账号, 群相册 as _群相册, 交互 as _交互)
    for 域 in (_群文件, _群管, _闪传, _联系, _表情, _翻译, _空间,
              _账号, _群相册, _交互):
        表.update(域.载入())
    from .规格 import 媒体下载 as _媒体下载
    # 媒体下载.py 是平铺的 4 个 服务()，从模块属性收
    for _名 in ("私聊语音", "群语音", "私聊视频", "群视频"):
        _规 = getattr(_媒体下载, _名, None)
        if _规 is not None:
            表[_规.名字] = _规
    return 表


def 拿(名字):
    return 表.get(名字)


def 全部():
    return sorted(表)
