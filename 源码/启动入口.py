#!/usr/bin/env python3
"""启动入口.py —— 容器化启动入口：按平台 + 账号起对应协议端。

容器里没 systemd，所以不走 `启动.sh`（它调 systemctl）。
跟 `启动.sh` 一致的逻辑：把 --平台 / --账号 翻译成对应协议端，前台跑。

用法：
    python3 启动入口.py --平台 QQ --账号 1508472365
    python3 启动入口.py --平台 哔哩哔哩 --账号 3747577092640393
    python3 启动入口.py --平台 抖音  --账号 3911427406435783

平台（大小写不敏感，别名认）：QQ / qq / 哔哩哔哩 / bili / 抖音 / dy
账号：QQ 号 / 平台 uid。不传就取 账号/<平台>/ 下第一个目录。

各平台协议端形态（2026-12-10 更新）：
- QQ        → Rust `qq-protocol` 二进制（Python 协议端已删，走环境变量 QQ_ACCOUNT）
- 哔哩哔哩/抖音 → 仍是 Python `协议端.py`（走命令行 --账号）
"""
import argparse
import os
import sys


def _平台目录(平台):
    表 = {"qq": "QQ", "哔哩哔哩": "哔哩哔哩", "bili": "哔哩哔哩",
          "抖音": "抖音", "dy": "抖音"}
    目 = 表.get(str(平台 or "").lower()) or 表.get(str(平台 or ""))
    if not 目:
        print("不认识的平台：%s（用 QQ / 哔哩哔哩 / 抖音）" % 平台, file=sys.stderr)
        sys.exit(2)
    return 目


def _默认账号(平台目):
    根 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "账号", 平台目)
    try:
        for 名 in sorted(os.listdir(根)):
            if os.path.isdir(os.path.join(根, 名)):
                return 名
    except OSError:
        pass
    return ""


def _起QQ(本层, 账号):
    """QQ 走 Rust qq-protocol 二进制：设环境变量后 execv。

    Rust 端读 QQ_ACCOUNT/QQ_NICKNAME/BOT_URL/QQ_ACTION_PORT/QQ_ACTION_TOKEN/
    QQ_RUNTIME_DIR，除 QQ_ACCOUNT 外都有默认值，故只必设账号。
    """
    二进制 = os.path.join(本层, "协议库", "qq-protocol")
    if not os.path.isfile(二进制):
        print("找不到 Rust 协议端二进制：%s（先 cargo build --release）" % 二进制,
              file=sys.stderr)
        sys.exit(1)

    os.chdir(本层)  # 跟 启动.sh 一致：WorkingDirectory = 协议层
    env = dict(os.environ)
    env.setdefault("QQ_ACCOUNT", 账号)
    # 其余走 Rust 默认（昵称/投递地址/动作端口/运行时目录），要定制就外面 export
    print("启动 QQ/%s 协议端（Rust qq-protocol）…" % 账号)
    os.execve(二进制, [二进制], env)


def _起Python(本层, 账号):
    """哔哩哔哩/抖音 仍走 Python 协议端.py（--账号 命令行）。
    协议端.py 在 协议层/协议库/ 下（多一层 协议/），别写成 协议层/协议端.py。"""
    端 = os.path.join(本层, "协议库", "协议端.py")
    if not os.path.isfile(端):
        print("找不到 %s" % 端, file=sys.stderr)
        sys.exit(1)
    os.chdir(本层)         # WorkingDirectory = 协议层（跟真机一致，别改成 协议/）
    sys.path.insert(0, os.path.join(本层, "协议库"))
    print("启动 %s/%s 协议端…" % (os.path.basename(os.path.dirname(本层)), 账号))
    os.execv(sys.executable, [sys.executable, 端, "--账号", 账号])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--平台", default="QQ", help="QQ / 哔哩哔哩 / 抖音")
    ap.add_argument("--账号", default="", help="QQ 号 / 平台 uid。留空取第一个")
    args = ap.parse_args()

    平台目 = _平台目录(args.平台)
    账号 = args.账号 or _默认账号(平台目)
    if not 账号:
        print("账号/%s/ 下没有目录，没法起" % 平台目, file=sys.stderr)
        sys.exit(1)

    本层 = os.path.join(os.path.dirname(os.path.abspath(__file__)), 平台目, "协议层")

    if 平台目 == "QQ":
        _起QQ(本层, 账号)      # Rust qq-protocol
    else:
        _起Python(本层, 账号)  # 哔哩哔哩 / 抖音：Python 协议端.py


if __name__ == "__main__":
    main()
