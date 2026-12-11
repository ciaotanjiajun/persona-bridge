#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫码登录.py —— 抖音这个号的登录：开一个能看见的浏览器，人扫码，程序把登录态收下来。

    python3 扫码登录.py --账号 <号>              # 开窗口等你扫（最多 300 秒）
    python3 扫码登录.py --账号 <号> --等 120     # 自定义等待秒数
    python3 扫码登录.py --账号 <号> --只读       # 不开页面：从 浏览器资料/ 里把 cookie 再抓一份
    python3 扫码登录.py --账号 <号> --截图 /tmp/qr.png

## 为什么不让人往 yaml 里抄一串 cookie（这一版就是被这句话推翻重写的）

先抄了哔哩哔哩那一套：`账号信息.yaml` 的 `cookie: SESSDATA`，人从 F12 里复制。
**在抖音这边不成立**，理由是查过两个同类项目之后明确的：

· dsh-douyin-scroll `tools/qr-login.mjs`：起**固定 profile 的有头 Chrome**，
  二维码截图给人看，人扫完再从 CDP 把 cookie 读出来。它自己写着
  「profile 固定 ⇒ 设备指纹稳定 ⇒ 少一道风控」。
· dsh-douyin-agent `docs/details.md:46`：专用持久资料在 `.dsh/douyin-browser/cli-profile`，
  「遇登录或验证码，在可见专用窗口手动完成」，而且明确说
  「登录、验证码…不能靠删登录目录解决」。

两家同一套做法：**抖音的登录态是一份长期活着的浏览器资料目录**，cookie 只是它吐出来的快照。
人抄一次掉一半，掉哪一格都不报错，只表现为「拉不到会话」。

所以这里：
  登录态正本 = `<账号目录>/浏览器资料/`（固定路径，反复登录复用，设备指纹稳定）
  导出的 cookie = 写进 `账号信息.yaml` 的 `cookie:` 段，给协议端轮询用
  过期了不用重扫：`--只读` 从同一个 profile 里再抓一份就行（profile 还登着的话）

## 依赖（本机都已装好）

· node —— 优先 PATH，其次 `~/.local/share/nodejs/bin/node`
  （本机没有系统 node，这份是从便携包落到家目录的，重启不会丢）
· puppeteer —— 它是**驱动**（走 CDP 的那只手），不是浏览器本体：默认用
  `~/.local/share/布局自检/node_modules/puppeteer`，可用 `DOUYIN_PUPPETEER` 指到别处
· 浏览器 —— 用**系统浏览器**（这台机器上是 deepin 自带那份，玲珑装的，
  Chromium 147），不用 puppeteer 自带那份「谷歌浏览器」：
  用户原话「有系统浏览器不用用谷歌浏览器」。挑法见 找浏览器.mjs，
  想指定别的就设 `DOUYIN_BROWSER=/path/to/browser`
· 显示 —— 要能看见窗口（人要扫码、要过滑块）。没有显示时它会如实说，不会假装登上了

为什么这一段是 node 而不是 Python：读浏览器 cookie 要走 CDP 的 WebSocket，
Python 标准库没有 WebSocket 客户端。为这一件事引一个 ws 依赖，不如把这段交给已经在的 puppeteer。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

本层 = os.path.dirname(os.path.abspath(__file__))            # …/连接/抖音/协议层/协议
mjs层 = os.path.join(os.path.dirname(本层), "浏览器")            # …/连接/抖音/协议层/浏览器
协议层 = os.path.dirname(本层)                                  # …/连接/抖音/协议层
平台根 = os.path.dirname(协议层)                                # …/连接/抖音
连接根 = os.path.dirname(os.path.dirname(平台根))                                # …/连接
for _p in (本层, os.path.join(连接根, "源码", "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 登录            # noqa: E402
import 私信            # noqa: E402

脚本 = os.path.join(mjs层, "扫码登录.mjs")
# 这些格子是「协议端真要用到的」：sessionid 是登录凭证，ttwid/odin_tt 是设备指纹，
# passport_csrf_token 与 sid_guard 一起决定写不写得了；msToken 会滚，有就带上。
要的键 = ["sessionid", "sessionid_ss", "sid_guard", "ttwid", "msToken",
         "passport_csrf_token", "passport_csrf_token_default", "odin_tt", "uid_tt", "sid_tt"]


def 找node():
    for 候选 in (os.environ.get("DOUYIN_NODE"), shutil.which("node"),
                 os.path.expanduser("~/.local/share/nodejs/bin/node"),
                 "/usr/local/bin/node", "/usr/bin/node"):
        if 候选 and os.path.isfile(候选) and os.access(候选, os.X_OK):
            return 候选
    return ""


def 找puppeteer():
    for 候选 in (os.environ.get("DOUYIN_PUPPETEER"),
                 os.path.expanduser("~/.local/share/布局自检/node_modules/puppeteer")):
        if 候选 and os.path.isfile(os.path.join(候选, "package.json")):
            return 候选
    return ""


def 读yaml(路径):
    try:
        import yaml
        with open(路径, encoding="utf-8") as f:
            值 = yaml.safe_load(f) or {}
        return 值 if isinstance(值, dict) else {}
    except Exception:                                        # noqa: BLE001
        return {}


def 写cookie段(路, cookie们):
    """只改 `cookie:` 这一段，别的一个字节不动。

    为什么不整份重写：账号信息.yaml 里有大段手写注释（抄法、为什么这个值这么写），
    yaml.safe_dump 一过就全没了。这里只把 cookie: 往下那几个键按值换掉。
    """
    with open(路, encoding="utf-8") as f:
        行们 = f.read().splitlines()
    出, i, 改过 = [], 0, False
    while i < len(行们):
        行 = 行们[i]
        if not 改过 and 行.startswith("cookie:"):
            出.append("cookie:")
            已有 = {}
            i += 1
            while i < len(行们) and (行们[i].startswith("  ") or not 行们[i].strip()):
                if not 行们[i].strip():
                    break
                段 = 行们[i].strip()
                if ":" in 段:
                    k, v = 段.split(":", 1)
                    已有[k.strip()] = v.strip().strip("'\"")
                i += 1
            合并 = dict(已有)
            合并.update({k: v for k, v in cookie们.items() if v})
            顺序 = [k for k in 要的键 if k in 合并] + \
                   [k for k in 合并 if k not in 要的键]
            for k in 顺序:
                出.append("  %s: '%s'" % (k, str(合并[k]).replace("'", "''")))
            改过 = True
            continue
        出.append(行)
        i += 1
    if not 改过:                       # 文件里没有 cookie: 段，补在末尾
        出.append("cookie:")
        for k in 要的键:
            if cookie们.get(k):
                出.append("  %s: '%s'" % (k, str(cookie们[k]).replace("'", "''")))
    with open(路, "w", encoding="utf-8") as f:
        f.write("\n".join(出) + "\n")
    try:
        os.chmod(路, 0o600)            # 里面有登录态，谁能读它 = 谁能用这个号说话
    except OSError:
        pass


def 找显示():
    """这次要在能看见的窗口里扫码，所以得有显示。

    先看环境变量；控制台那个进程是 systemd 用户单元起的，偶尔只给了 DISPLAY 没给
    WAYLAND_DISPLAY（或者反过来），所以再拿 X11 socket 兜一手 —— 别因为少一个环境变量
    就回一句「在没有桌面的会话里跑不起来」，那会让人白折腾。
    """
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return True
    x11 = "/tmp/.X11-unix"
    try:
        屏们 = sorted(n for n in os.listdir(x11) if n.startswith("X"))
    except OSError:
        屏们 = []
    if 屏们:
        os.environ["DISPLAY"] = ":" + 屏们[0][1:]
        return True
    return False


def 扫(资料, 等秒=300, 截图="", 只读=False, 超时加=120):
    """跑一次浏览器那一段，把它的 JSON 原样拿回来（不含任何落盘动作）。

    返回 (答, 原始输出, stderr)。答 是 {} 表示对面一句话都没说 —— 调用方据此说清原因。
    """
    node = 找node()
    if not node:
        raise RuntimeError("没找到 node（抖音登录要靠 puppeteer 读浏览器 cookie）")
    puppeteer = 找puppeteer()
    if not puppeteer:
        raise RuntimeError("没找到 puppeteer（设 DOUYIN_PUPPETEER 指到它的目录）")
    if not 只读 and not 找显示():
        raise RuntimeError("没有显示（DISPLAY / WAYLAND_DISPLAY 空、X11 socket 也没有）—— "
                           "扫码这一步要在能看见的窗口里做")
    os.makedirs(资料, exist_ok=True)
    命令 = [node, 脚本, "--profile", 资料, "--等", "0" if 只读 else str(max(0, int(等秒)))]
    if 只读:
        命令.append("--只读")
    if 截图:
        命令 += ["--截图", 截图]
    环境 = dict(os.environ, DOUYIN_PUPPETEER=puppeteer)
    结果 = subprocess.run(命令, capture_output=True,
                        timeout=max(60, int(等秒) + int(超时加)), env=环境)
    原 = 结果.stdout.decode("utf-8", "replace")
    try:
        答 = json.loads(原[原.find("{"):]) if "{" in 原 else {}
    except Exception:                                        # noqa: BLE001
        答 = {}
    return 答, 原, 结果.stderr.decode("utf-8", "replace")


def 拼cookie(格子):
    return "; ".join("%s=%s" % (k, v) for k, v in (格子 or {}).items() if v)


def 登录资料():
    """`--试扫` 用的那份资料目录：**先登录、后建号**时它必须先有个落脚处。

    为什么放在 账号/抖音/登录资料/ 而不是 账号/ 下：账号/ 是按「平台/号」摆的，这里还没有号 ——
    它是「还没认出来的登录态」。拿到 uid 建号之后，控制台会把整个目录搬进
    `数据/账号/抖音/<uid>/浏览器资料/`，从此那儿才是它该待的地方
    （设备指纹跟着走，所以搬过去不用重扫）。
    """
    return os.path.join(层路径.账号根, "抖音", "登录资料")


def main():
    a = argparse.ArgumentParser(description="抖音扫码登录：拿登录态写进 账号信息.yaml")
    # --试扫 的时候**还没有号**（uid 要登录之后才知道），所以这一格只在正常模式下必填
    a.add_argument("--账号", required=False, default="",
                   help="数据/账号/抖音/ 下的目录名（--试扫 时不用给）")
    a.add_argument("--等", type=int, default=300, help="等扫码多少秒（默认 300）")
    a.add_argument("--只读", action="store_true",
                   help="不开页面，直接从 浏览器资料/ 里再抓一份 cookie（刷新用）")
    a.add_argument("--截图", default="", help="把登录页截成 PNG 存这儿（看不到窗口时用）")
    a.add_argument("--试扫", action="store_true",
                   help="只登录、不碰任何账号文件：把 uid/昵称/cookie 打成一行 JSON"
                        "（控制台先扫码、拿到 uid 再建号，走的就是这条）")
    o = a.parse_args()

    if o.试扫:
        # 控制台那条路：**这个号还不存在**，所以不能要 --账号、也不能往任何 yaml 里写。
        # 登录态先落在 账号/抖音/登录资料/，控制台拿到 uid 建完号再把目录搬过去。
        资料 = 登录资料()
        print("起浏览器…（资料目录 %s）" % 资料, file=sys.stderr, flush=True)
        try:
            答, 原, 错 = 扫(资料, 等秒=o.等, 截图=o.截图)
        except RuntimeError as e:
            print(json.dumps({"ok": False, "说明": str(e)}, ensure_ascii=False))
            return 2
        cookie = {k: v for k, v in (答.get("cookie") or {}).items() if k in 要的键 and v}
        if not 答 or not cookie.get("sessionid"):
            print(json.dumps({"ok": False, "已登录": False,
                              "说明": (答.get("说明") if 答 else
                                     ("浏览器那一步没回话：%s" % 错[-300:]) or "没拿到 sessionid"),
                              "资料": 资料, "截图": 答.get("截图") or "",
                              "浏览器": 答.get("浏览器") or ""},
                             ensure_ascii=False))
            return 1
        串 = 拼cookie(cookie)
        我 = {"uid": "", "昵称": "", "登录": False}
        try:
            我 = 登录.自己(串)
        except 私信.失败 as e:
            print(json.dumps({"ok": False, "已登录": False, "说明": "验活没通：%s" % e,
                              "资料": 资料}, ensure_ascii=False))
            return 1
        print(json.dumps({"ok": bool(我.get("登录")), "已登录": bool(我.get("登录")),
                          "uid": str(我.get("uid") or ""),
                          "昵称": 我.get("昵称") or "",
                          "cookie": cookie, "资料": 资料,
                          "截图": 答.get("截图") or "",
                          "浏览器": 答.get("浏览器") or "",
                          "说明": "扫码成功" if 我.get("登录") else "profile/self 说没登录"},
                         ensure_ascii=False))
        return 0 if 我.get("登录") else 1

    if not o.试扫 and not str(o.账号 or "").strip():
        print("缺 --账号（数据/账号/抖音/ 下的目录名）；只想先把登录态拿到、之后由控制台建号的话用 --试扫")
        return 2
    目录 = 层路径.账号目录(o.账号)
    if not 目录:
        print("找不到账号目录：数据/账号/抖音/%s/账号信息.yaml\n"
              "先在连接控制台 :8000 建一个抖音号，再来扫码。" % o.账号)
        return 2
    配置路 = os.path.join(目录, "账号信息.yaml")
    资料 = os.path.join(目录, "浏览器资料")
    os.makedirs(资料, exist_ok=True)

    if not 找node():
        print("没找到 node。抖音登录这一步要靠 puppeteer 读浏览器 cookie，需要 node：\n"
              "  · 装一个（发行版的 nodejs 包），或\n"
              "  · 把便携版放到 ~/.local/share/nodejs/bin/node，或\n"
              "  · 设 DOUYIN_NODE=/path/to/node 再跑一次\n"
              "顺手记一句：浏览器资料目录是 %s —— 它就是登录态正本，别删。" % 资料)
        return 2
    if not 找puppeteer():
        print("没找到 puppeteer（它只是驱动；浏览器本身用的是系统那份）。"
              "设 DOUYIN_PUPPETEER=/path/to/node_modules/puppeteer 再跑一次。")
        return 2
    if not o.只读 and not 找显示():
        print("没有显示（DISPLAY / WAYLAND_DISPLAY 都是空的）—— 这次要在窗口里扫码，"
              "在没有桌面的会话里跑不起来。")
        return 2

    print(("从 %s 里捞登录态…" if o.只读 else "起浏览器…（资料目录 %s）")
          % 资料, flush=True)
    try:
        答, 原, 错 = 扫(资料, 等秒=0 if o.只读 else o.等, 截图=o.截图, 只读=o.只读)
    except RuntimeError as e:
        print(str(e))
        return 2
    except subprocess.TimeoutExpired:
        print("浏览器那一步超时了（等了 %d 秒没回话）" % max(60, o.等 + 120))
        return 2
    if not 答:
        print("浏览器那一步没回话。stderr：\n%s" % 错[-800:])
        return 2

    cookie = 答.get("cookie") or {}
    if not 答.get("ok") or not cookie.get("sessionid"):
        if o.只读:
            print("没捞到登录态：%s\n  说明这个 浏览器资料/ 还没登录过（或者登录已经彻底掉了）—— "
                  "去掉 --只读 重跑一次扫码。" % (答.get("说明") or "profile 里没有 sessionid"))
        else:
            print("这次没登成功：%s" % (答.get("说明") or "没拿到 sessionid"))
        if 答.get("截图"):
            print("登录页截图：%s（看一眼是不是卡在验证/二维码没出来）" % 答["截图"])
        if cookie:
            print("抓到这些格子：%s" % "、".join(sorted(cookie)))
        return 1

    写cookie段(配置路, {k: v for k, v in cookie.items() if k in 要的键})
    print("登录态已写进 %s（%d 格：%s）"
          % (配置路, len([k for k in cookie if k in 要的键]),
             "、".join(sorted(k for k in cookie if k in 要的键))))

    # 验一次：光有 cookie 不算数，得让服务端认这个号
    拼 = "; ".join("%s=%s" % (k, cookie[k]) for k in 要的键 if cookie.get(k))
    try:
        我 = 登录.自己(拼)
    except 私信.失败 as e:
        print("写进去了，但验活这一下没通：%s" % e)
        return 1
    if not 我.get("登录"):
        print("写进去了，但 profile/self 说没登录（status_code=%s）—— "
              "cookie 可能是半张，重跑一次扫码。" % (我.get("原样") or {}).get("status_code"))
        return 1
    print("验过了：%s（uid %s）" % (我.get("昵称") or "?", 我.get("uid")))
    值 = 读yaml(配置路)
    值["uin"] = str(我.get("uid") or 值.get("uin") or "")
    值["昵称"] = 我.get("昵称") or 值.get("昵称") or ""
    try:
        import yaml
        with open(配置路, "w", encoding="utf-8") as f:
            yaml.safe_dump(值, f, allow_unicode=True, sort_keys=False)
        os.chmod(配置路, 0o600)
        print("昵称与 uin 已回写")
    except Exception:                                        # noqa: BLE001
        pass
    print("\n下一步：systemctl --user restart 'persona-bridge-dy@%s'（有号单元的话）"
          % os.path.basename(目录))
    return 0


if __name__ == "__main__":
    sys.exit(main())
