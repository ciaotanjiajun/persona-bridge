#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""控制台入口 —— 两个控制台「快捷入口」的共用内核，一处逻辑、四处外壳。

    连接/连接控制台.desktop  /  .sh  /  .bat   →  控制台入口.py 连接
    机器/机器人控制台.desktop /  .sh  /  .bat   →  控制台入口.py 机器人

为什么外壳要分这么多种（照 SnowLuma / NotRainMeow 的 launcher 做法）：
    他们一个项目里同时放 `launcher.sh` 和 `launcher.bat` —— 工程自带入口，
    不往系统开始菜单装东西、也不往桌面丢图标；换台机器拷过去就能用。
    我们这边多一份 `.desktop`（Linux 桌面双击），三种外壳都只是薄薄一层，
    真正「起没起、等端口、开浏览器」的逻辑全在这个文件里，改一处三处生效。

「多平台」到底差在哪（这个文件自己抹平，外壳不用管）：

| 环节 | Linux（有 systemd） | Linux / macOS（没 systemd） | Windows |
|---|---|---|---|
| 起服务 | `systemctl --user start <单元>`（起来就交给 systemd，关掉终端也不死） | 直接 Popen 一个脱离会话的进程 | 同左（DETACHED_PROCESS） |
| 开浏览器 | `webbrowser.open`（走 xdg-open） | 同左 | 同左（走 startfile） |
| 读端口 | 都读各自那份 yaml 的 `监听端口`，别看死 8000/8100 | | |

用法：
    控制台入口.py 连接              # 起 → 等端口 → 开浏览器
    控制台入口.py 机器人
    控制台入口.py 连接 --不开浏览器   # 只想让它跑着（脚本/自测用）
    控制台入口.py 连接 --检查        # 只报现状，不起也不开（排障用）
"""

import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

def _找Bot根():
    """从本文件向上找「同时有 机器/ 和 连接/ 的那层」= Bot 根。

    这文件挪过两次家（共享/ → 面板/控制台/ → 控制台/脚本/），每挪一次
    写死的层数就断一次 —— 自己找才稳，不数层数。
    """
    d = os.path.dirname(os.path.abspath(__file__))
    for _ in range(6):
        if os.path.isdir(os.path.join(d, "机器")) and os.path.isdir(os.path.join(d, "连接")):
            return d
        d = os.path.dirname(d)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


Bot根 = _找Bot根()

两端 = {
    "连接": {
        "单元": "persona-bridge-panel",
        "名字": "连接控制台",
        "入口": os.path.join(Bot根, "连接", "控制台", "服务端", "服务.py"),
        "配置": os.path.join(Bot根, "连接", "控制台", "控制台配置.yaml"),
        "默认端口": 8000,
    },
    "机器人": {
        "单元": "persona-machine-web",
        "名字": "机器人控制台",
        "入口": os.path.join(Bot根, "机器", "控制台", "服务端", "服务.py"),
        "配置": os.path.join(Bot根, "机器", "控制台", "控制台配置.yaml"),
        "默认端口": 8100,
    },
}


def 读端口(配置路, 默认=None):
    """只认 `监听端口:` 那一行 —— 配置是给人看的 yaml，别为一行值把 ruamel 拖进来。"""
    try:
        with open(配置路, encoding="utf-8") as f:
            for 行 in f:
                行 = 行.split("#")[0].strip()
                if 行.startswith("监听端口:"):
                    值 = 行.split(":", 1)[1].strip().strip("'\"")
                    if 值.isdigit() and int(值) > 0:
                        return int(值)
    except OSError:
        pass
    return 默认


def 有systemd():
    """有没有能用的 systemd 用户实例。Windows / macOS 上一定是 False。"""
    if os.name != "posix" or not shutil.which("systemctl"):
        return False
    if not os.environ.get("XDG_RUNTIME_DIR"):
        return False
    try:
        完 = subprocess.run(["systemctl", "--user", "is-system-running"],
                            capture_output=True, text=True, timeout=6)
    except Exception:                                       # noqa: BLE001
        return False
    # running / degraded 都算能用；offline / 连不上 bus 就是没有
    return (完.stdout or "").strip() in ("running", "degraded", "starting", "initializing")


def 端口答不答(地址, 超时=2):
    try:
        with urllib.request.urlopen(地址, timeout=超时) as 应:
            return 应.status < 500
    except (urllib.error.URLError, OSError):
        return False


def 直接起(脚本, 目录):
    """没有 systemd 时把这个服务当子进程拉起来 —— 脱离当前终端/窗口，关掉也不死。"""
    旗 = 0
    if os.name == "nt":
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP：不跟着这个点开的窗口一起关
        旗 = 0x00000008 | 0x00000200
    subprocess.Popen(
        [sys.executable, 脚本, "--不开浏览器"],
        cwd=目录,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=旗,
        start_new_session=(os.name == "posix"),
        close_fds=True,
    )


def 起服务(项, 端口, 地址):
    说明 = ""
    if 有systemd():
        subprocess.run(["systemctl", "--user", "start", 项["单元"] + ".service"],
                       capture_output=True, text=True)
        说明 = "systemd " + 项["单元"]
    else:
        if 端口答不答(地址, 超时=0.6):
            说明 = "本来就在跑"
        else:
            直接起(项["入口"], os.path.dirname(项["入口"]))
            说明 = "后台进程（这台机器没有 systemd 用户实例）"
    return 说明


def 干活(参数):
    名 = 参数[0] if 参数 else ""
    项 = 两端.get(名)
    if not 项:
        print("用法：控制台入口.py 连接|机器人 [--不开浏览器] [--检查]", file=sys.stderr)
        return 2
    只看 = "--检查" in 参数
    不开 = "--不开浏览器" in 参数
    端口 = 读端口(项["配置"], 项["默认端口"])
    地址 = "http://127.0.0.1:%d/" % 端口

    if 只看:
        在听 = 端口答不答(地址)
        print("%s · 端口 %d · %s" % (项["名字"], 端口, "在听" if 在听 else "没在听"))
        if 有systemd():
            完 = subprocess.run(["systemctl", "--user", "is-active", 项["单元"] + ".service"],
                                capture_output=True, text=True)
            print("  单元 %s：%s" % (项["单元"], (完.stdout or "").strip() or "未知"))
        else:
            print("  这台机器没有 systemd 用户实例，靠 Background 进程跑")
        return 0 if 在听 else 1

    # 1) 起（已经在跑时 systemctl start / 端口已听 都是空操作，不会重启）
    说明 = 起服务(项, 端口, 地址)

    # 2) 等它能应答。第一次起来要读一堆 yaml，给足 30 秒
    好了 = False
    for _ in range(60):
        if 端口答不答(地址):
            好了 = True
            break
        time.sleep(0.5)
    if not 好了:
        print("%s没起来（%s，端口 %d 没应答）\n"
              "・有 systemd 的话看一眼：journalctl --user -u %s -n 50\n"
              "・没有 systemd 的话，直接跑一遍看它自己报什么：python3 \"%s\""
              % (项["名字"], 说明, 端口, 项["单元"], 项["入口"]), file=sys.stderr)
        return 1

    # 3) 叫浏览器。没有图形环境（纯终端 / SSH）就只把地址打出来
    if 不开:
        print("%s 已就绪：%s（%s）" % (项["名字"], 地址, 说明))
        return 0
    try:
        开了 = webbrowser.open(地址)
    except Exception:                                       # noqa: BLE001
        开了 = False
    if not 开了:
        print(地址)
    return 0


if __name__ == "__main__":
    sys.exit(干活(sys.argv[1:]))
