#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""来源 —— 这个 OneBot 端点是**谁**在伺候。

## 为什么要单独一个概念

以前控制台里默认「协议端就是我们自己那个 协议端.py」，于是：

  · 你把一个号接到 AstrBot 上、另一个号接到自研协议端，页面上两行长得一模一样；
  · 某个号连不上，第一反应是「协议端挂了」，其实那个口上坐的是别人的程序；
  · 换框架要在代码里找「哪个字符串是 QQ」，而不是在配置里改一格。

所以把「来源」变成数据模型里的一格：账号配置里的 `来源`，留空就自动探。

## 四种来源，外加「没有」

    原生自研    连接/QQ/协议层/协议端.py（这一套自己的）
    AstrBot     AstrBot 的 OneBot 适配（aiocqhttp / 自带 OneBot 服务）
    SnowLuma    SnowLuma 那个 Nokia 风格实现
    通用 OneBot  别的任何讲 OneBot 11 的东西（只认协议，不认牌子）

探测手段只有一样：**看那个端口上真正在听的进程是谁**（ss 拿 pid → /proc/<pid>/cmdline）。
不去连它、不发请求 —— 只读本机，一条包都不发。

探测不到（端口没人在听）就说「没有在听」，绝不顺着配置里的声明瞎说：
**声明写 AstrBot、实际没人听** 这件事本身就是要报出来的信息。
"""

import subprocess
import time

# 认牌子：按出现顺序判，先认自己人
记号 = (
    ("原生自研", ("协议端.py", "连接/QQ/协议层", "连接\\QQ\\协议层")),
    ("AstrBot", ("astrbot", "AstrBot", "aiocqhttp")),
    ("SnowLuma", ("snowluma", "SnowLuma")),
)

全部 = ("原生自研", "AstrBot", "SnowLuma", "通用 OneBot")

一句话 = {
    "原生自研": "这一套自己的协议端",
    "AstrBot": "AstrBot 的 OneBot 适配",
    "SnowLuma": "SnowLuma 那个实现",
    "通用 OneBot": "别的讲 OneBot 11 的东西",
    "没有在听": "这个端口现在没人听",
    "未知": "认不出是谁",
}

# 端口 → (时刻, 结论)。一秒内反复问同一个口不重复跑 ss。
_缓存 = {}
_寿命 = 1.0


def _听者(端口):
    """这个端口上在听的进程：(pid, 命令行)。没人听就 (0, "")。"""
    口 = str(端口 or "").strip()
    if not 口.isdigit():
        return 0, ""
    今 = time.time()
    旧 = _缓存.get(口)
    if 旧 and 今 - 旧[0] < _寿命:
        return 旧[1], 旧[2]
    pid, 令 = 0, ""
    try:
        出 = subprocess.run(["ss", "-ltnpH", "sport", "= :" + 口],
                            capture_output=True, text=True, timeout=2).stdout
        for 行 in 出.splitlines():
            if "pid=" not in 行:
                continue
            段 = 行.split("pid=")[1]
            pid = int(段.split(",")[0].split(")")[0])
            break
    except Exception:  # noqa: BLE001 —— 没装 ss / 没权限：就当没人听，别把页面拖死
        pid = 0
    if pid:
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                令 = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        except OSError:
            令 = ""
    _缓存[口] = (今, pid, 令)
    return pid, 令


def 认牌子(命令行):
    """命令行 → 牌子名。认不出就是「通用 OneBot」（它确实在讲 OneBot，只是不认得是谁）。"""
    文 = str(命令行 or "")
    for 名, 词们 in 记号:
        if any(词 in 文 for 词 in 词们):
            return 名
    return "通用 OneBot" if 文 else "未知"


def 认(端口="", 声明=""):
    """一个端点的来源。返回 {键, 名, 一句话, 在听, 声明, 对不上}。

    `声明` 是账号配置里手写的那一格（可空）。留空就以探测为准；
    写了但跟实际不符（或者压根没人听）→ `对不上` 为真，界面要把这件事说出来。
    """
    人 = str(声明 or "").strip()
    pid, 令 = _听者(端口)
    在听 = bool(pid)
    实 = 认牌子(令) if 在听 else "没有在听"
    键 = 人 if 人 in 全部 else (实 if 在听 else 人 or "没有在听")
    if not 键 or 键 not in 一句话:
        键 = "未知"
    return {"键": 键, "名": 键, "一句话": 一句话.get(键, ""), "在听": 在听,
            "pid": pid, "声明": 人, "实测": 实,
            "对不上": bool(人) and 在听 and 人 != 实}


def 说明(端口="", 声明=""):
    """一句话讲清，界面直接用。"""
    结 = 认(端口, 声明)
    if 结["对不上"]:
        return "%s | 实际探到的是%s，跟配置里说的不一样" % (结["名"], 结["实测"])
    if 结["在听"]:
        return "%s | pid %d" % (结["名"], 结["pid"])
    return "%s | 配置里写的是%s" % (结["名"], 结["声明"]) if 结["声明"] else 结["名"]


if __name__ == "__main__":      # 手工看一眼：python3 连接/OneBot/来源.py 3000
    import sys

    for _口 in sys.argv[1:] or ["3000"]:
        print(_口, "→", 说明(_口))
