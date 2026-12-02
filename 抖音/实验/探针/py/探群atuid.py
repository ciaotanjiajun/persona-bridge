#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探群atuid.py —— 跑一次 探群atuid_node.mjs（扒 @ 面板每行背后的 uid）。只读。"""
import argparse
import os
import subprocess
import sys

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "mjs")
根 = os.path.dirname(本层)
sys.path.insert(0, 根)
sys.path.insert(0, os.path.join(根, "协议层"))

import 发送            # noqa: E402
import 扫码登录        # noqa: E402
import 浏览器登录态    # noqa: E402


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--账号", required=True)
    a.add_argument("--群", default="")
    a.add_argument("--筛", default="")
    o = a.parse_args()
    账号 = o.账号
    if not os.path.isdir(账号):
        账号 = os.path.join(os.path.dirname(根), "账号", "抖音", str(o.账号))
    账号 = os.path.abspath(账号)
    node = 扫码登录.找node()
    puppeteer = 扫码登录.找puppeteer()
    if not node or not puppeteer:
        print("缺 node / puppeteer")
        return 2
    命令 = [node, os.path.join(mjs层, "探群atuid_node.mjs"), "--profile", 发送.资料目录(账号)]
    if o.群:
        命令 += ["--群", o.群]
    if o.筛:
        命令 += ["--筛", o.筛]
    柄 = 浏览器登录态.cookie临时文件(账号)
    try:
        if 柄:
            命令 += ["--cookie", 柄.name]
        r = subprocess.run(命令, capture_output=True, timeout=300,
                           env=dict(os.environ, DOUYIN_PUPPETEER=puppeteer))
        print(r.stdout.decode("utf-8", "replace").strip() or "(stdout 空)")
        错 = r.stderr.decode("utf-8", "replace").strip()
        if 错:
            print("--- stderr ---")
            print(错[-1500:])
        return 0
    finally:
        if 柄:
            try:
                柄.close()
                os.unlink(柄.name)
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
