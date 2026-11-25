#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""现场生成.py —— 在「实际部署机」上探一遍，生成这台机器专属的绑定

分工：
    接口目录.json   通用（随包走）：动作怎么走、服务/方法/命令叫什么。跨平台一致，不用重建。
    本机绑定.json   现场生成（不进包）：这台机器上这个符号在不在、地址在哪、版本支不支持。

本脚本只干后者 + 体检。它不会去猜映射、不会把没确认的东西标成可用。

用法：
    python3 构建/现场生成.py                       # 自动找 QQ 目录
    python3 构建/现场生成.py --wrapper <路径>
    python3 构建/现场生成.py --只体检               # 不写文件
"""

import argparse
import importlib.util
import json
import os
import platform
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))   # 构建/ 在 宿主层/ 下，ROOT=QQ根
目录路径 = os.path.join(ROOT, "协议层", "接口目录.json")
绑定路径 = os.environ.get("QQHOOK_本机绑定") or os.path.join(ROOT, "宿主层", "本机绑定.json")

默认候选 = [
    "/opt/apps/linux.qq.com/files/resources/app/wrapper.node",
    "/opt/QQ/resources/app/wrapper.node",
    os.path.join(ROOT, "wrapper.node"),
]


def 载入体检():
    spec = importlib.util.spec_from_file_location(
        "样本先验", os.path.join(HERE, "样本先验.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def 找文件(指定):
    if 指定:
        return 指定 if os.path.isfile(指定) else None
    for p in 默认候选:
        if os.path.isfile(p):
            return p
    return None


def 打开镜像(体检, path):
    with open(path, "rb") as f:
        b = f.read()
    if b[:4] == b"\x7fELF":
        return 体检.ElfImage(path, b)
    return 体检.PeImage(path, b)


def 建索引(img):
    """数据段字符串集合 + trpc 命令集合 + 符号/导出集合。"""
    串 = set()
    for _off, raw in img.cstrings():
        try:
            串.add(raw.decode("latin1"))
        except Exception:  # noqa: BLE001
            continue
    命令 = {s for s in 串 if s.startswith(("trpc.", "trpcs.")) and len(s) <= 120 and " " not in s}
    名字 = set(img.symbols) | set(img.exports)
    return 串, 命令, 名字


def 判定(条目, 通路, 命令, 串, 命令集, 名字):
    """本机到底有没有这条。只报「名字在不在」，不报「能不能调」。"""
    if 通路 == "trpc":
        if 命令 in 命令集:
            return True, "trpc 命令名在 .rodata 实证存在"
        return False, "本机 .rodata 里没有这条 trpc 命令"
    # jsapi：方法名通常以字符串出现在数据段（JS 绑定时按名字注册）
    次数 = 1 if 命令 in 串 else 0
    if 次数 or any(命令 in n for n in 名字):
        return True, "方法名在本机可见；能否调用仍需活 session 确认"
    return False, "本机数据段与符号表里都没有这个方法名"


def main():
    ap = argparse.ArgumentParser(description="部署机现场生成：体检 + 本机绑定")
    ap.add_argument("--wrapper", help="wrapper.node / QQNT.dll 路径")
    ap.add_argument("--只体检", action="store_true", help="只打印，不写绑定文件")
    args = ap.parse_args()

    系统, 架构 = platform.system(), platform.machine()
    print("[现场生成] 宿主 %s/%s · Python %s" % (系统, 架构, platform.python_version()))
    if not (系统 == "Linux" and 架构 in ("x86_64", "amd64")):
        print("[现场生成] ⚠ 本仓库平台层目前只实现 Linux x86_64；"
              "这台机器要先按《通用包.md》第三节自举、第四节补原语")

    路径 = 找文件(args.wrapper)
    if not 路径:
        print("[现场生成] ✗ 找不到 wrapper.node，用 --wrapper 指定，例如：")
        print("              /opt/apps/linux.qq.com/files/resources/app/wrapper.node")
        print("            Windows：<安装目录>\\resources\\app\\wrapper.node")
        return 2

    体检 = 载入体检()
    img = 打开镜像(体检, 路径)
    print("[现场生成] 文件 %s [%s] %.1f MB · 符号 %d · 导出 %d · 导入 %d"
          % (路径, img.fmt, img.size / 1048576.0,
             len(img.symbols), len(img.exports), len(img.imports)))

    结果 = [体检.check_rule(img, n, k, nd) for n, k, nd in 体检.RULES]
    活 = sum(1 for r in 结果 if r["hit"])
    print("\n— 锚点 —")
    for r in 结果:
        print("  %s %-4s %-24s %s" % ("✅" if r["hit"] else "❌", r["kind"], r["rule"], r["detail"]))
    print("  存活 %d/%d" % (活, len(结果)))
    关键 = 体检.CRITICAL_SYMBOL
    归属 = ("导出表（注册方）" if 关键 in img.exports
            else "导入表（使用方）" if any(i.split("!")[-1] == 关键 for i in img.imports)
            else "❌ 未找到")
    print("  关键符号 %s：%s" % (关键, 归属))

    串, 命令集, 名字 = 建索引(img)
    print("\n— 接口面 —")
    print("  数据段字符串 %d 条 · trpc 命令 %d 条" % (len(串), len(命令集)))

    目录 = {}
    try:
        with open(目录路径, encoding="utf-8") as f:
            目录 = json.load(f).get("动作") or {}
    except FileNotFoundError:
        print("  ⚠ 没有 接口目录.json（通用包本该自带），只做体检")
    except Exception as e:  # noqa: BLE001
        print("  ⚠ 接口目录.json 读不了：%s" % e)

    绑定 = {}
    print("\n— 按通用目录逐条核对本机 —")
    for 动作, 条目 in sorted(目录.items()):
        通路 = 条目.get("通路")
        if 通路 == "local":
            continue
        命令 = 条目.get("方法") if 通路 == "jsapi" else 条目.get("命令")
        if not 命令:
            绑定[动作] = {"通路": 通路, "命令": None, "存在": False,
                          "证据": "目录里还没填命令名"}
            print("  · %-22s 目录里没填命令名" % 动作)
            continue
        在, 证据 = 判定(条目, 通路, 命令, 串, 命令集, 名字)
        绑定[命令] = {"通路": 通路, "命令": 命令, "存在": 在, "证据": 证据,
                       "动作": 动作}
        print("  %s %-22s %-12s %s" % ("✅" if 在 else "❌", 动作, 通路, 证据[:48]))

    print("\n— 缺口 —")
    缺 = []
    if 活 < len(结果):
        缺.append("锚点缺 %d 条：%s" % (len(结果) - 活,
                                    "、".join(r["rule"] for r in 结果 if not r["hit"])))
    缺.append("编解码层：动作 → NT 包 的字段映射还没接（要活的 session/msgService 才能探）")
    缺.append("jsapi 类只核了「名字在不在」，「能不能调」要等 JS 桥拿到活实例")
    for x in 缺:
        print("  · " + x)

    if args.只体检:
        print("\n[现场生成] --只体检，未写文件")
        return 0

    表 = {
        "版本": 1,
        "生成时间": time.strftime("%Y-%m-%d %H:%M:%S"),
        "生成工具": "构建/现场生成.py",
        "宿主": {"系统": 系统, "架构": 架构, "Python": platform.python_version(),
                 "文件": 路径, "格式": img.fmt},
        "体检": {"锚点": "%d/%d" % (活, len(结果)),
                 "缺失": [r["rule"] for r in 结果 if not r["hit"]],
                 "关键符号": {关键: 归属},
                 "trpc命令数": len(命令集)},
        "命令": 绑定,
    }
    with open(绑定路径, "w", encoding="utf-8") as f:
        json.dump(表, f, ensure_ascii=False, indent=2)
    存 = sum(1 for v in 绑定.values() if v.get("存在"))
    print("\n[现场生成] 已写 %s（%d/%d 条在本机找到；找不到的一律如实说不支持）"
          % (绑定路径, 存, len(绑定)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
