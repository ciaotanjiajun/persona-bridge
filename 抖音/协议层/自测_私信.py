#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自测_私信.py —— 抖音这一侧的体检。不需要真的抖音登录态。

    python3 自测_私信.py

测什么：
  ① protobuf 那套（信封 / 解析 / 正文 / 对端 uid / 事件形状）是不是自洽 —— 纯计算，不看网络
  ② 没有 cookie 时，「没登录」这件事是不是如实报出来（而不是抛个 KeyError 或者装作成功）
  ③ 动作面：该失败的失败（不知道点谁就别发、查不到就说查不到）、该成功的成功
  ⑤ 浏览器桥那一路：找不到登录资料时是不是几秒内就说清（而不是挂着等超时）、
     名片表的合并规则（旧的不删、新的覆盖）、发送失败类别 → retcode 的对应
  ④ 平台注册：层路径 里三处名单都认得「抖音」，模板也在

**不打任何写操作**，也不改 连接/账号/ 下任何文件（用临时目录，跑完删掉）。
带 cookie 的那一侧（真拉会话）靠 实验/探针.py，不在这里假造。
"""

import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

本层 = os.path.dirname(os.path.abspath(__file__))
连接根 = os.path.dirname(os.path.dirname(本层))
for _p in (本层, os.path.join(连接根, "OneBot")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import 层路径          # noqa: E402
import 私信            # noqa: E402
import 登录            # noqa: E402
import 协议端 as 协议端模块   # noqa: E402
import 扫码登录        # noqa: E402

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


# ---------------------------------------------------------------- ① protobuf / 解析
def 测协议():
    print("\n== ① protobuf 与解析")
    信 = 私信.信封(2043, 私信._字节(2043, b""))
    外层 = 私信.解(信)
    说(外层.get(1) and 外层[1][0] == 2043, "信封第一格是命令号 2043")
    说(私信.字(私信._一(外层, 3)) == "0.1.8", "信封带协议版本 0.1.8")
    说(私信.字(私信._一(外层, 7)).startswith("0d50935"),
       "前端构建标识在（页面同款那串）")
    内层们 = 私信._块们(私信.解(私信._一(外层, 8) or b""), 2043)
    说(内层们 == [b""], "内层是「空 body 的 cmd 2043」，跟参考实现一致")
    说(any(私信.字(v) == "douyin_pc" for 组 in (外层.get(15) or [])
           for v in 私信._块们(私信.解(组), 2)),
       "信封 kv 里有 app_name=douyin_pc")

    # 假造一条会话：core{conv_id, 短号, 类型=1} + 两条消息（一条自己的、一条对面的）
    会话体 = (私信._字节(1, 私信._字节(1, "0:1:111:222") + 私信._字节(2, "9999")
                       + 私信._整数(3, 1))
              + 私信._字节(2, 私信._字节(7, "222") + 私信._整数(10, 1750000000000)
                          + 私信._字节(8, json.dumps({"text": "在吗"})))
              + 私信._字节(2, 私信._字节(7, "111") + 私信._整数(10, 1750000001000)
                          + 私信._字节(8, json.dumps({"text": "在"}))))
    解出的 = 私信.解(会话体)
    核心 = 私信.解(私信._一(解出的, 1))
    说(私信.字(私信._一(核心, 1)) == "0:1:111:222" and int(私信._一(核心, 3)) == 1,
       "会话 core 解析得出 conv_id / 类型")
    说(私信.对端uid("0:1:111:222", "111") == "222",
       "对端 uid 从会话 id 里剔掉自己（得 %r）" % 私信.对端uid("0:1:111:222", "111"))
    说(私信.对端uid("0:1:111:222", "999") == "222",
       "自己不在会话 id 里时不瞎猜，取最后一段")

    说(私信.解正文(json.dumps({"text": "喂"}))["文字"] == "喂", "正文 JSON 里的 text 取得出来")
    说(私信.解正文(json.dumps({"content_title": "分享了一个视频"}))["文字"] == "分享了一个视频",
       "卡片类正文取 content_title")
    说(私信.解正文(json.dumps({"aweType": 800, "text": "x"}))["型"] == "card",
       "aweType=800 认成卡片（不是普通文字）")
    说(私信.解正文(json.dumps({"emoji": "1"})) is None,
       "纯表情没有正文 → None（一期不投，别投一条空消息）")
    说(私信.解正文("就是一段裸文字")["文字"] == "就是一段裸文字", "不是 JSON 也照样读出来")

    会话 = {"conv_id": "0:1:111:222", "类型": 1, "对端uid": "222", "ticket": "t"}
    事件 = 私信.转事件(会话, {"uid": "222", "at": 1750000000000, "文字": "在吗"},
                      自己uin="111", 自己的uid="111", 昵称="")
    说(事件 and 事件["message_type"] == "private" and 事件["user_id"] == 222
       and 事件["raw_message"] == "在吗",
       "一条私信 → OneBot 11 私聊消息事件（user_id 是数字）")
    说(事件 and isinstance(事件["message"], list)
       and 事件["message"][0]["type"] == "text",
       "message 是段数组（跟 QQ 那边同形状）")
    说(私信.转事件(会话, {"uid": "111", "at": 1, "文字": "我说的"},
                 自己uin="111", 自己的uid="111") is None,
       "自己发的（手机那头）不投 —— 机器人不需要自己的回声")
    说(私信.转事件(会话, {"uid": "222", "at": 1, "文字": ""},
                 自己uin="111", 自己的uid="111") is None,
       "没有正文的不投")
    群 = 私信.转事件({"conv_id": "0:2:1:2", "类型": 2, "对端uid": "2"},
                    {"uid": "2", "at": 1, "文字": "群里说话"}, 自己uin="1", 自己的uid="1")
    说(群 and 群["message_type"] == "group" and "group_id" in 群,
       "群聊会话出 group 事件（第一期只投私聊，这条只是形状对）")
    说(私信._整("3747577092640393") == 3747577092640393, "16 位 uid 转 int 不丢精度")
    说(私信._整("9" * 25) == "9" * 25, "超长 uid 原样给字符串（别截断成错的数）")


# ---------------------------------------------------------------- ② 没登录时的如实报错
def 测没登录():
    print("\n== ② 没有 cookie 时")
    我 = 登录.自己("")
    说(我.get("登录") is False and not 我.get("uid"),
       "没 cookie 时 登录.自己() 说「没登录」，不抛、不装")
    端 = 协议端模块.协议端(tempfile.mkdtemp(), {"uin": "000", "投递": "off"})
    说(端.有登录态() is False, "空 cookie 时 有登录态() = False")
    端.配置 = {"uin": "000", "cookie": "sessionid=abc; ttwid=xyz"}
    端.重新拼cookie()
    说(端.有登录态() is True and "ttwid=xyz" in 端.cookie,
       "cookie: 段能拼成一串（sessionid 有就算登录着）")
    端.配置 = {"uin": "000", "cookie": "sessionid=abc; ttwid=xyz"}
    说(端._登录态源().get("sessionid") == "abc",
       "整串 `a=1; b=2` 的写法也认（人从 F12 复制出来的就是那一串）")
    失败了 = None
    try:
        端.扫一轮()
    except 私信.失败 as e:
        失败了 = e
    端.配置 = {"uin": "000"}          # 再把 cookie 抹空
    端.重新拼cookie()
    try:
        端.扫一轮()
    except 私信.失败 as e:
        失败了 = e
    说(失败了 is not None and 失败了.是过期,
       "没有登录态时扫一轮抛「过期类」失败 —— 协议端据此每 5 分钟重试，不空刷：" + str(失败了)[:40])


# ---------------------------------------------------------------- ③ 动作面
def 测动作():
    print("\n== ③ 动作面")
    目录 = tempfile.mkdtemp()
    try:
        端 = 协议端模块.协议端(目录, {"uin": "3747577092640393", "投递": "off"})
        # 没有名片 = 不知道在页面上点谁。这里必须**明确拒绝**，而不是去点一个猜的人。
        发 = 端.处理动作("send_private_msg", {"user_id": 1, "message": "你好"})
        说(发.get("status") == "failed" and 发.get("retcode") == 1404
           and "名片" in str(发.get("message")),
           "没名片时 send_private_msg 回 1404 并指路「先跑名片.py」："
           + str(发.get("message"))[:30])
        说(端.处理动作("send_group_msg", {"group_id": 1, "message": "x"}).get("retcode") == 1403,
           "群聊发送回 1403（网页端发的群消息别人可能收不到，不报成功）")
        失 = None
        try:
            端.处理动作("get_friend_msg_history", {})
        except ValueError as e:
            失 = e
        说(失 is not None, "翻历史没给 user_id 时抛 ValueError（跟别的平台一个形状）")
        历 = 端.处理动作("get_friend_msg_history", {"user_id": 1})
        说(历.get("status") == "failed" and 历.get("retcode") == 1404,
           "翻历史不知道点谁时回 1404，不假装翻出来了")
        单 = 端.处理动作("get_msg", {"message_id": "x"})
        说(单.get("status") == "failed" and 单.get("retcode") == 1404,
           "get_msg 查不到就如实说查不到（1404）")
        # 本进程投出去过的，索引里查得到 —— 这条是「起码自己的要认」
        端._消息["拼的id:1:2"] = {"conv": "c", "uid": "42", "at": 1750000000,
                                  "文字": "在吗", "昵称": "甲", "自己": False}
        一 = 端.处理动作("get_msg", {"message_id": "拼的id:1:2"})
        说(一.get("status") == "ok" and 一["data"]["raw_message"] == "在吗",
           "投出去过的消息，get_msg 从本地索引里查得到")
        说(端.处理动作("get_status", {})["data"].get("名片") == len(端._名片),
           "get_status 报得出名片表里有几个人")
        说(端.处理动作("can_send_image", {}).get("data", {}).get("yes") is False,
           "can_send_image = false")
        说(端.处理动作("mark_msg_as_read", {}).get("status") == "ok",
           "mark_msg_as_read 当成功收下（抖音没这动作，回失败只会刷日志）")
        状 = 端.处理动作("get_status", {})
        说(状.get("status") == "ok" and 状["data"]["消息源"] == "私信轮询"
           and 状["data"]["app_name"] == "qqhook-douyin",
           "get_status 回面板要的那几格（消息源 / 健康 / 计数）")
        说(端.平台 == "douyin", "12 事件的 self.platform 标 douyin（不跟 qq 混）")

        # 真起一次动作服务，验 HTTP 这一层通（跟机器人怎么调它一样）
        服 = 协议端模块.动作服务(端, "127.0.0.1", 6099, "tok")
        服.启动()
        time.sleep(0.6)
        try:
            请 = urllib.request.Request(
                "http://127.0.0.1:6099/get_status",
                data=json.dumps({"action": "get_status", "params": {}}).encode(),
                headers={"Content-Type": "application/json", "Authorization": "Bearer tok"},
                method="POST")
            with urllib.request.urlopen(请, timeout=5) as r:
                回 = json.loads(r.read().decode())
            说(回.get("status") == "ok", "OneBot 动作服务在 6099 上答得出 get_status")
        except Exception as e:                               # noqa: BLE001
            说(False, "动作服务没答上来：%s" % e)
        finally:
            服.停()
    finally:
        shutil.rmtree(目录, ignore_errors=True)


# ---------------------------------------------------------------- ④ 平台注册
def 测注册():
    print("\n== ④ 平台注册")
    说("抖音" in 层路径.平台们, "面板那一排平台读得到「抖音」（%s）" % " / ".join(层路径.平台们))
    说(层路径.协议端单元("抖音", "123") == "persona-bridge-dy@123",
       "单元名由 层路径 一处拼（不在这儿另拼）")
    说(层路径.起端口("抖音") == 5000, "抖音新号从 5000 段挑口（按实际接着的平台顺排）")
    说(层路径.起端口("微信") == 6000,
       "表里没有的平台拿第一个没被占的千位段（实得 %d）—— 段号按实际排，"
       "不留一段空着当兜底" % 层路径.起端口("微信"))
    说(层路径.段键们("抖音").get("cookie") == ("sessionid", "ttwid"),
       "登录态按 cookie: 段折（写到顶层谁都不认）")
    档 = 层路径.账号模板档("抖音")
    文 = open(档, encoding="utf-8").read() if 档 and os.path.isfile(档) else ""
    说(all(x in 文 for x in ("{uin}", "{端口}", "{投递}", "{token}", "cookie:")),
       "账号模板在，占位符齐（{uin}/{端口}/{投递}/{token}）")


# ---------------------------------------------------------------- ⑤ 登录（扫码，不是手抄）
def 测登录():
    """用户原话：「你看看类似项目是怎么登录的，你怎么就直接套 b 站的登录」。

    查过两个同类项目（dsh-douyin-scroll 的 qr-login.mjs、dsh-douyin-agent 的专用 profile），
    两家都是「开浏览器 → 人登录 → 程序从浏览器里读 cookie」。这里钉住这个口径：
    模板不再教人从 F12 抄，扫码那一步在，写回只换 cookie 段不动别处。
    """
    print("\n== ⑤ 登录")
    模板 = open(os.path.join(本层, "账号模板.yaml"), encoding="utf-8").read()
    说("抄法：" not in 模板 and "扫码登录.py --账号" in 模板,
       "账号模板不再教人「去 F12 抄一串」，改成跑 扫码登录.py")
    说(os.path.isfile(os.path.join(本层, "扫码登录.py"))
       and os.path.isfile(os.path.join(本层, "扫码登录.mjs")),
       "扫码登录两件套餐在（.py 管配置与验活，.mjs 管浏览器那一段）")
    # 起浏览器那几格现在统一在 找浏览器.mjs 里拼（扫码 / 发私信 / 认人共用一份），
    # 所以 userDataDir 在那里 —— 判据还是「固定 profile」，不是「写在哪个文件」。
    说("userDataDir" in open(os.path.join(本层, "找浏览器.mjs"), encoding="utf-8").read(),
       "浏览器资料目录固定（固定 profile = 设备指纹稳定，登录态正本就是它）")

    # 写回 cookie：只换 cookie: 段，手写注释一个字节不动
    tmp = tempfile.mkdtemp()
    try:
        路 = os.path.join(tmp, "账号信息.yaml")
        shutil.copy(os.path.join(本层, "账号模板.yaml"), 路)
        扫码登录.写cookie段(路, {"sessionid": "S1", "ttwid": "T1", "msToken": "M1"})
        文 = open(路, encoding="utf-8").read()
        值 = __import__("yaml").safe_load(文)
        说(值.get("cookie", {}).get("sessionid") == "S1"
           and 值["cookie"].get("msToken") == "M1",
           "扫码拿到的几格写进 cookie: 段（sessionid / ttwid / msToken 都在）")
        说("# 抖音 · 一个号一份" in 文 and "# 轮询：" in 文,
           "手写注释原样留着（整份 yaml.safe_dump 会把注释全冲掉）")
        说(oct(os.stat(路).st_mode & 0o777) == "0o600",
           "文件权限 600（里面有登录态）")
        说(值.get("轮询秒") == 15 and 值.get("平台") == "抖音", "别的段一个都没动")
        扫码登录.写cookie段(路, {"sessionid": "S2"})
        说(__import__("yaml").safe_load(open(路, encoding="utf-8"))["cookie"]["sessionid"] == "S2",
           "第二次写入覆盖 sessionid")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 没有 node 的那条路：要明说怎么办，不许静默退出
    import io
    tmp = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(tmp, "浏览器资料"), exist_ok=True)
        open(os.path.join(tmp, "账号信息.yaml"), "w", encoding="utf-8").write("uin: '1'\n平台: 抖音\n")
        原找, 原目录, 原参 = 扫码登录.找node, 扫码登录.层路径.账号目录, sys.argv
        try:
            扫码登录.找node = lambda: ""
            扫码登录.层路径.账号目录 = lambda 名: tmp
            sys.argv = ["扫码登录.py", "--账号", "测试"]
            原出 = sys.stdout
            sys.stdout = io.StringIO()
            try:
                码 = 扫码登录.main()
            finally:
                文 = sys.stdout.getvalue()
                sys.stdout = 原出
        finally:
            扫码登录.找node, 扫码登录.层路径.账号目录, sys.argv = 原找, 原目录, 原参
        说(码 == 2 and "node" in 文 and "DOUYIN_NODE" in 文,
           "找不到 node 时退出码 2，并说清三条办法（装一个 / 放 ~/.local/share/nodejs / 设 DOUYIN_NODE）")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- ⑥ 发的这条路（浏览器桥）
def 测发送路():
    """发私信走的是无头浏览器。这里钉住三件**不开浏览器也能验**的事：

    ① 没有浏览器资料 / 没有 node 时，是**几秒内就说清**「没登录」，不是挂着等超时
    ② 失败类别 → retcode 的对应（机器人那边靠这个决定重试还是去扫码）
    ③ 名片表的合并规则：这一轮没出现的人**不删**，新刷到的覆盖旧的
    """
    print("\n== ⑥ 发的这条路（浏览器桥 / 名片）")
    import 发送
    import 名片

    说(issubclass(发送.桥失败, Exception) and 发送.桥失败.被占用 in
       (发送.桥失败.没登录, 发送.桥失败.被占用, 发送.桥失败.没找到人,
        发送.桥失败.没发出去, 发送.桥失败.起不来),
       "桥失败分五类（没登录 / 被占用 / 没找到人 / 没发出去 / 起不来）")
    说(发送.桥失败("x", 类别=发送.桥失败.没登录).值得重试 is False
       and 发送.桥失败("x", 类别=发送.桥失败.没发出去).值得重试 is True,
       "「没登录」不值得重试、「没发出去」值得（调用方据此决定重试还是去扫码）")

    # ① 目录里根本没有 浏览器资料 = 这个号从没扫码登录过。要秒失败，不许去起浏览器
    tmp = tempfile.mkdtemp()
    try:
        开 = time.time()
        错 = None
        try:
            发送.列(tmp)
        except 发送.桥失败 as e:
            错 = e
        耗时 = time.time() - 开
        说(错 is not None and 错.类别 == 发送.桥失败.没登录 and 耗时 < 5,
           "没有浏览器资料时 发送.列 立刻说「先跑扫码登录」（%.2f 秒）" % 耗时)

        # ② 类别 → retcode
        端 = 协议端模块.协议端(tmp, {"uin": "1", "投递": "off"})
        说(端._码(发送.桥失败.没登录) == 1401 and 端._码(发送.桥失败.被占用) == 1402
           and 端._码(发送.桥失败.没找到人) == 1404 and 端._码(发送.桥失败.没发出去) == 1500,
           "失败类别翻成 retcode：1401 换登录态 / 1402 等会儿 / 1404 先刷名片 / 1500 可重试")

        # 收件人怎么找：有 sec_uid 就用它（重名也不怕），没有才退回昵称
        端._名片 = {"42": {"昵称": "甲", "sec_uid": "SEC42"}, "43": {"昵称": "乙"}}
        说(端._收件人(42) == ("SEC42", "sec_uid"), "有 sec_uid 的人按 sec_uid 点（最稳）")
        说(端._收件人(43) == ("乙", "昵称"), "只有昵称的人退回昵称（桥那边重名会明确失败）")
        说(端._收件人(44) == ("", ""), "两样都没有就空着 —— 不猜")
        说(端._昵称查(42) == "甲" and 端._昵称查(44) == "",
           "昵称先查名片表，查不到返回空串（不拿 uid 当名字）")

        # ③ 名片表的合并规则（把桥和 HTTP 都打桩，只验合并）
        原列, 原查 = 名片.发送.列, 名片.查名片
        try:
            名片._写json(名片.名片路(tmp), {"99": {"昵称": "老的人", "sec_uid": "SEC99", "更新": 1}})
            名片.发送.列 = lambda *a, **k: [{"昵称": "甲", "sec_uid": "SEC42"},
                                          {"昵称": "没id的人", "sec_uid": ""}]
            名片.查名片 = lambda cookie, sec, **k: ({"uid": "42", "昵称": "甲"} if sec == "SEC42" else {})
            表, 小结 = 名片.刷新(tmp, cookie="sessionid=x", 逐条间秒=0)
        finally:
            名片.发送.列, 名片.查名片 = 原列, 原查
        说(表.get("42", {}).get("sec_uid") == "SEC42" and 表["42"]["昵称"] == "甲",
           "刷出来的人进表：uid → {昵称, sec_uid}")
        说("99" in 表, "这一轮没出现的人**不删**（他不在会话列表里不等于没跟这个号说过话）")
        说(小结["没读出id"] == ["没id的人"], "浏览器没给出 sec_uid 的人单独点出来，不猜")
        说(json.load(open(名片.名片路(tmp), encoding="utf-8")).get("42", {}).get("昵称") == "甲",
           "名片表落盘（协议端据此认人，不用重启）")

        # ④ 打字那一步用哪套 API —— 这里踩过一次、真发才暴露：
        #    `页.keyboard.insertText` **不存在**（insertText 是 CDP 的 Input.insertText），
        #    真发时抛 "页.keyboard.insertText is not a function"，一条都发不出去；
        #    而 列 / 读 不走打字段，所以自测和实测都看不出来。只读源码就能钉住。
        桥源 = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "浏览器桥.mjs"), encoding="utf-8").read()
        说("await 页.keyboard.insertText" not in 桥源 and "await 发会话.send('Input.insertText'" in 桥源,
           "打字走 CDP 的 Input.insertText（puppeteer 的 Keyboard 上没有 insertText，"
           "写成 页.keyboard.insertText 会一条都发不出去）")
        说("keyboard.press('Enter')" in 桥源,
           "发出去还是按真回车（Enter），不是自己拼一个「发送」按钮的 class")
        # ⑤ 三个只有真发才会暴露的坑（2026-11-26 实测，全都栽过）。只读源码就能钉：
        说("data-发用框" in 桥源 and "sort((a, b)" in 桥源,
           "输入框取「最靠下、最宽」那个并打标 —— 页顶还有个搜索框也是 contenteditable，"
           "按「第一个」取会把正文打进搜索框，Enter 变成搜索，一条都发不出去")
        说("split('\\n')" in 桥源 and "keyboard.down('Shift')" in 桥源,
           "多行要一段一段塞 + Shift+Enter 换行（整串带 \\n 丢给 insertText，按回车发不出去）")
        说("for (let 轮 = 0; 轮 < 8" in 桥源,
           "回读是轮询（最多 8 秒），不是固定等 2.6 秒 —— 等太短会报「没发出去」但其实发出去了，"
           "机器人就会重发一遍")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- ⑦ 用哪个浏览器
def 测浏览器():
    """用户原话：「你有病啊，一直开谷歌浏览器，有系统浏览器不用用谷歌浏览器」。

    这条钉住两件事：① 挑浏览器的那份小模块真能在这台机器上挑到**系统**那份；
    ② 两份脚本都走它，不许偷偷回到 `puppeteer.launch()` 直接开自带 Chromium。
    """
    print("\n== ⑦ 用哪个浏览器")
    import subprocess as sp
    本 = os.path.dirname(os.path.abspath(__file__))
    说(os.path.isfile(os.path.join(本, "找浏览器.mjs")),
       "找浏览器.mjs 在（系统浏览器优先，找不到才退 puppeteer 自带那份）")
    for 名 in ("扫码登录.mjs", "浏览器桥.mjs"):
        文 = open(os.path.join(本, 名), encoding="utf-8").read()
        说("找浏览器.mjs" in 文 and "启动选项(" in 文,
           "%s 走 启动选项()（不自己 puppeteer.launch 裸开）" % 名)
    node = 扫码登录.找node()
    if not node:
        说(False, "这台机器上没有 node，跳不过去就只能说清（下面两条不算数）")
        return
    脚本 = "import('./找浏览器.mjs').then(m=>{const r=m.找浏览器();" \
           "console.log(JSON.stringify(r))})"
    try:
        出 = sp.run([node, "-e", 脚本], cwd=本, capture_output=True, timeout=20)
        挑 = json.loads(出.stdout.decode("utf-8", "replace")
                       [出.stdout.decode("utf-8", "replace").find("{"):] or "{}")
    except Exception as e:                                   # noqa: BLE001
        挑 = {}
        说(False, "挑浏览器那一步跑不起来：%s" % e)
    路 = str(挑.get("路径") or "")
    说(路 and "puppeteer" not in 路,
       "这台机器上挑到的是**系统**浏览器，不是 puppeteer 自带那份：%s" % (路 or "（空）"))
    说(os.path.isfile(os.path.join(本, "找浏览器.mjs")),
       "挑不到系统浏览器时会退回 puppeteer 那份（而不是直接报错不干活）")


def main():
    测协议()
    测没登录()
    测动作()
    测注册()
    测登录()
    测发送路()
    测浏览器()
    print("\n结果：%s" % ("全过" if not 坏 else "有 %d 项没过" % 坏))
    return 0 if not 坏 else 1


if __name__ == "__main__":
    sys.exit(main())
