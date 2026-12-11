# 日志级别 | 自动维护：否 | 协议端往 journal 里写多少「静默 / 错误 / 常规 / 详细 / 追踪」
"""日志级别 —— 面板点一下，协议端立刻跟着变，**不用重启**。

为什么要有这个：
    协议端把每一条收发都打到 stderr，journald 全接走。查问题时嫌少，
    平时嫌多 —— 以前只能改代码重启，现在落到账号目录里一个文件，
    面板写、协议端读，读的是文件 mtime，一秒内生效。

档位（越往后越多，前一级全部包含）：
    静默  什么都不写
    错误  只写失败：解包失败、投递失败、被服务端拒
    常规  加收包摘要、登录态、投递、预热、启停     ← 默认
    详细  加发包、动作、参数、留样
    追踪  加完整包体 hex「对照 SnowLuma 的 packet_send 用的就是这层」

存哪：
    连接/QQ/账号/<uin>/日志/日志级别.yaml
    放账号目录是因为**级别是按号说话的** —— 小号在调协议，大号在正常用，
    不该因为小号开了追踪就把大号也刷屏。
"""

import os
import sys
import time

# 账号目录在 连接/人格/<人格>/<平台>/<账号>/，由 层路径 统一找，别自己拼
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import 层路径  # noqa: E402

全部级别 = ("静默", "错误", "常规", "详细", "追踪")
数值 = {"静默": 0, "错误": 1, "常规": 2, "详细": 3, "追踪": 4}
英文 = {"静默": "off", "错误": "error", "常规": "info", "详细": "debug", "追踪": "trace"}
别名 = {v: k for k, v in 英文.items()}
别名.update({v: v for v in 全部级别})
别名.update({"0": "静默", "1": "错误", "2": "常规", "3": "详细", "4": "追踪"})
默认 = "常规"

说明 = {
    "静默": "什么都不写",
    "错误": "只写失败",
    "常规": "收包、登录态、投递、启停",
    "详细": "另加发包、动作、参数",
    "追踪": "另加完整包体 hex",
}

文件名 = "日志级别.yaml"
表头 = ("# 日志级别 | 自动维护：否 | 协议端往 journal 里写多少"
        "「静默 / 错误 / 常规 / 详细 / 追踪」\n")

# uin -> (级别, 到期时刻)。同一微秒里连打十几行也不去反复 stat。
_缓存 = {}
_缓存寿命 = 1.0
_绑定 = {"uin": ""}
_强制 = {"级别": None}    # 命令行 --日志级别 临时压过文件，控制台/文件仍按号存


def 规整(名):
    """把控制台/命令行/文件里写的各种写法折成一个档位名，认不出就是 None。"""
    文 = str(名 or "").strip().strip("\"'「」")
    return 别名.get(文) or 别名.get(文.lower())


def 路径(uin):
    目 = 层路径.账号目录(uin)
    return os.path.join(目, "日志", 文件名) if 目 else os.path.join("/tmp", 文件名)


def _号(uin=None):
    return str(uin if uin is not None else _绑定["uin"] or "")


def 绑定(uin):
    """协议端启动时调一次：之后 打()/要() 不写 uin 就用这个号。"""
    _绑定["uin"] = str(uin or "")
    _缓存.pop(_绑定["uin"], None)
    return 级别()


def _读盘(号):
    if not 号.isdigit():
        return 默认
    try:
        with open(路径(号), encoding="utf-8") as f:
            文 = f.read()
    except OSError:
        return 默认
    for 行 in 文.splitlines():
        行 = 行.strip()
        if 行.startswith("#") or ":" not in 行:
            continue
        键, 值 = 行.split(":", 1)
        if 键.strip() == "级别":
            return 规整(值) or 默认
    return 默认


def 级别(uin=None):
    """这个号现在的档位。文件不在/写坏了 → 常规，绝不因为日志配置把人挡住。"""
    if _强制["级别"]:
        return _强制["级别"]
    号 = _号(uin)
    现在 = time.monotonic()
    条 = _缓存.get(号)
    if 条 and 现在 < 条[1]:
        return 条[0]
    名 = _读盘(号)
    _缓存[号] = (名, 现在 + _缓存寿命)
    return 名


def 强制(名=""):
    """命令行临时压一个档位「不改文件」：None/空 就是取消压制。"""
    _强制["级别"] = 规整(名) if 名 else None
    return 级别()


def 写(uin, 名):
    """改档位。写入是「临时文件 + 改名」，协议端那一秒里读到的要么旧要么新。"""
    号 = str(uin or "")
    if not 号.isdigit():
        raise ValueError("uin 不像个 QQ 号：%r" % uin)
    正 = 规整(名)
    if not 正:
        raise ValueError("没有这个档位：%r（只有 %s）" % (名, " / ".join(全部级别)))
    目录 = os.path.dirname(路径(号))
    os.makedirs(目录, exist_ok=True)
    路 = 路径(号)
    临时 = 路 + ".tmp"
    with open(临时, "w", encoding="utf-8") as f:
        f.write(表头)
        f.write("级别: %s\n" % 正)
    os.replace(临时, 路)
    _缓存.pop(号, None)
    return 级别(号)


def 要(级, uin=None):
    """这条日志该不该打。"""
    return 数值.get(级, 2) <= 数值.get(级别(uin), 2)


def 打(级, 文本, uin=None):
    """该打就打一行到 stderr「journald 接走」。不该打什么都不做 —— 连字符串都不拼。"""
    if not 要(级, uin):
        return False
    import sys
    print("[协议端] %s" % 文本, file=sys.stderr, flush=True)
    return True


def 概览():
    """给面板用：每个号现在的档位。"""
    出 = {}
    for _软, 号, _目 in 层路径.账号们():
        出[号] = 级别(号)
    return 出
