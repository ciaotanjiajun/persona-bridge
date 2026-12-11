#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发送.py —— 抖音的「发」和「认人」这两件事，走浏览器那条路。

    python3 发送.py --账号 <号> --列
    python3 发送.py --账号 <号> --读 --到 <sec_uid 或 昵称>
    python3 发送.py --账号 <号> --发 --到 <…> --文字 "在吗"

为什么单独一层
-------------------------------------------------------------------------------
`私信.py` 是纯 HTTP（imapi 的 protobuf），只读；`浏览器桥.mjs` 是那个无头 Chrome
的手脚。这一层夹在中间只干三件脏活：

  ① 把 node / puppeteer / 浏览器资料目录 找齐（跟 扫码登录.py 同一套找法，不另抄一份）
  ② **排队**：抖音一份 profile 同时只能被一个浏览器打开。协议端要发、名片要刷新、
     人可能还开着扫码窗口 —— 三个都想用同一份资料。这里用一把文件锁排队，
     撞上了就说「正被另一个窗口占着」，不让人等一个注定的超时
  ③ 把桥吐的 JSON 翻成人话（哪种失败、要不要重试、是不是没登录）

失败分三类，调用方据此决定怎么办：
    没登录   → 换 cookie / 重扫，重试没用
    被占用   → 等会儿再来（有人在用浏览器）
    没发出去 → 页面没认（找不到人、输入框没内容、回读没找到），重试也许有用
"""

import argparse
import json
import os
import subprocess
import sys
import threading
import time

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "浏览器")
协议层 = os.path.dirname(本层)                    # …/连接/抖音/协议层
平台根 = os.path.dirname(协议层)                  # …/连接/抖音
连接根 = os.path.dirname(os.path.dirname(平台根))                  # …/连接
for _p in (本层, os.path.join(连接根, "源码", "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 扫码登录
import 浏览器登录态        # noqa: E402   ← 找 node / 找 puppeteer 用它那一份，别抄第二份

脚本 = os.path.join(mjs层, "浏览器桥.mjs")

# 一份 profile 一条队：同一个进程内用线程锁，跨进程用 flock。
_进程内锁 = threading.Lock()


class 桥失败(Exception):
    """桥没办成。`类别` 让调用方知道该重试还是该换登录态。"""

    没登录 = "没登录"
    被占用 = "被占用"
    没找到人 = "没找到人"
    没发出去 = "没发出去"
    起不来 = "起不来"

    def __init__(self, 说明, 类别="没发出去", 原=None):
        super().__init__(说明)
        self.类别 = 类别
        self.原 = 原 or {}

    @property
    def 值得重试(self):
        return self.类别 in (self.被占用, self.没发出去, self.起不来)


def 资料目录(账号目录):
    return os.path.join(账号目录, "浏览器资料")


try:
    import fcntl                                             # 只有 Linux/macOS 有
except Exception:                                            # noqa: BLE001
    fcntl = None


def _开锁文件(账号目录):
    """跨进程排队的那个文件。返回句柄；没有 fcntl（Windows）或开不了时返回 None（不排队）。"""
    if not fcntl:
        return None
    路 = os.path.join(账号目录, "运行时", "浏览器桥.lock")
    os.makedirs(os.path.dirname(路), exist_ok=True)
    try:
        return open(路, "a+")
    except OSError:
        return None


def 桥(账号目录, 模式, 到="", 文字="", 作品="", 提到=(), 只试=False,
      超时=180, 等列表秒=25, 截图=""):
    """调一次桥，返回它那格 JSON。**这是唯一进出的地方。**

    排队逻辑：先拿进程内锁（同一进程里两个线程），再拿文件锁（跨进程），
    拿不到就等最多 `超时` 秒 —— 等不到就明说「被占用」。
    """
    资料 = 资料目录(账号目录)
    if not os.path.isdir(资料):
        raise 桥失败("这个号还没有浏览器资料目录（%s）—— 先跑一次 扫码登录.py" % 资料,
                   类别=桥失败.没登录)
    node = 扫码登录.找node()
    if not node:
        raise 桥失败("没找到 node（抖音的发和认人要走 puppeteer）", 类别=桥失败.起不来)
    puppeteer = 扫码登录.找puppeteer()
    if not puppeteer:
        raise 桥失败("没找到 puppeteer（它只是驱动；浏览器用的是系统那份）",
                   类别=桥失败.起不来)

    命令 = [node, 脚本, "--profile", 资料, "--等列表", str(int(等列表秒))]
    命令.append({"--列": "--列", "--读": "--读", "--发": "--发", "--分享": "--分享"}[模式])
    if 到:
        命令 += ["--到", str(到)]
    if 文字:
        命令 += ["--文字", str(文字)]
    if 作品:
        命令 += ["--作品", str(作品)]
    if 只试:
        命令.append("--不发")                     # 摆一遍、不按回车（测 @ 用，不真发）
    if 提到:
        # 只给「--发」用：发之前先在群里真 @ 这些人（名字是**页面上那一行**的名字）
        命令 += ["--at", "，".join(str(x) for x in (提到 if isinstance(提到, (list, tuple))
                                                   else [提到]))]
    if 截图:
        命令 += ["--截图", 截图]
    环境 = dict(os.environ, DOUYIN_PUPPETEER=puppeteer)

    # 登录态：私信也走同一份浏览器资料，同样「每次注一遍」（见 刷视频.py 里那段）。
    cookie柄 = 浏览器登录态.cookie临时文件(账号目录)

    fcntl_柄 = _开锁文件(账号目录)
    开抢 = time.time()
    有了进程内锁 = _进程内锁.acquire(timeout=max(1, 超时))
    if not 有了进程内锁:
        if cookie柄:
            try:
                cookie柄.close()
                os.unlink(cookie柄.name)
            except OSError:
                pass
        raise 桥失败("这个号的浏览器正被本进程的另一件事用着，等了 %d 秒没等到" % 超时,
                   类别=桥失败.被占用)
    try:
        if fcntl_柄:
            while True:
                try:
                    fcntl.flock(fcntl_柄, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.time() - 开抢 > 超时:
                        raise 桥失败("这个号的浏览器资料正被另一个进程占着（扫码窗口？），"
                                   "等了 %d 秒没等到" % 超时, 类别=桥失败.被占用) from None
                    time.sleep(1)
        if cookie柄:
            命令 += ["--cookie", cookie柄.name]
        结果 = subprocess.run(命令, capture_output=True,
                            timeout=max(60, min(超时, 300) + 60), env=环境)
    except subprocess.TimeoutExpired:
        raise 桥失败("桥超时（%d 秒没回话）—— 页面卡住或被风控" % 超时,
                   类别=桥失败.没发出去) from None
    finally:
        if cookie柄:
            try:
                cookie柄.close()
                os.unlink(cookie柄.name)
            except OSError:
                pass
        if fcntl_柄:
            try:
                fcntl.flock(fcntl_柄, fcntl.LOCK_UN)
                fcntl_柄.close()                          # 关文件也就释放了
            except OSError:
                pass
        if 有了进程内锁:
            _进程内锁.release()

    原 = 结果.stdout.decode("utf-8", "replace")
    if "{" not in 原:
        # 桥一行 JSON 都没吐出来：stderr 里那句才是真原因（起不来最常见）
        raise 桥失败("桥没回话：%s" % (结果.stderr.decode("utf-8", "replace")[-300:] or "（两边都空）"),
                   类别=桥失败.起不来)
    try:
        答 = json.loads(原[原.find("{"):])
    except Exception:                                        # noqa: BLE001
        raise 桥失败("桥回的不是 JSON：%s" % 原[:200], 类别=桥失败.起不来) from None
    if 答.get("已登录") is False:
        raise 桥失败("这个浏览器资料没登录（%s）—— 跑一次 扫码登录.py" % (答.get("说明") or ""),
                   类别=桥失败.没登录, 原=答)
    if 答.get("占用"):
        raise 桥失败(答.get("说明") or "浏览器资料被占用", 类别=桥失败.被占用, 原=答)
    return 答


# ---------------------------------------------------------------- 三个动作
def 列(账号目录, **kw):
    """会话列表：`[{昵称, sec_uid, 未读}]`。认人靠这个（sec_uid 是唯一稳定的 id）。"""
    答 = 桥(账号目录, "--列", **kw)
    if not 答.get("ok"):
        类别 = 桥失败.没登录 if 答.get("个数") == 0 else 桥失败.没发出去
        raise 桥失败(答.get("说明") or "列不出来", 类别=类别, 原=答)
    return 答.get("会话们") or []


def 读(账号目录, 到, **kw):
    """点开一个会话，把页面上看得见的消息读出来：`[{谁, 昵称, 文字}]`，**旧的在前**。

    这是「发之前先看一眼」和「翻历史」共用的那条路。没有时间戳、没有消息 id ——
    抖音前端就不给，别替它编。
    """
    答 = 桥(账号目录, "--读", 到=到, **kw)
    if not 答.get("ok"):
        类别 = 桥失败.没找到人 if 答.get("状态") in ("找不到", "重名", "没对上") else 桥失败.没登录
        raise 桥失败(答.get("说明") or "读不到", 类别=类别, 原=答)
    # 桥给的是 DOM 顺序（新的在上），翻成时间正序，跟 OneBot 的习惯一致
    return list(reversed(答.get("消息们") or [])), 答


def 发(账号目录, 到, 文字, 提到=(), 只试=False, **kw):
    """真发一条。成功与否看**回读**：我发的里面这句话的条数 +1、输入框空了 —— 两个都满足才算。

    返回桥那一格 JSON（里面有 回读 / 我发的之前 / 我发的之后，可当证据看）。
    """
    答 = 桥(账号目录, "--发", 到=到, 文字=文字, 提到=提到, 只试=只试, **kw)
    if 答.get("ok") and 答.get("发出"):
        return 答
    类别 = 桥失败.没找到人 if 答.get("状态") in ("找不到", "重名", "没对上") else 桥失败.没发出去
    raise 桥失败(答.get("说明") or "没发出去", 类别=类别, 原=答)


def main():
    a = argparse.ArgumentParser(description="抖音：发私信 / 读会话 / 列会话（走无头浏览器）")
    a.add_argument("--账号", required=True, help="账号目录名（uin 或标签）")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--列", action="store_true", help="列出会话（昵称 + sec_uid）")
    g.add_argument("--读", action="store_true", help="读某个会话的消息")
    g.add_argument("--发", action="store_true", help="给某个人发一条")
    g.add_argument("--分享", action="store_true", help="把一条作品当卡片分享给某个会话（要 --作品 + --到）")
    a.add_argument("--到", default="", help="sec_uid（首选）或唯一昵称")
    a.add_argument("--文字", default="", help="要发的话")
    a.add_argument("--作品", default="", help="作品 id（--分享 用）")
    a.add_argument("--at", default="", help="发之前先真 @ 这些人（逗号分隔；群里才管用）")
    a.add_argument("--只试", action="store_true", help="摆一遍但不按回车（验 @ 有没有插进去，不真发）")
    a.add_argument("--截图", default="", help="把页面截成 PNG（排查用）")
    a.add_argument("--超时", type=int, default=180)
    o = a.parse_args()

    目录 = 层路径.账号目录(o.账号)
    if not 目录:
        print("找不到账号目录：数据/账号/抖音/%s/账号信息.yaml" % o.账号)
        return 2
    模式 = "--列" if o.列 else ("--读" if o.读 else ("--分享" if o.分享 else "--发"))
    if 模式 == "--分享" and not o.作品:
        print("--分享 要给 --作品 <作品 id>")
        return 2
    try:
        提到 = [x for x in o.at.replace("，", ",").split(",") if x.strip()]
        答 = 桥(目录, 模式, 到=o.到, 文字=o.文字, 作品=o.作品, 提到=提到,
                只试=o.只试, 超时=o.超时, 截图=o.截图)
    except 桥失败 as e:
        print("没成（%s）：%s" % (e.类别, e))
        return 1
    if 模式 == "--列":
        for c in 答.get("会话们") or []:
            # 群聊没有 sec_uid（群里不是「某一个人」），报的是那串群号
            print("%-20s %-12s %s%s" % (c.get("昵称"), c.get("未读") and ("未读 %d" % c["未读"]) or "",
                                        c.get("sec_uid") or (("群号 " + c["对端id"]) if c.get("对端id")
                                                             else "（没读出 id）"),
                                        "" if c.get("在视图", True) else "  [屏外]"))
            if c.get("字段") and os.environ.get("DY_DEBUG"):
                print("      字段: %s" % "; ".join(c["字段"]))
    elif 模式 == "--读":
        for m in reversed(答.get("消息们") or []):
            # 谁发的靠气泡靠左靠右判（见 浏览器桥.mjs）；判不出来就写「未知」——
            # 抖音的「我们已互相关注…」这类系统提示既不在左也不在右，以前显示成一个「?」
            名 = {"me": "我", "them": "他"}.get(m.get("谁"), "未知")
            print("%s：%s" % (名, m.get("文字")))
    elif 模式 == "--分享":
        print("分享到「%s」：%s\n面板提示：%s" % (答.get("发到") or o.到, 答.get("说明"),
                                          (答.get("面板提示") or {}).get("命中") or "（没有明确提示）"))
    else:
        if 答.get("只试"):
            print("发到「%s」：只试（没按回车，框里 at 段 %s 个，框里是「%s」）"
                  % (答.get("到") or o.到, 答.get("at段"), 答.get("框里")))
        else:
            print("发到「%s」：%s（我发的条数 %s → %s，回读 %s）"
                  % (答.get("到") or o.到, "成了" if 答.get("发出") else "没成",
                     答.get("我发的之前"), 答.get("我发的之后"), 答.get("回读")))
        if not 答.get("发出") and not 答.get("ok"):
            # 桥这次连「到」都没填上，那就是**没走到发**（没开上会话/重名/没列表）——
            # 真正的理由在 说明 里，别只报个 None 让人猜。
            print("  说明：%s%s" % (答.get("说明") or "（桥没给理由）",
                                  ("；状态 %s" % 答.get("状态")) if 答.get("状态") else ""))
            for c in (答.get("候选") or [])[:8]:
                print("  候选：%s" % c)
        提到 = 答.get("提到")
        if 提到:
            print("@ 明细：成了 %s；没成 %s；%s"
                  % ("、".join(提到.get("成了") or []) or "无",
                     "、".join(提到.get("没成") or []) or "无",
                     "（整条退回纯文字 @）" if 提到.get("退回纯文字") else "（真 at 段）"))
            for 条 in 提到.get("明细") or []:
                if not 条.get("ok"):
                    print("  没 @ 上「%s」：%s" % (条.get("名"), 条.get("说明")))
        # 回执是**第二层**答案：页面回读只说「我这儿看得见」，群聊那边出现过
        # 「页面有、服务端 7523、群里别人没收到」。所以有就抄出来给人看。
        回执 = 答.get("回执们") or []
        if 回执:
            print("这场发送的接口流水（%d 条，看有没有 im/message/send）：" % len(回执))
            for 条 in 回执:
                print("  %s → 码 %s %s" % (条.get("接口"), 条.get("码"), 条.get("话") or ""))
    return 0 if 答.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
