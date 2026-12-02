#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""浏览器登录态.py —— 抖音「浏览器那条路」的登录态，一处管住。

为什么要这一层（2026-11-26 踩的坑）
-------------------------------------------------------------------------------
抖音这边有两条路，**它们各有各的登录态**：

  · HTTP 那条（收私信、读会话、查名片）用 `账号信息.yaml` 里的 `cookie:` —— 一直好用；
  · 浏览器那条（点赞/收藏/关注/评论/弹幕/发私信）用 `浏览器资料/` 那个 profile。

两条会**各自失效**。第一次出事时 profile 里 34 条抖音 cookie 没有一条 `sessionid`，
于是点赞、收藏、关注全是**游客**在点：前端照样变蓝、接口照样回 `is_digg=1`，
服务端一条都不算 —— 看上去像「抖音风控」，其实是自己没登录。

所以规矩定成：**动浏览器之前，先确认 profile 里有 sessionid；没有就用 yaml 里
那份（已验证有效的）cookie 注进去**，注不进去才报「要扫码」。

判断只读 sqlite（毫秒级、不起浏览器）：
Chromium 不把会话 cookie 写进库，所以 `扫码登录.mjs` 那边会把它钉成 30 天持久
cookie；那条规矩要是没赶上（老 profile / 被清过），这里就是兜底。
"""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile

import yaml

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "浏览器")
脚本 = os.path.join(mjs层, "注登录态.mjs")

# yaml 里这几格是「有它就算登录了」的那几格
关键键 = ("sessionid", "sessionid_ss", "sid_tt", "uid_tt")


def 资料目录(账号目录):
    return os.path.join(账号目录, "浏览器资料")


def 已登录(账号目录):
    """profile 的 Cookies 库里有没有 sessionid。**只读**，不起浏览器。

    库在被浏览器占着的时候读不了（WAL 锁），所以先拷一份到临时目录再读 ——
    拷一份几十毫秒，比为了判断去起个浏览器便宜得多。
    """
    库 = os.path.join(资料目录(账号目录), "Default", "Cookies")
    if not os.path.isfile(库):
        return False
    临时 = os.path.join(tempfile.mkdtemp(prefix="dyck-"), "Cookies")
    try:
        shutil.copy(库, 临时)
        c = sqlite3.connect(临时)
        try:
            行 = c.execute("select count(*) from cookies where name='sessionid'").fetchone()
            return bool(行 and 行[0])
        finally:
            c.close()
    except Exception:                                        # noqa: BLE001
        return False
    finally:
        shutil.rmtree(os.path.dirname(临时), ignore_errors=True)


def cookie临时文件(账号目录):
    """把 账号信息.yaml 里的 cookie 写成一份临时 json，给桥用（`--cookie <文件>`）。

    调用方负责 `close()` + `unlink()`。没有 sessionid 就回 None。
    """
    cookie = _yaml的cookie(账号目录)
    if not cookie.get("sessionid"):
        return None
    柄 = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(cookie, 柄, ensure_ascii=False)
    柄.flush()
    return 柄


def _yaml的cookie(账号目录):
    路 = os.path.join(账号目录, "账号信息.yaml")
    try:
        值 = yaml.safe_load(open(路, encoding="utf-8")) or {}
    except Exception:                                        # noqa: BLE001
        return {}
    cookie = 值.get("cookie")
    return cookie if isinstance(cookie, dict) else {}


def 注入(账号目录, 超时=180, 找puppeteer=None):
    """把 yaml 里那份 cookie 注进 profile。返回 (成功, 说明)。

    走 `注登录态.mjs`（puppeteer 的 `browser.setCookie`）——
    CDP 的 `Storage.setCookies` 在这份 profile 上**静默不落地**，别再用它。
    """
    cookie = _yaml的cookie(账号目录)
    if not cookie.get("sessionid"):
        return False, "账号信息.yaml 里没有 cookie.sessionid —— 只能扫码登录"
    if not os.path.isfile(脚本):
        return False, "找不到 注登录态.mjs"

    import 扫码登录                                          # 局部 import：避免循环
    node = 扫码登录.找node()
    if not node:
        return False, "没找到 node"
    排 = 找puppeteer or 扫码登录.找puppeteer()
    cookie路, 临时 = None, tempfile.mkdtemp(prefix="dyck-")
    try:
        cookie路 = os.path.join(临时, "cookie.json")
        with open(cookie路, "w", encoding="utf-8") as f:
            json.dump(cookie, f, ensure_ascii=False)
        环境 = dict(os.environ)
        if 排:
            环境["DOUYIN_PUPPETEER"] = 排
        结果 = subprocess.run(
            [node, 脚本, "--profile", 资料目录(账号目录), "--cookie", cookie路],
            capture_output=True, timeout=超时, env=环境)
        原 = 结果.stdout.decode("utf-8", "replace")
        if "{" not in 原:
            return False, "注登录态没回话：%s" % 结果.stderr.decode("utf-8", "replace")[-200:]
        答 = json.loads(原[原.find("{"):])
        return bool(答.get("ok")), str(答.get("说明") or "")
    except Exception as e:                                   # noqa: BLE001
        return False, "注登录态出错：%s" % e
    finally:
        shutil.rmtree(临时, ignore_errors=True)


def 确保(账号目录, 超时=180, 找puppeteer=None, 静默=True):
    """⚠️ 现在**不该再用它当门闩**：sessionid 是会话 cookie，浏览器一关就从库里没了，
    所以 `已登录()` 恒为 False，调它等于每次都白起一次浏览器。
    真正的做法是「每次动浏览器时把 yaml 那份注进去」—— 见 刷视频.mjs / 浏览器桥.mjs
    的 `--cookie`，以及本文件的 cookie临时文件()。这个函数留作诊断/一次性修复用。"""
    """动浏览器前的统一入口：已登录就直接回 True，没登录就注入一次。

    返回 (是否可用, 说明)。**不抛异常** —— 调用方按「能不能继续」处理。
    """
    if 已登录(账号目录):
        return True, "profile 里有 sessionid"
    成功, 说明 = 注入(账号目录, 超时=超时, 找puppeteer=找puppeteer)
    if 成功:
        return True, "profile 里没有 sessionid，已把 账号信息.yaml 那份注进去（%s）" % 说明
    return False, 说明
