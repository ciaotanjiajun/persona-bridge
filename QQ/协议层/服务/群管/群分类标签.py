#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""加群分类标签 —— AddGroupCategoryTag 0x967d_0。
删群分类标签 —— DeleteGroupCategoryTag 0x967e_0。

请求 { 1 groupClass, 2 name }
"""

from 服务.规格.规格定义 import 服务
from 编解码 import 消息构造


def _加(参数):
    return b"".join([
        消息构造._变长(1, int(参数.get("group_class", 1))),
        消息构造._字节(2, str(参数["name"]).encode()),
    ])


def _删(参数):
    return b"".join([
        消息构造._变长(1, int(参数.get("group_class", 1))),
        消息构造._字节(2, str(参数["name"]).encode()),
    ])


def _反(正文):
    return {}


加群分类标签 = 服务("加群分类标签", 0x967d, 0, 序列化=_加, 反序列化=_反)
删群分类标签 = 服务("删群分类标签", 0x967e, 0, 序列化=_删, 反序列化=_反)
