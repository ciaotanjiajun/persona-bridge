#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""方案提取 —— 看参照物里某个 action 到底是怎么实现的。

之前补接口老是「猜参数、试回调名」，其实参照物的 `run` 函数里写得明明白白：
它调哪个 `bridge.apis.X.Y(...)`、还是走 `invokeOidb(...)`、还是纯 HTTP。
照抄就行。

用法：
    python3 构建/方案提取.py get_profile_like
    python3 构建/方案提取.py get_profile_like like_qzone set_group_add_request
    python3 构建/方案提取.py --全部 > 方案清单.txt     # 217 个全部导出

输出三段：
    1. run 函数体（它怎么调的）
    2. bridge.apis 调用链（哪些域）
    3. 底层落点（Oidb 服务名 / web 函数名）
"""

import os
import re
import sys

参照物 = os.environ.get("QH_REF_JS") or ""   # 参照物的 index.mjs 路径 · 用 QH_REF_JS 指定


def 取实现(源, 动作):
    """返回 (run 体, 备注)。找不到返回 (None, 原因)。"""
    m = re.search(r'name:\s*"%s"' % re.escape(动作), 源)
    if not m:
        return None, "参照物里没有这个 action"
    起 = m.end()
    # run 可能在 returnsSchema 之后很远处，但不会跨过下一个 defineAction
    下一个 = 源.find("defineAction(", 起)
    窗口 = 源[起:下一个 if 下一个 > 0 else 起 + 40000]
    r = re.search(r'run:\s*async\s*\([^)]*\)\s*=>\s*\{', 窗口)
    if not r:
        简单 = re.search(r'run:\s*\([^)]*\)\s*=>\s*([^\n]+)', 窗口)
        return (简单.group(1).strip(), "") if 简单 else (None, "没有 run")
    体起 = r.end()
    体 = 窗口[体起:]
    # 按缩进截断：遇到顶格的 \n\t\t} 就结束
    断 = re.search(r'\n\t\t\}', 体)
    if 断:
        体 = 体[:断.start()]
    return 体.strip(), ""


def 分析(体):
    """从 run 体里抽出调用链。"""
    api = re.findall(r'apis\.([a-zA-Z]+)\.([a-zA-Z]+)\(', 体)
    ctx方法 = re.findall(r'ctx\.([a-zA-Z]+)\(', 体)
    oidb = re.findall(r'invokeOidb\([^,]+,\s*([A-Za-z0-9_]+)', 体)
    web = re.findall(r'(getQzone[A-Za-z]*|setQzone[A-Za-z]*|likeQzone[A-Za-z]*|'
                     r'commentQzone[A-Za-z]*|deleteQzone[A-Za-z]*)\(', 体)
    return {
        "bridge.api": ["%s.%s" % (a, b) for a, b in dict.fromkeys(api)],
        "ctx 方法": list(dict.fromkeys(ctx方法)),
        "Oidb 服务": list(dict.fromkeys(oidb)),
        "web 函数": list(dict.fromkeys(web)),
    }


def 打印(动作, 体, 备注):
    print("═" * 70)
    print("■", 动作)
    if 体 is None:
        print("  ✗", 备注)
        return
    a = 分析(体)
    if a["bridge.api"]:
        print("  桥接调用 :", ", ".join(a["bridge.api"]))
    if a["Oidb 服务"]:
        print("  Oidb 服务:", ", ".join(a["Oidb 服务"]))
    if a["web 函数"]:
        print("  web 函数 :", ", ".join(a["web 函数"]))
    if a["ctx 方法"]:
        print("  ctx 方法 :", ", ".join(a["ctx 方法"]))
    print("  —— run ——")
    for 行 in 体.split("\n")[:14]:
        print("   ", 行.strip()[:150])


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if not os.path.exists(参照物):
        print("找不到参照物：", 参照物)
        return 1
    源 = open(参照物, encoding="utf-8", errors="ignore").read()
    if args[0] == "--全部":
        名字 = re.findall(r'name:\s*"([a-z_0-9]+)"', 源)
        for 动作 in sorted(set(名字)):
            体, 备注 = 取实现(源, 动作)
            打印(动作, 体, 备注)
        return 0
    for 动作 in args:
        体, 备注 = 取实现(源, 动作)
        打印(动作, 体, 备注)
    return 0


if __name__ == "__main__":
    sys.exit(main())
