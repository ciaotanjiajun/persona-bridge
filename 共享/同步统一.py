#!/usr/bin/env python3
"""把 连接/共享/统一.js 内联进两个控制台的 index.html。

为什么不走 /assets/ 外链：两个 服务.py 的静态白名单是**代码里的字面量表**，
加一条就要重启两个控制台（机器人那个一重启就吃消息，用户的硬规矩是少重启）。
index.html 本身是每次请求现读现发的，所以内联进去改完刷新就生效，一个都不用重启。

两边工程仍然互相独立：只共用这一个源文件，各自内联一份到自己的页面里。

用法：
    python3 连接/共享/同步统一.py          # 同步
    python3 连接/共享/同步统一.py --查      # 只查两边是不是已经是最新的
"""
import io
import os
import sys

根 = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
源 = os.path.join(根, "连接", "共享", "统一.js")

页们 = [
    os.path.join(根, "机器", "控制台", "index.html"),
    os.path.join(根, "连接", "面板", "index.html"),
]

起 = "<!-- 统一前端层：开始（由 连接/共享/同步统一.py 从 连接/共享/统一.js 生成，别手改这一段） -->"
止 = "<!-- 统一前端层：结束 -->"
外链 = '<script src="/assets/统一.js"></script>'


def 块(正文):
    return "%s\n<script>\n%s\n</script>\n%s" % (起, 正文.rstrip("\n"), 止)


def main():
    查 = "--查" in sys.argv
    with io.open(源, encoding="utf-8") as f:
        正文 = f.read()
    新块 = 块(正文)
    坏 = 0
    for 页 in 页们:
        with io.open(页, encoding="utf-8") as f:
            文 = f.read()
        if 起 in 文 and 止 in 文:
            头 = 文.split(起, 1)[0]
            尾 = 文.split(止, 1)[1]
            目标 = 头 + 新块 + 尾
        elif 外链 in 文:
            目标 = 文.replace(外链, 新块, 1)
        else:
            目标 = 文
            坏 += 1
            print("!! %s 里找不到标记，也没找到外链，跳过" % 页)
            continue
        if 目标 == 文:
            print("=  %s 已经是最新" % 页)
            continue
        if 查:
            坏 += 1
            print("*  %s 需要同步" % 页)
            continue
        with io.open(页, "w", encoding="utf-8") as f:
            f.write(目标)
        print("+  %s 已同步（%d 字节）" % (页, len(新块)))
    return 1 if 坏 else 0


if __name__ == "__main__":
    sys.exit(main())
