#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探群at.py —— 跑一次 探群at_node.mjs：在群输入框敲「@」看页面弹不弹成员列表。

只读：敲 @ 之后不按回车、不点任何人，只截图 + 抄 DOM，浏览器关掉就当没发生过。

    python3 实验/探群at.py --账号 3911427406435783 --群 大鸡窝
    python3 实验/探群at.py --账号 3911427406435783 --群 大鸡窝 --筛 漓
"""
import argparse
import os
import subprocess
import sys
import tempfile

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "浏览器")
根 = os.path.dirname(本层)
sys.path.insert(0, 根)
sys.path.insert(0, os.path.join(根, "协议层"))

import 发送            # noqa: E402
import 扫码登录        # noqa: E402
import 浏览器登录态    # noqa: E402


def main():
    a = argparse.ArgumentParser(description="探抖音群里 @ 会不会弹成员列表（只读）")
    a.add_argument("--账号", required=True)
    a.add_argument("--群", default="", help="会话名（群里那一行的名字）；不给就点第一个会话")
    a.add_argument("--筛", default="", help="敲完 @ 再补几个字，看列表会不会被筛（不给就不筛）")
    a.add_argument("--点", default="", help="从 @ 列表里按这个名字点一下，抄下输入框结构（不发送）")
    a.add_argument("--截图", default="")
    o = a.parse_args()

    账号 = o.账号
    if not os.path.isdir(账号):
        账号 = os.path.join(os.path.dirname(根), "账号", "抖音", str(o.账号))
    账号 = os.path.abspath(账号)
    资料 = 发送.资料目录(账号)
    if not os.path.isdir(资料):
        print("这个号没有浏览器资料目录：%s（先跑扫码登录.py）" % 资料)
        return 2

    node = 扫码登录.找node()
    puppeteer = 扫码登录.找puppeteer()
    if not node or not puppeteer:
        print("缺 node 或 puppeteer（node=%r puppeteer=%r）" % (node, puppeteer))
        return 2

    截图 = o.截图 or os.path.join(tempfile.mkdtemp(prefix="dyat-"), "群at.png")
    命令 = [node, os.path.join(mjs层, "探群at_node.mjs"), "--profile", 资料, "--截图", 截图]
    if o.群:
        命令 += ["--群", o.群]
    if o.筛:
        命令 += ["--筛", o.筛]
    if o.点:
        命令 += ["--点", o.点]

    饼 = 发送._开锁文件(账号)                        # 跟协议端抢同一把锁，别把 profile 撕了
    if 饼:
        import fcntl
        import time
        开抢 = time.time()
        while True:
            try:
                fcntl.flock(饼, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() - 开抢 > 120:
                    print("浏览器资料正被别的进程占着，等了 120 秒没等到")
                    return 3
                time.sleep(1)

    柄 = 浏览器登录态.cookie临时文件(账号)
    try:
        if 柄:
            命令 += ["--cookie", 柄.name]
        环境 = dict(os.environ, DOUYIN_PUPPETEER=puppeteer)
        r = subprocess.run(命令, capture_output=True, timeout=300, env=环境)
        出 = r.stdout.decode("utf-8", "replace")
        错 = r.stderr.decode("utf-8", "replace")
        print(出.strip() or "(stdout 空)")
        if 错.strip():
            print("--- stderr ---")
            print(错.strip()[-2000:])
        print("截图：%s" % 截图)
        return 0 if '"ok": true' in 出 else 1
    finally:
        if 柄:
            try:
                柄.close()
                os.unlink(柄.name)
            except OSError:
                pass
        if 饼:
            try:
                import fcntl
                fcntl.flock(饼, fcntl.LOCK_UN)
            except OSError:
                pass
            饼.close()


if __name__ == "__main__":
    sys.exit(main())
