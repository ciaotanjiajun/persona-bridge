#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接口注册表 —— 让新接口写在各自文件里，不再往协议端.py 里塞。

为什么要有：协议端.py 已经 4000 多行，「造包」和「处理」两个类混在一起，
今天有 5 次把 `if action == "xxx"` 插错类，全是静默失败（HTTP 超时 / 返回元组）。
拆成「一个域一个文件」之后，这类错从"要靠记性"变成"不可能发生"。

用法（接口/群管.py 之类）：

    from .注册 import 动作

    @动作("get_at_all_remain")
    def 取艾特全体(端, params):
        body = b"..."                      # 造包
        return 端.发包解析(cmd, body)         # 发包 + 等应答 + 给你原始字节

约定：
  · 第一个参数是协议端实例（可拿 端.账号 / 端.编解码 / 端.钩子）
  · 返回 OneBot 格式的 dict（status/retcode/data）
  · 别把异常吞掉：抛 NotImplementedError 会被上层翻成 1404，抛别的就如实报错
"""

表 = {}


def 动作(*名字):
    """把一个函数注册成若干个 action 的处理者。"""
    def 装(函):
        for 名 in 名字:
            表[名] = 函
        return 函
    return 装


def 载入():
    """把所有域模块 import 进来（它们靠装饰器自己注册）。"""
    from . import (闪传文件 as _闪传文件, 转发 as _转发, 别名 as _别名, 群管 as _群管,
                   群文件 as _群文件, 好友 as _好友, 查询 as _查询, 账号 as _账号,
                   媒体 as _媒体, 空间 as _空间, 消息 as _消息, 表情 as _表情)
    return (_闪传文件, _转发, _别名, _群管, _群文件, _好友, _查询, _账号, _媒体, _空间,
            _消息, _表情)


def 拿(名字):
    return 表.get(名字)


def 全部():
    return sorted(表)
