#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""服务.py —— 连接控制台的 HTTP 服务（整个「连接」的，不属于某个平台）

控制台是「连接」的东西：**平台 → 账号**（平铺）。人格只在机器人控制台那边。
底下每个平台各自提供能力 —— 现在只有 QQ，它的能力在
`连接/QQ/宿主层/工具/注入.py` 里：认账号、探进程、注入、卸载、端口归属。
这一层只做三件事：读配置、发页面、把 /api/* 路由到对应能力。

为什么单独一个文件：以前整份塞在 QQ 的 注入.py 里，等于把整个连接的控制台
当成了 QQ 的一个功能。接第二个平台时，那个平台的宿主层不该长出一个控制台。

用法：
    python3 控制台/服务.py                # 按 控制台/控制台配置.yaml 起
    python3 控制台/服务.py --端口 8000    # 临时覆盖
"""

import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
import urllib.parse
import sys

本层 = os.path.dirname(os.path.abspath(__file__))          # 连接/源码/控制台/服务端
连接根 = os.path.dirname(os.path.dirname(os.path.dirname(本层)))   # 连接（跨 src/控制台）
ONEBOT = os.path.join(连接根, "源码", "OneBot")
QQ宿主 = os.path.join(连接根, "源码", "QQ", "宿主层")
for _p in (ONEBOT, QQ宿主):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径  # noqa: E402

# 和机器人控制台（机器/控制台/服务.py）共用的那一份：现在看的是哪个人格。
# 目录关系问 层路径，别在这儿再拼一次路径。
# 两端状态/同步统一 在 控制台/脚本库/（按作用分目录后）；访问 在 服务端/（同目录）。
for _p in (层路径.控制台根,
           os.path.join(层路径.控制台根, "脚本库"),
           os.path.join(层路径.控制台根, "控制台")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import 两端状态  # noqa: E402
import 来源 as 来源表  # noqa: E402
import 访问  # noqa: E402

# 把 QQ 的宿主层当「能力提供者」加载：它只定义函数，不会自己启动任何东西
_spec = importlib.util.spec_from_file_location(
    "QQ宿主", os.path.join(QQ宿主, "工具库", "注入.py"))
QQ能力 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(QQ能力)

def 补来源(视图):
    """把「这个端点是哪个软件在伺候」补到每个号上。

    来源的规矩在 连接/OneBot/来源.py：配置里写了就按写的算，
    但**实际探到的跟写的不一样时要如实带出来**（对不上=true），界面会说出来 ——
    「配的是 AstrBot、其实谁都没在听」这种事正是要报的。
    """
    for 组 in 视图 or []:
        for 条 in 组.get("账号") or []:
            条["来源"] = 来源表.认(条.get("端口"), 条.get("来源"))
    return 视图


# 网页() 原来和这些函数同处一个模块，直接调名字。搬过来后显式取一遍，代码不用改。
_开 = QQ能力._开
_端口占用 = QQ能力._端口占用
_调协议端 = QQ能力._调协议端
主进程们 = QQ能力.主进程们
连接视图 = QQ能力.连接视图
停协议端 = QQ能力.停协议端
协议端单元 = QQ能力.协议端单元       # 平台 → unit 模板在 层路径 里，别在这儿拼名字
全部账号配置 = QQ能力.全部账号配置
写账号配置 = QQ能力.写账号配置
写控制台配置 = QQ能力.写控制台配置
列清单 = QQ能力.列清单
删账号配置 = QQ能力.删账号配置
协议端在听 = QQ能力.协议端在听
卸载 = QQ能力.卸载
启动 = QQ能力.启动
处理一个 = QQ能力.处理一个
容量页 = QQ能力.容量页
日志源表 = QQ能力.日志源表
构建号 = QQ能力.构建号
概览 = QQ能力.概览
清一格 = QQ能力.清一格
空的原因 = QQ能力.空的原因
端口归属 = QQ能力.端口归属
级别状态 = QQ能力.级别状态
自动注入白名单 = QQ能力.自动注入白名单
暂停自动注入 = QQ能力.暂停自动注入
设级别 = QQ能力.设级别
设自动注入 = QQ能力.设自动注入
设协议端自启 = QQ能力.设协议端自启
记暂停自动 = QQ能力.记暂停自动
索引 = QQ能力.索引
建账号 = QQ能力.建账号
认账号 = QQ能力.认账号
读控制台配置 = QQ能力.读控制台配置
账号配置路径 = QQ能力.账号配置路径
进程动作 = QQ能力.进程动作
进程页 = QQ能力.进程页
追踪打包 = QQ能力.追踪打包
追踪报告 = QQ能力.追踪报告
控制台配置键 = QQ能力.控制台配置键
页面 = QQ能力.页面


# 各平台的「登录」能力：`连接/<平台>/协议层/登录.py`（现在只有哔哩哔哩有）。
# 为什么按平台动态找、而不是把哔哩哔哩那套写死在这儿：QQ 没有登录这回事（QQ 自己登），
# 将来哪个平台能扫码/短信登，加一个 登录.py 就自动出现在控制台上，这里一行不用改。
# 这些模块 `import 签名` 之类（同目录），所以先把它那个协议层目录塞进 sys.path。
平台登录 = {}
for _平台 in 层路径.平台们:
    # 登录.py 真实位置：连接/<平台>/协议层/协议库/登录.py（抖音/哔哩哔哩都是这个深一层的结构）。
    # 旧的只拼到 协议层/登录.py，少一层 `协议/` —— 报「没有登录能力（登录.py 不存在）」。
    # 两个位置都探，先深后浅；导入时把它自己那个目录塞进 sys.path（同目录 import 签名/私信）。
    _目录 = None
    for _相 in (("协议层", "协议库"), ("协议层",)):
        _候 = os.path.join(层路径.连接(_平台), *_相)
        if os.path.isfile(os.path.join(_候, "登录.py")):
            _目录 = _候
            break
    if not _目录:
        continue
    _路 = os.path.join(_目录, "登录.py")
    if _目录 not in sys.path:
        sys.path.insert(0, _目录)
    _名 = "登录_%s" % _平台
    _spec2 = importlib.util.spec_from_file_location(_名, _路)
    _模 = importlib.util.module_from_spec(_spec2)
    sys.modules[_名] = _模          # 让模块内部的 import 与自省都找得到它
    try:
        _spec2.loader.exec_module(_模)
    except Exception as _e:         # noqa: BLE001
        print("[控制台] %s 的 登录.py 载不进来：%s: %s" % (_平台, type(_e).__name__, _e))
        continue
    平台登录[_平台] = _模

# 平板扫码（App 身份）：跟 登录.py 并列的第二个模块。
# 为什么两个都要：登录.py 产出的是**网页 cookie**（SESSDATA/bili_jct），它产出的是
# **access_token**。web 那条通道发不了分享卡（msg_type=7 一律 -400），卡片得走 gRPC，
# 而 gRPC 认的是 token。两套身份并存，谁也不替代谁，所以是两个文件、两个入口。
平台平板登录 = {}
for _平台 in 层路径.平台们:
    # 同 登录.py：真实位置在 协议层/协议库/（哔哩哔哩），先深后浅探。
    _目录 = None
    for _相 in (("协议层", "协议库"), ("协议层",)):
        _候 = os.path.join(层路径.连接(_平台), *_相)
        if os.path.isfile(os.path.join(_候, "平板登录.py")):
            _目录 = _候
            break
    if not _目录:
        continue
    _路 = os.path.join(_目录, "平板登录.py")
    if _目录 not in sys.path:
        sys.path.insert(0, _目录)
    _名 = "平板登录_%s" % _平台
    _spec3 = importlib.util.spec_from_file_location(_名, _路)
    _模 = importlib.util.module_from_spec(_spec3)
    sys.modules[_名] = _模
    try:
        _spec3.loader.exec_module(_模)
    except Exception as _e:         # noqa: BLE001
        print("[控制台] %s 的 平板登录.py 载不进来：%s: %s" % (_平台, type(_e).__name__, _e))
        continue
    平台平板登录[_平台] = _模


def _平板模块(平台):
    """取某个平台的平板扫码能力；不支持就抛。"""
    名 = str(平台 or "").strip()
    模 = 平台平板登录.get(名)
    if not 模:
        raise RuntimeError("%s 没有平板扫码能力（连接/%s/协议层/平板登录.py 不存在）"
                           % (名 or "?", 名 or "?"))
    return 模


def _写app凭据(平台, uin, 结):
    """把平板扫码拿到的 token 落到那个号的 `运行时/App凭据.json`。

    为什么不写进 账号信息.yaml：cookie 是人抄进去的配置（长期不变），token 是机器自己
    滚的状态（180 天过期、续期还换新）。一份给人看、一份给机器改，混一起迟早互相覆盖。
    """
    uin = str(uin or "").strip()
    if not uin.isdigit():
        raise RuntimeError("扫码回包里没有像样的 mid：%r" % uin)
    目 = 层路径.账号目录(uin)
    if not 目:
        raise RuntimeError("uid %s 还没建号 —— 先在控制台建一个号，再来扫平板码" % uin)
    运 = os.path.join(目, "运行时")
    os.makedirs(运, exist_ok=True)
    路 = os.path.join(运, "App凭据.json")
    值 = {"access_token": 结.get("access_token") or "",
          "refresh_token": 结.get("refresh_token") or "",
          "mid": uin,
          "过期时刻": int(time.time()) + int(结.get("expires_in") or 0),
          "来源": "平板扫码 android_hd",
          "扫码时刻": time.strftime("%Y-%m-%d %H:%M:%S")}
    临时 = 路 + ".tmp"
    with open(临时, "w", encoding="utf-8") as f:
        json.dump(值, f, ensure_ascii=False, indent=1)
    os.replace(临时, 路)
    return 路


def _回写cookie(uin, 新cookie):
    """扫码拿到的 cookie（SESSDATA/bili_jct…）写回 账号信息.yaml 的 cookie: 段。

    以前这块漏了：平板码一次给 cookie **加** access_token，但控制台只落了 token
    （_写app凭据），cookie 只在回包里丢给前端、前端没往 yaml 写 ——
    于是 cookie 仍然要人手抄、掉了就得重抄（2026-12-06 就是这么丢的）。
    只改 cookie: 段里这几行，别的字节不动。
    """
    新cookie = dict(新cookie or {})
    要写的 = {k: 新cookie.get(k) for k in ("SESSDATA", "bili_jct")
              if str(新cookie.get(k) or "").strip()}
    if not 要写的:
        return
    目 = 层路径.账号目录(str(uin or ""))
    if not 目:
        return
    单 = os.path.join(目, "账号信息.yaml")
    try:
        with open(单, encoding="utf-8") as f:
            行们 = f.read().splitlines()
    except OSError:
        return
    出 = []
    在cookie段 = False
    for 行 in 行们:
        if 行.rstrip() == "cookie:":
            在cookie段 = True
            出.append(行)
            continue
        if 在cookie段:
            name = 行.split(":", 1)[0].strip()
            if name in 要写的:
                出.append("  %s: '%s'" % (name, 要写的.pop(name).replace("'", "''")))
                continue
            在cookie段 = False
        出.append(行)
    for name, v in 要写的.items():
        出.append("  %s: '%s'" % (name, v.replace("'", "''")))
    try:
        临时 = 单 + ".tmp"
        with open(临时, "w", encoding="utf-8") as f:
            f.write("\n".join(出) + "\n")
        os.chmod(临时, 0o600)
        os.replace(临时, 单)
    except OSError:
        pass


# ---------------------------------------------------------------- 浏览器扫码（抖音）
# 抖音的登录态正本是**一份浏览器资料目录**（见 连接/抖音/协议层/扫码登录.py 的文件头），
# 所以控制台这边没有「取一张码回来画」这回事：要真开一个窗口，人拿手机扫。
# 于是这里是个**任务**：点一下 → 起进程（窗口弹出来）→ 前端轮询任务状态。
#
# 为什么不把 抖音/协议层/扫码登录.py import 进来：它 `import 私信`、`import 登录`，
# 而哔哩哔哩/抖音两个平台各有一份同名的 私信.py —— 谁先被 import 进 sys.modules，
# 后一个就静悄悄拿到错的那份（B 站那份没有 网页请求/COMMON）。这种错不报错、只出错数，
# 排查起来要命。所以走**子进程**：各自一个解释器，互不污染。
_扫码任务 = {}
_扫码锁 = threading.Lock()
_扫码等秒 = 300


def _扫码脚本(平台="抖音"):
    """扫码登录.py 的真实位置。抖音的目录比 QQ/B 站深一层：协议层/协议库/扫码登录.py，
    旧的只拼到 协议层/扫码登录.py 少了一层 —— 报「找不到 连接/抖音/协议层/扫码登录.py」。
    两个位置都探，先深后浅，免得哪个平台挪了目录又找不到。"""
    根 = 层路径.连接(平台)
    for 相对 in (("协议层", "协议库", "扫码登录.py"), ("协议层", "扫码登录.py")):
        候选 = os.path.join(根, *相对)
        if os.path.isfile(候选):
            return 候选
    # 都没有：返回深的那个（让调用方的「找不到」报出正确路径）
    return os.path.join(根, "协议层", "协议库", "扫码登录.py")


def _扫码记(任务, **改):
    with _扫码锁:
        条 = _扫码任务.setdefault(任务, {})
        条.update(改)
    return 条


def _扫码读(任务):
    with _扫码锁:
        return dict(_扫码任务.get(任务) or {})


def _抖音开扫(等秒=None):
    """开一个扫码任务，返回 (任务号, 那一条)。**已经在等的那个直接复用** ——

    复用不是省事：一份浏览器资料同时只能被一个浏览器打开，开第二个会回
    「被占用」，人看到的就是「点了没反应」。所以宁可把已经开着的那个窗口指给他看。
    """
    等秒 = int(等秒 or _扫码等秒)
    脚本 = _扫码脚本()
    if not os.path.isfile(脚本):
        raise RuntimeError("找不到 连接/抖音/协议层/扫码登录.py")
    with _扫码锁:
        for 旧号, 旧 in _扫码任务.items():
            if 旧.get("状态") == "等待":
                return 旧号, dict(旧)
        任务 = "dy" + secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8]
        _扫码任务[任务] = {"状态": "等待", "平台": "抖音",
                         "说明": "系统浏览器窗口已经打开：用抖音 App 扫码（最长 %d 秒）" % 等秒,
                         "开": time.time(), "资料": ""}

    def 跑():
        截图 = "/tmp/抖音登录页.png"
        try:
            结果 = subprocess.run(
                [sys.executable, 脚本, "--试扫", "--等", str(等秒), "--截图", 截图],
                capture_output=True, timeout=等秒 + 200)
            文 = 结果.stdout.decode("utf-8", "replace")
            答 = json.loads(文[文.find("{"):]) if "{" in 文 else {}
        except subprocess.TimeoutExpired:
            答 = {"ok": False, "说明": "浏览器那一步超时（%d 秒没回话）" % (等秒 + 200)}
        except Exception as e:                             # noqa: BLE001
            答 = {"ok": False, "说明": "起不来：%s: %s" % (type(e).__name__, e)}
        if 答.get("ok") and 答.get("uid"):
            _扫码记(任务, 状态="成功", 说明=答.get("说明") or "扫码成功",
                   uid=str(答.get("uid") or ""), 昵称=答.get("昵称") or "",
                   cookie=答.get("cookie") or {}, 资料=答.get("资料") or "")
        else:
            _扫码记(任务, 状态="失败", 说明=答.get("说明") or "没拿到登录态",
                   截图=截图)

    threading.Thread(target=跑, daemon=True, name="抖音扫码").start()
    return 任务, _扫码读(任务)


def _搬资料到号(资料, 账号目录):
    """把「先登录、后建号」时那份临时资料目录搬到这个号名下。

    为什么要搬：设备指纹就在这份目录里，搬过去**不用重扫**；留在 账号/ 下的话，
    下一个人来扫会把上一个人的指纹覆盖掉（而且发私信/名片都要用这份 profile）。
    目标里已经有一份就不动它 —— 那说明这个号以前登录过，别拿新的盖旧的。
    """
    目标 = os.path.join(账号目录, "浏览器资料")
    if not 资料 or not os.path.isdir(资料):
        return ""
    if os.path.isdir(目标) and os.listdir(目标):
        return 目标
    os.makedirs(os.path.dirname(目标), exist_ok=True)
    try:
        shutil.move(资料, 目标)
    except Exception:                                      # noqa: BLE001
        # 跨设备时 shutil.move 会退化成拷贝+删除，也可能中途失败：
        # 那就不搬，让调用方把「资料还在 账号/」照实说出来。
        return ""
    return 目标


def _登录模块(平台):
    """取某个平台的登录能力；不支持就抛（调用方把话原样回给控制台）。"""
    名 = str(平台 or "").strip()
    模 = 平台登录.get(名)
    if not 模:
        # QQ 不走「登录.py」这条：它自己登录（人开 QQ 客户端登），我们只做「认出是哪个号
        # → 注入」。所以对 QQ 说人话，别甩「登录.py 不存在」这种技术话。
        if 名 == "QQ":
            raise RuntimeError("QQ 不在这里登录：你自己开 QQ 客户端登录，"
                               "然后在「平台账号」页点「注入」挂上这个号就行。")
        raise RuntimeError("%s 没有登录能力（连接/%s/协议层/协议库/登录.py 不存在）" % (名 or "?", 名 or "?"))
    return 模


def _验完写进账号(平台, uin, cookie, 投递="", 重启=True, 日志=True, 昵称=""):
    """登录拿到 cookie 之后那一步：这个 uid 有账号就写进去，没有就建一个再写。

    为什么登录和写账号分开两件事：登录是 passport 的事（只产出 cookie），
    写哪个号的哪个文件是连接侧的事（层路径/注入的事）。控制台把两步串起来。

    **要写哪几格是平台自己的知识**（`层路径.账号键表` / `嵌入键表`），别在这儿写死。
    以前这里写死 SESSDATA + bili_jct，于是抖音扫码扫上了、人按「写入这个号」，
    换来的是「没有 SESSDATA，这份登录态是空的」—— 扫十遍也写不进去。
    """
    uin = str(uin or "").strip()
    if not uin.isdigit():
        raise RuntimeError("登录回来的 uid 不是纯数字：%r" % uin)
    平台 = str(平台 or "").strip() or "哔哩哔哩"
    cookie = dict(cookie or {})
    段键 = 层路径.段键们(平台)                          # {'cookie': ('sessionid', 'ttwid')}
    要写 = {}
    for 段, 键们 in 段键.items():
        for k in 键们:
            要写[k] = cookie.get(k) or ""
    # 必填的那一格：段里第一项就是「主键」（B 站 SESSDATA / 抖音 sessionid）
    主 = next(iter(next(iter(段键.values()), ())), "")
    if 主 and not 要写.get(主):
        raise RuntimeError("没有 %s，这份登录态是空的（%s 要的是：%s）"
                           % (主, 平台, "、".join(要写) or "?"))
    行 = []
    新建 = False
    if not 层路径.账号目录(uin):
        建账号(uin, 平台, 投递 or "off")
        新建 = True
        行.append("✓ 新建账号 %s · %s" % (uin, 平台))
    新 = 写账号配置(uin, 要写)
    行.append("✓ 登录态已写回 %s（%s）"
              % (账号配置路径(uin), "、".join(k for k, v in 要写.items() if v)))
    if 昵称:
        _写昵称(账号配置路径(uin), 昵称)
        行.append("✓ 昵称写成「%s」" % 昵称)
    if 重启:
        单元 = 协议端单元(uin, 值=新, 平台=平台)
        完 = subprocess.run(["systemctl", "--user", "restart", 单元],
                            capture_output=True, text=True, timeout=90)
        行.append("已重启 %s" % 单元 if 完.returncode == 0
                  else "重启 %s 失败：%s" % (单元, (完.stderr or "").strip()))
        if 日志:
            time.sleep(1.5)
            行.append("—— %s 最近的日志 ——" % 单元)
            行.extend(QQ能力._读服务(单元 + ".service", 10) or ["（读不到）"])
    if 新建:
        行.append("提示：机器人那边还要在**它自己的人格配置**里加一段端点"
                  "（uin: %s, url: http://127.0.0.1:%s, token: …），它才认这个号 —— "
                  "「谁用这个号」是机器人的事，这边不管。"
                  % (uin, 新.get("端口") or "?"))
    return {"uin": uin, "新建": 新建, "配置": 新, "输出": "\n".join(行)}


def _写昵称(配置路, 昵称):
    """把 昵称 那一行改掉（账号键表里没有它，所以不走 写账号配置）。"""
    try:
        with open(配置路, encoding="utf-8") as f:
            行们 = f.readlines()
        改过 = False
        for i, 行 in enumerate(行们):
            if 行.startswith("昵称:"):
                行们[i] = "昵称: %s\n" % json.dumps(str(昵称), ensure_ascii=False)
                改过 = True
                break
        if 改过:
            with open(配置路, "w", encoding="utf-8") as f:
                f.writelines(行们)
    except OSError:
        pass


def _抖音落盘(uin, 等=300):
    """从号自己的 `浏览器资料/` 里再抓一份登录态落进 账号信息.yaml —— 补票用。

    什么时候用：扫码那一次回包的 cookie 丢了/半张（比如窗口被人提前关了），
    但 profile 里的登录态还在。这条路走 `扫码登录.py --账号 X --只读`：
    无头起浏览器 → CDP 读整个 cookie 库 → 写 yaml → 回写昵称。
    返回 (成不成, 那段话)。
    """
    脚本 = _扫码脚本("抖音")
    if not os.path.isfile(脚本):
        return False, "找不到 连接/抖音/协议层/扫码登录.py"
    try:
        完 = subprocess.run([sys.executable, 脚本, "--账号", str(uin), "--只读"],
                            capture_output=True, timeout=等)
    except subprocess.TimeoutExpired:
        return False, "从浏览器资料里抓 cookie 超时（%d 秒）" % 等
    except Exception as e:                                 # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e)
    文 = (完.stdout or b"").decode("utf-8", "replace").strip()
    return 完.returncode == 0, 文


def _账号协议端日志(uin, 行数, 平台="全部"):
    """一个号的协议端日志；号空就按平台把各号的尾巴并成一条时间线。

    平台筛的是「这一路里都有谁」：全部=所有号，QQ/哔哩哔哩/抖音=该平台下的号。
    journal 的 short-iso 行首就是时间戳（`YYYY-MM-DDTHH:MM:SS`），多号合并按它排。
    """
    号们 = []
    for 平, 号, _目录 in 层路径.账号们():
        if uin:
            if str(号) == str(uin):
                号们.append((平, 号))
                break
        elif 平台 in ("", "全部") or 平 == 平台:
            号们.append((平, 号))
    if not 号们:
        return []
    if len(号们) == 1:
        平, 号 = 号们[0]
        单元 = 协议端单元(号, 平台=平)
        return QQ能力._读服务(单元 + '.service', 行数) if 单元 else []
    并 = []
    for 平, 号 in 号们:
        单元 = 协议端单元(号, 平台=平)
        if not 单元:
            continue
        并.extend(QQ能力._读服务(单元 + '.service', 行数))
    并.sort(key=lambda x: x[:19])
    return 并[-int(行数):] if 行数 else 并


def _号们(值):
    """把「一行一个 / 逗号 / 空格 / 分号」的输入拆成 QQ 号列表（去重、只留纯数字）。"""
    if isinstance(值, (list, tuple)):
        文本 = " ".join(str(x) for x in 值)
    else:
        文本 = str(值 or "")
    for 隔 in ("，", ",", "；", ";", "\n", "\t", "\r"):
        文本 = 文本.replace(隔, " ")
    出 = []
    for 块 in 文本.split():
        if 块.isdigit() and 块 not in 出:
            出.append(块)
    return 出


# ---------------- 莫奈动态取色 | 跟随壁纸 ----------------
# 深度自己的外观服务就在做这件事：com.deepin.daemon.Appearance 的
# GetActiveColors 给的就是从壁纸里挑出来的强调色（浅色一个、深色一个），
# 换壁纸它自己会重算 —— 所以控制台不用去解码图片（Android 那套是拿图片再量化一遍）。
# 问不到服务时，退一步：读壁纸文件，按「彩度 × 出现率」挑一个当种子。
_取色 = {"时候": 0.0, "值": None}
_外观服务 = "com.deepin.daemon.Appearance"
_外观对象 = "/com/deepin/daemon/Appearance"


def _跑(命令, 超时=2.5):
    try:
        return subprocess.run(命令, capture_output=True, text=True, timeout=超时).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _bus串(文本):
    """busctl 的输出是 `s "#1F6EE7,#024CCA"`：去掉类型标记和两边的引号。"""
    文本 = (文本 or "").strip()
    if len(文本) > 1 and 文本[0] == "s" and 文本[1] in " \"'":
        文本 = 文本[1:].strip()
    return 文本.strip("\"'")


def _图里挑色(路径):
    """壁纸图里挑一个当种子：彩度高的优先，其次别太黑太白，再按出现次数加权。"""
    try:
        from collections import Counter

        from PIL import Image
    except Exception:  # noqa: BLE001
        return ""
    try:
        图 = Image.open(路径).convert("RGB")
        图.thumbnail((96, 96))
        数 = Counter(图.getdata())
    except Exception:  # noqa: BLE001
        return ""

    def 分(色):
        高 = max(色)
        低 = min(色)
        彩 = (高 - 低) / 高 if 高 else 0.0
        亮 = 1 - abs(sum(色) / 3 - 150) / 150
        return (彩 * 1.0 + 亮 * 0.35) * (数[色] ** 0.3) if 数.get(色) else 0.0

    try:
        最好 = max(数, key=分)
    except ValueError:
        return ""
    return "#%02X%02X%02X" % 最好


def 取色(强制=False):
    """壁纸主色。给控制台前端拿去生成整套 M3 配色（「莫奈」/ Material You 那套）。

    返回 {"ok", "源", "壁纸", "种子": "#RRGGBB", "种子浅", "种子深"}
    缓存 10 秒：控制台打开、切深浅、点一下「跟随壁纸」都会问到它。
    """
    现在 = time.time()
    if not 强制 and _取色["值"] is not None and 现在 - _取色["时候"] < 10:
        return _取色["值"]

    出 = {"ok": False, "源": "", "壁纸": "", "种子": "", "种子浅": "", "种子深": ""}
    壁纸 = _bus串(_跑(["busctl", "--user", "call", _外观服务, _外观对象,
                       _外观服务, "GetCurrentWorkspaceBackground"]))
    if 壁纸.startswith("file:"):
        出["壁纸"] = 壁纸

    色们 = [s.strip() for s in _bus串(_跑(["busctl", "--user", "call", _外观服务, _外观对象,
                                           _外观服务, "GetActiveColors"])).split(",")
            if s.strip().startswith("#")]
    if 色们:
        出.update({"ok": True, "源": "桌面外观服务 GetActiveColors",
                   "种子浅": 色们[0], "种子深": (色们[1] if len(色们) > 1 else 色们[0]),
                   "种子": 色们[1] if len(色们) > 1 else 色们[0]})

    if not 出["ok"]:
        一 = _bus串(_跑(["busctl", "--user", "get-property", _外观服务, _外观对象,
                        _外观服务, "QtActiveColor"]))
        if 一.startswith("#"):
            出.update({"ok": True, "源": "桌面外观服务 QtActiveColor",
                       "种子": 一, "种子浅": 一, "种子深": 一})

    if not 出["ok"] and 出["壁纸"]:
        路径 = 出["壁纸"]
        if 路径.startswith("file://"):
            路径 = 路径[7:]
        elif 路径.startswith("file:"):
            路径 = 路径[5:]
        import urllib.parse as _up
        路径 = _up.unquote(路径)
        if os.path.isfile(路径):
            一 = _图里挑色(路径)
            if 一:
                出.update({"ok": True, "源": "壁纸取色（%s）" % os.path.basename(路径),
                           "种子": 一, "种子浅": 一, "种子深": 一})

    _取色["时候"] = 现在
    _取色["值"] = 出
    return 出


def _监听地址(服务, 配=None):
    """服务**实际**绑在哪个地址上（配置文件里那个只是「重启后会用的」）。

    令牌闸拿它判断「这条访问是不是从外面进来的」：用配的值会判错 ——
    命令行 `--地址 0.0.0.0` 覆盖时文件里还写着 127.0.0.1；
    改了文件没重启时同理。`0.0.0.0` / `::` 这种「全听」一律算非本机。
    """
    址 = ""
    try:
        址 = str((服务.server_address or ("", 0))[0] or "")
    except (AttributeError, IndexError, TypeError):
        址 = ""
    if not 址:
        址 = str((配 or {}).get("监听地址") or "")
    return 址


def 网页(端口=0, 地址="", 开浏览器=True):
    """起控制台。参数全从 控制台/控制台配置.yaml 来，命令行只做临时覆盖。

    端口已经被占(控制台已经开着)就不再起第二个 —— 直接把浏览器叫到那个地址上，
    免得同一个人开两个控制台还分不清哪个是最新的。
    """
    配置 = 读控制台配置()
    端口 = int(端口 or 配置["监听端口"])
    地址 = 地址 or 配置["监听地址"]
    开浏览器 = 配置["自动开浏览器"] if 开浏览器 is None else 开浏览器

    if _端口占用(地址, 端口):
        网址 = "http://%s:%d/" % (地址, 端口)
        print("[控制台] %s 已经在跑了，直接打开浏览器" % 网址, flush=True)
        if 开浏览器:
            _开(网址)
        return 0

    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json

    # 注入 / 卸载 / 启动 / 删号 一次只做一件。
    # 控制台是多线程 HTTP，手指连点两下就是两份并发 ptrace；而"卸载还没落地就又注入"
    # 正是把 QQ 搞崩的那种时序（SnowLuma / NotRainMeow 用一条 promise 链串起来躲这件事）。
    操作锁 = threading.Lock()
    class 处理(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _写(self, 原):
            """写响应体。浏览器中途刷新/切页会把连接掐掉，
            这时 sendall 会抛 BrokenPipe —— 那是它自己走了，不是出错，别往日志里撒堆栈。"""
            try:
                self.wfile.write(原)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def _回(self, 体, 类型="application/json; charset=utf-8"):
            原 = 体.encode("utf-8") if isinstance(体, str) else 体
            self.send_response(200)
            self.send_header("Content-Type", 类型)
            # 一律不缓存：改了就得看得见，别让浏览器拿旧页面糊弄人
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Content-Length", str(len(原)))
            self.end_headers()
            self._写(原)

        def _回下载(self, 体, 文件名, 类型, 备名="trace"):
            """当附件给出去。文件名带中文，按 RFC 5987 再给一份 utf-8 的。

            老的 http.client / 命令行 curl 只认 filename=，所以还得有纯 ASCII 备名，
            否则它们会拿到一个只剩横杠的名字。
            """
            import urllib.parse as _up
            原 = 体.encode("utf-8") if isinstance(体, str) else 体
            纯 = 备名.encode("ascii", "ignore").decode() or "trace"
            self.send_response(200)
            self.send_header("Content-Type", 类型)
            self.send_header("Content-Disposition",
                             "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                             % (纯, _up.quote(文件名)))
            self.send_header("Content-Length", str(len(原)))
            self.end_headers()
            self._写(原)

        def _访问信息(self, 参=None):
            """这一趟从哪儿来、要不要令牌（顶栏那颗小标签和 /api/访问 都读它）。"""
            配 = 读控制台配置()
            层 = 访问.分层(self.client_address[0])
            # **听着的地址**要用服务器自己的（配置文件改了但没重启时，配置里那个是「以后」，
            # 命令行 --地址 覆盖掉的更是压根没进文件）—— 用配置值会把令牌闸判错。
            听 = _监听地址(self.server, 配)
            要 = 访问.要令牌(self.client_address[0], 听, 配.get("访问令牌") or "")
            return {"访问": 层, "客户端": self.client_address[0],
                    "监听": 听,
                    "端口": int(配.get("监听端口") or 0),
                    "要令牌": 要, "有令牌": bool(str(配.get("访问令牌") or "").strip()),
                    "说明": 访问.说明(self.client_address[0], 听, 配.get("访问令牌") or "")}

        def _令牌闸(self, 参=None):
            """要不要令牌。放行返回 True；不放行时 401 页已经发出去，调用方直接 return。"""
            信 = self._访问信息(参)
            if not 信["要令牌"]:
                return True
            配 = 读控制台配置()
            if 访问.比对(访问.取令牌(self.headers, 参), 配.get("访问令牌") or ""):
                return True
            正文 = ("<!doctype html><meta charset=\"utf-8\"><title>要令牌</title>"
                    "<h2>这个控制台要令牌</h2><p>它在「%s」上听着，从%s进来得带令牌："
                    "在网址后面加 <code>?令牌=…</code>。令牌写在 "
                    "<code>连接/控制台/控制台配置.yaml</code> 的「访问令牌」那一行。</p>"
                    % (信["监听"], 信["访问"])).encode("utf-8")
            try:
                self.send_response(401)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(正文)))
                self.end_headers()
                self._写(正文)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
            return False

        def _发Flutter静态(self, 路):
            """Flutter Web 构建产物（客户端/build/web）。

            只认落在构建根内的普通文件，拒绝 `..` 穿目录。命中就发完并返回 True；
            没命中返回 None，让后面的路由继续试。
            """
            import mimetypes
            web根 = os.path.join(层路径.控制台根, "客户端", "build", "web")
            if not os.path.isdir(web根):
                return None
            rel = 路.lstrip("/")
            if not rel or rel.endswith("/"):
                return None
            full = os.path.normpath(os.path.join(web根, rel))
            根 = os.path.normpath(web根)
            if full != 根 and not full.startswith(根 + os.sep):
                return None
            if not os.path.isfile(full):
                return None
            try:
                with open(full, "rb") as f:
                    原 = f.read()
            except OSError:
                return None
            类型 = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if 类型.startswith("text/") or 类型 in (
                    "application/javascript", "application/json",
                    "image/svg+xml", "application/wasm"):
                类型 += "; charset=utf-8" if 类型.startswith("text/") else ""
            self.send_response(200)
            self.send_header("Content-Type", 类型)
            # Flutter 的 hash 文件名可以长缓存；index/service worker 要跟 页面() 一样不缓存
            if "/assets/" in 路 or 路.startswith("/canvaskit/"):
                self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            else:
                self.send_header("Cache-Control", "no-store, must-revalidate")
            self.send_header("Content-Length", str(len(原)))
            self.end_headers()
            self._写(原)
            return True

        def do_GET(self):
            路 = self.path.split("?")[0]
            # 浏览器发中文路径时是百分号编码的（/api/%E5%90%8C%E6%AD%A5），
            # 不解码就跟字面量对不上 —— 表现是「页面报 404，路由明明写着」。
            路 = urllib.parse.unquote(路)
            if not self._令牌闸():
                return
            if 路 == "/api/访问":
                return self._回(json.dumps(dict(self._访问信息(), ok=True),
                                           ensure_ascii=False))
            if 路 in ("/", "/index.html"):
                return self._回(页面(), "text/html; charset=utf-8")
            # Flutter Web 构建产物（客户端/build/web）：main.dart.js / flutter.js /
            # assets/* / canvaskit/* … 统一走这条，路径必须落在构建根里（防穿目录）。
            if self._发Flutter静态(路) is not None:
                return
            if 路.startswith("/assets/"):
                # 老控制台的组件与字体：@material/web 用 esbuild 打成的单文件（控制台要
                # 「标准组件」，但不想给这一页上构建链 —— 于是打包产物直接当静态资源发）。
                # 只认白名单里这几个名字，绝不用 路 拼路径（防穿目录）。
                表 = {
                    "material.js": ("text/javascript; charset=utf-8", "material.js"),
                    "material-symbols-rounded.woff2": ("font/woff2",
                                                       "material-symbols-rounded.woff2"),
                    # 控制台自己的标识（抽屉头那颗 hub 的同一张图）：浏览器标签、
                    # 桌面/项目目录里的快捷方式都用它，省得图标对不上。
                    "logo.svg": ("image/svg+xml", "logo.svg"),
                }
                名 = 路[len("/assets/"):]
                if 名 in 表:
                    类型, 文件名 = 表[名]
                    try:
                        with open(os.path.join(层路径.控制台根, "资源库", 文件名), "rb") as f:
                            原 = f.read()
                    except OSError:
                        return self.send_error(404)
                    self.send_response(200)
                    self.send_header("Content-Type", 类型)
                    self.send_header("Cache-Control", "no-store, must-revalidate")
                    self.send_header("Content-Length", str(len(原)))
                    self.end_headers()
                    return self._写(原)
                return self.send_error(404)
            if 路 == "/api/configs":
                return self._回(json.dumps({"accounts": 全部账号配置()}, ensure_ascii=False))
            if 路 == "/api/config":
                return self._回(json.dumps(读控制台配置(), ensure_ascii=False))
            if 路 == "/api/logs":
                import urllib.parse as _up
                参 = dict(_up.parse_qsl(self.path.split("?", 1)[1], keep_blank_values=True)) if "?" in self.path else {}
                号 = 参.get("uin") or ""
                平台名 = 参.get("平台") or "全部"
                平台清单 = ["全部"] + list(层路径.平台们)
                if 平台名 not in 平台清单:
                    平台名 = "全部"
                源表 = 日志源表()
                源表["协议端"] = lambda n: _账号协议端日志(号, n, 平台名)
                if "uin" in 参:
                    # 控制台日志是全局来源；旧的聊天和钩子日志没有可靠的逐账号标记。
                    源表 = {"协议端": 源表["协议端"], "控制台": 源表["控制台"],
                             "全局聊天": 源表["聊天记录"], "QQ 全局钩子": 源表["钩子"]}
                名 = 参.get("源") or ("协议端" if "uin" in 参 else "收发包")
                if 名 not in 源表:
                    return self._回(json.dumps({"ok": False, "源们": list(源表),
                                               "message": "没有这个日志源"}, ensure_ascii=False))
                try:
                    行数 = max(1, int(参.get("行数") or 300))
                except ValueError:
                    行数 = 300
                try:
                    行 = 源表[名](行数)
                except Exception as e:  # noqa: BLE001
                    行 = ["读取失败：%s" % e]
                return self._回(json.dumps({"ok": True, "源": 名, "行数": len(行),
                                            "源们": list(源表), "行": 行,
                                            "平台": 平台名, "平台们": 平台清单,
                                            # 平台筛的是各号协议端日志；控制台那路是全局的，筛不了
                                            "平台可切": 名 == "协议端"},
                                           ensure_ascii=False))
            if 路 == "/api/build":
                return self._回(json.dumps({"id": 构建号()}, ensure_ascii=False))
            if 路 == "/api/monet":
                # 壁纸取色：前端拿去生成整套 M3 角色（取不到就返回 ok:false，前端退回内置紫）
                try:
                    return self._回(json.dumps(取色(), ensure_ascii=False))
                except Exception as e:  # noqa: BLE001
                    return self._回(json.dumps(
                        {"ok": False, "message": "取色失败：%s: %s" % (type(e).__name__, e)},
                        ensure_ascii=False))
            if 路 == "/api/clean":
                try:
                    return self._回(json.dumps(容量页(), ensure_ascii=False, default=str))
                except Exception as e:  # noqa: BLE001
                    return self._回(json.dumps(
                        {"ok": False, "message": "容量算不出来：%s: %s"
                         % (type(e).__name__, e)}, ensure_ascii=False))
            if 路 == "/api/procs":
                try:
                    return self._回(json.dumps(进程页(), ensure_ascii=False, default=str))
                except Exception as e:  # noqa: BLE001
                    return self._回(json.dumps(
                        {"ok": False, "message": "进程页拼不出来：%s: %s"
                         % (type(e).__name__, e)}, ensure_ascii=False))
            if 路 == "/api/overview":
                try:
                    return self._回(json.dumps(概览(), ensure_ascii=False, default=str))
                except Exception as e:  # noqa: BLE001
                    return self._回(json.dumps(
                        {"ok": False, "message": "概览拼不出来：%s: %s"
                         % (type(e).__name__, e)}, ensure_ascii=False))
            if 路 == "/api/logs/level":
                return self._回(json.dumps(dict(级别状态(), ok=True), ensure_ascii=False))
            if 路 == "/api/logs/export/trace":
                import urllib.parse as _up
                参 = dict(_up.parse_qsl(self.path.split("?", 1)[1])) if "?" in self.path else {}
                号 = 参.get("账号") or 参.get("uin") or ""
                try:
                    行数 = max(1, int(参.get("行数") or 3000))
                except ValueError:
                    行数 = 3000
                try:
                    报告 = 追踪报告(号, 行数)
                except Exception as e:  # noqa: BLE001
                    return self._回(json.dumps(
                        {"ok": False, "message": "导出失败：%s: %s"
                         % (type(e).__name__, e)}, ensure_ascii=False))
                时 = time.strftime("%Y%m%d-%H%M%S")
                名 = "追踪-%s-%s" % (号 or "全部", 时)
                备 = "trace-%s-%s" % (号 or "all", 时)
                if str(参.get("打包") or "") in ("是", "1", "true", "on"):
                    try:
                        return self._回下载(追踪打包(报告, 名), 名 + ".tar.gz",
                                            "application/gzip", 备 + ".tar.gz")
                    except Exception as e:  # noqa: BLE001
                        return self._回(json.dumps(
                            {"ok": False, "message": "打包失败：%s: %s"
                             % (type(e).__name__, e)}, ensure_ascii=False))
                return self._回下载(报告, 名 + ".txt", "text/plain; charset=utf-8",
                                   备 + ".txt")
            if 路 == "/api/login/qr":
                import urllib.parse as _up
                参 = _up.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                key = (参.get("key") or [""])[0]
                平台 = (参.get("平台") or ["哔哩哔哩"])[0]
                if 平台 == "抖音":
                    # 抖音那条路是「任务」不是「码」：查的是那个扫码进程现在到哪一步了。
                    # 成功了就地建号并把这批登录态收进号里（窗口是我开的，我知道它是哪个号的）。
                    任务 = (参.get("任务") or [""])[0]
                    条 = _扫码读(任务)
                    if not 条:
                        return self._回(json.dumps({"ok": True, "状态": "已过期",
                                                    "提示": "这个扫码任务不在了（控制台重启过？）再点一次"},
                                                   ensure_ascii=False))
                    态 = 条.get("状态") or "等待"
                    if 条.get("回包"):
                        # 已经办完了（建号 + 搬资料 + 写 cookie + 起协议端）。
                        # 前端在等写入的那几秒里会再问一次，直接把它上次的答案给它 ——
                        # 不然 859MB 的资料会被搬第二遍、协议端会被重启第二遍。
                        return self._回(json.dumps(条["回包"], ensure_ascii=False, default=str))
                    if 态 != "成功":
                        return self._回(json.dumps(
                            {"ok": True, "状态": 态, "提示": 条.get("说明") or ""},
                            ensure_ascii=False, default=str))
                    uin = str(条.get("uid") or "").strip()
                    if not uin.isdigit():
                        return self._回(json.dumps(
                            {"ok": False, "message": "扫上了，但回来的 uid 不是数字：%r" % uin},
                            ensure_ascii=False))
                    新建 = ""
                    if not 层路径.账号目录(uin):
                        完 = 建账号(uin, "抖音", "off")
                        新建 = "｜顺手建了号：抖音/%s（端口 %s）" % (uin, 完["端口"])
                    目录 = 层路径.账号目录(uin)
                    搬 = _搬资料到号(条.get("资料") or "", 目录)
                    # 扫上就**当场写进号**，不再等人去点「写入这个号」。
                    # 抖音的 sessionid 是会话 cookie：窗口一关，票就凉了 —— 这也正是
                    # 「扫上了、写入半天、最后还没写进去」的根源（见 扫码登录.mjs 的 钉住()）。
                    写 = ""
                    try:
                        果 = _验完写进账号("抖音", uin, 条.get("cookie") or {},
                                         重启=True, 日志=False,
                                         昵称=条.get("昵称") or "")
                        写 = "｜" + "；".join(x for x in 果["输出"].splitlines()[:3] if x)
                    except Exception as e:              # noqa: BLE001
                        # 回包里的票不能用（半张/丢了），但 profile 里可能还有一张：
                        # 从号自己的 浏览器资料/ 无头捞一份，写进去。
                        成, 文 = _抖音落盘(uin)
                        写 = ("｜" + (文.splitlines() or ["从浏览器资料补了一份"])[-1]) if 成 \
                            else ("｜自动写入没成：%s" % e)
                    return self._回(json.dumps(
                        _扫码记(任务, 回包={
                            "ok": True, "状态": "成功", "uin": uin,
                            "昵称": 条.get("昵称") or "",
                            "cookie": 条.get("cookie") or {},
                            "资料": 搬 or (条.get("资料") or ""),
                            "提示": ("扫上了：「%s」（uid %s）%s｜浏览器资料在 %s%s"
                                     % (条.get("昵称") or "没名字", uin, 新建,
                                        搬 or (条.get("资料") or "账号/抖音/登录资料"), 写)),
                            "已写入": not 写.startswith("｜自动写入没成")}).get("回包"),
                        ensure_ascii=False, default=str))
                # 扫码只有一种：平板码（android_hd）。
                # 2026-11-23 用户定「每种登录方式只留一种」：网页扫码只给 cookie，
                # 平板码一次给 cookie **加** access_token（发分享卡要的那个），
                # 所以留平板这条，网页那条连同 方式=qr 一起删了（见 进度.md 第 24 条）。
                try:
                    结 = _平板模块(平台).查码(key)
                    态 = 结.get("状态") or ""
                    if 态 != "成功":
                        return self._回(json.dumps(
                            {"ok": True,
                             "状态": "已过期" if 态 == "已失效" else 态,
                             "code": 结.get("code"),
                             "提示": 结.get("提示") or ""},
                            ensure_ascii=False, default=str))
                    # 扫完码按 uid 在 数据/账号/<平台>/ 下建号。
                    # 不建的话：token 无处可落、cookie 也写不进去，手机白扫一次 ——
                    # 之前就是死在 _写app凭据 那句「还没建号」，整个请求直接抛。
                    uin = str(结.get("mid") or "").strip()
                    新建 = ""
                    if uin.isdigit() and not 层路径.账号目录(uin):
                        try:
                            完 = 建账号(uin, 平台, "off")
                        except Exception as e:     # noqa: BLE001
                            # 建号这一步挂了就别装作没事：token 这会儿还没落盘，
                            # 说清楚「重扫一次」比让人对着 400 猜要好。
                            raise RuntimeError(
                                "扫码成功了（uid %s），但建号失败：%s: %s"
                                "｜这次拿到的 token 还没落盘，处理好再扫一次"
                                % (uin, type(e).__name__, e))
                        新建 = "｜顺手建了号：%s/%s（端口 %s）" % (
                            平台, uin, 完["端口"])
                    # 先落盘再回话：refresh_token 用过即废，落了盘才算拿到
                    路 = _写app凭据(平台, uin, 结)
                    我 = {}
                    try:
                        我 = _登录模块(平台).验登录态(结.get("cookie") or {})
                    except Exception:              # noqa: BLE001
                        我 = {}
                    # cookie 也一并写进 账号信息.yaml（验过了才写，见下面「国内站不认」那段）
                    if 我.get("登录"):
                        _回写cookie(uin, 结.get("cookie") or {})
                    天 = int((结.get("expires_in") or 0) // 86400)
                    if not 我.get("登录"):
                        # 平板回的 cookie_info 万一国内站不认，就别往号里写 ——
                        # 写了只会让协议端拿着废 cookie 天天 -101，还不如只留 token。
                        return self._回(json.dumps(
                            {"ok": True, "状态": "成功", "uin": str(结.get("mid") or ""),
                             "昵称": 我.get("昵称") or "", "cookie": {},
                             "提示": "App 身份已存到 %s（%d 天有效）；但这份 cookie 国内站不认"
                                     "（%s），没往号里写%s"
                                     % (路, 天, 我.get("错误") or "?", 新建)},
                            ensure_ascii=False, default=str))
                    return self._回(json.dumps(
                        {"ok": True, "状态": "成功", "uin": str(结.get("mid") or ""),
                         "昵称": 我.get("昵称") or "", "cookie": 结.get("cookie") or {},
                         "提示": "cookie + App 身份都拿到了｜App 身份存到 %s（%d 天有效）%s"
                                 % (路, 天, 新建)},
                        ensure_ascii=False, default=str))
                except Exception as e:              # noqa: BLE001
                    return self._回(json.dumps(
                        {"ok": False, "message": "%s: %s" % (type(e).__name__, e)},
                        ensure_ascii=False))
            if 路 == "/api/同步":
                import urllib.parse as _up
                参 = dict(_up.parse_qsl(self.path.split("?", 1)[1], keep_blank_values=True)) if "?" in self.path else {}
                return self._回(json.dumps(两端状态.同步包(参.get("自")), ensure_ascii=False))
            if 路 in ("/api/links", "/api/roles"):
                # /api/roles 是老名字，留着给旧脚本；返回的已经不是「人格」了。
                return self._回(json.dumps({"links": 补来源(连接视图()),
                                            "来源们": list(来源表.全部),
                                            "账号根": 层路径.账号根,
                                            "Bot根": 层路径.Bot根},
                                           ensure_ascii=False, default=str))
            if 路 == "/api/index":
                # 机器读的索引：平台 → uin → 怎么接（OneBot 端点 + token）。
                # 别的框架（AstrBot 之类）照这份配就能对上号，不用等 QQ 登录、不用先注入。
                return self._回(json.dumps({"索引": 索引(),
                                            "说明": "uin 是主键；端口/token/投递 就是那个号的 OneBot 端点"},
                                           ensure_ascii=False, default=str))
            if 路 == "/api/accounts":
                清单 = 列清单()
                最新 = 读控制台配置()
                # 控制台是「连接级」的：把「这个号来自哪个平台」摆在每条上，
                # 前端才能把它塞进 平台 → 账号 那一格，而不是另起一张表。
                for 条 in 清单:
                    条.setdefault("平台", "QQ")
                return self._回(json.dumps({
                    "accounts": 清单,
                    "ports": {k: v for k, v in 协议端在听().items() if v},
                    "原因": 空的原因() if not 清单 else "",
                    "端口归属": 端口归属(),
                    # 平台名单和每个平台「账号能改哪几项」都由服务端给：
                    # 前端以前把 平台们=['QQ']、账号键=['端口','投递','token','运行时']
                    # 各抄了一份，接哔哩哔哩时两边就对不上了（前端根本没有那个平台，
                    # 后端却会按平台写不同的键）。现在只有 层路径 一处真相。
                    "平台们": list(层路径.平台们),
                    "账号键": {软: 层路径.账号键们(软) for 软 in 层路径.平台们},
                    # 端口分段：每个平台一段千位（层路径.端口段表），前端只在说明里念一遍，
                    # 挑口还是后端 _空闲端口 干的 —— 前端别自己算端口。
                    "端口段": {软: 层路径.起端口(软) for 软 in 层路径.平台们},
                    # 哪些平台有登录能力（连接/<平台>/协议层/登录.py）：控制台据此决定
                    # 要不要摆「用 X 登录」那个按钮，别在前端猜平台名。
                    "可登录": sorted(平台登录),
                    # 来源那几档（连接/OneBot/来源.py）：前端摆提示、做下拉都按这份念，
                    # 不在页面里再抄一遍牌子名 —— 加一个来源只改那一个文件。
                    "来源们": list(来源表.全部),
                    # 配置每轮重读：以前用启动时的快照，控制台上把自动注入开关点开之后，
                    # 页面底部还一直写着「自动注入关」，看着像没生效。
                    "刷新间隔": 最新["刷新间隔"], "配置": 最新},
                    ensure_ascii=False, default=str))
            return self._回(json.dumps({"ok": False, "message": "没有这个路径"},
                                       ensure_ascii=False))

        def do_POST(self):
            import json as _json
            if not self._令牌闸():
                return
            # 中文路径是百分号编码来的，先解一次（见 do_GET 那一段的说明）
            路 = urllib.parse.unquote(self.path.split("?")[0])
            if 路 == "/api/同步":
                # 前端报「我这边把人格切成谁了」——写进两端共用的那一份，另一个控制台下一轮就看见。
                # 只收 当前人格 / 平台 两个键（其余字段一律不进文件，见 两端状态.py）。
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    参 = {}
                if not isinstance(参, dict):
                    参 = {}
                try:
                    出 = 两端状态.写(参, str(参.get("来源") or "连接控制台"))
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps(
                        {"ok": False, "message": "%s: %s" % (type(e).__name__, e)},
                        ensure_ascii=False))
                return self._回(_json.dumps(dict(出, ok=True), ensure_ascii=False))
            if self.path.split("?")[0] == "/api/clean":
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                try:
                    输出 = 清一格(参.get("动作"), 参)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps(
                        {"ok": False, "输出": "%s: %s" % (type(e).__name__, e)},
                        ensure_ascii=False))
                return self._回(_json.dumps(
                    {"ok": True, "输出": 输出, "容量": 容量页()}, ensure_ascii=False, default=str))
            if self.path.split("?")[0] == "/api/login":
                # 登录统一入口：方式 = tv（平板扫码）/ cookie / sms / sms-login / password / apply
                # 注：原来的方式 qr（网页扫码）2026-11-23 删了 —— 扫码统一走 tv。
                # 登录（passport 的事：只产出 cookie）与写入账号（连接侧的事）分开，
                # 控制台那边把两件事串起来 —— 这样"换 cookie"和"新建号"不必各写一套登录。
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                方式 = str(参.get("方式") or "").strip()
                平台 = str(参.get("平台") or "哔哩哔哩").strip() or "哔哩哔哩"
                try:
                    # 抖音的登录态是一份**浏览器资料目录**，没有「取张码回来画」这回事：
                    # 点一下就在桌面上开一个窗口，人自己扫。前端拿 任务 去 /api/login/qr 轮询。
                    if 平台 == "抖音" and 方式 in ("扫码", "qr", "浏览器"):
                        任务, 条 = _抖音开扫(参.get("等") or None)
                        复用 = bool(条.get("开")) and (time.time() - float(条.get("开") or 0)) > 2
                        return self._回(json.dumps(
                            {"ok": True, "任务": 任务, "复用": 复用,
                             "输出": ("桌面上那个抖音窗口还开着（系统浏览器），直接扫它"
                                      if 复用 else "抖音窗口已经在系统浏览器里打开了：用抖音 App 扫一下"),
                             "提示": 条.get("说明") or ""}, ensure_ascii=False))
                    模 = _登录模块(平台)
                    if 方式 == "tv":
                        # 平板扫码：产出 App 身份（access_token），不是 cookie。
                        # 前端比照 qr 那套用：拿 qrcode_key 去 /api/login/qr 轮询，只是多带 方式=tv。
                        码 = _平板模块(平台).取码()
                        出 = {"ok": True,
                             "输出": "平板扫码｜用手机 App 扫，确认后拿到 App 身份（能发分享卡）",
                             "qrcode_key": 码["auth_code"],
                             "url": 码["url"],
                             "图片": 模.二维码图(码["url"])}
                    elif 方式 == "cookie":
                        串 = 参.get("文本") or 参.get("cookie") or ""
                        # 认哪一格是**这个平台自己的知识**：B 站要 SESSDATA，抖音要 sessionid。
                        # 以前这里写死 SESSDATA，抖音粘一坨 sessionid 过来会被说成「没认出 SESSDATA」。
                        要的 = {"哔哩哔哩": ("SESSDATA", "粘「SESSDATA=…; bili_jct=…」"
                                            "或整条回调 URL 或只要 SESSDATA 那一段"),
                                "抖音": ("sessionid", "粘「sessionid=…; ttwid=…」整串"
                                        "（不过抖音建议直接扫码：它一次要用好几格，抄容易掉）")}
                        if not (hasattr(模, "拆cookie串") and hasattr(模, "验登录态")):
                            raise RuntimeError("%s 没有「粘一串 cookie」这条路，用扫码" % 平台)
                        键, 提示 = 要的.get(平台, ("", ""))
                        cookie = 模.拆cookie串(串)
                        if 键 and not cookie.get(键):
                            raise RuntimeError("没认出 %s｜%s" % (键, 提示))
                        我 = 模.验登录态(cookie)
                        出 = {"ok": bool(我.get("登录")), "cookie": cookie,
                             "uin": str(我.get("uin") or cookie.get("DedeUserID") or ""),
                             "昵称": 我.get("昵称") or "",
                             "输出": ("这份 cookie 是「%s」（%s）" % (我.get("昵称"), 我.get("uin"))
                                      if 我.get("登录") else
                                      "这份 cookie 登不上：%s" % (我.get("错误") or "?"))}
                    elif 方式 == "captcha":
                        # 极验参数现拿：challenge 一次性、gt 会轮换，不能缓存
                        出 = dict({"ok": True, "输出": "极验参数已生成"}, **模.取极验())
                    elif 方式 == "sms":
                        模.短信发(参.get("tel") or "", 参.get("极验") or {},
                                  参.get("token") or "")
                        出 = {"ok": True, "输出": "验证码已发｜填进来，再过一次验证后登录"}
                    elif 方式 == "sms-login":
                        出 = dict({"ok": True, "输出": "短信登录成功"}, **模.短信登(
                            参.get("tel") or "", 参.get("code") or "",
                            参.get("极验") or {}, 参.get("token") or ""))
                    elif 方式 == "password":
                        出 = dict({"ok": True, "输出": "密码登录成功"}, **模.密码登(
                            参.get("用户名") or "", 参.get("密码") or "",
                            参.get("极验") or {}, 参.get("token") or ""))
                    elif 方式 == "apply":
                        uin0 = str(参.get("uin") or "").strip()
                        # 抖音：回包里那格 cookie 常常是空的（人早把窗口关了，sessionid 是
                        # 会话 cookie）—— 那就从号自己的 浏览器资料/ 无头捞一份再写。
                        if (平台 == "抖音" and uin0.isdigit()
                                and not (参.get("cookie") or {}).get("sessionid")):
                            成, 文 = _抖音落盘(uin0)
                            if not 成:
                                raise RuntimeError(文[-400:] or "从浏览器资料里没捞到登录态")
                            单元 = 协议端单元(uin0, 平台="抖音")
                            完 = subprocess.run(["systemctl", "--user", "restart", 单元],
                                                capture_output=True, text=True, timeout=90)
                            出 = {"ok": True, "输出": 文 + "\n" + (
                                "已重启 %s" % 单元 if 完.returncode == 0 else
                                "重启 %s 失败：%s" % (单元, (完.stderr or "").strip()))}
                        else:
                            出 = dict({"ok": True}, **_验完写进账号(
                                平台, uin0, 参.get("cookie") or {},
                                投递=参.get("投递") or "",
                                重启=bool(参.get("重启", True))))
                    else:
                        raise RuntimeError("不认识的登录方式：%r" % 方式)
                except Exception as e:          # noqa: BLE001
                    # RuntimeError 里写的就是给人看的话（-105 要极验、缺 SESSDATA…），别加类名前缀；
                    # 其它异常（真 bug）才把类名露出来，方便查。
                    文 = str(e) if isinstance(e, RuntimeError) else "%s: %s" % (type(e).__name__, e)
                    return self._回(json.dumps(
                        {"ok": False, "输出": 文, "message": 文}, ensure_ascii=False))
                return self._回(json.dumps(出, ensure_ascii=False, default=str))
            if self.path.split("?")[0] == "/api/proc":
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                动作 = str(参.get("动作") or "")
                try:
                    输出 = 进程动作(动作, 参)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps(
                        {"ok": False, "输出": "%s: %s" % (type(e).__name__, e)},
                        ensure_ascii=False))
                return self._回(_json.dumps(
                    {"ok": True, "输出": 输出, "进程": 进程页()}, ensure_ascii=False,
                    default=str))
            if self.path.split("?")[0] == "/api/logs/level":
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                号 = str(参.get("uin") or 参.get("账号") or "全部")
                名 = str(参.get("级别") or 参.get("level") or "")
                try:
                    结果 = 设级别(号, 名)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps(
                        {"ok": False, "message": "%s: %s" % (type(e).__name__, e)},
                        ensure_ascii=False))
                return self._回(_json.dumps(
                    {"ok": True, "账号": 结果["账号"],
                     "message": "已改成「%s」" % next(iter(结果["账号"].values()), 名),
                     "改到": "全部账号" if 结果["全部"] else "单个账号",
                     "状态": 级别状态()}, ensure_ascii=False))
            if self.path.split("?")[0] == "/api/debug/send":
                try:
                    长 = int(self.headers.get("Content-Length") or 0)
                    入 = _json.loads(self.rfile.read(长) or b"{}")
                except Exception:  # noqa: BLE001
                    入 = {}
                uin = str(入.get("uin") or "")
                if not uin:
                    return self._回(_json.dumps(
                        {"status": "failed", "message": "缺账号 uin"}, ensure_ascii=False))
                参数 = {k: 入[k] for k in ("cmd", "sub", "body", "名字", "超时") if k in 入}
                结果 = _调协议端(uin, "oidb_dump", 参数)
                return self._回(_json.dumps(结果, ensure_ascii=False, default=str))

            if self.path.split("?")[0] == "/api/configs":
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                    uin = str(参.get("uin") or "")
                    值 = 参.get("配置") or {}
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                if not uin.isdigit():
                    return self._回(_json.dumps({"ok": False, "message": "uin 不对"},
                                                ensure_ascii=False))
                try:
                    新 = 写账号配置(uin, 值)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "%s: %s"
                                                 % (type(e).__name__, e)}, ensure_ascii=False))
                输出 = "已写回 %s" % 账号配置路径(uin)
                if 参.get("重启"):
                    单元 = 协议端单元(uin, 值=新, 平台=新.get("平台") or "QQ")
                    完 = subprocess.run(["systemctl", "--user", "restart", 单元],
                                        capture_output=True, text=True, timeout=90)
                    输出 += "\n" + ("已重启 %s" % 单元 if 完.returncode == 0
                                    else "重启 %s 失败：%s" % (单元, (完.stderr or "").strip()))
                    # 登录态类平台（哔哩哔哩）：重启完把单元日志尾巴带回来 ——
                    # 换了 cookie 到底成没成，看的就是「身份：昵称（uid）」还是
                    # 「cookie 可能失效：nav 没返回 uid」，别让人再自己去翻日志。
                    if 层路径.段键们(新.get("平台") or "QQ"):
                        time.sleep(1.5)
                        行 = QQ能力._读服务(单元 + ".service", 12)
                        输出 += "\n—— %s 最近的日志 ——\n%s" % (单元, "\n".join(行) or "（读不到）")
                return self._回(_json.dumps({"ok": True, "配置": 新, "输出": 输出},
                                            ensure_ascii=False))
            if self.path.split("?")[0] == "/api/config":
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                值 = {}
                for k in 控制台配置键:
                    if k not in 参:
                        continue
                    v = 参[k]
                    if k in ("监听端口", "刷新间隔"):
                        try:
                            v = int(v)
                        except (TypeError, ValueError):
                            return self._回(_json.dumps(
                                {"ok": False, "message": "%s 要是个整数" % k}, ensure_ascii=False))
                    elif k in ("自动开浏览器", "注入后起协议端"):   # 自动注入是「按号名单」，不是布尔开关
                        v = "是" if v in (True, "是", "1", "true", "on") else "否"
                    值[k] = v
                try:
                    新 = 写控制台配置(值)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "%s: %s"
                                                 % (type(e).__name__, e)}, ensure_ascii=False))
                return self._回(_json.dumps({"ok": True, "配置": 新, "输出":
                                             "已写回 控制台/控制台配置.yaml。" +
                                             ("(改了地址/端口要重启控制台才生效："
                                              "systemctl --user restart persona-bridge-panel)"
                                              if ("监听端口" in 值 or "监听地址" in 值) else "")},
                                            ensure_ascii=False))
            if self.path.split("?")[0] in ("/api/new-account", "/api/new-role"):
                # 加号：填 uin 就行。索引先有号，QQ 什么时候登进来都行。
                # **建人格不在这儿**：人格是机器人那边的东西（:8100「人格设定」）。
                # 老名字 /api/new-role 收下但只建号，不建人格 —— 免得旧脚本静默走老路。
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                try:
                    号们 = _号们(参.get("账号") or 参.get("uin"))
                    平台 = str(参.get("平台") or "QQ").strip() or "QQ"
                    if not 号们:
                        raise RuntimeError("要填至少一个号（纯数字）—— 号本身就是 uin")
                    结果 = []
                    行 = []
                    for 号 in 号们:
                        try:
                            r = 建账号(号, 平台, str(参.get("投递") or "off").strip() or "off")
                            结果.append(r)
                            行.append("✓ %s | %s | 端口 %s | 单元 %s"
                                     % (号, r["平台"], r["端口"], r["服务单元"]))
                        except Exception as e:  # noqa: BLE001
                            结果.append({"uin": 号, "错误": str(e)})
                            行.append("❌ %s | %s: %s" % (号, type(e).__name__, e))
                    输出 = "\n".join(行) + "\n索引已同步"
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "输出": "%s: %s"
                                                 % (type(e).__name__, e)}, ensure_ascii=False))
                return self._回(_json.dumps({"ok": True, "输出": 输出, "结果": 结果},
                                           ensure_ascii=False, default=str))
            if self.path.split("?")[0] == "/api/auto-inject":
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                    uin = str(参.get("uin") or "")
                    开 = bool(参.get("开"))
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                if not uin.isdigit():
                    return self._回(_json.dumps({"ok": False, "message": "uin 不对"},
                                                ensure_ascii=False))
                try:
                    结果 = 设自动注入(uin, 开)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "输出": "%s: %s"
                                                 % (type(e).__name__, e)}, ensure_ascii=False))
                return self._回(_json.dumps({"ok": True, "输出": "%s 自动注入 %s · 名单 %s"
                                             % (uin, "开" if 开 else "关",
                                                " ".join(结果["名单"]) or "空"),
                                             "结果": 结果}, ensure_ascii=False))
            if self.path.split("?")[0] == "/api/auto-start":
                # 协议端开机自启开关（给轮询类 哔哩哔哩/抖音 用；QQ 走自动注入链，不用这个）。
                # POST {平台, 账号, 开} → 改配置白名单 + systemctl enable/disable。
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                    平台 = str(参.get("平台") or "")
                    账号 = str(参.get("账号") or "")
                    开 = bool(参.get("开"))
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                if not 平台 or not 账号:
                    return self._回(_json.dumps({"ok": False, "message": "缺 平台 / 账号"},
                                                ensure_ascii=False))
                try:
                    结果 = 设协议端自启(平台, 账号, 开)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "输出": "%s: %s"
                                                 % (type(e).__name__, e)}, ensure_ascii=False))
                return self._回(_json.dumps({"ok": True, "输出": "%s/%s 自启 %s · 名单 %s"
                                             % (平台, 账号, "开" if 开 else "关",
                                                " ".join("%s:%s" % (p, a) for p, a in 结果["名单"]) or "空"),
                                             "结果": 结果}, ensure_ascii=False))
            if self.path.split("?")[0] == "/api/resume-auto":
                # 「自动注入 已暂停」那个 chip 点一下 = 抹掉卸载留下的记号，
                # 不立刻注入：下一轮（≤5 秒）自动线程自己就挂上了。
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                    uin = str(参.get("uin") or "")
                    pid = int(参.get("pid") or 0)
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                if not uin.isdigit():
                    return self._回(_json.dumps({"ok": False, "message": "uin 不对"},
                                                ensure_ascii=False))
                try:
                    记暂停自动(pid, uin, False)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "输出": "%s: %s"
                                                 % (type(e).__name__, e)}, ensure_ascii=False))
                return self._回(_json.dumps(
                    {"ok": True, "输出": "%s 恢复自动注入 | 最多 5 秒自己挂上（不想等就按「注入」）"
                                        % uin}, ensure_ascii=False))
            if self.path.split("?")[0] in ("/api/unload", "/api/start", "/api/delete-account",
                                           "/api/stop-protocol"):
                长 = int(self.headers.get("Content-Length") or 0)
                try:
                    参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON"},
                                                ensure_ascii=False))
                路 = self.path.split("?")[0]
                if not 操作锁.acquire(blocking=False):
                    return self._回(_json.dumps(
                        {"ok": False, "输出": "上一个操作还在跑（注入/卸载一次只做一件）| 等它回话"},
                        ensure_ascii=False))
                try:
                    if 路 == "/api/delete-account":
                        uin = str(参.get("uin") or "")
                        # 2026-11-23 07:0x 事故：一个号目录凭空没了（`哔哩哔哩/` 空着），
                        # 事后谁也说不清是谁删的 —— 控制台日志只打启动行，暂停表在内存里，
                        # 零痕迹。从此每次删号都在 journal 里留一行：谁、何时、删哪个号。
                        print("[删号] %s uin=%s 来自 %s | UA=%s"
                              % (time.strftime("%Y-%m-%d %H:%M:%S"), uin,
                                 self.client_address[0],
                                 (self.headers.get("User-Agent") or "")[:70]), flush=True)
                        输出 = 删账号配置(uin)
                        try:
                            if uin.isdigit():
                                记暂停自动(0, uin, False)   # 号都没了，别留记号挡下次登录
                        except RuntimeError:
                            pass
                    elif 路 == "/api/stop-protocol":
                        输出 = 停协议端(str(参.get("uin") or ""))
                    else:
                        pid = int(参.get("pid") or 0)
                        进程 = next((p for p in 主进程们() if p["pid"] == pid), None)
                        if not 进程:
                            return self._回(_json.dumps(
                                {"ok": False, "message": "pid %d 不在了" % pid},
                                ensure_ascii=False))
                        账号 = 认账号(进程)
                        输出 = 卸载(pid) if 路 == "/api/unload" else 启动(pid)
                        # 卸载＝人的意思，不是故障：这一次 QQ 进程内自动注入别再挂回来
                        # （2026-11-22 报的"卸载完自己又注入"就是没这张表）。
                        # 注入 / 启动载荷＝你说这次要它，记号当场抹掉。
                        try:
                            if 账号:
                                记暂停自动(pid, 账号["uin"], 路 == "/api/unload")
                                if 路 == "/api/unload":
                                    输出 += ("\n已记下：%s 在本次 QQ 进程内不再自动注入 | "
                                           "要恢复按「注入」或卡片上那个「自动注入 已暂停」"
                                           % 账号["uin"])
                        except Exception as e:  # noqa: BLE001
                            输出 += "\n（暂停记号没写成：%s: %s）" % (type(e).__name__, e)
                except Exception as e:  # noqa: BLE001
                    return self._回(_json.dumps({"ok": False, "输出": "%s: %s"
                                                 % (type(e).__name__, e)}, ensure_ascii=False))
                finally:
                    操作锁.release()
                return self._回(_json.dumps({"ok": True, "输出": 输出}, ensure_ascii=False))
            if self.path.split("?")[0] != "/api/inject":
                return self._回(_json.dumps({"ok": False, "message": "没有这个路径"},
                                            ensure_ascii=False))
            长 = int(self.headers.get("Content-Length") or 0)
            try:
                参 = _json.loads(self.rfile.read(长).decode("utf-8") or "{}")
                pid = int(参.get("pid") or 0)
            except Exception:  # noqa: BLE001
                return self._回(_json.dumps({"ok": False, "message": "请求体要 JSON：{\"pid\": 123}"},
                                            ensure_ascii=False))
            进程 = next((p for p in 主进程们() if p["pid"] == pid), None)
            if not 进程:
                return self._回(_json.dumps({"ok": False, "message": "pid %d 不在了(QQ 关掉了？)" % pid},
                                            ensure_ascii=False))
            if not 操作锁.acquire(blocking=False):
                return self._回(_json.dumps(
                    {"ok": False, "输出": "上一个操作还在跑（注入/卸载一次只做一件）| 等它回话"},
                    ensure_ascii=False))
            try:
                输出 = 处理一个(进程)
                好 = "❌" not in 输出
            except Exception as e:  # noqa: BLE001
                输出, 好 = "%s: %s" % (type(e).__name__, e), False
            finally:
                操作锁.release()
            if 好:
                # 你手点了「注入」＝这一次你要它：把上次「卸载」留下的暂停记号抹掉
                try:
                    账号 = 认账号(进程)
                    if 账号:
                        记暂停自动(pid, 账号["uin"], False)
                except Exception:  # noqa: BLE001
                    pass
            return self._回(_json.dumps({"ok": 好, "输出": 输出}, ensure_ascii=False))

    # 没有总开关：名单里有谁就自动挂谁，名单空就一个都不挂。
    # 三件事必须同时成立才动手：
    #   ① 在自动注入名单里（人的配置）
    #   ② 没被手按过「卸载」（人的临时意思，见 工具/注入.py 暂停自动注入()）
    #   ③ 抢得到操作锁（跟手动注入/卸载串成一条，不并发上 ptrace）
    if True:

        def _自动():
            上次名单 = None
            上次让路 = []
            while True:
                # 名单**每轮重读**：以前只在启动时读一次，于是控制台上把开关关掉了，
                # 卸载之后照旧按旧名单挂回去，看着像"关了还自动注入"。
                白名单 = 自动注入白名单()
                名单 = "、".join(白名单) or "空 · 点号后面的「自动注入」开关加进来"
                if 名单 != 上次名单:
                    print("[自动] 自动注入名单：%s" % 名单, flush=True)
                    上次名单 = 名单
                暂停 = 暂停自动注入()
                待挂 = [a for a in 列清单()
                        if (not a["已注入"]) or (not a.get("载荷在跑", True))]
                待挂 = [a for a in 待挂 if str(a["账号"]) in 白名单]
                让路 = [a for a in 待挂 if (a["pid"], str(a["账号"])) in 暂停]
                待挂 = [a for a in 待挂 if (a["pid"], str(a["账号"])) not in 暂停]
                让路名单 = sorted((a["pid"], str(a["账号"])) for a in 让路)
                if 让路名单 and 让路名单 != 上次让路:
                    print("[自动] 让路（手按过卸载）：%s"
                          % "、".join("%s@%d" % (u, p) for p, u in 让路名单), flush=True)
                上次让路 = 让路名单
                if 待挂:
                    进程 = next((p for p in 主进程们() if p["pid"] == 待挂[0]["pid"]), None)
                    # 手动注入/卸载正在跑 → 这一轮不动手，等下一轮。
                    # 以前这里不拿锁，等于跟控制台上的手按动作同时 ptrace（真崩 QQ 的时序）。
                    if 进程 and 操作锁.acquire(blocking=False):
                        try:
                            print("[自动] " + 处理一个(进程).replace("\n", " | "), flush=True)
                        except Exception as e:  # noqa: BLE001
                            print("[自动] 失败：%s: %s" % (type(e).__name__, e), flush=True)
                        finally:
                            操作锁.release()
                time.sleep(5)
        threading.Thread(target=_自动, daemon=True).start()

    服 = ThreadingHTTPServer((地址, 端口), 处理)
    网址 = "http://%s:%d/" % (地址, 端口)
    print("[控制台] %s  (配置：控制台/控制台配置.yaml；Ctrl-C 退出)" % 网址, flush=True)
    if 开浏览器:
        _开(网址)
    try:
        服.serve_forever()
    except KeyboardInterrupt:
        print("\n[控制台] 关了")
    服.server_close()
    return 0



if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="连接控制台（平台 / 账号）")
    ap.add_argument("--端口", type=int, default=0, help="临时覆盖 控制台配置.yaml 的监听端口")
    ap.add_argument("--地址", default="", help="临时覆盖监听地址")
    ap.add_argument("--不开浏览器", dest="不开", action="store_true")
    ap.add_argument("--开浏览器", dest="不开", action="store_false")
    ap.set_defaults(不开=None)
    a = ap.parse_args()
    sys.exit(网页(a.端口, a.地址, a.不开))
