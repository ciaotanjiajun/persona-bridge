#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接口自检 —— 专治「动作分支插错类」这个反复犯的错。

今天（2026-11-19）同一个坑踩了 5 次：`if action == "xxx"` 被插进
`编解码器.动作转包`（只负责造包）和 `协议端.处理动作`（负责发包/回包）两处之一错了位置，
表现分别是：

    '编解码器' object has no attribute '编解码'      ← 本该用 self.xxx 却写了 self.编解码.xxx
    '协议端' object has no attribute '取uid'          ← 本该用 self.编解码.xxx 却写了 self.xxx
    返回 ["OidbSvcTrpcTcp.…", b"…"]                   ← 构造分支插到处理动作里，把 (cmd, body) 当结果返回了

而且**都是静默的**：要么整条 HTTP 超时，要么返回一个看着像数据其实是 tuple 的东西。
pyflakes 管不到，因为语法没错。

这个脚本检查：
  1. 同一个 action 是否在两个类里各插了一份（重复）
  2. 每个分支里 self.xxx 的引用，在那个类里有没有定义
  3. 构造分支（含 消息构造.）有没有出现在 处理动作 里

用法：python3 构建/接口自检.py
"""

import ast
import os
import sys

源文件 = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "协议层", "协议端.py")


def 类方法(节点):
    """一个 ClassDef 里定义的所有方法名 + 它引用的 self.xxx"""
    方法们 = set()
    引用们 = set()
    for 子 in ast.walk(节点):
        if isinstance(子, (ast.FunctionDef, ast.AsyncFunctionDef)):
            方法们.add(子.name)
        if isinstance(子, ast.Attribute) and isinstance(子.value, ast.Name) \
                and 子.value.id == "self":
            引用们.add(子.attr)
    return 方法们, 引用们


def 找分支(节点, 动作名们):
    """在某个类里找 `if action == "xxx"` / `if action in ("a","b")` 的分支。"""
    出 = []
    for 子 in ast.walk(节点):
        if not isinstance(子, ast.If):
            continue
        测 = 子.test
        名 = None
        if isinstance(测, ast.Compare) and len(测.comparators) == 1:
            左 = 测.left
            右 = 测.comparators[0]
            if isinstance(左, ast.Name) and 左.id == "action":
                if isinstance(右, ast.Constant) and isinstance(右.value, str):
                    名 = [右.value]
                elif isinstance(右, (ast.Tuple, ast.List)):
                    名 = [e.value for e in 右.elts
                          if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        if 名:
            出.append((名, 子.lineno))
    return 出


def main():
    源 = open(源文件, encoding="utf-8").read()
    树 = ast.parse(源)
    类们 = {n.name: n for n in ast.walk(树) if isinstance(n, ast.ClassDef)}
    问题 = []

    分支表 = {}          # action -> [(类名, 行号), …]
    for 类名 in ("编解码器", "协议端"):
        节点 = 类们.get(类名)
        if 节点 is None:
            问题.append("找不到类 %s" % 类名)
            continue
        方法们, 引用们 = 类方法(节点)
        # 1) 引用检查：self.xxx 必须在本类里有定义（或属性在 __init__ 里赋过，
        #    或是类变量 _xxx = ...）
        定义 = 方法们 | {n.attr for n in ast.walk(节点)
                        if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)}
        # 类变量：类体里的 `xxx = ...` 赋值（Name + Store）
        定义 |= {n.id for n in ast.walk(节点)
                 if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
                 and n.id.startswith("_")}
        for 名 in sorted(引用们 - 定义):
            问题.append("[%s] 引用了本类没有的 self.%s" % (类名, 名))
        # 2) 收集 action 分支
        for 名们, 行 in 找分支(节点, None):
            for 名 in 名们:
                分支表.setdefault(名, []).append((类名, 行))
        # 3) 处理动作 里不该出现「造包」语句
        if 类名 == "协议端":
            for 子 in ast.walk(节点):
                if isinstance(子, ast.Return) and isinstance(子.value, ast.Call):
                    函 = 子.value.func
                    名 = 函.attr if isinstance(函, ast.Attribute) else (
                        函.id if isinstance(函, ast.Name) else "")
                    if 名.startswith("构造"):
                        问题.append("[协议端] 第 %d 行直接 return 构造器 %s —— "
                                    "造包应该在 编解码器.动作转包 里" % (子.lineno, 名))

    # 4) 跨类重复**大多是对的**：查询类接口本来就要在 动作转包 造包、
    #    在 处理动作 解析响应。这里只提示，不算问题。
    提示 = []
    for 名, 位置 in sorted(分支表.items()):
        if len({c for c, _ in 位置}) > 1:
            提示.append("%s（造包 %s / 处理 %s）" % (
                名,
                "、".join(str(l) for c, l in 位置 if c == "编解码器"),
                "、".join(str(l) for c, l in 位置 if c == "协议端")))

    if not 问题:
        print("✅ 自检通过：%d 个 action 分支，引用都对、没有把造包写到处理动作里"
              % len(分支表))
        if 提示:
            print("   （%d 个 action 在两个类里都有分支，这是查询类接口的正常写法）" % len(提示))
        return 0
    print("❌ 发现 %d 个问题：" % len(问题))
    for p in 问题:
        print("   -", p)
    return 1


if __name__ == "__main__":
    sys.exit(main())
