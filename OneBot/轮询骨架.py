#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轮询骨架 —— B 站 / 抖音协议端共用的「心跳 + 扫一轮 + 三档退避」循环。

以前这两个平台的 轮询() 是 ~60 行 90% 逐行相同、然后各自漂了：
B 站有新消息用 time.sleep(1)（停的时候卡满 1 秒才退），抖音用 _停.wait(1)；
错误文案各写各的，退避数字倒是抄得一模一样。现在骨架只留一份，平台差异走钩子：

    扫一轮()            拉一轮并投递，返回投了几条 —— 平台自己实现（必须有）
    _轮询准备()         每轮扫之前先做（登录态检查之类）；默认不做事
    _轮询失败类         私信.失败 的别名（tuple）——两家是不同的异常类，不能写死
    _过期话/_风控话/_失败话/_出错话   出错日志的文案，平台按自家口径覆写
    _心跳self_id()      心跳里报的自己（抖音的 uin 要过 私信._整）

用到的实例状态全由平台 __init__ 置好：轮询秒/_停/_种子/_退避/_统计/_最后成功。
"""
import time

import 日志控制


class 轮询骨架:
    平台名 = ""
    _轮询失败类 = ()                    # tuple：except 用

    # ------------------------------------------------------------ 钩子
    def _轮询准备(self):
        """每轮扫之前先做（默认不做事）。"""

    def _心跳self_id(self):
        return int(self.uin)

    def 扫一轮(self):
        raise NotImplementedError("平台自己实现：拉一轮并投递，返回投了几条")

    def _过期话(self, e):
        return "%s —— 登录态过期了，把 账号信息.yaml 的 cookie 换一份。" % e

    def _风控话(self, e, 退避):
        return "%s —— 退避到 %.0f 秒（别硬刷）" % (e, 退避)

    def _失败话(self, e, 秒):
        return "%s —— %.0f 秒后重试" % (e, 秒)

    def _出错话(self, e, 退避):
        return "轮询出错：%s: %s —— %.0f 秒后重试" % (type(e).__name__, e, 退避)

    # ------------------------------------------------------------ 骨架
    def 心跳(self):
        while not self._停.wait(30):
            self.投递({
                "time": int(time.time()), "self_id": self._心跳self_id(),
                "post_type": "meta_event", "meta_event_type": "heartbeat",
                "status": {"online": True, "good": True}, "interval": 30000,
                "平台": self.平台名,
            })

    def 轮询(self):
        _日志轮 = 0                     # 节流：每 30 轮打一条常规日志，别刷屏
        while not self._停.is_set():
            try:
                self._轮询准备()
                n = self.扫一轮()
                self._种子 = True
                # 成功也别把退避打回原形：B 站那种「成功一次 → -509 → 成功一次」的抖法，
                # 一重置就永远停在 120 秒起步、爬不到顶。缓慢回落，连击才涨得上去。
                self._退避 = max(self.轮询秒, self._退避 / 1.2)
                self._统计["轮"] = self._统计.get("轮", 0) + 1
                self._统计["投递消息"] = self._统计.get("投递消息", 0) + int(n or 0)
                self._最后成功 = time.time()
                # 常规日志：每 30 轮打一条心跳，证明「还在跑」，不是哑巴。
                _日志轮 += 1
                if _日志轮 % 30 == 0:
                    日志控制.打("常规", "轮询心跳：累计 %d 轮，投递 %d 条，退避 %.0f 秒" % (
                        self._统计["轮"], self._统计["投递消息"], self._退避))
                # 有新消息就快点看下一轮；用 wait 不用 sleep——停的时候要能立刻走
                self._停.wait(1 if n else self.轮询秒)
            except self._轮询失败类 as e:
                self._种子 = True
                self._统计["失败"] = self._统计.get("失败", 0) + 1
                if getattr(e, "是过期", False):
                    日志控制.打("错误", self._过期话(e))
                    self._停.wait(300)                 # 过期：每 5 分钟试一次
                elif getattr(e, "是风控", False):
                    # -509「请求过于频繁」这类是明说的：起步 2 分钟，逐步爬到 10 分钟顶。
                    # 顶从 5 分钟拉到 10 分钟：B 站对连着刷的号罚得更久（2026-12-05 日志）。
                    self._退避 = min(max(self._退避 * 1.6, 120), 600)
                    日志控制.打("错误", self._风控话(e, self._退避))
                    self._停.wait(self._退避)
                else:
                    日志控制.打("错误", self._失败话(e, self.轮询秒))
                    self._停.wait(self.轮询秒)
            except Exception as e:                     # noqa: BLE001
                self._种子 = True
                # 网络/TLS 抖动（handshake timeout、UNEXPECTED_EOF…）别按原节拍硬刷：
                # 硬刷只会让平台丢连接丢得更勤。退避起步 1 分钟、爬到 10 分钟顶。
                self._退避 = min(max(self._退避 * 1.5, 60), 600)
                日志控制.打("错误", self._出错话(e, self._退避))
                self._停.wait(self._退避)
