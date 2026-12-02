#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群消息探针 —— 群会话 blob 里到底有什么？（这次是为了「uid → 群里叫什么」）

结论（2026-11-26 实测，别再翻第二遍）：

* 群会话的核心字段 6 = **成员名册**：第一层 `1` 重复 N 次，每次 `{1: uid, 5: sec_uid}`。
  没有昵称 —— 名字还得拿 sec_uid 去 `名片.查名片`（profile/other）换。
  名册只列**活跃的十几个**（152 人的群只给 12 个）。
* 消息本身（字段 7=发件人 uid / 8=正文 JSON / 10=时间）**没有发送者昵称**，
  正文 JSON 的键里有 display_name，但实测是空串。
* 所以「uid → 名字」这条路是：uid →（名册）sec_uid →（profile/other）昵称。

这个探针只做只读的一件事：把名册摊出来，顺手把每个人的昵称查一遍。

    python3 实验/群消息探针.py --账号 3911427406435783
"""
import argparse
import io
import os
import sys

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "mjs")
根 = os.path.dirname(本层)
sys.path.insert(0, 根)
sys.path.insert(0, os.path.join(根, "协议层"))
sys.path.insert(0, os.path.join(os.path.dirname(根), "OneBot"))

import yaml      # noqa: E402
import 私信      # noqa: E402
import 名片      # noqa: E402
import 层路径    # noqa: E402


def main():
    a = argparse.ArgumentParser(description="摊开抖音群会话里的成员名册（只读）")
    a.add_argument("--账号", required=True)
    a.add_argument("--查名", action="store_true", help="顺手把每个人 sec_uid 换成昵称（会多打 N 次接口）")
    o = a.parse_args()
    目录 = os.path.abspath(o.账号)
    if not os.path.isdir(目录):
        目录 = 层路径.账号目录(o.账号)
    配 = yaml.safe_load(io.open(os.path.join(目录, "账号信息.yaml"), encoding="utf-8")) or {}
    ck = 配.get("cookie") or {}
    cookie = ck if isinstance(ck, str) else "; ".join("%s=%s" % (k, v) for k, v in ck.items() if v)

    答 = 私信.会话们(cookie)
    print("我自己 = %s" % 答.get("我自己"))
    群们 = [c for c in 答.get("会话们") or [] if int(c.get("类型") or 0) != 私信.私聊类型]
    if not 群们:
        print("这个号一个群会话都没有")
        return 0
    for 会话 in 群们:
        人 = 会话.get("成员们") or []
        print("\n=== 群 %s：名册 %d 人（消息 %d 条）==="
              % (会话.get("对端uid"), len(人), len(会话.get("消息们") or [])))
        名们 = {}
        if o.查名:
            for m in 人:
                try:
                    名们[m["uid"]] = str((名片.查名片(cookie, m["sec_uid"]) or {}).get("昵称") or "")
                except Exception as e:                          # noqa: BLE001
                    名们[m["uid"]] = "（查不出：%s）" % e
        for m in 人:
            print("  uid %-20s sec_uid %s%s"
                  % (m["uid"], m["sec_uid"][:34],
                     ("  → " + 名们[m["uid"]]) if o.查名 else ""))
    print("\n（提醒：名册只有活跃成员；不在名册里的 uid，发群时 @ 不出来，只能退回纯文字。）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
