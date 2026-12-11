#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""注入.py —— 你自己打开 QQ 登录，这里认出是哪个号，你挑一个按注入。

跟 NotRainMeow 一样的分工：**QQ 客户端不归我们管**(官方图标、官方登录)，
我们只做认账号 → 你选 → 挂载荷 → 起协议端。不再有我们造的启动器、
也不在后台替你拉窗口。

认账号两步，都是读 QQ 自己的东西，不猜：
  1 名册：`<配置根>/QQ/global/nt_db/login.db` 是 SQLite，口令固定
    (BD156D6710D54D8782F4)，表 `login_table` 列 1000=uin 1001=uid 1007=昵称。
    复用 库解密器.py 的页解密(QQ NT 自有 1024 字节头 + AES-CBC + 页 HMAC)。
  2 谁在用哪个号：账号目录名 = md5(md5(uid) + "nt_kernel")，
    拿它跟进程 /proc/<pid>/fd 里打开着的目录对上，就绑定了 pid ↔ uin。
    (别用 /proc/<pid>/maps——那里面会留着已经删掉的旧路径，我按它认过一次，
      把登在 ~/.config 的大号认成了小号。)

用法：
  python3 注入.py                 看：哪些 QQ 在跑、各自是哪个号、注入没有
  python3 注入.py --注入 <pid|uin>
  python3 注入.py --控制台           图形控制台：选一行按确定＝注入
  python3 注入.py --协议 <uin>     只起协议端(已经注入过，只是协议端没跑)
"""

import argparse
import glob
import hashlib
import importlib.util
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

# 目录分了三层：本文件在 宿主层/，载荷与产物在 载荷层/，账号/ 在QQ根下。
# 层间关系统一由 协议层/层路径.py 负责 —— 先把 协议层 挂到 sys.path，
# 后面 `import 日志控制`、`import 层路径` 才找得到（顺序不能反）。
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # QQ根=src/QQ
ONEBOT = os.path.join(os.path.dirname(ROOT), "OneBot")   # src/OneBot
sys.path.insert(0, ONEBOT)                       # 层路径.py / 日志控制.py 在这
sys.path.insert(0, os.path.join(ROOT, "协议层"))  # 接口/ 编解码/ 服务/ 在这

import 日志控制  # noqa: E402
import 层路径    # noqa: E402


# 账号在 数据/账号/<平台>/<账号>/ —— 平铺，一个号一个目录。
# 「这个号是谁的」不归这里管：那是机器人侧的 机器/数据/<人格>/网络配置.yaml。
def _账号目录(uin, 新建=False, 平台="QQ"):
    """找账号目录（按目录名 = uin/标签）。新建=True 时不存在就建 账号/<平台>/<uin>。"""
    uin = str(uin or "")
    if not uin:
        return ""
    目 = 层路径.账号目录(uin)
    if 目:
        return 目
    目 = os.path.join(层路径.账号根, str(平台 or "QQ"), uin)
    if 新建:
        os.makedirs(目, exist_ok=True)
    return 目
SO = 层路径.载荷so
INJECTOR = 层路径.注入器
RUNTIME_BASE = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
QQ口令 = b"BD156D6710D54D8782F4"      # login.db 的固定口令(QQ 自己写死的)


# ---------------------------------------------------------------- login.db
def _解密器():
    spec = importlib.util.spec_from_file_location(
        "库解密器", os.path.join(层路径.宿主层, "工具库", "库解密器.py"))
    模块 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(模块)
    return 模块


def 账号清单(配置根):
    """这个配置根里 QQ 记着的所有号(uin / uid / 昵称 / 对应账号目录)。"""
    出 = []
    for 候选 in (os.path.join(配置根, "QQ", "global", "nt_db", "login.db"),
                 os.path.join(配置根, "QQ", "nt_qq", "global", "nt_db", "login.db")):
        if not os.path.isfile(候选):
            continue
        出 = _读login库(候选)
        if 出:
            break
    return 出


def _读login库(路径):
    模块 = _解密器()
    图 = open(路径, "rb").read()
    try:
        明文, _ = 模块.解整库(图, QQ口令)
    except Exception:  # noqa: BLE001 —— 口令/布局不对就是读不出，别装作读到了
        return []
    # WAL 里可能躺着刚刚登录的那个号(QQ 很少 checkpoint)
    if os.path.isfile(路径 + "-wal"):
        try:
            _, 摘要, _, 密钥 = 模块.探算法(图, QQ口令)
            新, _ = 模块.回放wal(
                {"明文": 明文, "wal": open(路径 + "-wal", "rb").read()},
                密钥, 模块._留区(摘要))
            if 新 is not None:
                明文 = 新
        except Exception:  # noqa: BLE001
            pass
    临时 = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    临时.write(bytes(明文))
    临时.close()
    try:
        连 = sqlite3.connect("file:%s?mode=ro" % 临时.name, uri=True)
        try:
            行们 = list(连.execute("select [1000],[1001],[1007] from login_table"))
        finally:
            连.close()
    except sqlite3.DatabaseError:
        return []
    finally:
        os.unlink(临时.name)
    出 = []
    for uin, uid, 昵称 in 行们:
        uin = str(uin or "")
        uid = str(uid or "")
        if not uin.isdigit() or not uid:
            continue
        出.append({"uin": uin, "uid": uid, "昵称": str(昵称 or ""),
                   "账号目录": 账号目录名(uid)})
    return 出


def 账号目录名(uid):
    """QQ 的账号目录 = md5(md5(uid)+"nt_kernel")，两位 md5 都对上过。"""
    内 = hashlib.md5(uid.encode("utf-8")).hexdigest()
    return "nt_qq_" + hashlib.md5((内 + "nt_kernel").encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 进程
def 主进程们():
    """映射了 wrapper.node 的进程＝QQ 客户端本身(Electron helper 没有它)。"""
    出 = []
    for 名 in sorted(os.listdir("/proc"), key=lambda x: (len(x), x)):
        if not 名.isdigit():
            continue
        try:
            with open("/proc/%s/maps" % 名, encoding="utf-8", errors="replace") as f:
                映射 = f.read()
        except OSError:
            continue
        if "wrapper.node" not in 映射:
            continue
        pid = int(名)
        出.append({
            "pid": pid,
            "已注入": "qqhook" in 映射,   # libqqhook.so 或暂存名 qqhook-<hash>.so 都算
            "载荷在跑": _载荷在跑(pid),
            "配置根": _配置根(pid),
            "在使用目录": _打开着的账号目录(pid),
        })
    return 出


def _载荷在跑(pid):
    """socket 还在＝载荷真在跑。镜像映射着但 socket 没了，说明是卸载过或服务停了。"""
    return bool(glob.glob(os.path.join(RUNTIME_BASE, "qqprobe-*",
                                       "mojo.%d.recv.sock" % pid)))


def _运行时目录(pid):
    """这个 pid 的载荷运行时目录：找它自己的 control socket，找不到再猜。"""
    命中 = glob.glob(os.path.join(RUNTIME_BASE, "*", "mojo.%d.control.sock" % int(pid)))
    if 命中:
        return os.path.dirname(命中[0])
    候选 = sorted(glob.glob(os.path.join(RUNTIME_BASE, "qqprobe-*")))
    return 候选[0] if 候选 else ""


def _载荷日志尾巴(pid, 行数=6):
    """载荷自己的日志末尾几行 —— 「起来没有」的真正原因都写在这儿（槽位被占、序言不符…）。"""
    目 = _运行时目录(pid)
    if not 目:
        return ""
    路 = os.path.join(目, "qqhook.log")
    try:
        with open(路, encoding="utf-8", errors="replace") as f:
            行 = [x.rstrip() for x in f.readlines()[-int(行数):] if x.strip()]
    except OSError:
        return ""
    return "\n".join(行)


def _现役载荷(pid):
    """(路径, 世代) —— 载荷起来时自己写在运行目录的 qqhook.current 里。

    为什么不让这里猜：一个进程里可能同时映射着好几份 qqhook（半卸载放不掉的那些
    加上现役这一份），各份的符号偏移还不一样。按关键字找基址会打到错的那一份上，
    表现就是「卸载说成功、其实现役那份没动」。载荷自己最清楚它是谁。
    """
    目 = _运行时目录(pid)
    if not 目:
        return "", 0
    try:
        with open(os.path.join(目, "qqhook.current"), encoding="utf-8") as f:
            段 = f.read().strip().split("\t")
    except OSError:
        return "", 0
    if len(段) < 3 or not 段[2].startswith("/"):
        return "", 0
    if 段[0].isdigit() and int(段[0]) != int(pid):
        return "", 0          # 上一份留下的，pid 已经换了
    # 标记留着是为了热启动；那份镜像真的被卸掉了（路径从 maps 里没了）就当没有
    try:
        with open("/proc/%d/maps" % int(pid), encoding="utf-8", errors="replace") as f:
            在映射里 = 段[2] in f.read()
    except OSError:
        在映射里 = False
    if not 在映射里:
        return "", 0
    try:
        世代 = int(段[1])
    except ValueError:
        世代 = 0
    return 段[2], 世代


def _现役或自带(pid):
    """要远程调载荷导出时，用哪一份 .so 算符号偏移：优先现役那份。"""
    路, _ = _现役载荷(pid)
    return 路 or SO


def _配置根(pid):
    try:
        环境 = open("/proc/%d/environ" % pid, "rb").read().split(b"\0")
    except OSError:
        return ""
    根 = ""
    家 = ""
    for 项 in 环境:
        if 项.startswith(b"XDG_CONFIG_HOME="):
            根 = 项.split(b"=", 1)[1].decode("utf-8", "replace")
        elif 项.startswith(b"HOME="):
            家 = 项.split(b"=", 1)[1].decode("utf-8", "replace")
    return 根 or os.path.join(家 or os.path.expanduser("~"), ".config")


def _打开着的账号目录(pid):
    """进程真正打开着的账号目录(fd 才代表现在在用，maps 会留旧路径)。"""
    计数 = {}
    try:
        for 名 in os.listdir("/proc/%d/fd" % pid):
            try:
                目标 = os.readlink("/proc/%d/fd/%s" % (pid, 名))
            except OSError:
                continue
            找 = re.search(r"nt_qq_[0-9a-f]{32}", 目标)
            if 找:
                计数[找.group(0)] = 计数.get(找.group(0), 0) + 1
    except OSError:
        pass
    if not 计数:
        return ""
    return max(计数.items(), key=lambda kv: kv[1])[0]


def 认账号(进程):
    """pid → (账号 dict 或 None)。名册 + 目录名对得上才算认出来。"""
    if not 进程["在使用目录"]:
        return None
    for 账号 in 账号清单(进程["配置根"]):
        if 账号["账号目录"] == 进程["在使用目录"]:
            return 账号
    return None


# ---------------------------------------------------------------- 账号配置
def 读平铺(路径):
    结果 = {}
    try:
        with open(路径, encoding="utf-8") as f:
            for 行 in f:
                行 = 行.split("#")[0].rstrip()
                if not 行.strip() or ":" not in 行 or len(行) - len(行.lstrip()):
                    continue
                k, v = 行.strip().split(":", 1)
                结果[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return 结果


def 写账号信息(目录, 值):
    顺序 = ["标签", "uin", "昵称", "账号目录", "端口", "运行时", "投递", "token"]
    行 = ["# 账号信息 | 自动维护：uin / 昵称 / 账号目录 / 运行时 由 注入.py 回写 ·"
          "人工维护：端口 / 投递 / token"]
    for k in 顺序:
        行.append("%s: %s" % (k, 值.get(k, "") or ""))
    for k, v in 值.items():
        if k not in 顺序:
            行.append("%s: %s" % (k, v))
    os.makedirs(目录, exist_ok=True)
    with open(os.path.join(目录, "账号信息.yaml"), "w", encoding="utf-8") as f:
        f.write("\n".join(行) + "\n")


def 写模板账号(目录, 平台, uin, 端口, 投递="off", token="", 昵称=""):
    """按 `<平台>/协议层/契约库/账号模板.yaml` 建一个号的文件。

    QQ 那份字段是写死在这儿的（就那八个）；别的平台不一样 ——
    哔哩哔哩多 cookie 和轮询、少运行时。所以模板归那个平台自己放，
    这里只负责把 {uin} {昵称} {端口} {投递} {token} 填进去。

    权限 600：文件里可能有登录态（cookie），谁能读它 = 谁能拿这个号说话。
    QQ 那侧对应的东西是 运行时/载荷，不在这里。
    """
    档 = 层路径.账号模板档(平台)
    if not 档:
        raise RuntimeError("%s 没有账号模板（应为 连接/%s/协议层/契约库/账号模板.yaml）"
                           % (平台, 平台))
    with open(档, encoding="utf-8") as f:
        文 = f.read()
    for 占, 值 in (("{uin}", uin), ("{昵称}", 昵称 or ""), ("{端口}", str(端口)),
                   ("{投递}", 投递 or "off"), ("{token}", token or "")):
        文 = 文.replace(占, str(值))
    os.makedirs(目录, exist_ok=True)
    路 = os.path.join(目录, "账号信息.yaml")
    with open(路, "w", encoding="utf-8") as f:
        f.write(文 if 文.endswith("\n") else 文 + "\n")
    try:
        os.chmod(路, 0o600)
    except OSError:
        pass
    return 路


def 账号项(uin, 平台="QQ"):
    目 = _账号目录(uin, 新建=True, 平台=平台)
    单 = os.path.join(目, "账号信息.yaml")
    return (目, 读平铺(单)) if os.path.isfile(单) else (目, {})


def 记账号(账号, 运行时):
    目, 值 = 账号项(账号["uin"])
    值 = dict(值)
    值.update({"标签": 值.get("标签") or 账号["uin"],
               "uin": 账号["uin"],
               "账号目录": 账号["账号目录"],
               "运行时": 运行时})
    if 账号.get("昵称"):
        值["昵称"] = 账号["昵称"]      # 昵称＝QQ 自己报的；"别称"那套人起的外号已经去掉
    值.setdefault("端口", "3001")
    值.setdefault("投递", "off")
    写账号信息(目, 值)
    return 目, 值


# ---------------------------------------------------------------- 动手
def 注入(pid, 运行时):
    # 入口只能被"第一个"镜像挂钩：已经注入过的进程里再注一份，新镜像序言校验不过、
    # 挂不上钩子，看起来"注入成功"其实跑的还是旧代码。宁可拒绝也不要骗自己。
    # 只挡「真正还在跑」的那一份：上一份已经停过（socket 没了）却因为文件被覆盖
    # dlclose 不掉、镜像还留着的，不该拦着新载荷 —— 入口序言已经还原，新镜像
    # （按内容哈希取名，路径不同）照样挂得上。2026-11-21 就是被这条挡在门外。
    try:
        with open("/proc/%d/maps" % int(pid), encoding="utf-8", errors="replace") as f:
            映射里有 = "qqhook" in f.read()
    except OSError:
        映射里有 = False
    if 映射里有 and _载荷在跑(int(pid)):
        raise RuntimeError("这个进程里已经有一份在跑的载荷 | 同一入口只能挂一次 | "
                           "要换新载荷先「卸载」再「注入」")
    if not os.path.isfile(INJECTOR):
        raise RuntimeError("注入器不存在 | %s | 由 Linux 发行版自带" % INJECTOR)
    if not os.path.isfile(SO):
        raise RuntimeError("载荷不存在 | %s | 由 Linux 发行版自带" % SO)
    os.makedirs(运行时, exist_ok=True)
    完成 = subprocess.run([INJECTOR, str(pid), SO, "--运行时", 运行时],
                          capture_output=True, text=True, timeout=60)
    输出 = ((完成.stdout or "") + (完成.stderr or "")).strip()
    if 完成.returncode != 0:
        raise RuntimeError("注入失败 | 退出码 %d\n%s" % (完成.returncode, 输出))
    return 输出


def 起协议(uin, 值):
    """把这个号的协议端拉起来（一个号一个端点：自己的端口 / token / 投递）。

    单元的选择交给 协议端单元()：主单元的 drop-in 里写死了某个号，别的号走 @实例，
    否则新人格下的号一注入就会把主单元那个号踢下线（2026-11-22 多号之前只有一号，看不出来）。
    """
    单元 = 协议端单元(uin)
    完成 = subprocess.run(["systemctl", "--user", "restart", 单元],
                          capture_output=True, text=True, timeout=90)
    if 完成.returncode == 0:
        return "协议端已起：%s（端口 %s）" % (单元, 值.get("端口") or "默认")
    return "协议端起不来 | %s | %s" % (单元, (完成.stderr or "").strip())


def 处理一个(进程):
    账号 = 认账号(进程)
    if not 账号:
        提示 = ("这个 QQ 还没登录 | 或者认不出是哪个号\n"
                "先把它登进去，再按一次注入。")
        if 进程["在使用目录"]:
            提示 = ("开了账号目录 %s，但 login.db 里没有对得上的号。\n"
                    "可能是 QQ 刚登录、名册还没落盘，等几秒再试。" % 进程["在使用目录"])
        return 提示
    运行时 = os.path.join(RUNTIME_BASE, "qqprobe-%s" % 账号["uin"])
    行 = ["账号 %s | %s | pid=%d" % (账号["uin"], 账号.get("昵称") or "无昵称", 进程["pid"])]

    if 进程["已注入"] and not 进程.get("载荷在跑", True):
        # 镜像还在、服务停了 → **先接上**，不注第二份。
        # 理由（照 SnowLuma 的 "reuse the loaded component" / SnowNative 的 "a load resumes it"）：
        # 暂存文件按内容取名，同一份内容再 dlopen 命中旧句柄，构造函数根本不跑 ——
        # 那样只会得到一句假的"注入成功"，通道还是没有。
        行.append("载荷停过但镜像还在 · 先热启动（不重新 dlopen）……")
        try:
            行.append(启动(进程["pid"]))
        except RuntimeError as e:
            # 热启动没成（镜像里是旧版载荷、或者不是我们在调的那一份）→ 换一份新镜像。
            # 这跟 SnowNative 的 "load injects a fresh copy" 是一个意思：
            # 能接上就接上，接不上才另起一份。
            行.append("热启动没成：%s" % e)
            行.append("改挂一份新镜像……")
            行.append(注入(进程["pid"], 运行时))
    elif 进程["已注入"]:
        行.append("载荷已经在跑 | 不重复注入（dlopen 同路径不会重跑构造函数）")
    else:
        行.append(注入(进程["pid"], 运行时))

    # 注入器说成功不等于载荷真起来了：槽位被另一份占着、序言对不上、
    # 或者 dx 里那份 .so 根本没跑构造函数，都可能在"成功"之后安静地什么都不发生。
    # 判据只认通道：socket 出来了才算活（跟控制台的「在跑」是同一个判据）。
    if not _载荷在跑(进程["pid"]):
        raise RuntimeError("注入没生效 | 通道没出现（槽位被另一份载荷占着？钩子序言不符？）\n" +
                           (_载荷日志尾巴(进程["pid"]) or "（载荷日志没内容）"))

    目, 值 = 记账号(账号, 运行时)
    if 值.get("端口"):
        行.append("接法：端口 %s · 投递 %s" % (值.get("端口"), 值.get("投递") or "off"))
    else:
        行.append("⚠ 这个号还没接过：账号页给它填端口/投递/token，或让机器人那边配端点")
    行.append("记进 %s" % os.path.join(目, "账号信息.yaml"))
    if 读控制台配置()["注入后起协议端"]:
        行.append(起协议(账号["uin"], 值))
    else:
        行.append("配置里关了「注入后起协议端」| 协议端你自己起：\n"
                  "systemctl --user start persona-bridge-qq@%s" % 账号["uin"])
    return "\n".join(行)


# ---------------------------------------------------------------- 控制台
def 控制台():
    进程们 = 主进程们()
    if not 进程们:
        _弹("没发现 QQ", "没找到映射了 wrapper.node 的进程。\n请先用 QQ 自己的图标打开并登录。")
        return 1
    行们 = []
    for 进程 in 进程们:
        账号 = 认账号(进程)
        行们.append([
            str(进程["pid"]),
            ("%s %s" % (账号["uin"], 账号.get("昵称") or "")).strip() if 账号 else "未登录 / 认不出",
            "已注入" if 进程["已注入"] else "未注入",
            进程["配置根"],
        ])
    命令 = ["zenity", "--list", "--title=QQ 控制台 | 选中要挂载荷的号 | 按「注入」",
            "--column=进程", "--column=账号", "--column=状态", "--column=配置根",
            "--width=760", "--height=260", "--print-column=1"]
    for 行 in 行们:
        命令 += 行
    完成 = subprocess.run(命令, capture_output=True, text=True)
    if 完成.returncode != 0 or not (完成.stdout or "").strip():
        return 0
    pid = int((完成.stdout or "").strip().split("|")[0])
    进程 = next((p for p in 进程们 if p["pid"] == pid), None)
    if not 进程:
        return 1
    try:
        结果 = 处理一个(进程)
    except Exception as e:  # noqa: BLE001
        结果 = "❌ %s: %s" % (type(e).__name__, e)
    _弹("注入结果", 结果)
    return 0


def _弹(标题, 正文):
    if subprocess.run(["which", "zenity"], capture_output=True).returncode == 0:
        subprocess.run(["zenity", "--info", "--title=%s" % 标题, "--text=%s" % 正文,
                        "--width=640", "--no-markup"], check=False)
    else:
        print("[%s]\n%s" % (标题, 正文))


def 卸载(pid):
    """全卸载。注入器会**等到镜像真的从 maps 里消失**才回话（最多等 5 秒），
    所以这里只有两种结论：镜像已释放 / 半卸载（钩子还原了、镜像放不掉）。
    两种都能接着注入 —— 区别只是"再挂一份新的"还是"这份还能热启动"。"""
    源 = _现役或自带(pid)
    完成 = subprocess.run([INJECTOR, "--全卸载", str(pid), 源],
                          capture_output=True, text=True, timeout=90)
    输出 = ((完成.stdout or "") + (完成.stderr or "")).strip()
    if 完成.returncode != 0:
        raise RuntimeError("卸载失败 | %d\n%s" % (完成.returncode, 输出))
    行 = [输出, "钩子已还原 | 通道已关 | 槽位已让出 | QQ 不受影响"]
    if _载荷在跑(pid):
        行.append("⚠ 通道还在：这份载荷可能没收干净，先别再注入，看日志")
    elif "半卸载" in 输出:
        行.append("镜像还映射着（半卸载）| 要复活走热启动（启动载荷）；"
                "想换新载荷得先改内容，否则 dlopen 会命中旧句柄")
    else:
        行.append("镜像已释放 | 下次注入是一份干净的新镜像")
    return "\n".join(行)


def 启动(pid):
    """热启动：镜像还在进程里，远程调 start 把服务重新拉起来。
    载荷会自己把世代 +1、把残留钩子先还原再重装（见 载荷层/入口.c start_service），
    所以停过之后可以再起 —— 这是 2026-11-22 才敢开的功能。"""
    源 = _现役或自带(pid)
    完成 = subprocess.run([INJECTOR, "--启动", str(pid), 源],
                          capture_output=True, text=True, timeout=60)
    输出 = ((完成.stdout or "") + (完成.stderr or "")).strip()
    if 完成.returncode != 0:
        raise RuntimeError("启动失败 | %d\n%s" % (完成.returncode, 输出))
    if not _载荷在跑(pid):
        raise RuntimeError("启动没生效 | 通道没出现（多半是槽位被另一份载荷占着）\n%s\n%s\n"
                           "如果日志里写着「这份载荷停止过 · 不再热启动」，"
                           "说明进程里是旧版载荷：换一份内容不同的新载荷再注入"
                           % (输出, _载荷日志尾巴(pid)))
    return 输出 + "\n载荷已复活 | 世代 +1 · 钩子整表重装 · 通道已开"


def 删账号配置(uin):
    """删一个号的配置，并把它**连带占用的东西收干净**：
    载荷(还挂着就卸掉)→ 协议端单元(不然端口还在听)→ 配置目录。

    以前只删目录，协议端进程还活着，那个端口就一直 LISTEN —— 删了跟没删一样。
    """
    import shutil
    目 = _账号目录(uin)
    if not os.path.isdir(目):
        raise RuntimeError("没有这个账号目录：%s" % 目)
    # 删号留痕：2026-11-23 07:0x 有个号目录凭空消失，事后零痕迹查不动。
    # 删账号配置是所有删号路径的唯一出口（控制台删号 / 删人格也会走到这），
    # 所以在这一行打就够了 —— journal 里搜「[删号]」就是全部删除记录。
    print("[删号] 删账号目录 %s（uin=%s）" % (目, uin), flush=True)
    值 = 读平铺(os.path.join(目, "账号信息.yaml"))
    行 = []

    # 1) 载荷还挂在这个号上就摘掉
    for 进程 in 主进程们():
        账号 = 认账号(进程)
        if 账号 and 账号["uin"] == uin and 进程.get("载荷在跑"):
            行.append(卸载(进程["pid"]))
            break

    # 2) 停协议端：QQ 的号投递是 http 时占的是主单元，其余是 @uin 实例；
    #    别的平台（哔哩哔哩）只有自己的 @实例 —— 以前这里一律拼 persona-bridge-qq，
    #    删一个 B 站号会把 QQ 的主协议端一起停掉。
    for 单元 in _该号单元们(uin, 值):
        完 = subprocess.run(["systemctl", "--user", "stop", 单元],
                            capture_output=True, text=True, timeout=60)
        if 完.returncode == 0:
            行.append("已停协议端 %s" % 单元)
        else:
            行.append("停 %s 失败：%s" % (单元, (完.stderr or "").strip()))

    # 3) 删目录
    shutil.rmtree(目)
    重写索引()
    行.append("已删 %s" % 目)

    # 4) 复核端口真放了
    端口 = str(值.get("端口") or "").strip()
    if 端口.isdigit():
        time.sleep(1)
        还占 = _端口占用("127.0.0.1", int(端口))
        行.append("端口 %s：%s" % (端口, "还在听(查一下是不是别的进程占着)"
                                   if 还占 else "已释放 ✅"))
    行.append("机器人那边的 机器/数据/ 一个字没动（人设、对话、记忆都在那儿）"
              " | 这个平台自己的登录态/本地数据也不归这里管")
    return "\n".join(行)

# ---------------------------------------------------------------- 清单
def 列清单():
    """只列**现在能注入**的：正在跑、并且已经登录(认得出是哪个号)的 QQ。

    名册(login.db)里有、但当前没登着的号**不列** —— 那种点不了、只会占地方。
    QQ 没开或者停在登录页 → 返回空表，界面上就老老实实显示"没有"。
    """
    表 = []
    暂停 = 暂停自动注入()          # 读一次就够，别每个号都去读文件
    for 进程 in 主进程们():
        账号 = 认账号(进程)
        if not 账号:
            continue                      # 还没登录 / 认不出，不算"能注入"
        白名单 = 自动注入白名单()
        表.append({
            "pid": 进程["pid"],
            "账号": 账号["uin"],
            "自动注入": str(账号["uin"]) in 白名单,
            # 手按过「卸载」的号：名单里还算它，但这一次 QQ 进程内自动注入要让路
            "自动注入暂停": (进程["pid"], str(账号["uin"])) in 暂停,
            # 配过没有：False＝索引里还没有这个号，控制台上会摆在「未配置」那一堆
            "配过": bool(层路径.账号目录(账号["uin"])),
            "昵称": 账号.get("昵称", ""),
            "已注入": bool(进程["已注入"]),
            "载荷在跑": bool(进程.get("载荷在跑")),
            "配置根": 进程["配置根"],
            "在跑": True,
        })
    return 表


def 空的原因():
    """没东西可注入时，说清是"没开 QQ"还是"开了没登录"，别让人猜。

    注：**配置过的号不算"能注入"** —— 这里说的是"有没有活着的 QQ 进程可以挂载荷"。
    索引里配了几个号照样会摆在账号页上（带端口/端点），只是状态是「没在跑」。
    """
    进程们 = 主进程们()
    配了 = [x["uin"] for x in 索引()]
    尾巴 = ("索引里已经配了 %d 个号（%s），把它们登进来就会自己出现。"
            % (len(配了), "、".join(配了[:5]) + ("…" if len(配了) > 5 else ""))) if 配了 else \
           "账号页「加一个号」里可以先填号（不登录也能配）。"
    if not 进程们:
        return "QQ 没在跑 | " + 尾巴
    没登 = [p for p in 进程们 if not p["在使用目录"]]
    if 没登:
        return ("QQ 在跑(pid %s)但还没登录 | %s"
                % ("、".join(str(p["pid"]) for p in 没登), 尾巴))
    return "QQ 在跑，但 login.db 里对不上是哪个号(刚登录的话等几秒再刷新)。"


def 自动注入白名单(配置=None):
    """自动注入只认这些号 · 控制台上是每个号后面的开关，不用人手输。

    空名单＝谁都不自动挂。为什么要按号：临时登自己的号用一下，不该被机器人接管。
    """
    原 = (配置 or 读控制台配置()).get("自动注入账号") or ""
    return [x for x in re.split(r"[,，\s]+", 原) if x.isdigit()]


# ---------------------------------------------------------------- 卸载 vs 自动注入
# 手按一下「卸载」是**人的意思**，不是"载荷坏了"。自动注入以前只认白名单，
# 于是卸载完 5 秒内又给你挂回去 —— 2026-11-22 报的就是这个"打架"。
# 现在卸载在这里留个记号，自动注入看见就绕开；记号按 (pid, uin) 记，
# 绑在**当前这个 QQ 进程**上：QQ 一重启 pid 就变，旧记号自然失效，新进程照挂。
# 手点「注入」/「启动载荷」＝ 你说这次要它，记号当场抹掉。
暂停档 = os.path.join(RUNTIME_BASE, "qqhook.手动卸载")
_暂停锁 = threading.Lock()
_暂停内存 = set()      # 运行时目录写不进去时（只读 / 权限不对）至少这一次还认


def _活着的pid():
    活 = set()
    try:
        for 名 in os.listdir("/proc"):
            if 名.isdigit():
                活.add(int(名))
    except OSError:
        pass
    return 活


def 暂停自动注入():
    """{(pid, uin)}：手按过卸载、且那个 QQ 进程还在的号。

    过期的（QQ 关过的 pid）读的时候顺手丢掉，不让旧记号拦住新进程。
    """
    出 = set(_暂停内存)
    try:
        with open(暂停档, encoding="utf-8", errors="replace") as f:
            行们 = f.read().splitlines()
    except OSError:
        行们 = []
    for 行 in 行们:
        块 = 行.split("\t")
        if len(块) < 2:
            continue
        pid, uin = 块[0].strip(), 块[1].strip()
        if pid.isdigit() and uin.isdigit():
            出.add((int(pid), uin))
    活 = _活着的pid()
    return {x for x in 出 if x[0] in 活}


def 记暂停自动(pid, uin, 暂停=True):
    """卸载后留记号；注入 / 启动载荷 / 点「恢复」时抹掉。返回抹完的整张表。

    pid 给 0 ＝ 这个号的记号全抹（删号、重新打开自动注入时用，别让旧编号拦住新进程）。
    """
    pid, uin = int(pid), str(uin or "").strip()
    if not uin.isdigit():
        raise RuntimeError("uin 不对：%r" % uin)
    with _暂停锁:
        表 = 暂停自动注入()
        if 暂停:
            表.add((pid, uin))
        else:
            表 = {x for x in 表 if x[1] != uin or (pid and x[0] != pid)}
        _暂停内存.clear()
        _暂停内存.update(表)
        try:
            os.makedirs(os.path.dirname(暂停档), exist_ok=True)
            with open(暂停档, "w", encoding="utf-8") as f:
                f.write("".join("%d\t%s\n" % (p, u) for p, u in sorted(表)))
        except OSError:
            pass                # 写不了就只留在内存里：这次进程内仍然算数
    return 表


def 设自动注入(uin, 开=True):
    """把某个号加进/移出自动注入名单 · 界面按检测到的号给开关，不用人手输号码。"""
    uin = str(uin)
    现 = 自动注入白名单()
    有 = uin in 现
    if 开 and not 有:
        现.append(uin)
    elif not 开 and 有:
        现.remove(uin)
    写控制台配置({"自动注入账号": " ".join(现)})
    if 开:
        try:
            记暂停自动(0, uin, False)   # 重新打开＝你说要它，别让上次的卸载记号继续拦
        except RuntimeError:
            pass
    return {"uin": uin, "现在自动注入": 开, "名单": 现}


# ---------------------------------------------------------------- 协议端自启（开机自启 systemd）
# 跟自动注入同款白名单：控制台配置 `自启协议端` 里有谁就 enable 谁的 systemd 实例（开机自启）。
# 真正的开机自启是 systemctl --user enable —— 配置只是「谁该被 enable」的名单，
# 开关动作（enable/disable）由 设协议端自启 落地到 systemd。
#
# 单元名复用 层路径.协议端单元（别另造），跟 起协议() 用的一致。
# 注意：QQ 是注入类 —— 它靠「控制台驱动的自动注入 → 注入后起协议端」就自启了，
# 不该再用这个 systemd 自启开关（systemd 拉起的 @实例 会跟自动注入 restart 的打架，
# 且 QQ 没被注入时 @实例会空转等）。这个开关是给**轮询类**（哔哩哔哩/抖音）用的：
# 它们不注入，靠 systemctl enable 开机自启、自启即工作。


def 自启协议端名单(配置=None):
    """自启协议端白名单（`平台:账号` 一组，空格分隔）→ [(平台, 账号), …]。"""
    原 = (配置 or 读控制台配置()).get("自启协议端") or ""
    出 = []
    for 项 in 原.split():
        if ":" in 项:
            平台, 账号 = 项.split(":", 1)
            if 平台.strip() and 账号.strip():
                出.append((平台.strip(), 账号.strip()))
    return 出


def 设协议端自启(平台, 账号, 开=True):
    """开/关某个协议端的开机自启 · 改配置 + 落地到 systemctl enable/disable。

    跟 设自动注入 一样：控制台上每个号后面一个「自启 开/关」开关，点它就调这里。
    开 = systemctl --user enable（进 default.target.wants，开机自启）+ 立即 start；
    关 = systemctl --user disable（退出自启）+ stop。返回落地结果。
    """
    平台 = str(平台).strip()
    账号 = str(账号).strip()
    单元 = 层路径.协议端单元(平台, 账号)
    if not 单元:
        raise ValueError("认不出的平台/账号：%s / %s" % (平台, 账号))
    # 1. 改配置白名单
    现 = 自启协议端名单()
    项 = (平台, 账号)
    有 = 项 in 现
    if 开 and not 有:
        现.append(项)
    elif not 开 and 有:
        现.remove(项)
    写控制台配置({"自启协议端": " ".join("%s:%s" % (p, a) for p, a in 现)})
    # 2. 落地到 systemd —— 只管「开机自启」(enable/disable)，**不带 --now**：
    #    --now 会顺手 start/stop 当前服务，点「关自启」会把正在跑的协议端也停掉
    #    （自启开关只该管下次开不开始，不该动现在跑不跑）。
    try:
        动 = "enable" if 开 else "disable"
        完 = subprocess.run(["systemctl", "--user", 动, 单元],
                            capture_output=True, text=True, timeout=20)
        码 = 完.returncode
        消息 = (完.stdout or "").strip() or (完.stderr or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        码, 消息 = -1, str(e)
    return {"平台": 平台, "账号": 账号, "单元": 单元, "现在自启": 开,
            "systemd退出码": 码, "消息": 消息, "名单": 现}


def 端口归属():
    """哪个号的哪个端点占着哪个端口 —— 光说"3000 在听"没法判断是谁的，容易以为删了还在。

    只报「平台 · uin」：连接层不管这号是谁的。
    """
    出 = {}
    for 平台, 号, _目 in 层路径.账号们():
        账号 = 读平铺(os.path.join(_目, "账号信息.yaml"))
        端口 = str(账号.get("端口") or "").strip()
        uin = str(账号.get("uin") or 号)
        if 端口.isdigit() and _端口占用("127.0.0.1", int(端口)):
            出[端口] = "%s · %s" % (平台, uin)
    return 出


def _该号单元们(uin, 值=None):
    """停这个号的协议端要动哪些 unit。

    QQ：投递是 http 的号可能占着主单元 persona-bridge-qq，另外还有自己的 @实例，
        所以两个都列出来（停一个不存在的实例，systemctl 会如实报失败，无害）。
    别的平台：一个号就是一个 @实例，没有「主单元」这一说。
    """
    if not isinstance(值, dict):
        值 = 账号项(uin)[1] or {}
    平台 = _值平台(值) or _账号平台(uin) or "QQ"
    if 平台 != "QQ":
        return [层路径.协议端单元(平台, uin)]
    单元们 = ["persona-bridge-qq@%s" % uin]
    if str(值.get("投递") or "").strip().lower().startswith("http"):
        单元们.insert(0, "persona-bridge-qq")
    return 单元们


def 停协议端(uin):
    _, 值 = 账号项(uin)
    if not 值:
        raise RuntimeError("账号 %s 没有配置目录" % uin)
    单元们 = _该号单元们(uin, 值)
    行 = []
    for 单元 in 单元们:
        完 = subprocess.run(["systemctl", "--user", "stop", 单元],
                            capture_output=True, text=True, timeout=60)
        行.append("已停 %s" % 单元 if 完.returncode == 0
                  else "停 %s 失败：%s" % (单元, (完.stderr or "").strip()))
    端口 = str(值.get("端口") or "").strip()
    if 端口.isdigit():
        time.sleep(1)
        行.append("端口 %s：%s" % (端口, "还在听 | 查一下是不是别的进程占着"
                                   if _端口占用("127.0.0.1", int(端口)) else "已释放"))
    return "\n".join(行)


def 协议端在听():
    """哪些端点口有人在听 —— 注入完顺手看一眼，省得再去 systemctl。

    口不再写死 3000/3001（那是 QQ 侧的历史值）：接上哔哩哔哩之后，
    顶栏只报 QQ 的口，看着就像 B 站那个号没起来。现在按「索引里真配了哪些号」扫，
    没配号的 QQ 也留出它那一段的头两个口（主单元 + 第二号），段起点在 层路径.端口段表。
    """
    起 = 层路径.起端口("QQ")
    端口们 = {起, 起 + 1}
    for 账号 in 全部账号配置().values():
        端口 = str(账号.get("端口") or "").strip()
        if 端口.isdigit():
            端口们.add(int(端口))
    出 = {}
    for 端口 in sorted(端口们):
        try:
            with socket.create_connection(("127.0.0.1", 端口), timeout=0.3):
                出[str(端口)] = True
        except OSError:
            出[str(端口)] = False
    return 出


# ---------------------------------------------------------------- 命令行交互
def 交互():
    """把能注入的号打出来，输个序号就注入 —— 跟 qq-native 一样：先看后按。"""
    表 = 列清单()
    if not 表:
        print(空的原因())
        return 1
    _打表(表)
    while True:
        try:
            原 = input("\n输入序号注入(q 退出)：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if 原.lower() in ("q", "quit", "exit", ""):
            return 0
        if not 原.isdigit() or not (1 <= int(原) <= len(表)):
            print("序号不对。")
            continue
        行 = 表[int(原) - 1]
        try:
            print(处理一个({"pid": 行["pid"], "已注入": 行["已注入"], "配置根": 行["配置根"],
                            "在使用目录": _目录名反查(行["账号"])}))
        except Exception as e:  # noqa: BLE001
            print("❌ %s: %s" % (type(e).__name__, e))
        return 0


def _目录名反查(uin):
    目, 值 = 账号项(uin)
    return 值.get("账号目录", "")


def _打表(表):
    print("%-4s %-9s %-24s %-8s %s" % ("#", "进程", "账号", "载荷", "配置根"))
    for i, 行 in enumerate(表, 1):
        账号 = ("%s %s" % (行["账号"], 行["昵称"])).strip() if 行["账号"] else "(未登录/认不出)"
        状态 = "已注入" if 行["已注入"] else "未注入"
        print("%-4d %-9s %-24s %-8s %s" % (i, 行["pid"] or "-", 账号, 状态, 行["配置根"]))


# ---------------------------------------------------------------- 网页
控制台目录 = 层路径.控制台根
控制台配置 = os.path.join(控制台目录, "控制台配置.yaml")


def 读控制台配置():
    """控制台自己的参数(地址/端口/自动开浏览器/注入后起不起协议端)。

    放在 控制台/控制台配置.yaml，人工维护；这里只给缺省值，读到什么用什么。
    """
    值 = 读平铺(控制台配置)
    出 = {
        "监听地址": 值.get("监听地址") or "127.0.0.1",
        "监听端口": int(str(值.get("监听端口") or "8000").strip() or 8000),
        "自动开浏览器": str(值.get("自动开浏览器", "是")).strip().lower()
                        in ("是", "1", "true", "yes", "on"),
        "注入后起协议端": str(值.get("注入后起协议端", "是")).strip().lower()
                          in ("是", "1", "true", "yes", "on"),
        "刷新间隔": max(0, int(str(值.get("刷新间隔") or "2").strip() or 2)),
        "自动注入账号": str(值.get("自动注入账号") or "").strip(),
        "自启协议端": str(值.get("自启协议端") or "").strip(),
        # 留空＝不校验。只有「监听地址不是本机」+「这儿写了东西」才对外面那条路要令牌
        # （判定在 连接/控制台/访问.py，控制台 服务.py 只负责问它）。
        "访问令牌": str(值.get("访问令牌") or "").strip(),
    }
    return 出


控制台配置键 = ["监听地址", "监听端口", "自动开浏览器", "注入后起协议端",
              "刷新间隔", "自动注入账号", "自启协议端",
              # 留空＝不校验。只有「监听地址不是本机」+「这儿写了东西」同时成立，
              # 外面那条路才要令牌；本机永远放行（见 连接/控制台/访问.py）。
              "访问令牌"]


def 写平铺文件(路径, 新值, 键序):
    """把改过的键写回一个平铺 yaml —— 逐行替换，注释和顺序都留着，不整份重写。"""
    原 = []
    try:
        with open(路径, encoding="utf-8") as f:
            原 = f.read().splitlines()
    except OSError:
        pass
    留 = set(键序)
    for i, 行 in enumerate(原):
        if ":" not in 行 or 行.lstrip().startswith("#"):
            continue
        k = 行.split(":", 1)[0].strip()
        if k in 新值:
            旧 = 行.split(":", 1)[1].strip()
            新 = str(新值[k])
            # 原来带引号的接着带（模板里 token 是 'xxx'，保存一次就掉引号的话，
            # 每次保存都在 diff 里多一行噪音，看着像改了什么）
            if len(旧) >= 2 and 旧[0] in "'\"" and 旧[-1] == 旧[0]:
                原[i] = "%s: %s%s%s" % (k, 旧[0], 新.replace(旧[0], 旧[0] * 2), 旧[0])
            else:
                原[i] = "%s: %s" % (k, 新)
            留.discard(k)
    缺 = [k for k in 键序 if k in 留 and k in 新值]
    缺 = [k for k in 缺 if k in 新值]
    全缺 = [k for k in 键序 if k not in {行.split(":", 1)[0].strip() for 行 in 原
                                        if ":" in 行 and not 行.lstrip().startswith("#")}
            and k in 新值]
    if 全缺:
        原.append("")
        原.append("# 以下由控制台补上(原来文件里没有这几项)")
        for k in 全缺:
            原.append("%s: %s" % (k, 新值[k]))
    with open(路径, "w", encoding="utf-8") as f:
        f.write("\n".join(原) + "\n")


def 写控制台配置(新值):
    """控制台自己的参数写回 控制台配置.yaml。"""
    写平铺文件(控制台配置, 新值, 控制台配置键)
    return 读控制台配置()


# ---------------------------------------------------------------- 段（缩进的那几行）
# 账号信息.yaml 里不是所有东西都在顶层：哔哩哔哩的登录态长成
#     cookie:
#       SESSDATA: '…'
#       bili_jct: '…'
# 所以读/写各要一对能进段里干活的函数，只认一层缩进（够用，别写成通用 yaml 解析器）。
def _读段(路径, 段名):
    """读一个缩进段：`段名:` 下面那几行 `子键: 值`。注释、顺序都不管，只要值。"""
    出 = {}
    在 = False
    try:
        with open(路径, encoding="utf-8") as f:
            行们 = f.read().splitlines()
    except OSError:
        return 出
    for 行 in 行们:
        干 = 行.split("#")[0].rstrip()
        if not 干.strip():
            continue
        if not (len(干) - len(干.lstrip())):
            在 = 干.strip().rstrip(":") == 段名      # 顶层行：是不是这个段的开头
            continue
        if 在 and ":" in 干:
            k, v = 干.strip().split(":", 1)
            出[k.strip()] = v.strip().strip("'\"")
    return 出


def _写段(路径, 段名, 新值):
    """把子键写回缩进段里 —— 只换那几行的值，段的注释和顺序原样留着。

    文件里根本没有这个段就补到末尾（两空格缩进，跟 契约/账号模板.yaml 一个形状）。
    """
    try:
        with open(路径, encoding="utf-8") as f:
            原 = f.read().splitlines()
    except OSError:
        return
    留 = dict(新值)
    段行 = None
    for i, 行 in enumerate(原):
        干 = 行.split("#")[0].rstrip()
        if not 干.strip():
            continue
        缩进 = len(干) - len(干.lstrip())
        if not 缩进:
            段行 = i if 干.strip().rstrip(":") == 段名 else None
            continue
        if 段行 is None or ":" not in 干:
            continue
        k = 干.strip().split(":", 1)[0].strip()
        if k in 留:
            原[i] = "%s%s: '%s'" % (" " * 缩进, k, str(留.pop(k)).replace("'", "''"))
    if 留:
        if 段行 is None:
            原.extend(["", "%s:" % 段名])
        for k, v in 留.items():
            原.append("  %s: '%s'" % (k, str(v).replace("'", "''")))
    with open(路径, "w", encoding="utf-8") as f:
        f.write("\n".join(原) + "\n")


def _值平台(值, 缺=""):
    """账号信息.yaml 里的「平台」字段。

    2026-11-23 之前这个字段叫「软件」——从旧备份恢复回来的账号文件还是那个写法，
    读的时候顺手兼容一下：一个称呼不该让整个号读不出来。写回时一律用新名字。
    """
    if not isinstance(值, dict):
        return 缺
    return str(值.get("平台") or 值.get("软件") or 缺).strip()


def _账号平台(uin):
    """这个号属于哪个平台 —— 按目录名反查（配置永远在目录里，索引只是副产物）。

    以前全按 QQ 办：读配置只认 QQ 那四个键，重启协议端也只认 persona-bridge-qq。
    接上哔哩哔哩之后这么干会去 restart 一个根本不存在的单元，
    所以平台得从账号目录本身读出来，别默认。
    """
    名 = str(uin or "").strip()
    for 软, 号, _目 in 层路径.账号们():
        if 号 == 名:
            return 软
    return "QQ"


def 账号配置键们(uin):
    """这个号的控制台可改项 —— 按它的平台取（QQ 四格，哔哩哔哩多 轮询秒/自动已读）。"""
    return 层路径.账号键们(_账号平台(uin))


def 账号配置路径(uin):
    return os.path.join(_账号目录(uin), "账号信息.yaml")


def 读账号配置(uin):
    """这个号的可改项，带只读的 uin / 平台 / 账号目录。

    键按平台取：QQ 是 端口/投递/token/运行时；哔哩哔哩多 轮询秒/自动已读，
    再加登录态 SESSDATA / bili_jct —— 那两个在 yaml 里嵌在 `cookie:` 段下
    （见 层路径.嵌入键表），这儿摊平回成同名的键，控制台一格一个框。
    **平台本身一定要回**：控制台拿它决定重启哪个单元、参数表单摆哪几格。
    """
    平台 = _账号平台(uin)
    路 = 账号配置路径(uin)
    值 = 读平铺(路)
    出 = {k: 值.get(k, "") for k in 层路径.账号键们(平台)}
    for 段, 键们 in 层路径.段键们(平台).items():
        段值 = _读段(路, 段)
        for k in 键们:
            出[k] = 段值.get(k, "")
    出["uin"] = 值.get("uin") or uin
    出["平台"] = _值平台(值) or 平台
    出["昵称"] = 值.get("昵称") or ""
    出["账号目录"] = 值.get("账号目录", "")
    出["存在"] = os.path.isfile(路)
    return 出


def 写账号配置(uin, 新值):
    """按平台写回该号的可改项。逐行替换 —— 注释、顺序、cookie 那段都原样留着。

    顶层的走 写平铺文件；嵌在段里的（哔哩哔哩的 SESSDATA / bili_jct）
    走 _写段，折回 `cookie:` 里面去 —— **不能写到顶层**，协议端只读那一段。
    """
    平台 = _账号平台(uin)
    键们 = 层路径.账号键们(平台)
    路 = 账号配置路径(uin)
    改 = {k: v for k, v in 新值.items() if k in 键们}
    if not os.path.isfile(路):
        raise RuntimeError("账号 %s 还没有 账号信息.yaml(先注入一次让它自己建)" % uin)
    顶层键 = [k for k in 键们 if not 层路径.键段(平台, k)]
    顶值 = {k: v for k, v in 改.items() if k in 顶层键}
    if 顶值:
        写平铺文件(路, 顶值, 顶层键)
    for 段, 段键 in 层路径.段键们(平台).items():
        段值 = {k: 改[k] for k in 段键 if k in 改}
        if 段值:
            _写段(路, 段, 段值)
    重写索引()          # 端口 / 投递 改了，索引里那张表也得跟着对
    return 读账号配置(uin)


def 全部账号配置():
    出 = {}
    for _软, 名, _目 in 层路径.账号们():
        出[名] = 读账号配置(名)
    return 出


# ---------------------------------------------------------------- 账号 / 索引
# 2026-11-24 用户定的形状：**连接层平铺** —— 一个号一个目录、各自转成一个 OneBot 端点
# （端口 + token + 投递），目录里不再有「人格」这一层。
# 谁是谁的号归机器人那边（机器/数据/<人格>/网络配置.yaml 的端点表），
# 协议端只管「这个号接在哪个口、token 是什么」—— 别的框架（AstrBot 之类）
# 照 uin + 端口 + token 配就能对上，不用知道这边有几号人。
#
# 索引文件：连接/账号索引.yaml 里夹一段自动生成的表（人读）；
# 同一个东西还有机器读的出口：注入.py 的 索引() → 控制台 GET /api/index。
索引档 = os.path.join(层路径.连接根, "账号索引.yaml")
_索引头 = "# >>> 自动生成：账号清单（控制台/注入.py 写，别手改这一段）"
_索引尾 = "# <<< 自动生成"


def 索引():
    """连接索引：平台 → uin → 怎么接。**只讲声明，不讲进程现状。**

    主键是 uin（跨框架唯一共同的东西）；端口/token 是接法。
    「这号是谁的」不在这张表里 —— 那是机器人的事。
    """
    出 = []
    for 软, 号, 目 in 层路径.账号们():
        值 = 读平铺(os.path.join(目, "账号信息.yaml"))
        端口 = str(值.get("端口") or "").strip()
        出.append({
            "平台": 软,
            "uin": str(值.get("uin") or 号),
            "目录名": 号,
            "昵称": 值.get("昵称") or "",
            "端口": 端口,
            "投递": 值.get("投递") or "",
            "token": 值.get("token") or "",
            "运行时": 值.get("运行时") or "",
            "目录": 目,
            # 别的框架直接抄这一段就能接（OneBot 11 HTTP，动作服务在 端口 上）
            "onebot": {"http": "http://127.0.0.1:%s/" % 端口 if 端口.isdigit() else "",
                       "token": 值.get("token") or "",
                       "投递": 值.get("投递") or "",
                       "服务单元": 协议端单元(值.get("uin") or 号, 平台=软)},
        })
    return 出


def 重写索引():
    """把 账号索引.yaml 里那一段「账号清单」按目录重写。人工说明留在外面，不动。"""
    段 = [_索引头, "# 平台 | uin | 端口 | 投递"]
    条们 = 索引()
    if not 条们:
        段.append("# （还没有账号）")
    for 条 in 条们:
        段.append("%s | %s | 端口 %s | 投递 %s"
                  % (条["平台"], 条["uin"], 条["端口"] or "-",
                     条["投递"] or "-"))
    段.append(_索引尾)
    原 = []
    try:
        with open(索引档, encoding="utf-8") as f:
            原 = f.read().splitlines()
    except OSError:
        pass
    if _索引头 in 原 and _索引尾 in 原:
        头 = 原.index(_索引头)
        尾 = 原.index(_索引尾)
        新 = 原[:头] + 段 + 原[尾 + 1:]
    else:
        新 = 原 + [""] + 段
    try:
        os.makedirs(os.path.dirname(索引档), exist_ok=True)
        with open(索引档, "w", encoding="utf-8") as f:
            f.write("\n".join(新) + "\n")
    except OSError:
        pass                      # 索引是给人看的副产物，写不了也不能耽误正事
    return 段


def _空闲端口(平台="QQ", 起=0):
    """给新号挑端口：先避开我们自己账号里已写的，再看本机真有没有人在听。

    口按平台分段（见 层路径.端口段表）：QQ 从 3000、哔哩哔哩从 4000 起，
    千位数一眼就知道是哪个平台的号。以前所有平台都从 3000 起，QQ 的第二个号
    就摸到 3002、正好骑在哔哩哔哩那格上，两个平台的号互相挤。
    起 > 0 时按调用方给的起点（手工指口用）。
    """
    起 = int(起 or 层路径.起端口(平台))
    用了 = set()
    for 值 in 全部账号配置().values():
        端口 = str(值.get("端口") or "").strip()
        if 端口.isdigit():
            用了.add(int(端口))
    for 端 in range(起, 起 + 层路径.段宽):
        if 端 not in 用了 and not _端口占用("127.0.0.1", 端):
            return str(端)
    raise RuntimeError("%d~%d 都占了 | 自己指定端口"
                       % (起, 起 + 层路径.段宽 - 1))


def 建账号(uin, 平台="QQ", 投递="off"):
    """登记一个号：数据/账号/<平台>/<uin>/账号信息.yaml（端口自动挑一个空的）。

    以前号只能"登录之后被认出来"；现在可以先登记 uin —— **索引先有号**，
    QQ 什么时候登进来都行，名下的号一律按 OneBot 端点摆着给别的框架接。
    不接收「人格」：连接层不认识人格，谁用这个号由机器人那边配。
    """
    uin = str(uin or "").strip()
    平台 = str(平台 or "QQ").strip() or "QQ"
    if not uin.isdigit():
        raise RuntimeError("账号 id 就是号本身，得是纯数字：%r" % uin)
    已 = 层路径.账号目录(uin)
    if 已:
        raise RuntimeError("这个号已经在 %s 了 | 一个号一份配置" % 已)
    目 = os.path.join(层路径.账号根, 平台, uin)
    if os.path.isdir(目):
        raise RuntimeError("目录已经在了：%s" % 目)
    端口 = _空闲端口(平台)
    token = secrets.token_urlsafe(24)
    if 层路径.账号模板档(平台):
        # 有模板的平台（哔哩哔哩）：照着它抄。**字段和注释都是那个平台自己的知识**
        # —— 多一段 cookie、多 轮询秒/自动已读、没有 运行时，这些不该在注入.py 里拼。
        写模板账号(目, 平台, uin, 端口, 投递, token)
    else:
        值 = {"标签": uin, "uin": uin, "昵称": "",
              "端口": 端口, "运行时": os.path.join(RUNTIME_BASE, "qqprobe-%s" % uin),
              "投递": 投递 or "off", "token": token}
        写账号信息(目, 值)
    重写索引()
    return {"平台": 平台, "uin": uin, "端口": 端口,
            "token": token, "目录": 目,
            "服务单元": 协议端单元(uin, 平台=平台)}


def 连接视图():
    """连接的全貌：**平台 → 账号**（平铺，没有人格那一层）。控制台的「平台账号」页要的就是这个。

    控制台是整个连接的东西，不是 QQ 的：将来接微信，这个结构里多一个平台就行，
    前端不用改。状态能拿到的就带上，拿不到的如实留空，别编。
    """
    出 = {}
    for 平台, 号, 目 in 层路径.账号们():
        # 走 读账号配置：它按这个号的平台给出「控制台那几格」。
        # 以前这里直接读平铺再只挑 端口/投递/token/运行时 —— 哔哩哔哩的
        # 轮询秒 / 自动已读 就进不了控制台，打开表单是空的，一保存还会被写成空串。
        值 = 读账号配置(号)
        条 = {
            "账号": 号,
            "平台": 平台,
            "昵称": 值.get("昵称") or "",
            "uin": 值.get("uin") or "",
            "端口": 值.get("端口") or "",
            "投递": 值.get("投递") or "",
            "token": 值.get("token") or "",
            "运行时": 值.get("运行时") or "",
            "目录": 目,
        }
        for k in 层路径.账号键们(平台):          # 各平台自己的那几格，原样带上
            条[k] = 值.get(k, "")
        出.setdefault(平台, []).append(条)
    return [{"平台": k, "账号": v} for k, v in sorted(出.items())]


def _前端入口():
    """控制台入口文件：Flutter Web 构建产物优先，没有就退回老的 HTML 控制台。

    客户端/ 是 flutter build web 的工程（产物在 客户端/build/web/）。
    老 前端库/index.html 仍保留作兜底 —— 构建目录空了也不至于白屏。
    """
    flutter = os.path.join(控制台目录, "客户端", "build", "web", "index.html")
    if os.path.isfile(flutter):
        return flutter
    return os.path.join(控制台目录, "前端库", "index.html")


def 构建号():
    """控制台的「版本」：取 index.html 的 mtime。

    浏览器会把这个页面缓存住，改了样式它还显示旧的 —— 之前就吃过这个亏：
    后台改完，前台看到的还是老页面，白白返工。现在页面里带着构建号，
    前端每 5 秒问一次 /api/build，对不上就自己刷新。
    """
    try:
        return str(int(os.path.getmtime(_前端入口())))
    except OSError:
        return "0"


def 页面():
    """控制台的 HTML 是文件，不塞在代码里 —— 改样式/文案不用动 Python。"""
    路径 = _前端入口()
    try:
        with open(路径, encoding="utf-8") as f:
            文 = f.read()
    except OSError:
        return "<h1>控制台入口不见了（客户端/build/web/index.html 和 前端/index.html 都没有）</h1>"
    # 把构建号塞进去，前端拿它跟自己手上的比（Flutter 页没有这个占位就原样发）
    return 文.replace("__构建__", 构建号())


def _端口占用(地址, 端口):
    try:
        with socket.create_connection((地址, 端口), timeout=0.4):
            return True
    except OSError:
        return False



def _读尾巴(路, 行数):
    """从文件尾部读最后 行数 行。文件可能很大，只 seek 到靠近末尾的位置。"""
    try:
        with open(路, "rb") as f:
            f.seek(0, 2)
            大小 = f.tell()
            块 = max(int(行数) * 220, 65536)
            f.seek(max(0, 大小 - 块))
            文 = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    行 = 文.splitlines()
    # 从中间切进去的第一行多半是半截，丢掉
    if 块 < 大小 and 行:
        行 = 行[1:]
    return 行[-int(行数):] if 行数 else 行


def _读服务(单元, 行数):
    import subprocess
    try:
        出 = subprocess.run(
            ["journalctl", "--user", "-u", 单元, "-n", str(int(行数)),
             "--no-pager", "--output=short-iso"],
            capture_output=True, text=True, timeout=15)
    except Exception:  # noqa: BLE001
        return []
    return [x for x in (出.stdout or "").splitlines() if x.strip()]


def _载荷日志路():
    候选 = glob.glob("/run/user/%d/qqprobe*/qqhook.log" % os.getuid())
    if not 候选:
        return ""
    return max(候选, key=os.path.getmtime)


def _账号参数(uin):
    """从 账号/<平台>/<uin>/账号信息.yaml 读端口和 token —— 控制台要用它去敲协议端。

    以前是拿子串去比「uin: 123」：账号文件里一旦带引号（按模板生成的就是 uin: '123'），
    就永远比不中，概览里那个号会回一句「找不到端口」——B 站那个号就是这么挂的。
    改成按目录名 + 字段比值：**别拿文本长得像不像当判据**。
    """
    uin = str(uin or "").strip()
    for _软, 号, 目 in 层路径.账号们():
        if str(号).strip() != uin:
            continue
        值 = 读平铺(os.path.join(目, "账号信息.yaml"))
        if str(值.get("uin") or 号).strip() != uin:
            continue
        try:
            端口 = int(值.get("端口") or 0)
        except ValueError:
            端口 = 0
        return {"端口": 端口, "token": 值.get("token") or ""}
    return None


def _调协议端(uin, action, 参数, 超时=60):
    """把控制台上的操作转给协议端。控制台只管界面，正经发包在协议端那边。"""
    import json as _json
    import urllib.request as _rq
    信 = _账号参数(uin)
    if not 信 or not 信["端口"]:
        return {"status": "failed", "retcode": 1404,
                "message": "找不到账号 %s 的端口（账号信息.yaml）" % uin}
    址 = "http://127.0.0.1:%d/%s" % (信["端口"], action)
    请求 = _rq.Request(
        址, data=_json.dumps(参数, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + 信["token"]})
    try:
        with _rq.urlopen(请求, timeout=超时) as r:
            return _json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "retcode": 1500, "message": "协议端没回话：%s" % e}


def _读消息(行数):
    """把 日志/事件流水.jsonl 摊成一行一条聊天记录。

    事件流水是协议端自己留的那份（投给机器人的事件都记一行），
    是给程序吃的（一行一坨 JSON），直接看看不下去；
    这里按「时间 [群/私聊 号] 谁: 内容」摊平，就成了一份能翻的聊天记录。
    """
    import json as _json
    # 自家流水，不再翻 机器/日志/events.jsonl（那是机器人自己的）
    路 = os.path.join(层路径.日志根, "事件流水.jsonl")
    行们 = _读尾巴(路, max(int(行数) * 3, 600))
    出 = []
    for 行 in 行们:
        try:
            条 = _json.loads(行)
        except Exception:  # noqa: BLE001
            continue
        类 = str(条.get("type") or "")
        if not 类.startswith("message"):
            continue
        体 = 条.get("body")
        if isinstance(体, str):
            try:
                体 = _json.loads(体)
            except Exception:  # noqa: BLE001
                体 = {}
        if not isinstance(体, dict):
            体 = {}
        谁 = 体.get("sender") or {}
        名 = 谁.get("card") or 谁.get("nickname") or str(条.get("uid") or "")
        号 = 体.get("group_id") or 体.get("user_id") or ""
        前 = "群" if 类.endswith("group") else "私聊"
        文 = str(体.get("raw_message") or "").replace("\n", " ")
        出.append("%s [%s %s] %s: %s"
                   % (str(条.get("ts") or "")[11:19], 前, 号, 名, 文))
    return 出[-int(行数):]


def _进程内存(pid):
    """这个进程实际占了多少物理内存「字节」。读不到就 None，不瞎猜。"""
    try:
        with open("/proc/%d/status" % int(pid), encoding="utf-8", errors="replace") as f:
            for 行 in f:
                if 行.startswith("VmRSS:"):
                    return int(行.split()[1]) * 1024
    except (OSError, ValueError, TypeError):
        return None
    return None


def _进程年龄(pid):
    """活了多久「秒」。从 /proc 的 starttime 算，比解析 systemctl 的时间戳稳。"""
    try:
        钟 = os.sysconf("SC_CLK_TCK")
        with open("/proc/%d/stat" % int(pid), encoding="utf-8", errors="replace") as f:
            段 = f.read().rsplit(")", 1)[1].split()
        起始 = float(段[19]) / 钟
        with open("/proc/uptime", encoding="utf-8") as f:
            开机 = float(f.read().split()[0])
        return max(0, int(开机 - 起始))
    except (OSError, ValueError, IndexError, TypeError):
        return None


def 本机概况():
    """内存总量/可用、负载、开机多久 —— 概览页顶上那排用。"""
    出 = {"内存总量": None, "内存可用": None, "负载": None, "开机": None}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for 行 in f:
                if 行.startswith("MemTotal:"):
                    出["内存总量"] = int(行.split()[1]) * 1024
                elif 行.startswith("MemAvailable:"):
                    出["内存可用"] = int(行.split()[1]) * 1024
                if 出["内存总量"] and 出["内存可用"]:
                    break
    except (OSError, ValueError):
        pass
    try:
        出["负载"] = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        pass
    try:
        with open("/proc/uptime", encoding="utf-8") as f:
            出["开机"] = int(float(f.read().split()[0]))
    except (OSError, ValueError):
        pass
    return 出


def 服务概况(单元们=("persona-bridge-qq", "persona-bridge-panel")):
    """三个服务各自的活性、pid、内存、活了多久、重启次数。"""
    出 = {}
    for 单元 in 单元们:
        条 = {"状态": "?", "子": "", "pid": None, "内存": None, "已活": None, "重启": None}
        try:
            完 = subprocess.run(
                ["systemctl", "--user", "show", 单元 + ".service", "--no-pager",
                 "-p", "ActiveState", "-p", "SubState", "-p", "ExecMainPID",
                 "-p", "NRestarts"],
                capture_output=True, text=True, timeout=10)
            值 = {}
            for 行 in (完.stdout or "").splitlines():
                if "=" in 行:
                    k, v = 行.split("=", 1)
                    值[k.strip()] = v.strip()
            条["状态"] = 值.get("ActiveState") or "?"
            条["子"] = 值.get("SubState") or ""
            try:
                条["pid"] = int(值.get("ExecMainPID") or 0) or None
            except ValueError:
                条["pid"] = None
            try:
                条["重启"] = int(值.get("NRestarts") or 0)
            except ValueError:
                条["重启"] = None
        except Exception as e:  # noqa: BLE001
            条["错"] = "%s: %s" % (type(e).__name__, e)
        if 条["pid"]:
            条["内存"] = _进程内存(条["pid"])
            条["已活"] = _进程年龄(条["pid"])
        出[单元] = 条
    return 出


def 概览():
    """概览页：谁在跑、跑了多久、吃了多少、还在不在收发。

    三路数据拼起来，各自都说自己那一摊：
      服务   systemctl 说进程活着没有；
      账号   协议端自己报的 get_status「收了多少包、多久没包进来」；
      QQ     /proc 说注入没有、载荷挂上没有。
    """
    服务 = 服务概况()
    账号们 = []
    for uin in sorted(全部账号配置()):
        配置 = 读账号配置(uin)
        应答 = _调协议端(uin, "get_status", {}, 超时=6)
        数据 = 应答.get("data") if isinstance(应答, dict) else None
        if not isinstance(数据, dict):
            数据 = {}
        计数 = 数据.get("计数") if isinstance(数据.get("计数"), dict) else {}
        最后 = 数据.get("最后收包") or 0
        账号们.append({
            "uin": uin, "昵称": 配置.get("昵称") or "",
            "平台": _账号平台(uin),
            "端口": 配置.get("端口"), "投递": 配置.get("投递"),
            "在线": 数据.get("online"), "消息源": 数据.get("消息源") or "",
            "日志级别": 数据.get("日志级别") or 日志控制.级别(uin),
            "已活": 数据.get("uptime"), "计数": 计数,
            "距上次收包": (int(time.time()) - int(最后)) if 最后 else None,
            "健康": 数据.get("健康"), "载荷pid": 数据.get("载荷pid") or 0,
            "回话": (应答.get("message") or "") if isinstance(应答, dict) else "协议端没回话",
        })
    QQ们 = []
    for 项 in 列清单():
        QQ们.append({
            "pid": 项["pid"], "uin": 项["账号"], "昵称": 项.get("昵称") or "",
            "已注入": bool(项.get("已注入")), "载荷在跑": bool(项.get("载荷在跑")),
            "内存": _进程内存(项["pid"]), "已活": _进程年龄(项["pid"]),
            "配置根": 项.get("配置根") or "",
        })
    return {"ok": True, "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
            "服务": 服务, "账号": 账号们, "QQ": QQ们, "本机": 本机概况()}


# ---------------------------------------------------------------- 容量（留样 / journal）
# 机器人那边的东西（bot.log、events.jsonl、备份、记忆、参数）**一概不在这里**：
# 那是「她」的，归机器人控制台（Bot/机器/控制台/）管。这里只说协议侧自己攒下来的：
#   · 逆向时落盘的包样本与运行时留样（QQ/实验层 与 /run/user 下的 cap-*.bin）
#   · journal 里协议端与控制台自己打的日志（systemd 的，只能 vacuum）

# ---------------------------------------------------------------- 容量（日志 / 备份 / 留样）
# 这里**只清机器人不归它清的东西**：
#   · bot.log 与 events.jsonl 归机器人自己 —— 夜间维护里那句「日志清理」按
#     记忆.一级天数（现在 20 天）逐行判断日期，规矩是它定的；
#   · 备份 归夜间维护的「只保留最近 keep 份」，但只在它自己备份时才顺带清，
#     所以历史堆下来的 1.4G 没人收拾；
#   · journal 归 systemd，一直没人 vacuum。
# 控制台不去写第二份「清 bot.log」的实现，只把该收拾的收拾了，剩下如实标出来。


def _占盘(st):
    """一个文件实际占多少盘：按块算，不是按内容长度。

    873 个小包样本内容才 960KB，占盘 4.1MB —— 控制台要说「清它能省多少盘」，
    就得说块；说内容长度只会让人白高兴。
    """
    return (getattr(st, "st_blocks", 0) or 0) * 512 or st.st_size


def _量的(路):
    """(文件数, 占盘字节)。目录递归，文件直接算。"""
    try:
        st = os.lstat(路)
    except OSError:
        return 0, 0
    if not os.path.isdir(路) or os.path.islink(路):
        return 1, _占盘(st)
    n = b = 0
    for 根, _目们, 文件们 in os.walk(路):
        for f in 文件们:
            路2 = os.path.join(根, f)
            try:
                if os.path.islink(路2):
                    continue        # 链接本身不占盘，指过去的那份另有主人
                n += 1
                b += _占盘(os.lstat(路2))
            except OSError:
                pass
    return n, b


def _journal用量():
    try:
        完 = subprocess.run(["journalctl", "--user", "--disk-usage"],
                            capture_output=True, text=True, timeout=10)
        文 = (完.stdout or "").strip()
        m = re.search(r"take up ([\d.]+)([KMG]?)", 文)
        if not m:
            return None
        n = float(m.group(1))
        return int(n * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2) or ""])
    except Exception:  # noqa: BLE001
        return None


def 容量页():
    """日志与容量：**协议侧自己攒的**那些，谁在吃盘、清一次能省多少。

    bot.log、events.jsonl、备份、记忆、媒体全是机器人自己的，一律不算：
    那几个数归机器人控制台（Bot/机器/控制台/）说，控制台不替它报账。
    """
    项 = []

    def 加(名, 路, 说明, 能清, 备注=""):
        n, b = _量的(路)
        项.append({"名": 名, "路": 路, "文件数": n, "大小": b,
                   "说明": 说明, "能清": 能清, "备注": 备注})

    加("包样本", os.path.join(ROOT, "实验", "包样本"), "逆向时留下的原包", True)
    运 = "/run/user/%d" % os.getuid()
    样们 = glob.glob(os.path.join(运, "qqprobe*", "cap-*.bin"))
    样大 = 0
    for 图 in 样们:
        try:
            样大 += os.path.getsize(图)
        except OSError:
            pass
    项.append({"名": "运行时留样", "路": 运, "文件数": len(样们), "大小": 样大,
               "说明": "抓包落盘的 cap-*.bin", "能清": True, "备注": "在 tmpfs 里，重启就没了"})
    j = _journal用量()
    项.append({"名": "journal", "路": "", "文件数": 0, "大小": j or 0,
               "说明": "协议端与控制台打到 journal 的日志", "能清": j is not None,
               "备注": "systemd 的，只能 vacuum"})
    return {"ok": True, "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
            "项": 项, "合计": sum(x["大小"] for x in 项)}


def 清样本(天=7):
    """包样本 + 运行时 cap：比 N 天还老的删掉。"""
    天 = float(天 or 7)
    限 = time.time() - 天 * 86400
    目标 = glob.glob(os.path.join(ROOT, "实验", "包样本", "*.bin"))
    目标 += glob.glob(os.path.join("/run/user/%d" % os.getuid(), "qqprobe*", "cap-*.bin"))
    删 = 0
    省 = 0
    for 路 in 目标:
        try:
            if os.path.getmtime(路) >= 限:
                continue
            大 = os.path.getsize(路)
            os.unlink(路)
            删 += 1
            省 += 大
        except OSError:
            pass
    if not 删:
        return "%s 内没有要清的样本" % _人读天数(天)
    return "删了 %d 个样本，省 %s" % (删, _人读(省))


def 清journal(天=7):
    """journalctl --user --vacuum-time=<天>d。"""
    天 = max(1, int(float(天 or 7)))
    前 = _journal用量()
    try:
        完 = subprocess.run(["journalctl", "--user", "--vacuum-time=%dd" % 天],
                            capture_output=True, text=True, timeout=120)
    except Exception as e:  # noqa: BLE001
        return "vacuum 失败：%s" % e
    后 = _journal用量()
    文 = ((完.stdout or "") + (完.stderr or "")).strip().splitlines()
    return "journal 留 %d 天：%s → %s%s" % (
        天, _人读(前 or 0), _人读(后 or 0),
        ("\n" + "\n".join(文[-2:])) if 文 else "")


def _人读(字节):
    if not 字节:
        return "0 B"
    if 字节 < 1024:
        return "%d B" % 字节
    for 单位 in ("KB", "MB", "GB"):
        字节 /= 1024.0
        if 字节 < 1024:
            return "%.1f %s" % (字节, 单位)
    return "%.1f TB" % (字节 / 1024.0)


def _人读天数(天):
    return ("%d 天" % 天) if float(天).is_integer() else ("%s 天" % 天)


def 清一格(动作, 参):
    动作 = str(动作 or "")
    天 = 参.get("天") or 7
    if 动作 in ("样本", "samples"):
        return 清样本(天)
    if 动作 in ("journal", "日志"):
        return 清journal(天)
    raise RuntimeError("不认识的清理动作：%s" % 动作)


def 协议端单元(uin, 值=None, 平台="QQ"):
    """这个号该由哪个 unit 管 —— 有了人格/多号之后，不能再一律用主单元。

    判据只有一条：**主单元现在跑的是哪个号**。
      · 是它 → 继续用 persona-bridge-qq（现役那个号不动，别把人家踢下线）
      · 不是 → persona-bridge-qq@<uin> 实例（端口/token/投递/运行时全在它自己的
        账号信息.yaml 里，各号互不相干；投递是 http 也照样能投，@实例自己会读）

    「主单元跑的是哪个号」怎么看：**协议端是 Rust 之后，账号是用环境变量传的**
    （`Environment=QQ_ACCOUNT=<uin>`，ExecStart 里不再有 `--账号 X`）。
    以前拿 `--账号 X in ExecStart` 当判据 —— Rust 版 ExecStart 是裸的 qq-protocol，
    永远比不中，于是**每个号都被误判成 @实例**，而 @实例是旧 Python 版的死单元、没日志，
    表现就是「控制台协议端日志一片空白」。改成读主单元的 QQ_ACCOUNT；
    万一还跑着旧 Python 版（ExecStart 带 `--账号`），仍走老判据兜底。
    """
    uin = str(uin or "").strip()
    # 账号配置里写了平台就用它 —— 一多半调用方是「有值就顺手传进来」(协议端单元(uin, 值))，
    # 不传 平台 就等于默认 QQ：B 站的号会被算成 persona-bridge-qq@<uin>（一个不存在的单元）
    if isinstance(值, dict):
        平台 = _值平台(值) or str(平台 or "QQ").strip() or "QQ"
    # 不是 QQ 的平台：单元名在 层路径.协议端单元模板 里查，QQ 那套"主单元"的判断与它无关
    # （哔哩哔哩没有注入、没有主单元，一个号就是一个 @实例）
    if str(平台 or "QQ").strip() != "QQ":
        return 层路径.协议端单元(平台, uin) or ""
    if not uin:
        return "persona-bridge-qq"
    # 主单元跑的是哪个号：Rust 版看 Environment 里的 QQ_ACCOUNT，旧 Python 版看 ExecStart 的 --账号。
    完 = subprocess.run(["systemctl", "--user", "show", "persona-bridge-qq",
                         "-p", "Environment", "-p", "ExecStart", "--value"],
                        capture_output=True, text=True)
    文本 = (完.stdout or "") + (完.stderr or "")
    # 1) Rust 版：Environment=QQ_ACCOUNT=<uin>
    _主 = re.search(r"\bQQ_ACCOUNT=([0-9]+)", 文本)
    if _主 and _主.group(1) == uin:
        return "persona-bridge-qq"
    # 2) 旧 Python 版兜底：ExecStart 里 `--账号 <uin>`
    if ("--账号 %s" % uin) in 文本:
        return "persona-bridge-qq"
    return "persona-bridge-qq@%s" % uin


def _单元快照(单元们):
    """一次问清几个 unit 的状态，别一个 unit 起一个 systemctl。"""
    出 = {}
    for 单元 in 单元们:
        条 = {"状态": "?", "子": "", "pid": None, "重启": 0}
        try:
            完 = subprocess.run(
                ["systemctl", "--user", "show", 单元 + ("" if "@" in 单元 or "." in 单元 else ".service"),
                 "--no-pager", "-p", "ActiveState", "-p", "SubState",
                 "-p", "ExecMainPID", "-p", "NRestarts"],
                capture_output=True, text=True, timeout=10)
            for 行 in (完.stdout or "").splitlines():
                if "=" not in 行:
                    continue
                k, v = 行.split("=", 1)
                条[{"ActiveState": "状态", "SubState": "子", "ExecMainPID": "pid",
                     "NRestarts": "重启"}.get(k.strip(), k.strip())] = v.strip()
            try:
                条["pid"] = int(条["pid"] or 0) or None
            except (TypeError, ValueError):
                条["pid"] = None
            try:
                条["重启"] = int(条["重启"] or 0)
            except (TypeError, ValueError):
                条["重启"] = 0
        except Exception as e:  # noqa: BLE001
            条["错"] = "%s: %s" % (type(e).__name__, e)
        出[单元] = 条
    return 出


def 进程页():
    """进程页：QQ 那边谁在跑、挂了没有；协议端那边谁在听、该不该重启。

    跟「概览」的分工：概览只回答「整体健康吗」，这里回答「哪一条要动手」。
    """
    QQ = []
    for 进程 in 主进程们():
        账号 = 认账号(进程) or {}
        uin = str(账号.get("uin") or "")
        值 = (账号项(uin)[1] or {}) if uin else {}
        运 = 值.get("运行时") or ""
        if not 运 and uin:
            候选 = glob.glob(os.path.join(RUNTIME_BASE, "qqprobe-%s" % uin))
            运 = 候选[0] if 候选 else ""
        留样数 = 0
        留样大小 = 0
        socket有 = False
        if 运 and os.path.isdir(运):
            图们 = glob.glob(os.path.join(运, "cap-*.bin"))
            留样数 = len(图们)
            for 图 in 图们:
                try:
                    留样大小 += os.path.getsize(图)
                except OSError:
                    pass
            socket有 = bool(glob.glob(os.path.join(运, "mojo.%d.*.sock" % 进程["pid"])))
        QQ.append({
            "pid": 进程["pid"], "uin": uin,
            "昵称": (账号.get("昵称") or ""),
            "配置根": 进程.get("配置根") or "",
            "账号目录": 进程.get("在使用目录") or "",
            "已注入": bool(进程.get("已注入")),
            "载荷在跑": bool(进程.get("载荷在跑")),
            "socket": socket有,
            "运行时": 运, "留样数": 留样数, "留样大小": 留样大小,
            "内存": _进程内存(进程["pid"]), "已活": _进程年龄(进程["pid"]),
        })

    账号们 = []
    单元表 = {}
    for uin in sorted(全部账号配置()):
        值 = 读账号配置(uin)
        单元 = 协议端单元(uin, 值)
        单元表[单元] = True
        端口 = str(值.get("端口") or "")
        账号们.append({
            "uin": uin, "端口": 端口, "单元": 单元,
            # 平台也带上：前端要按它决定这一行说什么（QQ 的号才有「QQ 进程」那一段，
            # B 站的号只有协议端，摆"QQ 没在跑"会让人以为它挂了）
            "平台": _值平台(值) or _账号平台(uin),
            "投递": 值.get("投递") or "", "昵称": 值.get("昵称") or "",
            "级别": 日志控制.级别(uin),
            "运行时": 值.get("运行时") or "",
            "在听": bool(端口.isdigit() and _端口占用("127.0.0.1", int(端口))),
        })
    快照 = _单元快照(sorted(单元表))
    for 条 in 账号们:
        快 = 快照.get(条["单元"]) or {}
        条["状态"] = 快.get("状态") or "?"
        条["子"] = 快.get("子") or ""
        条["pid"] = 快.get("pid")
        条["重启"] = 快.get("重启") or 0
        条["内存"] = _进程内存(快["pid"]) if 快.get("pid") else None
        条["已活"] = _进程年龄(快["pid"]) if 快.get("pid") else None
    return {"ok": True, "时间": time.strftime("%Y-%m-%d %H:%M:%S"), "QQ": QQ,
            "协议端": 账号们, "残留socket": _残留socket(),
            "自启名单": [list(x) for x in 自启协议端名单()]}


def _残留socket():
    """运行时目录里那些「pid 已经不在了」的 mojo socket。

    QQ 每重启一次就留一对，协议端虽然会挑对的那个用，但文件一直堆着，
    堆到几百个之后 `ls` 都看不清。这里只数不删 —— 删不删由人点。
    """
    出 = []
    for 路 in glob.glob(os.path.join(RUNTIME_BASE, "qqprobe-*", "mojo.*.sock")):
        名 = os.path.basename(路)
        段 = 名.split(".")
        if len(段) < 3 or not 段[1].isdigit():
            continue
        if os.path.isdir("/proc/%s" % 段[1]):
            continue
        出.append(路)
    return 出


def 清残留socket():
    删 = 0
    for 路 in _残留socket():
        try:
            os.unlink(路)
            删 += 1
        except OSError:
            pass
    return 删


def _pid运行时(pid):
    """这个 QQ 进程的载荷该挂到哪个运行时目录：认得出号就按号，认不出按 pid。"""
    号 = int(pid)
    for 进程 in 主进程们():
        if 进程["pid"] != 号:
            continue
        账号 = 认账号(进程) or {}
        uin = str(账号.get("uin") or "")
        if uin:
            值 = 账号项(uin)[1] or {}
            return 值.get("运行时") or os.path.join(RUNTIME_BASE, "qqprobe-%s" % uin)
    return os.path.join(RUNTIME_BASE, "qqprobe-%d" % 号)


# 只有连接自己的两个：协议端 + 控制台。
# 机器人（persona-machine）不在这里 —— 它不是连接的东西，起停都在它自己的控制台上。
服务白名单 = {"protocol": "persona-bridge-qq", "协议端": "persona-bridge-qq",
              "panel": "persona-bridge-panel", "控制台": "persona-bridge-panel"}


def 服务动作(名, 动作):
    """启停/重启一个**白名单里的**服务。只认这两个，不让控制台成为万能 systemctl。"""
    单元 = 服务白名单.get(str(名 or ""))
    if not 单元:
        raise RuntimeError("不认这个服务：%s「只有 protocol / panel」" % 名)
    英 = {"启动": "start", "停止": "stop", "重启": "restart"}.get(str(动作 or ""),
                                                              str(动作 or ""))
    if 英 not in ("start", "stop", "restart"):
        raise RuntimeError("不认这个动作：%s" % 动作)
    try:
        完 = subprocess.run(["systemctl", "--user", 英, 单元],
                            capture_output=True, text=True, timeout=120)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError("%s %s 没跑起来：%s" % (英, 单元, e))
    if 完.returncode != 0:
        raise RuntimeError("%s %s 失败：%s" % (英, 单元, (完.stderr or "").strip()))
    中文 = {"start": "启动", "stop": "停止", "restart": "重启"}[英]
    if 单元 == "persona-bridge-panel" and 英 in ("stop", "restart"):
        return "已%s %s「这个页面会断一下，几秒后自己回来」" % (中文, 单元)
    快 = _单元快照([单元]).get(单元) or {}
    return "已%s %s | %s | 进程 %s「刚起来内存还小是正常的，它在重新加载」" % (
        中文, 单元, 快.get("状态") or "?", 快.get("pid") or "无")


def 进程动作(动作, 参):
    """进程页那几个按钮：全是「让 systemd 动」或「让载荷动」，自己不造轮子。"""
    动作 = str(动作 or "")
    uin = str(参.get("uin") or "")
    pid = str(参.get("pid") or "")
    if 参.get("服务"):
        return 服务动作(参.get("服务"), 动作)
    if 动作 in ("启动", "停止", "重启", "start", "stop", "restart"):
        英 = {"启动": "start", "停止": "stop", "重启": "restart"}.get(动作, 动作)
        if 英 == "stop":
            return 停协议端(uin)
        值 = 账号项(uin)[1] or {}
        # 单元按这个号自己的平台算：以前一律 persona-bridge-qq@<uin>，
        # B 站那个号按下去只会 systemctl 一个不存在的单元，然后报"启动失败"
        单元 = 协议端单元(uin, 值) or 协议端单元(uin)
        完 = subprocess.run(["systemctl", "--user", 英, 单元],
                            capture_output=True, text=True, timeout=90)
        if 完.returncode != 0:
            return "%s %s 失败：%s" % (英, 单元, (完.stderr or "").strip())
        端口 = str(值.get("端口") or "")
        if 英 in ("start", "restart") and 端口.isdigit():
            时间 = time.time()
            while time.time() - 时间 < 8:
                if _端口占用("127.0.0.1", int(端口)):
                    return "已%s %s | 端口 %s 在听" % ({"start": "启动", "restart": "重启"}[英],
                                              单元, 端口)
                time.sleep(0.3)
            return "已%s %s | 但端口 %s 还没起来「看日志」" % (
                {"start": "启动", "restart": "重启"}[英], 单元, 端口)
        return "已%s %s" % ({"start": "启动", "restart": "重启"}[英], 单元)
    if 动作 in ("注入", "inject") and pid.isdigit():
        return 注入(int(pid), _pid运行时(pid))
    if 动作 in ("卸载", "unload") and pid.isdigit():
        return 卸载(int(pid))
    if 动作 in ("载荷启动", "start-payload") and pid.isdigit():
        return 启动(int(pid))
    if 动作 in ("清残留", "clean-sockets"):
        return "清掉 %d 个残留 socket" % 清残留socket()
    raise RuntimeError("不认识的动作：%s" % 动作)


def 级别状态():
    """控制台「日志」页那一排档位按钮要的东西：每个号现在几档 + 可选哪些档。"""
    return {"级别们": list(日志控制.全部级别),
            "说明": dict(日志控制.说明),
            "默认": 日志控制.默认,
            "账号": 日志控制.概览()}


def 设级别(uin, 名):
    """改档位。uin 给「全部」就是所有号一起改 —— 多个号时省得一个个点。"""
    号们 = [uin]
    if str(uin) in ("全部", "all", "*", ""):
        号们 = sorted(日志控制.概览()) or []
        是全部 = True
    else:
        是全部 = False
    if not 号们:
        raise ValueError("没有账号目录，改不了级别「先注入一次，账号目录才会建出来」")
    结果 = {}
    for 号 in 号们:
        结果[号] = 日志控制.写(号, 名)
    return {"全部": 是全部, "账号": 结果}


def 追踪报告(uin="", 行数=3000):
    """一整份现场，扽下来就能贴给别人看的那种。

    为什么要「导出」而不是在页面里翻：日志页一次只看一路、只留几百行，
    真出问题时往往是「协议端说发包了、服务端没反应」，得把收发包、钩子、
    账号配置、留样清单摆在一起才看得出断在哪一环。
    """
    行数 = max(1, int(行数 or 3000))
    号 = str(uin or "")
    if not 号.isdigit():
        候选 = sorted(日志控制.概览())
        号 = 候选[0] if 候选 else ""
    时 = time.strftime("%Y-%m-%d %H:%M:%S")
    出 = []
    出.append("# 追踪导出 | %s | 账号 %s | 级别 %s"
             % (时, 号 or "无", 日志控制.级别(号) if 号 else "—"))
    出.append("# 「协议端到底在跟 QQ 说什么」的一整份现场：服务状态、账号配置、"
             "收发包、钩子、聊天记录、留样清单。")
    出.append("# 想抓全包体就把级别切到「追踪」再跑一会儿 —— 只有那一档才打完整 hex。")
    出.append("")

    def 段(标题, 内容):
        出.append("## %s" % 标题)
        if isinstance(内容, str):
            内容 = 内容.splitlines()
        if not 内容:
            出.append("「空」")
        else:
            出.extend(内容)
        出.append("")

    状 = []
    for 单元 in ("persona-bridge-qq.service", "persona-bridge-panel.service"):
        try:
            完 = subprocess.run(
                ["systemctl", "--user", "show", 单元, "--no-pager",
                 "-p", "ActiveState", "-p", "SubState", "-p", "ExecMainPID",
                 "-p", "ExecMainStartTimestamp", "-p", "NRestarts",
                 "-p", "MemoryCurrent"],
                capture_output=True, text=True, timeout=10)
            状.append("· " + 单元)
            状.extend("    " + x for x in (完.stdout or "").strip().splitlines())
        except Exception as e:  # noqa: BLE001
            状.append("· %s 查不出来：%s" % (单元, e))
    段("服务", 状)

    if 号:
        路 = os.path.join(_账号目录(号), "账号信息.yaml")
        try:
            段("账号信息", open(路, encoding="utf-8").read().splitlines())
        except OSError as e:
            段("账号信息", ["读不出来：%s" % e])

    段("日志级别", ["%s: %s" % (k, v) for k, v in 日志控制.概览().items()])

    for 名, 函数 in (("收发包", lambda: _读服务("persona-bridge-qq.service", 行数)),
                     ("钩子", lambda: _读尾巴(_载荷日志路(), 行数)),
                     ("控制台", lambda: _读服务("persona-bridge-panel.service", 行数))):
        try:
            段(名, 函数())
        except Exception as e:  # noqa: BLE001
            段(名, ["读不出来：%s" % e])

    try:
        段("聊天记录", _读消息(行数))
    except Exception as e:  # noqa: BLE001
        段("聊天记录", ["读不出来：%s" % e])

    for 名, 目录, 规矩 in (("运行时留样", "/run/user/%d" % os.getuid(),
                        "qqprobe*/cap-*.bin"),
                       ("实验包样本", os.path.join(ROOT, "实验", "包样本"), "*.bin")):
        条们 = []
        for 图 in sorted(glob.glob(os.path.join(目录, 规矩))):
            try:
                st = os.stat(图)
            except OSError:
                continue
            条们.append("%-46s %9d B  %s" % (os.path.basename(图), st.st_size,
                                             time.strftime("%m-%d %H:%M:%S",
                                                           time.localtime(st.st_mtime))))
        段("%s | %s | 打包导出才带内容" % (名, 目录), 条们)
    return "\n".join(出) + "\n"


def 追踪打包(报告, 名):
    """报告 + 留样内容一起打成 tar.gz。留样是真包体，光看清单对不上就白导。"""
    import io
    import tarfile
    缓 = io.BytesIO()
    with tarfile.open(fileobj=缓, mode="w:gz") as 包:
        原 = 报告.encode("utf-8")
        信 = tarfile.TarInfo("%s.txt" % 名)
        信.size = len(原)
        信.mtime = int(time.time())
        包.addfile(信, io.BytesIO(原))
        for 目录, 规矩 in (("/run/user/%d" % os.getuid(), "qqprobe*/cap-*.bin"),
                           (os.path.join(ROOT, "实验", "包样本"), "*.bin")):
            for 图 in sorted(glob.glob(os.path.join(目录, 规矩), recursive=True)):
                try:
                    包.add(图, arcname="留样/" + os.path.basename(图))
                except OSError:
                    continue
    return 缓.getvalue()


def 日志源表():
    """控制台能看的几路日志。键就是前端下拉里的名字。"""
    # **只放协议侧的日志**：这里看的是"协议端在跟 QQ 说什么"，
    # 不是机器人自己的业务流水 —— 那种进 日志/bot.log，不往这个控制台上混。
    return {
        # 聊天记录：收发的消息本身，摊成「时间 [群/私聊 号] 谁: 内容」。
        # 参照物日志页里能直接看到收发内容，我们这边对应物就是 events.jsonl。
        "聊天记录": lambda n: _读消息(n),
        "收发包": lambda n: _读服务("persona-bridge-qq.service", n),
        "钩子": lambda n: _读尾巴(_载荷日志路(), n),
        "控制台": lambda n: _读服务("persona-bridge-panel.service", n),
    }


def 网页(端口=0, 地址="", 开浏览器=True):
    """控制台已经独立到 连接/控制台/服务.py（它是整个连接的，不是 QQ 的）。

    这里只做转交，让老命令 `注入.py --网页` 还能用。
    """
    import importlib.util
    import sys as _sys
    路 = os.path.join(层路径.连接根, "控制台", "服务.py")
    _spec = importlib.util.spec_from_file_location("连接控制台服务", 路)
    模 = importlib.util.module_from_spec(_spec)
    _sys.modules["连接控制台服务"] = 模
    _spec.loader.exec_module(模)
    return 模.网页(端口, 地址, 开浏览器)

def _开(网址):
    try:
        import webbrowser
        webbrowser.open(网址)
    except Exception:  # noqa: BLE001
        print("[控制台] 自己开浏览器访问 %s" % 网址)


# ---------------------------------------------------------------- 入口
def main():
    ap = argparse.ArgumentParser(
        description="QQ 控制台 | 认出正在跑的 QQ 是哪个号 | 选一个注入载荷"
                    " | 不带参数就列出来按序号选 | --网页 是浏览器里点")
    ap.add_argument("--注入", dest="目标", default="", help="pid 或 uin")
    ap.add_argument("--协议", dest="协议库", default="", help="只起这个号的协议端")
    ap.add_argument("--控制台", action="store_true", help="zenity 图形控制台")
    ap.add_argument("--网页", action="store_true",
                    help="控制台页面 | 地址和端口读 控制台/控制台配置.yaml | 可用 --地址 --端口 临时改")
    ap.add_argument("--地址", default="", help="临时覆盖监听地址")
    ap.add_argument("--端口", type=int, default=0, help="临时覆盖监听端口 | 0 表示用配置里的")
    ap.add_argument("--不开浏览器", action="store_true", help="只起服务，不叫浏览器")
    ap.add_argument("--开浏览器", action="store_true", help="叫浏览器(覆盖配置)")
    ap.add_argument("--只看", action="store_true", help="只列表，不问也不注入")
    a = ap.parse_args()

    if a.控制台:
        return 控制台()
    if a.网页:
        开 = None
        if a.不开浏览器:
            开 = False
        elif a.开浏览器:
            开 = True
        return 网页(a.端口, a.地址, 开)

    进程们 = 主进程们()
    if a.协议:
        _, 值 = 账号项(a.协议)
        if not 值:
            print("账号 %s 还没被认出来过(先注入一次)" % a.协议)
            return 2
        print(起协议(a.协议, 值))
        return 0

    if not 进程们 or not 列清单():
        print(空的原因())
        return 1

    if a.目标:
        选 = [p for p in 进程们 if str(p["pid"]) == str(a.目标)
              or (认账号(p) or {}).get("uin") == str(a.目标)]
        if not 选:
            print("没有匹配的进程：%s(在跑：%s)" % (a.目标, ", ".join(
                "%d/%s" % (p["pid"], (认账号(p) or {}).get("uin") or "未认出") for p in 进程们)))
            return 2
        print(处理一个(选[0]))
        return 0

    if not a.只看 and sys.stdin.isatty():
        return 交互()
    _打表(列清单())
    print("\n注入 python3 注入.py --注入 进程号或uin"
          "　　控制台 python3 注入.py --网页　　小窗 --控制台")
    return 0


if __name__ == "__main__":
    sys.exit(main())
