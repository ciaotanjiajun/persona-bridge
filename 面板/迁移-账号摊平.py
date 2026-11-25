#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""迁移-账号摊平.py —— 把 连接/人格/<人格>/<平台>/<号>/ 摊成 连接/账号/<平台>/<号>/。

## 为什么要摊

2026-11-24 用户定的：**协议端只连接，不分人格**。人格是「她是谁」，只归机器人
（机器/数据/<名>/）；连接这一侧只回答「哪几个号、各占哪个端口、喂给谁」。
按人格分的旧目录让同一个号在两端各有一套说法，改一端另一端就对不上。

## 这个脚本做什么

1. 连接/人格/<人格>/<平台>/<号>/  →  连接/账号/<平台>/<号>/
2. 连接/人格/账号索引.yaml        →  连接/账号索引.yaml（列里去掉「人格」那列，铺平）
3. 连接/人格/<人格>/人格.yaml     →  备份/<时间>/人格登记/<人格>.yaml（连接侧不再记人格）
4. 空掉的 连接/人格/ 目录整个删掉（只在确实空了的时候）

**号目录是移动，不是复制**：里面的 运行时/ 软链、日志、QQ配置 都跟着走，
所以是先停协议端再迁、迁完再起（脚本只做文件，不动 systemd）。

## 怎么用

    python3 连接/共享/迁移-账号摊平.py --预演     # 只说要动什么，不动
    python3 连接/共享/迁移-账号摊平.py            # 真迁（先自己 stop 协议端）

可以重跑：已经摊平过的话它会说「没有旧结构」，然后什么都不做。
"""

import os
import shutil
import sys
import time

本层 = os.path.dirname(os.path.abspath(__file__))          # 连接/共享
连接根 = os.path.dirname(本层)                             # 连接
Bot根 = os.path.dirname(连接根)                             # Bot

人格根 = os.path.join(连接根, "人格")
账号根 = os.path.join(连接根, "账号")
旧索引 = os.path.join(人格根, "账号索引.yaml")
新索引 = os.path.join(连接根, "账号索引.yaml")
备份根 = os.path.join(Bot根, "备份")


def 旧账号们():
    """[(人格, 平台, 号, 路径)] —— 旧结构下所有带 账号信息.yaml 的目录。"""
    出 = []
    try:
        人目录们 = sorted(os.listdir(人格根))
    except OSError:
        return 出
    for 人 in 人目录们:
        人目录 = os.path.join(人格根, 人)
        if not os.path.isdir(人目录):
            continue
        for 软 in sorted(os.listdir(人目录)):
            软目录 = os.path.join(人目录, 软)
            if not os.path.isdir(软目录):
                continue
            for 号 in sorted(os.listdir(软目录)):
                目 = os.path.join(软目录, 号)
                if os.path.isfile(os.path.join(目, "账号信息.yaml")):
                    出.append((人, 软, 号, 目))
    return 出


def _还有旧壳():
    """旧结构里还剩「不带号的空壳目录 / 人格.yaml」吗（迁过一次之后常见）。"""
    if not os.path.isdir(人格根):
        return False
    for 人 in os.listdir(人格根):
        目 = os.path.join(人格根, 人)
        if os.path.isfile(目):
            return True
        if os.path.isdir(目):
            for 软 in os.listdir(目):
                子 = os.path.join(目, 软)
                if os.path.isfile(子):
                    return True
                if os.path.isdir(子) and not os.listdir(子):
                    return True
    return False


def 铺平索引(路):
    """账号索引.yaml 里那段自动生成的表：去掉第一列「人格」，标题也改。"""
    try:
        with open(路, encoding="utf-8") as f:
            行们 = f.read().splitlines()
    except OSError:
        return []
    出 = []
    for 行 in 行们:
        if 行.startswith("# 人格 | 平台 | uin | 端口 | 投递"):
            出.append("# 平台 | uin | 端口 | 投递")
            continue
        if 行.startswith("#") or not 行.strip():
            出.append(行)
            continue
        段 = [x.strip() for x in 行.split("|")]
        # 旧行：人格 | 平台 | uin | 端口 x | 投递 y  → 去掉第一段
        if len(段) >= 5:
            出.append(" | ".join(段[1:]))
        else:
            出.append(行)
    return 出


def main():
    预演 = "--预演" in sys.argv
    条们 = 旧账号们()
    if not 条们 and not os.path.isfile(旧索引) and not _还有旧壳():
        print("没有旧结构：连接/人格/ 下没有号，也没看到 账号索引.yaml")
        print("（已经摊平过了就不用再跑这个脚本）")
        return 0

    印 = (lambda *a: print(*a, end="")) if False else print
    印("找到 %d 个号要摊平：" % len(条们))
    for 人, 软, 号, _目 in 条们:
        印("  「%s」%s/%s  →  连接/账号/%s/%s" % (人, 软, 号, 软, 号))

    冲突 = []
    for _人, 软, 号, _目 in 条们:
        目标 = os.path.join(账号根, 软, 号)
        if os.path.exists(目标):
            冲突.append(目标)
    if 冲突:
        print("!! 目标已经存在，先人工看一眼再跑：")
        for 路 in 冲突:
            print("   ", 路)
        return 2

    if 预演:
        print("--预演：什么都没动。去掉 --预演 就真迁。")
        return 0

    os.makedirs(账号根, exist_ok=True)
    时 = time.strftime("%Y%m%d-%H%M%S")
    登记备份 = os.path.join(备份根, 时, "人格登记")
    for 人, 软, 号, 目 in 条们:
        目标 = os.path.join(账号根, 软, 号)
        os.makedirs(os.path.dirname(目标), exist_ok=True)
        shutil.move(目, 目标)
        印("+  已移 %s/%s" % (软, 号))

    # 人格.yaml：连接侧不再记人格，文件先收进备份，别直接删
    for 人 in sorted(os.listdir(人格根)) if os.path.isdir(人格根) else []:
        了 = os.path.join(人格根, 人, "人格.yaml")
        if os.path.isfile(了):
            os.makedirs(登记备份, exist_ok=True)
            shutil.copy2(了, os.path.join(登记备份, "%s.yaml" % 人))
            印("+  人格登记备份 %s → %s" % (人, 登记备份))

    if os.path.isfile(旧索引):
        行们 = 铺平索引(旧索引)
        if os.path.isfile(新索引):
            印("=  %s 已经在了，旧的那份只留备份" % 新索引)
        else:
            with open(新索引, "w", encoding="utf-8") as f:
                f.write("\n".join(行们) + "\n")
            印("+  索引 %s → %s" % (旧索引, 新索引))
        os.makedirs(登记备份, exist_ok=True)
        shutil.copy2(旧索引, os.path.join(登记备份, "账号索引.yaml"))
        os.remove(旧索引)

    # 人格.yaml 已经收进备份了，连接侧不再留这一层登记 —— 删掉
    for 人 in sorted(os.listdir(人格根)) if os.path.isdir(人格根) else []:
        了 = os.path.join(人格根, 人, "人格.yaml")
        if os.path.isfile(了):
            os.remove(了)
            印("-  已删登记 %s（备份里有）" % 了)

    # 旧壳逐层清：从最深的空目录往上删，只删真的空了的
    for _ in range(4):
        删了 = 0
        for 根, 目录们, 文件们 in os.walk(人格根, topdown=False):
            if 根 == 人格根:
                continue
            if not os.listdir(根):
                try:
                    os.rmdir(根)
                    删了 += 1
                except OSError:
                    pass
        if not 删了:
            break
    try:
        if os.path.isdir(人格根) and not os.listdir(人格根):
            os.rmdir(人格根)
            印("-  空目录 %s（连接层不再有人格这一层）" % 人格根)
    except OSError:
        pass

    print("摊平完成。协议端记得重新起一遍：")
    print("    systemctl --user restart persona-bridge-qq")
    print("    systemctl --user restart 'persona-bridge-bili@<uin>'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
