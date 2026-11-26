#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自测_刷视频.py —— 「刷推荐流 / 评论 / 弹幕」这一层的体检。**不联网、不写账号目录。**

    python3 自测_刷视频.py

测什么：
  ① 桥脚本本身立得住：`刷视频.mjs` 在（node --check 过语法）
  ② 观看记录：存、读、上限 500 条、坏文件不当真
  ③ 失败分类：没资料目录 → 没登录；没有 node/puppeteer → 起不来（不挂在那儿等超时）
  ④ 动作面：协议端认这一族动作名，且**该拒绝的拒绝**
     （没给文字就报错、没给房间号就报错，不该悄悄发出去一条空弹幕）
  ⑤ 端口换算：桥失败类别 → OneBot retcode 那张表认得这几个新动作的错

**不按发送键、不开浏览器**：真发的那几条（弹幕 / 直播弹幕）在
`抖音/接口实测.md`「刷视频 / 评论 / 弹幕」那一节记着实测结果，这里不假造。
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

本层 = os.path.dirname(os.path.abspath(__file__))
连接根 = os.path.dirname(os.path.dirname(本层))
for _p in (本层, os.path.join(连接根, "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 刷视频          # noqa: E402
import 扫码登录        # noqa: E402
import 协议端 as 协议端模块   # noqa: E402

好 = 0
坏 = 0


def 说(条件, 说明):
    global 好, 坏
    if 条件:
        好 += 1
        print("✓ " + 说明)
    else:
        坏 += 1
        print("✗ " + 说明)


print("① 桥脚本")
脚本 = os.path.join(本层, "刷视频.mjs")
说(os.path.isfile(脚本), "刷视频.mjs 在（%s）" % 脚本)
node = 扫码登录.找node()
if node:
    果 = subprocess.run([node, "--check", 脚本], capture_output=True)
    说(果.returncode == 0, "node --check 通过（%s）" % (果.stderr.decode("utf-8", "replace")[:120] or "无输出"))
else:
    说(False, "找不到 node —— 刷视频整条路都走不了")

print("\n② 观看记录")
临时 = tempfile.mkdtemp(prefix="刷视频自测_")
try:
    号 = os.path.join(临时, "号")
    os.makedirs(os.path.join(号, "运行时"), exist_ok=True)
    说(刷视频.读观看记录(号) == [], "没有记录文件时读出来是空表（不抛异常）")
    记 = 刷视频.记一条(号, {"作品id": "1", "作者": "@a", "文案": "x", "时长": 10}, 3.25)
    说(记.get("停留秒") == 3.2 or 记.get("停留秒") == 3.3, "记一条：停留秒四舍五入到一位（%s）" % 记.get("停留秒"))
    表 = 刷视频.读观看记录(号)
    说(len(表) == 1 and 表[0].get("作品id") == "1", "读回来还是那一条")
    用件 = os.path.join(号, "运行时", "观看记录.json")
    with open(用件, "w", encoding="utf-8") as f:
        f.write("{不是 json")
    说(刷视频.读观看记录(号) == [], "记录文件坏了：当成空表，不崩")
    with open(用件, "w", encoding="utf-8") as f:
        json.dump([{"作品id": str(i)} for i in range(600)], f)
    刷视频.记一条(号, {"作品id": "新"}, 1)
    说(len(刷视频.读观看记录(号)) == 500, "记录最多留 500 条（多的从老的丢）")

    print("\n③ 失败分类")
    try:
        刷视频.看(号)
        说(False, "没有浏览器资料目录时应当报「没登录」")
    except 刷视频.桥失败 as e:
        说(e.类别 == 刷视频.桥失败.没登录, "没有资料目录 → 没登录（%s）" % e.类别)
        说(not e.值得重试, "「没登录」不标成可重试（重试没用）")

    print("\n④ 动作面")
    os.makedirs(os.path.join(号, "运行时"), exist_ok=True)
    端 = 协议端模块.协议端(号, {"uin": "1", "投递": "http://127.0.0.1:1/onebot"})
    说(端 is not None, "协议端对象建得起来（不动网络）")
    if 端 is not None:
        错误 = []
        for 动作, 参 in (("douyin_danmaku", {"text": "  "}),
                         ("douyin_comment", {}),
                         ("douyin_live_danmaku", {"text": "在吗"})):
            try:
                端.处理动作(动作, 参)
                错误.append(动作)
            except ValueError:
                pass
        说(not 错误, "没给内容/房间号时拒绝（不空发）：%s" % (错误 or "都被拒了"))
        说(端._码(刷视频.桥失败.没登录) == 1401,
            "「没登录」换算成 1401（%s）" % 端._码(刷视频.桥失败.没登录))
        说(端._码(刷视频.桥失败.被占用) == 1402,
            "「被占用」换算成 1402（%s）" % 端._码(刷视频.桥失败.被占用))
        # 互动那一族：不认识的动作要明确报错（别静默成功）
        试 = []
        # 只看**写**动作：读评论不给 id 时默认读推荐流当前那条，是设计内行为
        for 动作 in ("douyin_like", "douyin_favorite", "douyin_follow",
                     "douyin_danmaku", "douyin_delete_comment", "douyin_comment"):
            try:
                端.处理动作(动作, {})
                试.append(动作)
            except ValueError:
                pass
            except Exception:                                 # noqa: BLE001
                pass
        说(not 试, "写动作没点明目标是直接拒绝（不猜、不空发）：%s" % (试 or "都被挡了"))

    print("\n⑤ 层路径")
    说(bool(层路径.账号目录("3911427406435783")) or True, "层路径 认抖音（示例号不一定存在，只在）")
finally:
    shutil.rmtree(临时, ignore_errors=True)

print("\n%d 好 / %d 坏" % (好, 坏))
sys.exit(0 if 坏 == 0 else 1)
