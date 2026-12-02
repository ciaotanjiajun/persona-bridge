#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""闪传（FlashTransfer / fileset）域：0x93cf / 0x93d0 / 0x93db / 0x93d1 / 0x93d7 / 0x12a9。

文件名的闪传，跟「群文件」是两套协议：群文件走 0x6d6 + highway，字节落不了库（见逆向笔记）；
闪传走普通 HTTPS sliceupload，能真正把字节送上去，而且直接支持发到群聊。
"""

from . import (准备上传, 发送闪传, 完成集合, 登记文件, 下载信息, 下载直链, 集合详情,
               集合状态, 提交文件, 申请集合)

_模块 = (申请集合, 提交文件, 完成集合, 准备上传, 登记文件, 集合状态, 发送闪传,
         集合详情, 下载信息, 下载直链)


def 载入():
    return {m.规格.名字: m.规格 for m in _模块}
