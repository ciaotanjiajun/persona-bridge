#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑一次 探成员名单_node.mjs（群里 @ 那一下，浏览器去打了哪些接口）。只读。"""
import argparse, os, subprocess, sys
本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "浏览器"); 根 = os.path.dirname(本层)
sys.path.insert(0, 根); sys.path.insert(0, os.path.join(根, "协议层"))
import 发送, 扫码登录, 浏览器登录态  # noqa: E402
a = argparse.ArgumentParser()
a.add_argument("--账号", required=True); a.add_argument("--群", default="")
o = a.parse_args()
账号 = o.账号 if os.path.isdir(o.账号) else os.path.join(os.path.dirname(根), "账号", "抖音", o.账号)
账号 = os.path.abspath(账号)
命令 = [扫码登录.找node(), os.path.join(mjs层, "探成员名单_node.mjs"), "--profile", 发送.资料目录(账号)]
if o.群: 命令 += ["--群", o.群]
柄 = 浏览器登录态.cookie临时文件(账号)
try:
    if 柄: 命令 += ["--cookie", 柄.name]
    r = subprocess.run(命令, capture_output=True, timeout=300,
                       env=dict(os.environ, DOUYIN_PUPPETEER=扫码登录.找puppeteer()))
    print(r.stdout.decode("utf-8", "replace").strip() or "(空)")
    错 = r.stderr.decode("utf-8", "replace").strip()
    if 错: print("--- stderr ---"); print(错[-1200:])
finally:
    if 柄:
        try: 柄.close(); os.unlink(柄.name)
        except OSError: pass
