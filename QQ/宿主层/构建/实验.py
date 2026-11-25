#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实验.py —— 往 QQ 主进程下发一段 JS，把结果收回来

机制：libqqhook.so 里的 JS 桥每 200ms 轮询 <运行时目录>/js-in.js，
执行后把结果写到 <运行时目录>/js-out.txt。所以改实验内容不用重启 QQ。

用法：
    python3 构建/实验.py -e 'return 1+1'
    python3 构建/实验.py 脚本.js
    python3 构建/实验.py --目录 /run/user/1000/qqprobe 脚本.js

脚本可用变量（由桥注入）：
    E      wrapper.node 的导出对象（NodeIQQNTWrapperSession / NodeIKernelMsgService …）
    pm     process.mainModule
    fs     require('fs')      path  require('path')
    dir    运行时目录          log   写 <dir>/js.log
脚本里可以 return 字符串/对象，会被写回并按 JSON 打印。
"""

import argparse
import os
import sys
import time

默认目录 = os.environ.get("QQHOOK_RUNTIME_DIR") or "/run/user/1000/qqprobe"


def main():
    ap = argparse.ArgumentParser(description="往 QQ 进程下发一段 JS")
    ap.add_argument("脚本", nargs="?", help="脚本文件路径")
    ap.add_argument("-e", "--代码", help="直接给脚本内容")
    ap.add_argument("--目录", default=默认目录, help="运行时目录（默认 %s）" % 默认目录)
    ap.add_argument("--超时", type=float, default=20.0)
    a = ap.parse_args()

    if not (a.脚本 or a.代码):
        ap.print_help()
        return 2
    if a.脚本:
        with open(a.脚本, encoding="utf-8") as f:
            src = f.read()
    else:
        src = a.代码

    目录 = a.目录
    入口 = os.path.join(目录, "js-in.js")
    出口 = os.path.join(目录, "js-out.txt")
    if not os.path.isdir(目录):
        print("运行时目录不存在：%s（QQ 是不是没带 QQHOOK_RUNTIME_DIR 起来？）" % 目录)
        return 2

    for p in (出口,):
        if os.path.exists(p):
            os.unlink(p)
    with open(入口 + ".tmp", "w", encoding="utf-8") as f:
        f.write(src)
    os.replace(入口 + ".tmp", 入口)   # 原子落盘，避免桥读到半截

    结束 = time.time() + a.超时
    while time.time() < 结束:
        if os.path.exists(出口):
            time.sleep(0.05)          # 等写完整
            with open(出口, encoding="utf-8") as f:
                内容 = f.read()
            print(内容)
            return 0 if 内容.startswith("OK") else 1
        time.sleep(0.1)

    print("超时：%ds 内没有回结果。检查 %s/js.log 与 qqhook-napi.log" % (a.超时, 目录))
    return 3


if __name__ == "__main__":
    sys.exit(main())
