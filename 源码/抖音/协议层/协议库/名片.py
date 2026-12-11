#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""名片.py —— 抖音的「谁是谁」：数字 uid → 昵称 + sec_uid。

    python3 名片.py --账号 <号>            # 刷一遍名片表（会开一次无头浏览器）
    python3 名片.py --账号 <号> --看       # 只看现在记着的那份，不开浏览器

## 为什么这件事要绕一个浏览器

会话包（`私信.py` 走的那条 imapi protobuf）里**只有数字 uid**，没有昵称、没有 sec_uid。
而反查昵称的那个口 `GET /aweme/v1/web/user/profile/other/` 只认 **sec_uid**：

    sec_uid ──(profile/other)──▶ {uid, nickname}

也就是说「uid → 昵称」这条路是断的，缺的是中间那一格 sec_uid。
整个抖音网页版里，sec_uid 只在一个地方现成摆着：**左边会话列表每一行的 React props**
（`conversation.toParticipantSecUserId`）。那是浏览器里的东西，协议口拿不到。

所以顺序反过来走：

    浏览器会话列表（昵称 + sec_uid）  ──profile/other──▶  uid
                    ↓                                      ↓
              私信名片.json  {uid: {昵称, sec_uid}}  ◀──────┘

一份名片表同时解决两件事：
  · 投递消息时 sender.nickname 是真名（不再拿 uid 当名字装作认识）
  · **发私信时**知道该点左边列表里的哪一行（点人只能靠 sec_uid 或唯一昵称）

## 诚实的三条

1. **只做「已建立会话」里的人**。陌生人消息走别的口，这里不覆盖（参考实现也不覆盖）。
2. 浏览器那头读不出 sec_uid 的人（页面改版/虚拟列表没渲染完），**留空、不猜**，
   并且在输出里点出来有几个。
3. 这份表是缓存，不是真理：人来来回回改昵称，它是「上次刷的时候叫这个」。
   时间戳一起存，一眼看得出新旧。
"""

import argparse
import json
import os
import sys
import time

本层 = os.path.dirname(os.path.abspath(__file__))
mjs层 = os.path.join(os.path.dirname(本层), "浏览器")
协议层 = os.path.dirname(本层)                    # …/连接/抖音/协议层
平台根 = os.path.dirname(协议层)                  # …/连接/抖音
连接根 = os.path.dirname(os.path.dirname(平台根))                  # …/连接
for _p in (本层, os.path.join(连接根, "源码", "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 私信            # noqa: E402
import 发送            # noqa: E402

文件名 = "私信名片.json"


def _读json(路, 默认):
    try:
        with open(路, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else 默认
    except Exception:                                        # noqa: BLE001
        return 默认


def _写json(路, 值):
    os.makedirs(os.path.dirname(路), exist_ok=True)
    tmp = 路 + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(值, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, 路)


def 名片路(账号目录):
    return os.path.join(账号目录, "运行时", 文件名)


def 读名片(账号目录):
    """现在记着的那份：`{uid: {昵称, sec_uid, 更新}}`。坏了就当没有，不抛。"""
    表 = _读json(名片路(账号目录), {})
    return {str(k): v for k, v in 表.items() if isinstance(v, dict)}


def 读yaml(路):
    try:
        import yaml
        with open(路, encoding="utf-8") as f:
            v = yaml.safe_load(f) or {}
        return v if isinstance(v, dict) else {}
    except Exception:                                        # noqa: BLE001
        return {}


def 拼cookie(配置):
    ck = 配置.get("cookie") or {}
    if isinstance(ck, str):
        出 = {}
        for 段 in ck.replace("\n", ";").split(";"):
            if "=" in 段:
                k, v = 段.split("=", 1)
                出[k.strip()] = v.strip()
        return "; ".join("%s=%s" % (k, v) for k, v in 出.items() if v)
    return "; ".join("%s=%s" % (str(k).strip(), str(v).strip())
                     for k, v in dict(ck).items() if str(v).strip())


def 查名片(cookie, sec_uid, 超时=12):
    """sec_uid → {uid, 昵称}。拿不到返回 {}（**不拿 sec_uid 当 uid 用**）。

    这条路只有在登录态下才有数据：没 cookie 时对面回空体（不是 403、不是报错），
    所以「空」要如实当「查不到」，别当成「这个人没名字」。
    """
    sec = str(sec_uid or "").strip()
    if not sec or not cookie:
        return {}
    路 = ("/aweme/v1/web/user/profile/other/?sec_user_id=" + sec + "&" + 私信.COMMON)
    try:
        原 = 私信.网页请求(路, cookie=cookie, 超时=超时)
    except Exception:                                        # noqa: BLE001
        return {}
    if not 原:
        return {}
    try:
        j = json.loads(原.decode("utf-8", "replace"))
    except Exception:                                        # noqa: BLE001
        return {}
    人 = j.get("user") or {}
    uid = str(人.get("uid") or "").strip()
    if not uid:
        return {}
    return {"uid": uid, "昵称": str(人.get("nickname") or "").strip()}


def 刷新(账号目录, cookie="", 逐条间秒=0.8, **kw):
    """刷一遍名片表，返回 (新表, 小结)。会开一次无头浏览器，会打一串 HTTP。

    合并规则：**旧表里有的不删**（人这一轮不在会话里，不代表他没跟这个号说过话），
    新刷到的覆盖旧的；一条都查不到时保持原样，不把表刷空。
    """
    旧 = 读名片(账号目录)
    会话们 = 发送.列(账号目录, **kw)
    新 = dict(旧)
    拿到 = 0
    没id = []
    没查到 = []
    现在 = int(time.time())
    for 人 in 会话们:
        sec = str(人.get("sec_uid") or "").strip()
        昵称 = str(人.get("昵称") or "").strip()
        if not sec:
            没id.append(昵称)
            continue
        # 先按 sec_uid 找旧记录：查不到也能凭昵称记一笔（至少页面上点得开）
        条 = 查名片(cookie, sec)
        if not 条:
            没查到.append(昵称)
            # 旧表里已经有这个 sec_uid 的就沿用（别因为这次 HTTP 挂了就把人丢了）
            已有 = next((k for k, v in 旧.items() if str(v.get("sec_uid") or "") == sec), "")
            if 已有:
                新[已有].update({"昵称": 昵称 or 新[已有].get("昵称", ""), "更新": 现在})
            continue
        新[条["uid"]] = {"昵称": 条["昵称"] or 昵称, "sec_uid": sec, "更新": 现在}
        拿到 += 1
        if 逐条间秒:
            time.sleep(逐条间秒)      # 抖音对频率敏感，别一口气打完
    _写json(名片路(账号目录), 新)
    小结 = {"会话": len(会话们), "刷新": 拿到, "表里共": len(新),
            "没读出id": 没id, "查不到": 没查到}
    return 新, 小结


def main():
    a = argparse.ArgumentParser(description="抖音名片：uid → 昵称 + sec_uid")
    a.add_argument("--账号", required=True)
    a.add_argument("--看", action="store_true", help="只打印现有名片表，不开浏览器")
    a.add_argument("--超时", type=int, default=180)
    o = a.parse_args()

    目录 = 层路径.账号目录(o.账号)
    if not 目录:
        print("找不到账号目录：数据/账号/抖音/%s/账号信息.yaml" % o.账号)
        return 2

    if o.看:
        表 = 读名片(目录)
        if not 表:
            print("名片表还是空的（跑一次 名片.py --账号 %s）" % o.账号)
            return 0
        for uid, v in sorted(表.items(), key=lambda kv: -(int(kv[1].get("更新") or 0))):
            print("%-22s %-20s %s" % (uid, v.get("昵称") or "?", v.get("sec_uid") or "（无 sec_uid）"))
        print("\n共 %d 人" % len(表))
        return 0

    配置 = 读yaml(os.path.join(目录, "账号信息.yaml"))
    cookie = 拼cookie(配置)
    try:
        表, 小结 = 刷新(目录, cookie=cookie, 超时=o.超时)
    except 发送.桥失败 as e:
        print("没刷成（%s）：%s" % (e.类别, e))
        return 1
    print("会话 %d 个，这次认出来 %d 人，表里共 %d 人 → %s"
          % (小结["会话"], 小结["刷新"], 小结["表里共"], 名片路(目录)))
    if 小结["没读出id"]:
        print("有 %d 个人的 sec_uid 没读出来（页面没渲染完/改版）：%s"
              % (len(小结["没读出id"]), "、".join(小结["没读出id"][:8])))
    if 小结["查不到"]:
        print("有 %d 个人 sec_uid 反查不到 uid（没有登录态时一律这样）：%s"
              % (len(小结["查不到"]), "、".join(小结["查不到"][:8])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
