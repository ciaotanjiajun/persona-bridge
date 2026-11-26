#!/usr/bin/env python3
"""协议端.py —— 自研 OneBot 11 协议端（纯 Python，不依赖 SnowLuma）

链路：
    QQ 进程里的 libqqhook.so  ──unix socket（40 字节帧）──▶ 本进程 ──HTTP──▶ 机器人

为什么用 Python 重写这一层：
  · 整条链只剩「C 载荷 + Python」两种语言，出问题不用在两套生态之间来回跳；
  · 上游哪天停更、删库、改协议，都跟我们无关；
  · 协议端是我们自己的代码，想加什么扩展就加什么。

分层（每层都能单独测）：
    帧会话   —— 40 字节帧编解码，连 QC 载荷的 socket
    钩子     —— control/recv 双通道，发 serviceCmd、收上行包、报登录态
    编解码   —— NT 包 ↔ OneBot 消息（**本文件目前是占位，见 编解码器**）
    动作服务 —— 对外提供 OneBot 11 HTTP 接口（机器人 POST 到 127.0.0.1:3000）
                 纯状态类动作（版本/登录/在线）内置；其余动作读「接口目录.json」
                 （通用，随包走）+「本机绑定.json」（现场生成，说地址与可用性）
    投递     —— 把事件 POST 给机器人（默认 127.0.0.1:8080/onebot）

用法：
    ./协议端.py               正常启动
    ./协议端.py --mock        不连 QQ，用假后端（只为测 OneBot 接口本身）
    ./协议端.py --端口 3000
"""
import argparse
import glob
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# 自测脚本是用 importlib 从文件加载本模块的，那时 sys.path 还没包含本目录
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 层路径.py / 日志控制.py / 服务端.py 都在 机器人接口/OneBot/（跨平台的 OneBot 侧）。
# 整个项目只有这一处需要「先找到层路径，才能用层路径」——只能按层级硬推一次。
ONEBOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "OneBot")
sys.path.insert(0, ONEBOT)

import 层路径 as 层路径  # noqa: E402
import 日志控制  # noqa: E402
from 服务端 import OneBot端, 动作服务, 钩子, 计数  # noqa: E402
from 编解码 import 消息解析, 消息构造, 桥接转换, 宽解析  # noqa: E402
from 服务 import 媒体上传  # noqa: E402
from 接口 import 注册 as 接口注册  # noqa: E402
from 持久化 import 持久化  # noqa: E402

接口注册.载入()

ROOT = 层路径.协议层          # 本层的名字（老代码里 ROOT 指的就是「我们这个包」）
BOT = 层路径.Bot根


def 缓存目录(自己):
    """协议端自己的缓存落在**这个号自己的目录**里：
    `连接/账号/<平台>/<uin>/运行时/`。

    以前 uid 表、名单快照都塞在机器人的 `数据/<人格>/配置/自动维护/` 下 ——
    那是「她」的目录，协议端连知道都不该知道（她有几个号、几个人格，跟接口无关）。
    现在各放各的：账号目录是连接实例，运行时数据本就该在那儿。
    """
    目 = 层路径.账号目录(str(自己 or ""))
    if not 目:
        return ""
    运 = os.path.join(目, "运行时")
    try:
        os.makedirs(运, exist_ok=True)
    except OSError:
        return ""
    return 运

# ---------------------------------------------------------------- 编解码器
class 编解码器:
    """NT 包 ↔ OneBot 消息。

    **这里是路线 B 剩下的主体工作**：把 SnowLuma 里 bridge/protobuf 那部分知识
    （serviceCmd 名、字段号、元素布局）在 Python 里重做一遍。
    在接好之前，动作一律如实返回「尚未实现」，让机器人那边按降级走，
    而不是假装成功——假装成功会让她以为消息发出去了。
    """
    端 = None          # 协议端在发包前会把它挂上来（发图/发语音/发文件要用到它）

    def 挂端(self, 端):
        """把协议端挂上来：发图/发语音/发文件要借它的钩子、账号和等应答。"""
        self.端 = 端

    def 取uid(self, uin):
        """uin → uid。值从收包（MsgPush 里两个都有）与名单快照里攒。
        优先 SQLite（持久化.py），回落内存字典。"""
        号 = int(uin or 0)
        端 = getattr(self, "端", None)
        持 = getattr(端, "持久", None) if 端 else None

        # 1. 查 SQLite
        if 持 and 号:
            hit = 持.查uid(号)
            if hit:
                return hit

        # 2. 内存字典（快照 + 老 JSON 兼容）
        表 = getattr(self, "_uid表", None)
        if 表 is None:
            表 = self._uid表 = {}
            try:
                快照 = getattr(self, "_快照", None) or {}
                for 成员列表 in (快照.get("成员") or {}).values():
                    for m in 成员列表:
                        if m.get("user_id") and m.get("uid"):
                            表[int(m["user_id"])] = m["uid"]
                for f in 快照.get("好友") or []:
                    if f.get("user_id") and f.get("uid"):
                        表[int(f["user_id"])] = f["uid"]
            except Exception:  # noqa: BLE001
                pass
            try:
                # 从 SQLite 批量加载
                if 持:
                    for k, v in (持.全部uid() or {}).items():
                        表[int(k)] = v
            except Exception:  # noqa: BLE001
                pass
        if 号 and 号 not in 表 and 端 is not None and not getattr(self, "_补过好友", False):
            self._补过好友 = True
            try:
                from 接口.注册 import 表 as _动作表
                函 = _动作表.get("get_friend_list")
                if 函:
                    结果 = 函(端, {"count": 500}) or {}
                    for 项 in (结果.get("data") or []):
                        if isinstance(项, dict) and 项.get("user_id") and 项.get("uid"):
                            表[int(项["user_id"])] = 项["uid"]
                            if 持:
                                持.存uid(项["user_id"], 项["uid"])
            except Exception:  # noqa: BLE001
                pass
        if 号 in 表 and 持:
            持.存uid(号, 表[号])
        return 表.get(号)

    def 取uin(self, uid):
        """uid → uin 反查。桥接给的 at 元素里只有 uid（atUin 常是 0）。"""
        键 = str(uid or "").strip()
        if not 键:
            return None
        # 1. 查 SQLite
        端 = getattr(self, "端", None)
        持 = getattr(端, "持久", None) if 端 else None
        if 持:
            hit = 持.查uin(键)
            if hit:
                return hit
        self.取uid(0)                       # 确保表建好
        表 = getattr(self, "_uid表", None) or {}
        for uin, u in 表.items():
            if str(u) == 键:
                return uin
        return None

    def 记uid(self, uin, uid):
        """收包时把 uin→uid 记下来。快照里没有 uid，这条是群管/点赞的唯一来源。"""
        try:
            u = int(uin)
        except (TypeError, ValueError):
            return
        if not uid or not str(uid).strip():
            return
        self.取uid(0)                     # 先把表建好（顺带填进快照里的那份）
        表 = getattr(self, "_uid表", None)
        if 表 is None:
            表 = self._uid表 = {}
        表[u] = str(uid)
        # 持久化到 SQLite
        端 = getattr(self, "端", None)
        持 = getattr(端, "持久", None) if 端 else None
        if 持:
            持.存uid(u, str(uid))

    def 动作转包(self, action, params):
        """OneBot 动作 → (cmd, 请求体)。不认识的如实说不支持，不硬凑。"""
        # 非文本类：走各自的构造器
        if action in ("set_self_longnick", "set_signature"):
            值 = params.get("longNick") or params.get("long_nick") or params.get("signature")
            if not isinstance(值, str):
                raise NotImplementedError("缺少要设置的内容")
            号 = getattr(self, "账号", 0)
            if not 号:
                raise NotImplementedError("还不知道自己的账号（等一个带账号的包，或配 QQBOT_账号）")
            return 消息构造.构造改昵称(int(号), 值)

        # 机器人调的是 group_poke / friend_poke（SnowLuma 的命名），
        # NapCat 那套统一叫 send_poke。同一个 Oidb，别再让它报 1404。
        if action in ("send_poke", "group_poke", "friend_poke"):
            目标 = params.get("user_id")
            if not 目标:
                raise NotImplementedError("戳一戳缺 user_id")
            return 消息构造.构造戳一戳(int(目标), 群号=params.get("group_id"))

        if action == "send_like":
            目标 = params.get("user_id")
            if not 目标:
                raise NotImplementedError("点赞缺 user_id")
            uid = self.取uid(int(目标))
            if not uid:
                raise NotImplementedError("还不知道 user_id=%s 的 uid（先让 TA 发条消息）" % 目标)
            return 消息构造.构造点赞(uid, params.get("times") or 1)

        if action == "set_group_add_request":
            return 消息构造.构造群申请处理(
                int(params.get("group_id") or 0), int(params.get("sequence") or 0),
                bool(params.get("approve")), int(params.get("type") or 1),
                params.get("reason") or "")

        if action == "delete_msg" and params.get("_私聊撤回"):
            对方uid, 序号, mid, 随机, 时间, 客户端序号 = params["_私聊撤回"]
            return 消息构造.构造私聊撤回(对方uid, 序号, mid, 随机, 时间, 客户端序号)

        if action in ("q_raw_share_link", "get_group_share_link"):
            return 消息构造.构造群分享链接(int(params.get("group_id") or 0))
        if action == "get_group_file_system_info":
            return 消息构造.构造群文件空间(int(params.get("group_id") or 0))
        if action == "get_group_file_count":
            return 消息构造.构造群文件数(int(params.get("group_id") or 0))
        if action == "set_friend_remark":
            号 = int(params.get("user_id") or 0)
            uid = self.取uid(号)
            if not uid:
                raise NotImplementedError("不知道 user_id=%s 的 uid" % 号)
            return 消息构造.构造设好友备注(号, uid,
                                        params.get("remark") or params.get("备注") or "")
        if action == "get_group_system_msg":
            return 消息构造.构造群申请列表(int(params.get("count") or 50),
                                       int(params.get("cursor") or 0))
        if action == "get_profile_like":
            号 = int(params.get("user_id") or 0)
            自己 = int(getattr(self, "账号", 0) or 0)
            uid = self.取uid(号 or 自己)
            if not uid:
                raise NotImplementedError("不知道这个人的 uid")
            return 消息构造.构造取获赞(uid, int(params.get("start") or 0),
                                    int(params.get("count") or 10),
                                    查自己=(not 号) or 号 == 自己)
        if action == "get_forward_msg":
            res = params.get("id") or params.get("res_id") or ""
            uid = self.取uid(getattr(self, "账号", 0))
            if not (res and uid):
                raise NotImplementedError("合并转发缺 res_id 或自己的 uid")
            return 消息构造.构造取合并转发(res, uid)
        if action == "set_friends_category":
            uid = self.取uid(params.get("user_id"))
            if not uid:
                raise NotImplementedError("不知道 user_id 的 uid")
            return 消息构造.构造设好友分组(uid, int(params.get("category_id") or 0))
        if action == "q_raw_forward":
            return 消息构造.构造取合并转发(params.get("res_id") or "",
                                    self.取uid(getattr(self, "账号", 0)) or "")
        if action == "get_group_file_url":
            return 消息构造.构造群文件下载(int(params.get("group_id") or 0),
                                      params.get("file_id") or "")
        if action == "delete_group_file":
            return 消息构造.构造群文件删除(int(params.get("group_id") or 0),
                                      params.get("file_id") or "")
        if action == "rename_group_file":
            return 消息构造.构造群文件改名(int(params.get("group_id") or 0),
                                      params.get("file_id") or "",
                                      params.get("name") or params.get("new_name") or "")
        if action == "move_group_file":
            return 消息构造.构造群文件移动(int(params.get("group_id") or 0),
                                      params.get("file_id") or "",
                                      params.get("folder_id") or params.get("target") or "")
        if action == "create_group_file_folder":
            return 消息构造.构造建群文件夹(int(params.get("group_id") or 0),
                                      params.get("name") or params.get("folder_name") or "")
        if action == "delete_group_file_folder":
            return 消息构造.构造删群文件夹(int(params.get("group_id") or 0),
                                      params.get("folder_id") or "")
        if action == "rename_group_file_folder":
            return 消息构造.构造改群文件夹名(int(params.get("group_id") or 0),
                                        params.get("folder_id") or "",
                                        params.get("name") or "")
        if action in ("get_group_files", "get_group_files_by_folder"):
            return 消息构造.构造群文件列表(int(params.get("group_id") or 0),
                                      条数=int(params.get("count") or 20))
        if action == "get_group_tags":
            return 消息构造.构造群标签()
        if action == "get_group_todo_list":
            return 消息构造.构造群待办(int(params.get("group_id") or 0))
        if action == "q_raw_tags":
            return 消息构造.构造群标签(int(params.get("group_class") or 0))
        if action == "q_raw_todo":
            return 消息构造.构造群待办(int(params.get("group_id") or 0))

        if action == "get_group_member_list_raw":
            return 消息构造.构造群成员列表(int(params.get("group_id") or 0))

        if action == "get_group_msg_history":
            群号 = params.get("group_id")
            if not 群号:
                raise NotImplementedError("拉历史缺 group_id")
            末 = int(params.get("message_seq") or 0)
            if not 末:
                raise NotImplementedError("不知道这个群的消息序号（先让群里有人说句话，"
                                          "或直接带 message_seq）")
            条数 = int(params.get("count") or 20)
            return 消息构造.构造拉群历史(int(群号), max(1, 末 - 条数), 末)

        if action == "delete_msg":
            群号 = params.get("_群号")
            序号 = params.get("_序号")
            if not (群号 and 序号):
                raise NotImplementedError("撤回不了：缺群号或消息序号")
            return 消息构造.构造群撤回(int(群号), int(序号))

        if action == "set_friend_add_request":
            uid = self.取uid(params.get("user_id") or params.get("flag"))
            if not uid:
                raise NotImplementedError(
                    "不知道要处理谁的申请：flag 里没有 uid，user_id 也查不到，"
                    "先让对方发条消息或传 uid")
            return 消息构造.构造好友申请处理(uid, bool(params.get("approve", True)))

        if action == "get_doubt_friends_add_request":
            return 消息构造.构造陌生申请列表(int(params.get("count") or 20))

        if action == "set_doubt_friends_add_request":
            uid = params.get("flag") or params.get("user_id")
            if not uid:
                raise NotImplementedError("陌生申请处理缺 flag/uid")
            if params.get("approve"):
                return 消息构造.构造陌生申请同意(uid)
            return 消息构造.构造陌生申请拒绝(uid)

        if action in ("set_group_ban", "set_group_kick", "set_group_card",
                      "set_group_name", "set_group_whole_ban", "set_input_status",
                      "set_group_admin", "set_group_leave", "set_group_special_title",
                      "set_group_remark", "delete_friend", "clear_friend_remark",
                      "set_friend_remark"):
            return self._构造管理包(action, params)

        文本 = params.get("message") or params.get("raw_message")
        段们 = []
        if isinstance(文本, list):
            for 段 in 文本:
                if not isinstance(段, dict):
                    raise NotImplementedError("消息段不是字典：%r" % (段,))
                self._收段(段们, 段)
        elif isinstance(文本, str):
            段们.append(("text", 文本))
        if not 段们:
            raise NotImplementedError("消息是空的")

        群号 = params.get("group_id")
        # send_msg 不一定带 message_type：**给了 group_id 又没给 user_id 就当群**。
        # 以前只认 message_type=="group"，于是「带 group_id 的 send_msg」被判成私聊、
        # 报"私聊消息缺 user_id"（2026-11-20 用 base64 图片自测时撞到的）。
        是群 = (action == "send_group_msg"
                or (action == "send_msg"
                    and (params.get("message_type") == "group"
                         or (params.get("group_id") and not params.get("user_id")))))
        if 是群:
            if not 群号:
                raise NotImplementedError("群消息缺 group_id")
            目标 = {"群号": int(群号)}
        else:
            用户号 = params.get("user_id")
            if not 用户号:
                raise NotImplementedError("私聊消息缺 user_id")
            目标 = {"用户号": int(用户号)}

        # ---- 私聊文件：单独一条路（MessageBody 用 msgContent，不是 richText）----
        if any(类 == "file" for 类, _ in 段们):
            if 是群:
                # 群文件那条 highway 落不了库（见逆向笔记），群里发文件走「闪传」：
                # 0x93cf 建集合 → 0x93d0/0x93db → 0x12a9 + HTTPS sliceupload → 0x93d7 发到群。
                from 服务.闪传 import 分片上传
                文件们 = [值 for 类, 值 in 段们 if 类 == "file"]
                路 = self._图片段本地路径(文件们[0])
                if not 路:
                    raise NotImplementedError("文件段缺本地文件路径：%r" % (文件们[0],))
                出 = 分片上传.发闪传文件(self.端, 群号=int(目标.get("群号") or 0), 路径=路)
                日志控制.打("常规", "闪传 %s（%d 字节）→ 群 %s"
                            % (出["名称"], 出["字节"], 目标.get("群号")))
                # QQ Linux 客户端不认闪传卡片（它自己弹的就是那句"Linux、鸿蒙暂不支持"），
                # 所以群里还是发一条正常文本，把分享链接摆出来 —— 手机端点开能直接下。
                大小 = 出["字节"]
                可读 = ("%.1f KB" % (大小 / 1024.0)) if 大小 >= 1024 else ("%d 字节" % 大小)
                文 = "📎 %s（%s）\n%s" % (出["名称"], 可读, 出.get("分享链接") or "")
                return 消息构造.命令名, 消息构造.构造请求(文, **目标)
            文件们 = [值 for 类, 值 in 段们 if 类 == "file"]
            路 = self._图片段本地路径(文件们[0])
            if not 路:
                raise NotImplementedError("文件段缺本地文件路径：%r" % (文件们[0],))
            对方uid = self.取uid(int(目标.get("用户号") or 0)) or ""
            if not 对方uid:
                raise NotImplementedError("私聊发文件要先知道对方 uid（先让 TA 发条消息）")
            元素 = 媒体上传.发私聊文件(self.端, 目标.get("用户号"), 对方uid, 路)
            日志控制.打("常规", "发文件 %s" % os.path.basename(路))
            return 消息构造.命令名, 消息构造.构造文件请求(
                元素, 用户号=目标.get("用户号"), 对方uid=对方uid)

        if not any(类 in ("image", "record") for 类, _ in 段们):
            文 = "".join(值 for 类, 值 in 段们 if 类 == "text")
            if not 文:
                raise NotImplementedError("只支持非空文本消息")
            return 消息构造.命令名, 消息构造.构造请求(文, **目标)

        # ---- 带图：逐段造元素 ----
        端 = getattr(self, "端", None)
        if 端 is None:
            raise NotImplementedError("发图需要协议端上下文（钩子/等应答），造包器没接上")
        # 图片要先向服务端申请一次上传（0x11c4_100 / 0x11c5_100），
        # 拿回来的 msgInfo 直接就是消息元素里要的那块，见 服务/媒体上传.py。
        对方uid = ""
        if not 是群:
            对方uid = self.取uid(目标.get("用户号")) or ""
            if not 对方uid:
                raise NotImplementedError("私聊发图要先知道对方 uid（先让 TA 发条消息）")
        元素们 = []
        for 类, 值 in 段们:
            if 类 == "text":
                if 值:
                    元素们.append(消息构造.文本元素(值))
                continue
            路 = self._图片段本地路径(值)
            if not 路:
                raise NotImplementedError("%s段缺本地文件路径：%r"
                                          % ("语音" if 类 == "record" else "图片", 值))
            # 语音（record）和图片走同一套：申请上传 → （没命中就）传字节 → 组元素。
            # 差别只在种类：语音 type=3、businessType 3、元素 businessType 22/12。
            种类 = "语音" if 类 == "record" else "图片"
            信息 = 媒体上传.看语音(路) if 种类 == "语音" else 媒体上传.看图(路)
            # 先问一句"服务端有没有同一份 md5"（tryFastUploadCompleted=1）。
            #   命中：回包里没有 uKey，图片元素（含 rkey）现成，发出去就能显示；
            #   没命中：回包给 uKey + 上传主机，得按 uKey 把字节 PUT 上去 ——
            #           那一步（highway）还没接上，所以这里如实报错，
            #           而不是照发一个指向"从没上传过的文件"的空壳元素
            #           「那就是你看到的『图片已过期』」。
            码, _树, 正文 = 媒体上传.请求上传(
                端, 信息, 群号=目标.get("群号", 0), 对方uid=对方uid,
                秒传=True, 种类=种类)
            if 码 is None:
                raise NotImplementedError("图片申请上传没等到应答：%s" % os.path.basename(路))
            if 码 != 0:
                raise NotImplementedError("图片申请上传被拒（业务码 %s）：%s"
                                          % (码, os.path.basename(路)))
            解析 = 媒体上传.解析上传回包(正文) or {}
            if not 解析.get("秒传命中"):
                # 服务端没有这一份：按 uKey 把字节真传上去（highway PUT）。
                # 传完再发消息，接收端才拉得到图 —— 不传就发，就是「图片已过期」。
                说明 = 媒体上传.传字节(端, 信息, 解析, 群号=目标.get("群号", 0),
                                     种类=种类)
                日志控制.打("常规", "发%s上传 %s | %s"
                            % ("语音" if 种类 == "语音" else "图",
                               os.path.basename(路), 说明))
            元素们.append(媒体上传.组图片元素(正文, 目标.get("群号", 0), 种类=种类))
            if 信息.get("临时"):                  # 现场转出来的 silk，用完就删
                try:
                    os.unlink(信息["临时"])
                except OSError:
                    pass
        return 消息构造.命令名, 消息构造.构造请求多段(
            元素们, 对方uid=对方uid, **目标)

    def _收段(self, 段们, 段):
        """把一个 OneBot 消息段收进来。不认识的段如实报，别静默丢。"""
        类 = 段.get("type")
        数据 = 段.get("data") or {}
        if 类 == "text":
            段们.append(("text", 数据.get("text") or 段.get("text") or ""))
        elif 类 in ("image", "record", "file"):
            段们.append((类, 数据))
        elif 类 == "face":
            raise NotImplementedError("表情段还没接（需要 0xfe1 那套 face 元素）")
        else:
            raise NotImplementedError("还不支持 %s 段" % 类)

    @staticmethod
    def _图片段本地路径(数据):
        """从图片段里找出本地文件路径。

        支持 file / path / url 三个键，file:// 前缀，以及 **base64://**。
        最后那个是必须的：机器人自己配图时走的就是 `{"file": "base64://…"}`，
        以前这里只认磁盘路径，于是"配图"永远报"图片段缺本地文件路径"。
        """
        for 键 in ("file", "path", "url"):
            值 = str((数据 or {}).get(键) or "")
            if not 值:
                continue
            if 值.startswith("base64://"):
                return _落盘base64(值[9:])
            if 值.startswith("file://"):
                值 = urllib.parse.unquote(值[7:])
            if os.path.isfile(值):
                return 值
        return None

    def _构造管理包(self, action, params):
        """群管与输入状态：都要 uid（不是 uin），取不到就如实说，不硬凑。"""
        if action == "set_input_status":
            uid = self.取uid(params.get("user_id"))
            if not uid:
                raise NotImplementedError("不知道 user_id=%s 的 uid（先让 TA 发条消息）"
                                          % params.get("user_id"))
            类型 = 2 if params.get("group_id") else 1
            return 消息构造.构造输入状态(uid, 聊天类型=类型,
                                     事件=int(params.get("event_type") or 1))

        if action == "delete_friend" or action == "clear_friend_remark":
            uid = self.取uid(params.get("user_id"))
            if not uid:
                raise NotImplementedError("不知道 user_id=%s 的 uid" % params.get("user_id"))
            if action == "delete_friend":
                return 消息构造.构造删好友(uid)
            return 消息构造.构造清好友备注(uid)

        群号 = params.get("group_id")
        if not 群号:
            raise NotImplementedError("%s 缺 group_id" % action)

        if action == "set_group_leave":
            return 消息构造.构造退群(int(群号))
        if action == "set_group_remark":
            备注 = params.get("remark")
            if 备注 is None:
                raise NotImplementedError("设群备注缺 remark")
            return 消息构造.构造设群备注(int(群号), 备注)

        if action == "set_group_whole_ban":
            开 = params.get("enable")
            return 消息构造.构造全员禁言(int(群号), True if 开 is None else bool(开))

        if action == "set_group_name":
            名 = params.get("group_name")
            if not 名:
                raise NotImplementedError("改群名缺 group_name")
            return 消息构造.构造改群名(int(群号), 名)

        目标uid = self.取uid(params.get("user_id"))
        if not 目标uid:
            raise NotImplementedError("不知道 user_id=%s 的 uid（先让 TA 在群里说句话）"
                                      % params.get("user_id"))
        if action == "set_group_admin":
            开 = params.get("enable")
            return 消息构造.构造设管理员(int(群号), 目标uid, True if 开 is None else bool(开))
        if action == "set_group_special_title":
            头衔 = params.get("special_title")
            if 头衔 is None:
                raise NotImplementedError("设头衔缺 special_title")
            return 消息构造.构造设头衔(int(群号), 目标uid, 头衔)
        if action == "set_group_ban":
            return 消息构造.构造禁言(int(群号), 目标uid, int(params.get("duration") or 0))
        if action == "set_group_kick":
            return 消息构造.构造踢人(int(群号), 目标uid,
                                     bool(params.get("reject_add_request")))
        名片 = params.get("card")
        if 名片 is None:
            raise NotImplementedError("改名片缺 card")
        return 消息构造.构造改群名片(int(群号), 目标uid, 名片)

    _rkey锁 = threading.Lock()
    _rkey线程已起 = False

    def _刷新下载rkey(self, 强制=False):
        """保证后台「换 rkey」的线程活着 —— **绝不能在收包线程里等这个应答**。

        0x9067_202 的回包要由读包线程分发进 self._应答；收包线程（也就是
        正在解析 MsgPush 的这条线）里调 _等应答，就是自己等自己 —— 必然
        10 秒超时、表永远是空，图片 url 永远拼不出来（11-20 之后的
        「图片一片空白 / 看不懂」就是这么来的）。所以这里只起线程，不等回包。
        """
        if getattr(self, "端", None) is None:
            return
        with self._rkey锁:
            if self._rkey线程已起:
                return
            self._rkey线程已起 = True
        threading.Thread(target=self._rkey守护, daemon=True).start()

    def _rkey守护(self):
        """后台线程：先拿到 rkey，之后按 ttl 续，让 解图片 永远有 rkey 可用。"""
        while True:
            睡 = 30.0
            try:
                if getattr(self, "端", None) is not None:
                    from 接口.查询 import 取下载rkey
                    表 = 取下载rkey(self.端)
                    if 表:
                        消息解析.设下载rkey(表)
                        最短 = min((v[1] or 0) for v in 表.values()) or 600
                        睡 = max(120.0, min(float(最短) - 180.0, 1500.0))
                        日志控制.打("常规", "下载 rkey 拿到手（%d 类），%.0f 分钟后换"
                                    % (len(表), 睡 / 60.0))
                    else:
                        日志控制.打("错误", "下载 rkey 没回来，30 秒后重试")
            except Exception as e:  # noqa: BLE001  拿不到 rkey 不能影响收消息
                日志控制.打("错误", "刷新下载 rkey 失败：%s" % e)
            time.sleep(睡)

    def 包转事件(self, cmd, seq, uin, body):
        """msgPush → OneBot 事件列表。认不出的命令如实返回空，不硬凑。"""
        if "MsgPush" not in str(cmd or ""):
            return []
        自号 = int(uin) if str(uin).isdigit() else 0
        self._刷新下载rkey()
        try:
            # 在线设备快照是 0x210/349 的推送，不是聊天消息，包成事件会被过滤掉；
            # 这里先截下来存一份，get_online_clients 就读它（QQ 也只给推送、不给查询接口）。
            快照 = 消息解析.解在线设备推送(body)
            if 快照 is not None:
                self._在线设备 = 快照
                日志控制.打("常规", "在线设备快照更新：%d 台（%s）"
                            % (len(快照), "、".join(x.get("kind") or "?" for x in 快照) or "空"))
        except Exception as e:  # noqa: BLE001  快照解析失败不能影响正常收消息
            日志控制.打("错误", "在线设备解析失败：%s" % e)
        try:
            return 消息解析.包转事件(body, 自号=自号)
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "解包失败 %s：%s" % (cmd, e))
            return []



# ---------------------------------------------------------------- 接口目录 / 本机绑定
# 两级，分工明确：
#
#   接口目录.json   ★ 通用资产，随包走。说清每个动作走哪条通路、服务/方法/命令叫什么。
#                   QQ 的 NT 接口面跨平台一致（Windows/Linux、x64/arm64 是同一份 C++ 源码
#                   编译出来的，NodeIKernel*Service 的方法名、trpc serviceCmd 名、
#                   protobuf 字段号都一样），所以这些「名字」属于通用部分，进包。
#
#   本机绑定.json   现场生成，不进包。说清这台机器上这个符号在不在、地址在哪、
#                   当前 QQ 版本支不支持。换机器/换版本就重生成一份。
目录路径 = os.path.join(层路径.协议层, "接口目录.json")
绑定路径 = 层路径.本机绑定          # 每台机器一份，由 宿主层/构建/现场生成.py 生成


def 读json(路径):
    """返回 (内容, 诊断)。缺失或坏掉都不抛，调用方按「未生成」如实报。"""
    try:
        with open(路径, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}, "未生成"
    except Exception as e:  # noqa: BLE001
        return {}, "读取失败（%s）" % e
    if not isinstance(d, dict):
        return {}, "格式不对"
    return d, "ok"


# ---------------------------------------------------------------- 主控
CQ图 = re.compile(r"\[CQ:image,file=([^,\]]+),url=[^,\]]*\]")
_图缓存 = {}


def 试发标记():
    """试发开关用文件而不是环境变量：touch 即开、rm 即关，不用重启服务。"""
    目录 = os.environ.get("QQHOOK_RUNTIME_DIR") or "/tmp"
    return os.path.join(目录, "trial")


def 试发开着():
    return os.environ.get("QQBOT_TRIAL") == "1" or os.path.exists(试发标记())


def _缓存根们(模式):
    """列出所有 QQ 配置根下匹配的缓存目录。

    多开时第二个号用的是 `XDG_CONFIG_HOME=~/.config-acc2`，
    它的媒体缓存在 `~/.config-acc2/QQ/nt_qq_*/…` —— 只认 `~/.config/QQ` 就找不到，
    表现是"图片/语音明明在本地却取不到"。
    """
    根们 = []
    候选 = [os.path.expanduser("~/.config/QQ")]
    候选 += sorted(glob.glob(os.path.expanduser("~/.config-*/QQ")))
    环境 = os.environ.get("XDG_CONFIG_HOME")
    if 环境:
        候选.append(os.path.join(环境, "QQ"))
    for 基 in 候选:
        根们 += glob.glob(os.path.join(基, "nt_qq_*", 模式), recursive=True)
    return 根们


def 默认消息库路径():
    """没给 db_path 时，自己在本机 QQ 数据根里找最大的那个 nt_msg.db。

    以前这里写死了一台机器的绝对路径，等于把机器痕迹焊进了协议层。
    """
    import glob
    根们 = [os.path.expanduser("~/.config/QQ"), os.environ.get("XDG_CONFIG_HOME", "")]
    候选 = []
    for 根 in 根们:
        if 根:
            候选 += glob.glob(os.path.join(根, "nt_qq_*", "nt_db", "nt_msg.db"))
    if not 候选:
        raise RuntimeError("找不到 nt_msg.db · 用 db_path 指定一个")
    return max(候选, key=os.path.getsize)


def _本地图片路径(文件名):
    """QQ 把收到的图片缓存在 nt_data/Pic/<月>/{Ori,Thumb}，按 md5 命名。

    能读本地就不走 http：直链带 rkey，过一阵就 400（08:04 的样本几分钟后就连不上了，
    07:54 那条也 400）。bot 的 _fetch_bytes 认 file://，直接喂绝对路径即可。
    """
    md5 = os.path.splitext(str(文件名 or ""))[0].lower()
    if len(md5) != 32 or any(c not in "0123456789abcdef" for c in md5):
        return None
    命中 = _图缓存.get(md5)
    if 命中 and os.path.exists(命中):
        return 命中
    最好 = None
    # 图片在 nt_data/Pic/<月>/{Ori,Thumb}，表情包在 nt_data/Emoji/emoji-recv/<月>/Ori
    # （表情包不在 Pic 下，早先只扫 Pic 就漏了）
    # 语音在 nt_data/Ptt/<月>/Ori，按 md5 命名（.amr / .silk / .slk）
    for 模式 in ("nt_data/Pic/*/Ori", "nt_data/Pic/*/Thumb",
                 "nt_data/Emoji/**/Ori", "nt_data/Emoji/**/Thumb",
                 "nt_data/Ptt/*/Ori", "nt_data/Ptt/**/Ori"):
        优 = 0 if 模式.endswith("Ori") else 1
        for 根 in _缓存根们(模式):
            for 路 in glob.glob(os.path.join(根, md5 + "*")):
                try:
                    大 = os.path.getsize(路)
                except OSError:
                    continue
                if 大 <= 0:
                    continue
                得分 = (优, -大)
                if 最好 is None or 得分 < 最好[0]:
                    最好 = (得分, 路)
    if 最好 is None:
        return None
    _图缓存[md5] = 最好[1]
    return 最好[1]


def _本地化图片(事件):
    """把 CQ:image 的 http 直链换成本地缓存文件；缓存里没有就原样留着。"""

    def _换(m):
        名 = m.group(1)
        路 = _本地图片路径(名)
        if not 路:
            return m.group(0)
        return "[CQ:image,file=%s,url=file://%s]" % (名, 路)

    for 键 in ("raw_message", "message"):
        文 = 事件.get(键)
        if isinstance(文, str) and "[CQ:image" in 文:
            事件[键] = CQ图.sub(_换, 文)
    return 事件


CQ引用 = re.compile(r"\[CQ:reply,seq=(\d+)\]")
CQat = re.compile(r"\[CQ:at,qq=(u_[A-Za-z0-9_-]+)\]")


class 协议端(OneBot端):
    def __init__(self, 钩子对象, 投递地址, 编解码=None, 昵称="伊蕾娜", 协议版本="12"):
        self.钩子 = 钩子对象
        self.投递地址 = 投递地址
        # 默认 12 推段数组格式，写 11 才回落。只影响投递出去的事件，动作两代都认。
        self.协议版本 = str(协议版本 or "12").strip() or "12"
        self.编解码 = 编解码 or 编解码器()
        self.昵称 = 昵称
        # 编解码器要借协议端发包/等应答（发图、换下载 rkey 都要）：
        # 以前只在「处理动作」时才挂上去，结果纯收消息的进程里 编解码.端 一直是
        # None，换 rkey 的线程根本没起，收到的图 url 全是空。
        # 注意：rkey 线程要等 _应答锁 建好才能起，见 __init__ 末尾。
        try:
            self.编解码.端 = self
            self.编解码.账号 = ""
        except Exception:  # noqa: BLE001
            pass
        self._已登录 = None
        # 兜底后端：我们自己还没实现的 action 转给它（当前是 NotRainMeow）
        # 这样「她什么都能说」和「收消息走我们自己的代码」可以并存，逐个替换
        self.兜底地址 = os.environ.get("QQBOT_兜底协议端") or ""
        self.账号 = ""          # 从收包头部学到的账号（QQ 自己填的，比 MSF 探测靠谱）
        self._快照 = None
        # 概览页要的计数走模块级 计数（收发两侧共用一份），这里只留启动时刻。
        # 重启归零 —— 想要长期曲线该去看 events.jsonl。
        self.启动时刻 = time.time()
        # cmd → (到达时间, 包体)：应答从上行流里抓，不依赖 C 侧的 request_id 匹配
        # （Linux 上 QQ 的 completion 回空，那条路等不到；上行流里包是齐的）
        self._应答 = {}
        self._应答锁 = threading.Lock()
        # message_id → {群号, 序号, 发送者, 时间}：撤回只能靠 message_id 反查 seq
        # 现在持久化到 SQLite（持久化.py），重启后仍可查
        self._消息索引 = {}
        self._索引锁 = threading.Lock()
        self._桥接锁 = threading.Lock()
        # SQLite 持久化：uid 表 + 消息索引 + 消息历史（替代 uid表.json + 纯内存）
        _缓存目 = 缓存目录(getattr(self, "账号", "") or "")
        self.持久 = 持久化(_缓存目) if _缓存目 else None
        # 消息从哪来：桥接（QQ 自己解析的 elements）还是字节（我们自己逆）
        # 两条路会收到同一条消息，必须二选一，否则机器人回两遍。
        self.消息源 = (os.environ.get("QQBOT_MSG_SOURCE") or "字节").strip()
        self.桥接最近投递 = 0.0   # 桥接最后一次真正投出事件的时刻
        目录, self.接口目录状态 = 读json(目录路径)
        self.接口目录 = 目录.get("动作") if isinstance(目录.get("动作"), dict) else {}
        绑定, self.本机绑定状态 = 读json(绑定路径)
        self.本机绑定 = 绑定.get("命令") if isinstance(绑定.get("命令"), dict) else {}
        # 收消息要用图片直链的 rkey（0x9067_202 换来的）。挂在后台线程里拿：
        # 收包线程里等这个应答就是自己等自己，必超时（见 _rkey守护 的注释）。
        self.编解码._刷新下载rkey()

    # -- 事件投递 --

    # -- 事件投递 --
    def 投递(self, 事件):
        """事件投递由 OneBot 侧统一实现（机器人接口/OneBot/服务端.py 的 OneBot端）。

        这里只是显式转交：投递格式是 OneBot 11 的，跟 QQ 无关；
        留着这个薄壳，是为了让「谁在抛事件」在这份文件里看得见。
        """
        return super().投递(事件)

    def _本地化at(self, 事件):
        """`[CQ:at,qq=u_xxx]` → `[CQ:at,qq=<QQ号>]`。

        桥接的 at 元素只给 atNtUid（u_xxx），atUin 常是 0；
        而机器人的 mentioned_me 是拿自己的 QQ 号去比对的，不换就永远认不出「@我」。
        查不到就保留 uid 原样，不瞎编一个号。
        """
        文 = 事件.get("raw_message")
        if not isinstance(文, str) or "[CQ:at,qq=u_" not in 文:
            return 事件

        def _换(m):
            uin = self.编解码.取uin(m.group(1))
            return "[CQ:at,qq=%s]" % uin if uin else m.group(0)

        新 = CQat.sub(_换, 文)
        事件["raw_message"] = 新
        事件["message"] = 新
        return 事件

    def _本地化引用(self, 事件):
        """`[CQ:reply,seq=N]` → `[CQ:reply,id=<message_id>]`。

        引用元素里只有被引消息的**序号**，而 OneBot 的 reply 用 message_id。
        索引里有 message_id↔序号，能换就换；换不到就保留 seq 原样（不假装）。
        """
        文 = 事件.get("raw_message")
        if not isinstance(文, str) or "[CQ:reply,seq=" not in 文:
            return 事件
        群号 = 事件.get("group_id")

        def _换(m):
            try:
                seq = int(m.group(1))
            except ValueError:
                return m.group(0)
            with self._索引锁:
                for mid, v in self._消息索引.items():
                    if v.get("序号") == seq and (not 群号 or v.get("群号") == 群号):
                        return "[CQ:reply,id=%s]" % mid
            return m.group(0)

        新 = CQ引用.sub(_换, 文)
        事件["raw_message"] = 新
        事件["message"] = 新
        return 事件

    def _记消息(self, 事件):
        """收消息时把 message_id ↔ (群号, seq, 发送者) 记下来，撤回/引用要靠它反查。
        同时把消息内容写进 SQLite 消息历史。"""
        mid = 事件.get("message_id")
        if not mid:
            return
        私聊 = 事件.get("message_type") == "private"
        with self._索引锁:
            self._消息索引[int(mid)] = {
                "群号": 事件.get("group_id"),
                "序号": 事件.get("message_seq") or 0,
                "发送者": 事件.get("user_id"),
                "时间": 事件.get("time"),
                "私聊": 私聊,
            }
        # 持久化（SQLite）
        if self.持久:
            self.持久.存索引(mid,
                            事件.get("group_id"),
                            事件.get("message_seq") or 0,
                            事件.get("user_id"),
                            事件.get("time"),
                            私聊)
            self.持久.存消息(mid,
                            事件.get("group_id"),
                            事件.get("user_id"),
                            事件.get("time"),
                            事件.get("message") or 事件.get("raw_message") or "",
                            私聊)

    def _最新序号(self, 群号):
        """本地索引里这个群最新的消息序号。"""
        if self.持久:
            return self.持久.最新序号(群号)
        with self._索引锁:
            候选 = [v["序号"] for v in self._消息索引.values()
                    if v.get("序号") and v.get("群号") and int(v["群号"]) == int(群号)]
        return max(候选) if 候选 else 0

    def _查消息(self, mid):
        try:
            # 先查内存热点
            with self._索引锁:
                hit = self._消息索引.get(int(mid))
            if hit:
                return hit
            # 再查 SQLite
            if self.持久:
                return self.持久.查索引(mid)
        except (TypeError, ValueError):
            pass
        return None

    def _记应答(self, cmd, body, error=0):
        if not cmd:
            return
        with self._应答锁:
            self._应答[cmd] = (time.time(), body or b"", int(error or 0))
            if len(self._应答) > 200:      # 只留最近的，别把内存堆满
                for k in sorted(self._应答, key=lambda x: self._应答[x][0])[:-100]:
                    self._应答.pop(k, None)

    def _等应答(self, cmd, 超时=8.0, 起=None):
        """等 cmd 的新应答。起 = 发包时刻；只有比它还晚到的才算这条的回包。"""
        # --mock 的假钩子不会往应答缓存里塞东西，等下去只会白等 8 秒
        # （自测 B 段就是被这个卡成超时的）。给它一条"空应答"，动作照常返回。
        if hasattr(self.钩子, "调用记录"):
            return (time.time(), b"", 0)
        起 = time.time() if 起 is None else 起
        deadline = 起 + 超时
        while time.time() < deadline:
            with self._应答锁:
                条 = self._应答.get(cmd)
            if 条 and 条[0] > 起:
                return 条
            time.sleep(0.02)
        return None

    def _取clientKey(self):
        """ForceFetchClientKey 0x102a_1 → (keyIndex, clientKey)。

        响应在 OidbBase #3 里：{ 1: keyIndex, 2: clientKey, 3: expireTime }
        （字段号从参照物的 OidbClientKeyResp 解码器里读的）
        """
        起 = time.time()
        cmd, body = 消息构造.构造Oidb(4138, 1, b"")
        try:
            self.钩子.发包(cmd, body, 想要回包=False)
        except Exception:  # noqa: BLE001
            return None
        应答 = self._等应答(cmd, 6.0, 起=起)
        if not 应答:
            return None
        体 = 应答[1] if isinstance(应答, tuple) else 应答
        from 编解码.线格式层 import 线消息, WireType_LengthDelimited
        根 = 线消息.decode(体 or b"")
        if 根 is None:
            return None
        # 应答实测：OidbBase{ 1: cmd, 2: sub, 3: errorCode, 4: 响应体 }
        #   响应体 { 2: keyIndex, 3: clientKey(96 字符 hex), 4: expireTime }
        # （#3 是 errorCode 不是响应体，这里取错过一次）
        内 = None
        for f in 根.全部字段:
            if f.字段号 == 4 and f.类型 == WireType_LengthDelimited and f.字节:
                内 = 线消息.decode(f.字节)
                break
        if 内 is None:
            return None
        键, 值 = 0, ""
        for f in 内.全部字段:
            if f.字段号 == 2 and f.类型 == 0:
                键 = f.整数
            elif f.字段号 == 3 and f.类型 == WireType_LengthDelimited and f.字节:
                try:
                    值 = f.字节.decode("utf-8")
                except UnicodeDecodeError:
                    值 = ""
        return (键, 值) if 值 else None

    def 批量探测(self, 清单, 超时=3.0):
        """把一批 Oidb 请求各发一次，看谁有响应 —— 用来一次性摸清一批接口的死活。

        清单：[{名, cmd, sub, body(可选)}]
        返回：[{名, cmd, 错误码, 字节数, 结构/提示}]
        只发请求不解释语义，所以**只用于只读接口**（Get/Fetch/List 前缀）。
        """
        from 编解码.线格式层 import 线消息, WireType_LengthDelimited
        出 = []
        for 条 in 清单:
            名 = 条.get("名")
            命令 = "OidbSvcTrpcTcp.0x%x_%d" % (int(条["cmd"]), int(条["sub"]))
            体 = 条.get("body")
            if 体 is None:
                体 = 消息构造._变长(1, int(条["cmd"])) + 消息构造._变长(2, int(条["sub"]))
                体 += 消息构造._字节(4, b"")
            起 = time.time()
            try:
                self.钩子.发包(命令, 体, 想要回包=False)
            except Exception as e:  # noqa: BLE001
                _ = e; 出.append({"名": 名, "cmd": 命令, "提示": "发包失败"}); continue
            应答 = self._等应答(命令, 超时, 起=起)
            if not 应答:
                出.append({"名": 名, "cmd": 命令, "提示": "无应答"})
                time.sleep(0.2)
                continue
            载荷 = 应答[1] if isinstance(应答, tuple) else 应答
            码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
            项 = {"名": 名, "cmd": 命令, "错误码": 码, "字节数": len(载荷 or b"")}
            根 = 线消息.decode(载荷 or b"")
            正文 = None
            业务码 = None
            if 根 is not None:
                for f in 根.全部字段:
                    if f.字段号 == 3 and f.类型 != WireType_LengthDelimited:
                        业务码 = f.整数          # ← 服务端业务码，不是 MSF 的码
                    elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
                        正文 = f.字节
            项["业务码"] = 业务码
            项["正文"] = len(正文 or b"")
            # 判据改一次：以前只看 MSF 的码（那是"送到了"），把服务端 #3 的拒绝
            # 当成"响应被加密"。现在 #3 != 0 一律如实记成业务拒绝。
            if 业务码:
                项["提示"] = "服务端业务码=%s（请求参数不对，不是加密）" % 业务码
            elif 正文:
                树 = 消息解析.转字典(正文)
                if 树:
                    项["结构"] = str(树)[:300]
            出.append(项)
            time.sleep(0.2)
        return 出

    def 发包解析(self, cmd, body, 超时=8.0, 要原始=False):
        """给 接口/ 目录下的处理器用：发一个 Oidb 请求，等应答，返回 OneBot 结果。

        查询类接口一律走这个，省得每个都抄一遍「发包→等应答→查 errorCode→剥 #4」。
        """
        if not self.钩子:
            return {"status": "failed", "retcode": 1500,
                    "message": "control 通道没连上", "data": None}
        起 = time.time()
        try:
            self.钩子.发包(cmd, body, 想要回包=False)
        except Exception as e:  # noqa: BLE001
            return {"status": "failed", "retcode": 1500,
                    "message": "发包失败：%s" % e, "data": None}
        应答 = self._等应答(cmd, 超时, 起=起)
        if not 应答:
            return {"status": "failed", "retcode": 1500,
                    "message": "%s 没等到应答" % cmd, "data": None}
        体 = 应答[1] if isinstance(应答, tuple) else 应答
        码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
        if 码:
            return {"status": "failed", "retcode": int(码),
                    "message": "服务端拒绝（errorCode=%s）" % 码, "data": None}
        if 要原始:
            return {"status": "ok", "retcode": 0, "data": {"bytes": len(体 or b"")}}
        from 编解码.线格式层 import 线消息, WireType_LengthDelimited
        根 = 线消息.decode(体 or b"")
        正文 = None
        if 根 is not None:
            for f in 根.全部字段:
                if f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
                    正文 = f.字节
                    break
        return {"status": "ok", "retcode": 0,
                "data": 消息解析.转字典(正文 or b"") or {}}

    def _解合并转发(self, 体):
        """RecvLongMsgResp → 消息列表。

        payload 在应答的 #4 里，是 **gzip** 压的（魔数 1f 8b 08），
        解开之后是 LongMsgResult，里面 action[] 的 actionCommand="MultiMsg" 那条
        的 actionData.msgBody[] 才是真正的聊天记录。
        """
        if not 体:
            return None
        import gzip as _gz
        from 编解码.线格式层 import 线消息, WireType_LengthDelimited
        根 = 线消息.decode(体)
        if 根 is None:
            return None
        for 层 in (根,):
            pass
        载荷 = None
        for f in 根.全部字段:
            if f.字段号 == 4 and f.类型 == WireType_LengthDelimited and f.字节:
                载荷 = f.字节
                break
        if not 载荷:
            # 有的版本 payload 再套一层 #1
            内 = None
            for f in 根.全部字段:
                if f.字段号 == 1 and f.类型 == WireType_LengthDelimited and f.字节:
                    内 = 线消息.decode(f.字节)
                    break
            if 内 is not None:
                for f in 内.全部字段:
                    if f.字段号 == 4 and f.类型 == WireType_LengthDelimited and f.字节:
                        载荷 = f.字节
                        break
        if not 载荷:
            return None
        try:
            明文 = _gz.decompress(载荷)
        except OSError:
            return None
        # 实测结构（解压后）：{ 2: [ { 1: ["MultiMsg"], 2: [ { 1: [消息…] } ] } ] }
        # 动作列表在 **#2**（不是 #1），每条消息在 动作["2"][i]["1"] 里。
        # 这里保持 protobuf 字节不动，直接把每条消息喂给现成的 解消息包 ——
        # 转成 dict 再解析等于白丢信息，合并转发里一样有 @ / 图片 / 引用。
        from 编解码.线格式层 import 线消息 as _线, WireType_LengthDelimited as _LD
        根2 = _线.decode(明文)
        if 根2 is None:
            return None
        出 = []
        for 动作f in 根2.全部字段:
            if 动作f.字段号 != 2 or 动作f.类型 != _LD or not 动作f.字节:
                continue
            动作 = _线.decode(动作f.字节)
            if 动作 is None:
                continue
            命令 = ""
            for g in 动作.全部字段:
                if g.字段号 == 1 and g.类型 == _LD and g.字节:
                    命令 = g.字节.decode("utf-8", "replace")
                    break
            if 命令 != "MultiMsg":
                continue
            for 组f in 动作.全部字段:
                if 组f.字段号 != 2 or 组f.类型 != _LD or not 组f.字节:
                    continue
                组 = _线.decode(组f.字节)
                if 组 is None:
                    continue
                for 消息f in 组.全部字段:
                    if 消息f.字段号 != 1 or 消息f.类型 != _LD or not 消息f.字节:
                        continue
                    包 = _线.decode(消息f.字节)
                    if 包 is None:
                        continue
                    # 转发节点是 msgType=9/subType=4，走 包成事件 会被「是不是
                    # 聊天消息」那张表拦掉（于是永远回 0 条）。节点单独摊。
                    出.append(消息解析.解转发节点(
                        包, 自号=int(self.账号) if str(self.账号).isdigit() else 0))
        return {"条数": len(出), "messages": 出}

    def _qzonebkn(self):
        psk = self._取pskey()
        if not psk:
            return "0"
        bkn = 5381
        for 字 in psk:
            bkn += (bkn << 5) + ord(字)
        return str(bkn & 0x7FFFFFFF)

    def _qzone请求(self, url, 参数=None, 体=None, 超时=12.0):
        """带 qzone cookie 发一次 HTTP GET，返回解析后的 JSON（去 JSONP 壳）。

        cookie 只有 p_skey（ptlogin2 那条 403），g_tk = djb2(p_skey) & 0x7FFFFFFF，
        和参照物的 getBknFromCookie 一致。
        """
        psk = getattr(self, "_pskey缓存", None)
        if not psk or psk[0] < time.time() - 600:
            psk = (time.time(), self._取pskey())
            self._pskey缓存 = psk
        if not psk[1]:
            return None
        键 = psk[1]
        bkn = 5381
        for 字 in 键:
            bkn += (bkn << 5) + ord(字)
        bkn &= 0x7FFFFFFF
        uin = str(self.账号 or "")
        参 = dict(参数 or {})
        参.setdefault("g_tk", str(bkn))
        if 参:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(参)
        cookie = "p_skey=%s; skey=%s; uin=o%s; p_uin=o%s" % (键, 键, uin, uin)
        # UA 与 Referer 是硬要求：拿 "QQ/8.9.63 Android" 那套 UA + h5 的 Referer，
        # qzone 的 CGI **一律回 403 Forbidden**（2026-11-20 实测，两次都是它）。
        # 换成桌面 Chrome UA + 本号空间做 Referer 之后整片就通了。
        头 = {
            "Cookie": cookie,
            "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
                           " (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
            "Referer": "https://user.qzone.qq.com/%s" % uin,
        }
        载荷 = None
        if 体 is not None:
            载荷 = dict(体)
            头["Content-Type"] = "application/x-www-form-urlencoded"
        # 走 requests 而不是 urllib：同样的 URL / 同样的头，urllib 一律 403，
        # requests 200（2026-11-20 对照过，差别在 urllib 那套默认头）。
        import requests as _rq
        try:
            if 载荷 is None:
                回 = _rq.get(url, headers=头, timeout=超时)
            else:
                回 = _rq.post(url, data=载荷, headers=头, timeout=超时)
            文 = 回.text or ""
            if 回.status_code != 200:
                日志控制.打("错误", "qzone 请求 HTTP %s · %s"
                              % (回.status_code, 文[:200]))
                return None
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "qzone 请求失败：%s" % e)
            return None
        # JSONP：_preloadCallback({...});  —— 只有**开头真的像回调**才剥壳。
        # 早先用「文本里有左括号就剥」，结果返回的纯 JSON 里带括号，被切成了半截。
        净 = 文.strip()
        for 头 in ("_preloadCallback(", "_Callback(", "_preloadCallback ("):
            if 净.startswith(头):
                净 = 净[净.find("(") + 1:净.rfind(")")]
                break
        文 = 净
        # 先按标准 JSON 试，不行就用宽解析（腾讯的 data 里是 JS 字面量）
        try:
            return json.loads(文)
        except ValueError:
            pass
        出 = 宽解析.解析内嵌(文)
        if 出 is None:
            日志控制.打("错误", "qzone 返回解析不出来「len=%d」" % len(文))
        return 出

    def _取pskey(self, 域名="qzone.qq.com"):
        """GetPskey 0x102a_0 → p_skey。比 ptlogin2 那条稳（那条 403）。
        响应：OidbBase#4 { 1: repeated { 1: 域名, 2: pskey } }（照参照物结构）"""
        起 = time.time()
        try:
            cmd, body = 消息构造.构造取pskey([域名])
            self.钩子.发包(cmd, body, 想要回包=False)
        except Exception:  # noqa: BLE001
            return None
        应答 = self._等应答(cmd, 6.0, 起=起)
        if not 应答:
            return None
        体 = 应答[1] if isinstance(应答, tuple) else 应答
        from 编解码.线格式层 import 线消息, WireType_LengthDelimited
        根 = 线消息.decode(体 or b"")
        if 根 is None:
            return None
        内 = None
        for f in 根.全部字段:
            if f.字段号 == 4 and f.类型 == WireType_LengthDelimited and f.字节:
                内 = 线消息.decode(f.字节)
                break
        if 内 is None:
            return None
        for f in 内.全部字段:
            if f.字段号 != 1 or f.类型 != WireType_LengthDelimited or not f.字节:
                continue
            条 = 线消息.decode(f.字节)
            if 条 is None:
                continue
            值 = ""
            for g in 条.全部字段:
                if g.字段号 == 2 and g.类型 == WireType_LengthDelimited and g.字节:
                    值 = g.字节.decode("utf-8", "replace")
            if 值:
                return 值
        return None

    def _取qzoneCookie(self):
        """拿 qzone 的 cookie（p_skey/skey）。

        参照物的链路：clientKey → ssl.ptlogin2.qq.com/jump → Set-Cookie。
        这里不跟随 302：cookie 在 302 的响应头里，跟过去反而丢了。
        """
        ck = self._取clientKey()
        if not ck:
            return None
        uin = str(self.账号 or "")
        if not uin.isdigit():
            return None
        url = ("https://ssl.ptlogin2.qq.com/jump?ptlang=1033&clientuin=%s"
               "&clientkey=%s&u1=https%%3AFFqzone.qq.comF%sFinfocenter&keyindex=%s"
               % (uin, ck[1], uin, ck[0]))

        class 不跳转(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):   # noqa: D401
                return None

        开 = urllib.request.build_opener(不跳转)
        try:
            应答 = 开.open(urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10)
            头 = 应答.headers
            状态 = 应答.status
        except urllib.error.HTTPError as e:
            头 = e.headers
            状态 = e.code
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "qzone cookie 请求失败：%s" % e)
            return None
        self._上次cookie调试 = {"状态": 状态, "位置": (头.get("Location") or "")[:120],
                              "SetCookie数": len(头.get_all("Set-Cookie") or []),
                              "URL": url[:120]}
        jar = {}
        for 值 in (头.get_all("Set-Cookie") or []):
            主 = 值.split(";")[0]
            if "=" in 主:
                k, v = 主.split("=", 1)
                jar[k.strip()] = v.strip()
        return jar or None

    def _Oidb群成员(self, 群号):
        """实时群成员（Oidb 0xfe7_3）。失败返回 None，让调用方回退快照。"""
        if not 群号:
            return None
        try:
            cmd, body = 消息构造.构造群成员列表(int(群号))
        except Exception:  # noqa: BLE001
            return None
        起 = time.time()
        try:
            self.钩子.发包(cmd, body, 想要回包=False)
        except Exception:  # noqa: BLE001
            return None
        应答 = self._等应答(cmd, 8.0, 起=起)
        if not 应答:
            return None
        体 = 应答[1] if isinstance(应答, tuple) else 应答
        码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
        if 码:
            日志控制.打("错误", "群成员列表被拒 errorCode=%s" % 码)
            return None
        try:
            成员 = 消息解析.解群成员列表(体, 自号=0)
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "群成员列表解析失败：%s" % e)
            return None
        return 成员 or None

    def _桥接群详情(self, 群号):
        """群详情直接从桥接的群列表里挑 —— 那份数据本来就带 groupName/memberCount/
        maxMember/ownerUid/createTime，没必要再逆 0x88d 的 config 必填位（那个一直回 69）。"""
        数据 = self._桥接执行(
            "var G=S.getGroupService(); G.getGroupList(true); return '发起';",
            等回调="群列表", 超时=6.0)
        if not isinstance(数据, dict):
            return None
        for g in 数据.get("列表") or []:
            try:
                if int(g.get("groupCode") or 0) != int(群号):
                    continue
            except (TypeError, ValueError):
                continue
            主 = g.get("groupOwnerId") or {}
            return {
                "group_id": int(g.get("groupCode") or 0),
                "group_name": g.get("groupName") or "",
                "member_count": int(g.get("memberCount") or 0),
                "max_member_count": int(g.get("maxMember") or 0),
                "owner_id": int(主.get("memberUin") or 0),
                "create_time": int(g.get("createTime") or 0),
                "is_top": bool(g.get("isTop")),
                "_原始": g,
            }
        return None

    def _桥接群列表(self):
        """实时群列表（桥接问 QQ 要）。拿不到返回 None，让调用方回退到快照。"""
        数据 = self._桥接执行("S.getGroupService().getGroupList(false); return '发起';",
                          等回调="群列表", 超时=6.0)
        if not isinstance(数据, dict):
            return None
        出 = []
        for g in 数据.get("列表") or []:
            try:
                出.append({
                    "group_id": int(g.get("groupCode") or 0),
                    "group_name": g.get("groupName") or "",
                    "member_count": int(g.get("memberCount") or 0),
                    "max_member_count": int(g.get("maxMember") or 0),
                })
            except (TypeError, ValueError):
                continue
        return 出 or None

    def _报登录态(self):
        if not self.钩子:
            return
        st = self.钩子.登录态
        if st["loggedIn"] == self._已登录:
            return
        self._已登录 = st["loggedIn"]
        self.投递({
            "time": int(time.time()),
            "self_id": int(st["uin"]) if str(st["uin"]).isdigit() else 0,
            "post_type": "meta_event",
            "meta_event_type": "lifecycle",
            "sub_type": "connect" if st["loggedIn"] else "disconnect",
        })

    # -- 上行包 → 事件 --
    def _上行(self, cmd, seq, uin, body, error=0):
        # 账号：QQ 在包头部自己填，先到的几个包（心跳）可能没有，学到之后就用它
        干净 = (uin or "").strip()
        if 干净.isdigit() and len(干净) >= 5:
            if 干净 != self.账号:
                self.账号 = 干净
                日志控制.绑定(干净)      # 日志级别是按号存的，学到号就换过来
                日志控制.打("常规", "学到账号 %s（来自包 %s）" % (干净, cmd))
            if self.钩子:
                self.钩子.登录态 = {"loggedIn": True, "uin": 干净}
        else:
            uin = self.账号 or "0"
        self._记应答(cmd, body, error)
        尾巴 = "" if not error else " 错误码=%s" % error
        计数.加("收包", 字节=len(body or b""))
        日志控制.打("常规", "收到包 seq=%s cmd=%s uin=%s 包体%dB%s"
                      % (seq, cmd, uin or "-", len(body or b""), 尾巴))
        if 日志控制.要("追踪"):
            日志控制.打("追踪", "收包 body=%s" % (body or b"").hex())
        self._留样本(cmd, seq, body)
        事件们 = self.编解码.包转事件(cmd, seq, uin, body) or []
        for 事件 in 事件们:
            # 桥接在的时候，message 事件让桥接发（它解析得更全，notice 等仍走这边）。
            # 但**注入到已经在跑的 QQ 时，桥接根本装不上**（napi 注册只在 wrapper.node
            # 初始化时发生一次），这种情况下 消息源 还是 "桥接"、桥接却一条也投不出来，
            # 按老写法就会把 message 事件全部 continue 掉 —— 机器人一声不响。
            # 判据改成"桥接最近 15 秒真的投过事件"，投不出来就自己顶上。
            if (self.消息源 == "桥接" and 事件.get("post_type") == "message"
                    and time.time() - self.桥接最近投递 < 15):
                continue
            _本地化图片(事件)
            发 = 事件.get("sender") or {}
            if 发.get("uid"):
                self.编解码.记uid(发.get("user_id"), 发.get("uid"))
            self._记消息(事件)
            self._本地化at(事件)
            self._本地化引用(事件)
            if os.environ.get("QQBOT_观望") == "1":
                日志控制.打("常规", "【观望】事件 %s" % json.dumps(事件, ensure_ascii=False))
                continue
            self.投递(事件)

    def 取自己账号(self):
        """学到的账号优先；还没学到就从 数据/ 下的账号目录推（自用单账号）。"""
        if str(self.账号).isdigit() and len(str(self.账号)) >= 5:
            return int(self.账号)
        环境 = os.environ.get("QQBOT_账号", "")
        if 环境.isdigit():
            return int(环境)
        # 数据按人格分，光看 数据/ 下的目录名已经认不出号了 —— 从 连接/账号 下的账号目录推
        号 = [号 for _软, 号, _目 in 层路径.账号们() if 号.isdigit()]
        return int(号[0]) if len(号) == 1 else 0

    def _转发(self, action, params):
        """把没实现的动作原样转给兜底协议端。失败就如实报，不假装。"""
        地址 = self.兜底地址.rstrip("/") + "/" + action
        try:
            体 = json.dumps(params or {}).encode()
            req = urllib.request.Request(地址, data=体,
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode() or "{}")
        except Exception as e:  # noqa: BLE001
            return {"status": "failed", "retcode": 1500,
                    "message": "兜底协议端不可用：%s" % e, "data": None}

    def _读快照(self):
        """群/好友/成员名单来自本地快照（切换协议端前从上一任导出的）。
        这是只读投影，不碰 NT 协议；名单变了要重新导出。"""
        if self._快照 is not None:
            return self._快照
        运 = 缓存目录(self.账号)
        路 = os.path.join(运, "名单快照.json") if 运 else ""
        if not 路 or not os.path.exists(路):
            return None
        try:
            with open(路, encoding="utf-8") as f:
                self._快照 = json.load(f)
        except Exception:  # noqa: BLE001
            return None
        return self._快照

    # -- 抓包留样（只落盘，不影响转发）--
    def _留样本(self, cmd, seq, body):
        if not body:
            return
        开关 = os.environ.get("QQBOT_抓包") == "1" or os.path.exists(
            os.path.join(os.path.dirname(试发标记()), "capture"))
        想要 = 开关 or ("Push" in str(cmd)) or ("PbSendMsg" in str(cmd))
        if not 想要:
            return
        目录 = 层路径.包样本
        try:
            os.makedirs(目录, exist_ok=True)
            名 = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in str(cmd))[:60]
            路径 = os.path.join(目录, "%s-%d.bin" % (名 or "未知", seq))
            if not os.path.exists(路径):
                with open(路径, "wb") as f:
                    f.write(body)
                日志控制.打("详细", "留样 %s「%d 字节」" % (os.path.basename(路径), len(body)))
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "留样失败：%s" % e)

    # -- 动作分发 --
    def 处理动作(self, action, params):
        st = self.钩子.登录态 if self.钩子 else {"loggedIn": False, "uin": "0"}
        uin = st.get("uin") or "0"

        if action == "get_version":
            return {"status": "ok", "retcode": 0, "data": {
                "app_name": "qqhook-protocol", "app_version": "0.1.0",
                "protocol_version": "v11"}}
        if action == "get_login_info":
            return {"status": "ok", "retcode": 0, "data": {
                "user_id": int(uin) if uin.isdigit() else 0,
                "nickname": self.昵称}}
        if action in ("get_group_member_list", "get_group_member_info"):
            快照 = self._读快照()
            if 快照 is None:
                return {"status": "failed", "retcode": 1404,
                        "message": "还没有名单快照（账号目录/运行时/名单快照.json 不存在）",
                        "data": []}
            if action == "get_friend_list":
                return {"status": "ok", "retcode": 0, "data": 快照.get("好友") or []}
            群号 = params.get("group_id")
            成员 = self._Oidb群成员(群号) or (快照.get("成员") or {}).get(str(群号)) or []
            if action == "get_group_member_list":
                return {"status": "ok", "retcode": 0, "data": 成员}
            目标 = params.get("user_id")
            单 = [m for m in 成员 if m.get("user_id") == 目标]
            return {"status": "ok" if 单 else "failed", "retcode": 0 if 单 else 1404,
                    "data": 单[0] if 单 else {}, "message": "" if 单 else "快照里没有这个成员"}

        if action in ("get_image", "get_file", "get_record", "get_voice"):
            # 参照物也是「查本地缓存」，不下载：getPhotoCache / getRecordCache。
            # 我们的图片缓存索引 _本地图片路径 现成，直接给它用。
            名 = params.get("file") or params.get("file_id") or ""
            路 = _本地图片路径(名) if 名 else None
            if not 路:
                return {"status": "failed", "retcode": 1404,
                        "message": "缓存里找不到这个图片/语音：%s" % 名, "data": None}
            try:
                大小 = os.path.getsize(路)
            except OSError:
                大小 = 0
            return {"status": "ok", "retcode": 0,
                    "data": {"file": 名, "path": 路, "url": "file://" + 路,
                             "size": 大小}}

        if action == "get_qzone_feeds":
            参 = {
                "uin": str(self.账号 or ""), "scope": "0", "view": "1", "gid": "",
                "flag": "1", "filter": "all", "applist": "all", "refresh": "0",
                "firstGetGroup": "0", "mixnocache": "0", "scene": "0",
                "sidomain": "qzonestyle.gtimg.cn",
                "count": str(int(params.get("count") or 10)),
                "begintime": "0", "dayspac": "0", "pagenum": "1",
                "aisortEndTime": "0", "aisortOffset": "0", "aisortBeginTime": "0",
                "aisortNextTime": "0", "icServerTime": "0", "externparam": "",
                "daylist": "", "uinlist": "",
                "getAisort": "0", "callback": "_preloadCallback",
                "format": "jsonp", "useutf8": "1", "outputhtmlfeed": "1",
                "usertime": str(int(time.time() * 1000)),
            }
            数据 = self._qzone请求(
                "https://h5.qzone.qq.com/proxy/domain/ic2.qzone.qq.com"
                "/cgi-bin/feeds/feeds3_html_more", 参)
            if 数据 is None:
                return {"status": "failed", "retcode": 1500,
                        "message": "qzone 好友动态请求失败（pskey 可能没拿到）", "data": None}
            码 = 数据.get("code")
            if 码 not in (0, None):
                return {"status": "failed", "retcode": int(码 or 0),
                        "message": "qzone 拒绝：code=%s subcode=%s"
                                   % (码, 数据.get("subcode")), "data": None}
            # 动态列表在 `data.data`（一个数组），机器人要的是 `data.feeds`。
            # 以前把原始回包整个塞进 data，机器人 `data.feeds` 永远是 None，
            # 于是它一直以为空间没人发动态（2026-11-20 对接口时发现的）。
            内 = 数据.get("data") or {}
            动态 = 内.get("data") if isinstance(内, dict) else None
            return {"status": "ok", "retcode": 0, "data": {
                "feeds": 动态 if isinstance(动态, list) else [],
                "has_more": bool((内.get("main") or {}).get("hasMoreFeeds"))
                            if isinstance(内, dict) else False,
                "raw": 数据,
            }}

        if action == "get_qzone_msg_list":
            目标 = str(params.get("target_uin") or self.账号 or "")
            # legacy 路由（h5.qzone.qq.com → taotao.qzone.qq.com）很容易撞 -10000
            # 「使用人数过多」，参照物实测 fallback 路由（user.qzone.qq.com → taotao.qq.com）
            # 不受这个限流。踩过一次就别忘了。
            数据 = self._qzone请求(
                "https://user.qzone.qq.com/proxy/domain/taotao.qq.com"
                "/cgi-bin/emotion_cgi_msglist_v6",
                {"uin": 目标, "ftype": "0", "sort": "0",
                 "pos": str(int(params.get("pos") or 0)),
                 "num": str(int(params.get("num") or 10)),
                 "replynum": "100", "callback": "_preloadCallback",
                 "code_version": "1", "format": "jsonp", "need_private_comment": "1"})
            if 数据 is None:
                return {"status": "failed", "retcode": 1500,
                        "message": "qzone 说说列表请求失败", "data": None}
            return {"status": "ok", "retcode": 0, "data": 数据}

        if action in ("like_qzone", "unlike_qzone"):
            喜欢 = action == "like_qzone"
            tid = str(params.get("tid") or "")
            目标 = str(params.get("target_uin") or self.账号 or "")
            自己 = str(self.账号 or "")
            if not tid:
                return {"status": "failed", "retcode": 1404,
                        "message": "缺 tid", "data": None}
            键 = "http://user.qzone.qq.com/%s/mood/%s" % (目标, tid)
            数据 = self._qzone请求(
                "https://h5.qzone.qq.com/proxy/domain/w.qzone.qq.com/cgi-bin/likes/"
                + ("internal_dolike_app" if 喜欢 else "internal_unlike_app"),
                None,
                体={"qzreferrer": "https://user.qzone.qq.com/%s" % 自己,
                    "opuin": 自己, "unikey": 键, "curkey": 键, "appid": "311",
                    "typeid": "0", "abstime": str(int(params.get("abstime") or 0)),
                    "fid": tid, "from": "1", "active": "0", "fupdate": "1",
                    "format": "json"})
            if 数据 is None:
                return {"status": "failed", "retcode": 1500,
                        "message": "qzone 点赞请求失败", "data": None}
            码 = 数据.get("code")
            if 码 not in (0, None):
                return {"status": "failed", "retcode": int(码 or 0),
                        "message": "qzone 拒绝：%s" % 数据.get("message"), "data": None}
            return {"status": "ok", "retcode": 0, "data": 数据}

        if action == "comment_qzone":
            tid = str(params.get("tid") or "")
            目标 = str(params.get("target_uin") or self.账号 or "")
            文 = str(params.get("content") or "")
            if not (tid and 文):
                return {"status": "failed", "retcode": 1404,
                        "message": "评论缺 tid 或 content", "data": None}
            自己 = str(self.账号 or "")
            数据 = self._qzone请求(
                "https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com"
                "/cgi-bin/emotion_cgi_re_feeds",
                {"g_tk": self._qzonebkn()}, 体={
                    "qzreferrer": "https://user.qzone.qq.com/%s" % 自己,
                    "topicId": "%s_%s__1" % (目标, tid),
                    "feedsType": "100", "inifertype": "1", "platformid": "qzone",
                    "uin": 自己, "hostUin": 目标, "content": 文,
                    "format": "fs", "ref": "", "epid": "",
                })
            if 数据 is None:
                return {"status": "failed", "retcode": 1500,
                        "message": "qzone 评论请求失败", "data": None}
            码 = 数据.get("code")
            if 码 not in (0, None):
                return {"status": "failed", "retcode": int(码 or 0),
                        "message": "qzone 评论被拒：%s" % 数据.get("message"), "data": None}
            return {"status": "ok", "retcode": 0, "data": 数据}

        # 说说的发/删/列已经搬到 接口/空间.py + 服务/空间说说.py，
        # 这里不再留第二份实现（两个实现必然漂移，删说说就是这么坏的）。

        if action == "qzone_cookie_debug":
            ck = self._取clientKey()
            信息 = {"clientKey": ("有 len=%d keyIndex=%s" % (len(ck[1]), ck[0])) if ck else "没有"}
            self._上次cookie调试 = None
            jar = self._取qzoneCookie() if ck else None
            信息["调试"] = getattr(self, "_上次cookie调试", None)
            psk = self._取pskey() if ck else None
            信息["pskey"] = ("有 len=%d" % len(psk)) if psk else "没有"
            if not jar:
                return {"status": "failed", "retcode": 1404,
                        "message": "拿不到 qzone cookie", "data": 信息}
            信息.update({"键": sorted(jar), "有p_skey": bool(jar.get("p_skey")),
                         "有skey": bool(jar.get("skey"))})
            信息["调试"] = getattr(self, "_上次cookie调试", None)
            psk = self._取pskey() if ck else None
            信息["pskey"] = ("有 len=%d" % len(psk)) if psk else "没有"
            return {"status": "ok", "retcode": 0, "data": 信息}

        # ---- 新接口走注册表（接口/ 目录，一个域一个文件）----
        _处理 = 接口注册.拿(action)
        if _处理 is not None:
            return _处理(self, params)

        if action == "oidb_raw":
            # 通用 Oidb 发放口：给 cmd/sub/body(hex) 就发，回包转字典。
            # 让「已登记但还没写专用构造器」的接口也能直接用。
            命令 = str(params.get("cmd") or "")
            if not 命令.startswith("OidbSvcTrpcTcp."):
                return {"status": "failed", "retcode": 1404,
                        "message": "cmd 必须是 OidbSvcTrpcTcp.0xNNN_M 形式", "data": None}
            try:
                载荷 = bytes.fromhex(str(params.get("body") or ""))
            except ValueError:
                return {"status": "failed", "retcode": 1404,
                        "message": "body 不是合法 hex", "data": None}
            命令段 = 命令.split(".", 1)[1]
            主, _, 子 = 命令段.partition("_")
            try:
                cmd号 = int(主, 16)
                sub号 = int(子 or 0)
            except ValueError:
                return {"status": "failed", "retcode": 1404,
                        "message": "cmd 解析不出来", "data": None}
            # 有的服务要 uinForm（OidbBase #12=1），不给就一直回空/业务码 ——
            # 以前 oidb_raw 没法带这个位，探「0xeac_0 列群精华」时白试了好几轮。
            体 = (消息构造._变长(1, cmd号) + 消息构造._变长(2, sub号)
                  + 消息构造._字节(4, 载荷))
            if int(params.get("保留") or params.get("reserved") or 0):
                体 += 消息构造._变长(12, 1)
            return self.发包解析(命令, 体)

        if action in ("q_raw_dbkey", "get_db_key"):
            # 密钥在应答 #4 里：{ 2: { 1: dbKey } }（内层 #1 是 hex 字符串）
            路 = params.get("db_path") or 默认消息库路径()
            try:
                salt = 消息构造.取库盐(路)
            except OSError as e:
                return {"status": "failed", "retcode": 1404,
                        "message": "读不到库文件 %s：%s" % (路, e), "data": None}
            if not salt:
                return {"status": "failed", "retcode": 1404,
                        "message": "%s 头部偏移 47 处不是 128 字符 hex 盐" % 路, "data": None}
            cmd, body = 消息构造.构造取库密钥(salt)
            起 = time.time()
            self.钩子.发包(cmd, body, 想要回包=False)
            应答 = self._等应答(cmd, 8.0, 起=起)
            if not 应答:
                return {"status": "failed", "retcode": 1500,
                        "message": "0xcde_2 无应答", "data": {"salt": salt}}
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            from 编解码.线格式层 import 线消息, WireType_LengthDelimited
            根 = 线消息.decode(体 or b"")
            头 = {}
            正文 = None
            for f in (根.全部字段 if 根 is not None else []):
                if f.字段号 in (1, 2, 3) and f.类型 != WireType_LengthDelimited:
                    头[f.字段号] = f.整数
                elif f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
                    正文 = f.字节 or b""
            内 = 线消息.decode(正文 or b"")
            密钥 = ""
            for f in (内.全部字段 if 内 is not None else []):
                if f.字段号 != 2 or f.类型 != WireType_LengthDelimited:
                    continue
                层 = 线消息.decode(f.字节 or b"")
                for g in (层.全部字段 if 层 is not None else []):
                    if g.字段号 == 1 and g.类型 == WireType_LengthDelimited and g.字节:
                        try:
                            密钥 = g.字节.decode("ascii")
                        except UnicodeDecodeError:
                            密钥 = ""
            if not 密钥:
                return {"status": "failed", "retcode": 1500,
                        "message": "0xcde_2 回包里没有 dbKey（业务码=%s）" % 头.get(3),
                        "data": {"头": 头, "字节数": len(体 or b""), "salt": salt}}
            return {"status": "ok", "retcode": 0,
                    "data": {"db_key": 密钥, "salt": salt, "业务码": 头.get(3)}}

        if action == "probe_readonly":
            import json as _json
            清单 = []
            try:
                with open("/tmp/只读缺口.txt", encoding="utf-8") as f:
                    for 行 in f:
                        段 = 行.split()
                        if len(段) == 3:
                            清单.append({"名": 段[0], "cmd": int(段[1]), "sub": int(段[2])})
            except OSError:
                return {"status": "failed", "retcode": 1500,
                        "message": "读不到 /tmp/只读缺口.txt", "data": None}
            _ = _json
            return {"status": "ok", "retcode": 0, "data": self.批量探测(清单)}

        if action == "get_group_info":
            群 = self._桥接群详情(int(params.get("group_id") or 0))
            if 群:
                return {"status": "ok", "retcode": 0, "data": 群}
            return {"status": "failed", "retcode": 1404,
                    "message": "桥接拿不到群详情（消息源不是桥接？）", "data": None}

        if action == "get_status":
            # OneBot 只要求 online/good，其余是我们自己加的（概览页要看的东西），
            # 多给的字段不会让标准客户端误会。
            钩 = self.钩子
            return {"status": "ok", "retcode": 0, "data": {
                "online": bool(st.get("loggedIn")), "good": True,
                "app_name": "qqhook-protocol", "app_version": "0.1.0",
                "账号": str(self.账号 or uin or ""),
                "消息源": self.消息源,
                "日志级别": 日志控制.级别(),
                "uptime": int(time.time() - self.启动时刻),
                "计数": 计数.快照(),
                "最后收包": int(getattr(钩, "_最后收包", 0) or 0),
                "健康": bool(钩.健康()) if 钩 and hasattr(钩, "健康") else None,
                "载荷pid": int(getattr(钩, "pid", 0) or 0) if 钩 else 0,
            }}
        # 二、其余走「接口目录（通用）+ 本机绑定（现场生成）」两级判定：
        #     目录说这条路怎么走，绑定说这台机器上到底有没有。
        条目 = self.接口目录.get(action)
        if not 条目:
            if self.接口目录状态 != "ok":
                return {"status": "failed", "retcode": 1404,
                        "message": "编解码层尚未接入：接口目录%s（通用包本该自带，检查是不是丢了）"
                                   % self.接口目录状态, "data": None}
            # 我们没实现的 → 转给兜底后端（NotRainMeow），它 155 个接口都有
            if self.兜底地址:
                return self._转发(action, params)
            return {"status": "failed", "retcode": 1404,
                    "message": "接口目录里没有这个动作：%s" % action, "data": None}

        通路 = 条目.get("通路")
        if 通路 not in ("jsapi", "trpc"):
            return {"status": "failed", "retcode": 1404,
                    "message": "编解码层尚未接入：%s 走「%s」通路，不是 NT 注入能做的"
                               "（%s）" % (action, 通路, 条目.get("说明") or ""),
                    "data": None}

        if 条目.get("确认度") != "实证" and not 试发开着():
            # QQBOT_TRIAL=1 只用于「第一次把某个接口打通」时放行一次，
            # 默认不通 —— 目录说没实证的执行了会让 1404 变成「假装成功」。
            return {"status": "failed", "retcode": 1404,
                    "message": "编解码层尚未接入：接口目录里 %s 还没实证（确认度=%s），"
                               "要试发就 touch %s"
                               % (action, 条目.get("确认度") or "未知", 试发标记()),
                    "data": None}

        命令 = 条目.get("方法") if 通路 == "jsapi" else 条目.get("命令")
        if not 命令:
            return {"status": "failed", "retcode": 1404,
                    "message": "编解码层尚未接入：接口目录里 %s 缺命令名" % action, "data": None}

        if 条目.get("免绑定"):
            # 我们自己实现了协议构造（不依赖 QQ 里有没有这个符号），直接放行
            pass
        elif self.本机绑定状态 != "ok":
            return {"status": "failed", "retcode": 1404,
                    "message": "编解码层尚未接入：本机绑定%s——目录里 %s 走 %s，"
                               "这台机器还没确认过（跑 构建/现场生成.py）"
                               % (self.本机绑定状态, action, 命令), "data": None}

        绑定 = (self.本机绑定.get(命令) or {}) if not 条目.get("免绑定") else {"存在": True}
        if not 绑定.get("存在"):
            return {"status": "failed", "retcode": 1404,
                    "message": "编解码层尚未接入：本机没有 %s（当前 QQ 版本不支持这条）" % 命令,
                    "data": None}

        类别 = 条目.get("类别")
        if 类别 not in ("发送", "社交", "操作", "资料", "群管"):
            return {"status": "failed", "retcode": 1404,
                    "message": "编解码层尚未接入：%s 是「%s」类动作，暂不支持"
                               % (action, 类别), "data": None}
        if action == "delete_msg":
            记 = self._查消息(params.get("message_id"))
            if not 记:
                # 索引里没有（自己刚发出去的那条往往还没进索引）——
                # 只要调用方肯给「群号 + 序号」就直接撤，不必等它被索引记住。
                群 = params.get("group_id")
                序 = params.get("message_seq")
                if 群 and 序:
                    记 = {"群号": int(群), "序号": int(序), "私聊": False}
                else:
                    return {"status": "failed", "retcode": 1404,
                            "message": "撤回不了：message_id=%s 不在本地索引里；"
                                       "也可以直接给 group_id + message_seq"
                                       % params.get("message_id"), "data": None}
            if 记["私聊"]:
                if not 记.get("随机"):
                    return {"status": "failed", "retcode": 1404,
                            "message": "这条私聊不是本机发的（收到的消息不带 随机/客户端序号），"
                                       "撤回不了", "data": None}
                对方uid = self.编解码.取uid(int(记.get("用户号") or 0))
                if not 对方uid:
                    return {"status": "failed", "retcode": 1404,
                            "message": "私聊撤回还不知道对方 uid（先让 TA 发条消息）",
                            "data": None}
                params = dict(params)
                params["_私聊撤回"] = [对方uid, int(记.get("序号") or 0),
                                       int(params.get("message_id") or 0),
                                       int(记["随机"]), int(记.get("时间") or 0),
                                       int(记.get("客户端序号") or 0)]
            if not 记["序号"]:
                return {"status": "failed", "retcode": 1404,
                        "message": "撤回不了：这条消息没记到序号", "data": None}
            params = dict(params)
            params["_群号"] = 记["群号"]
            params["_序号"] = 记["序号"]

        if action == "get_group_msg_history" and not params.get("message_seq"):
            末 = self._最新序号(params.get("group_id") or 0)
            if 末:
                params = dict(params)
                params["message_seq"] = 末
        try:
            self.编解码.账号 = self.取自己账号()   # 动作转包要用到自己的 uin
            # 发图要在造包阶段就申请上传（0x11c4/0x11c5），
            # 所以造包器要拿得到协议端本身（钩子 + 等应答都在它身上）。
            self.编解码.端 = self
            cmd, body = self.编解码.动作转包(action, params)
            # 发出去的那条消息的「客户端序号 / 随机 / 时间」得当场记住：
            # 私聊撤回是按这个四元组认消息的，事后拼不出来。
            self._发信参数 = (消息构造.取发送参数(body)
                              if cmd == 消息构造.命令名 else {})
        except NotImplementedError as e:
            return {"status": "failed", "retcode": 1404,
                    "message": "编解码层尚未接入：%s" % e, "data": None}
        # 不等 C 侧的 request_id 回包（Linux 上 completion 回空），改从上行流里抓应答：
        # MSF ack 只说明「送到了」，业务认不认账看应答里的 errorCode。
        起 = time.time()
        try:
            结果 = self.钩子.发包(cmd, body, 想要回包=False)
        except Exception as e:  # noqa: BLE001
            return {"status": "failed", "retcode": 1500,
                    "message": "发包失败：%s" % e, "data": None}
        if 结果.get("error"):
            return {"status": "failed", "retcode": int(结果["error"]),
                    "message": 结果["message"] or "发包失败"}
        应答 = self._等应答(cmd, 8.0, 起=起)
        if 应答 is None:
            return {"status": "failed", "retcode": 1500,
                    "message": "%s 发出去了但 8 秒没等到应答（QQ 可能没认这条命令）" % cmd,
                    "data": None}
        if action in ("get_doubt_friends_add_request",):
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            return {"status": "ok", "retcode": 0,
                    "data": {"原始": (体 or b"").hex(), "字节数": len(体 or b"")}}

        if action == "get_group_system_msg":
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
            if 码:
                return {"status": "failed", "retcode": int(码),
                        "message": "群申请列表被拒（errorCode=%s）" % 码, "data": None}
            from 编解码.线格式层 import 线消息, WireType_LengthDelimited
            根 = 线消息.decode(体 or b"")
            正文 = None
            if 根 is not None:
                for f in 根.全部字段:
                    if f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
                        正文 = f.字节
                        break
            return {"status": "ok", "retcode": 0,
                    "data": 消息解析.转字典(正文 or b"") or {}}

        if action == "get_profile_like":
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
            if 码:
                return {"status": "failed", "retcode": int(码),
                        "message": "获赞查询被拒（errorCode=%s）" % 码, "data": None}
            from 编解码.线格式层 import 线消息, WireType_LengthDelimited
            根 = 线消息.decode(体 or b"")
            正文 = None
            if 根 is not None:
                for f in 根.全部字段:
                    if f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
                        正文 = f.字节
                        break
            return {"status": "ok", "retcode": 0,
                    "data": 消息解析.转字典(正文 or b"") or {}}

        if action in ("q_raw_forward", "get_forward_msg"):
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
            if 码:
                return {"status": "failed", "retcode": int(码),
                        "message": "取合并转发被拒（MSF errorCode=%s）" % 码, "data": None}
            解析 = self._解合并转发(体)
            if 解析 is None:
                return {"status": "failed", "retcode": 1500,
                        "message": "合并转发应答解析失败（%d 字节）" % len(体 or b""),
                        "data": None}
            return {"status": "ok", "retcode": 0, "data": 解析}

        # 群文件那一族已经搬到「服务层 + 接口/群文件.py」，这里不再兜底（避免两套实现打架）。
        if action.startswith("q_raw_") or action in (
                "get_group_tags", "get_group_todo_list"):
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            from 编解码.线格式层 import 线消息, WireType_LengthDelimited
            根 = 线消息.decode(体 or b"")
            正文 = None
            if 根 is not None:
                for f in 根.全部字段:          # OidbBase #4 才是响应体
                    if f.字段号 == 4 and f.类型 == WireType_LengthDelimited:
                        正文 = f.字节
                        break
            return {"status": "ok", "retcode": 0,
                    "data": {"结构": 消息解析.转字典(正文 or b""),
                             "字节数": len(正文 or b"")}}

        if action == "get_doubt_friends_add_request":
            # 应答体在 Oidb #11 里是 trpc-sso 密文（能看到 "trpc-sso" 字样 + 密文），
            # 我们还没实现 QQ 那一层 sec 加解密 —— 如实说拿不到明文，不糊弄。
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            return {"status": "failed", "retcode": 1404,
                    "message": "%s 的应答是 trpc-sso 密文（%d 字节），"
                               "需要先做 QQ 的 sec 加解密才能解" % (action, len(体 or b"")),
                    "data": None}

        if action == "get_group_msg_history":
            自号 = int(self.账号) if str(self.账号).isdigit() else 0
            try:
                历史 = 消息解析.历史转事件(
                    (应答[1] if isinstance(应答, tuple) else 应答) or b"", 自号=自号)
            except Exception as e:  # noqa: BLE001
                return {"status": "failed", "retcode": 1500,
                        "message": "历史消息解析失败：%s" % e, "data": []}
            for 事件 in 历史:
                self._记消息(事件)             # 拉到历史也进索引：撤回/引用要用
            for 事件 in 历史:                  # 全部记完再换引用 id，否则前面的查不到后面的
                self._本地化引用(事件)
                事件.pop("post_type", None)   # 这里是查询结果，不是推送
            return {"status": "ok", "retcode": 0, "data": 历史}
        if cmd in (消息构造.命令名_群撤回, 消息构造.命令名_私聊撤回):
            # **成败要看回包体**，不能只看 MSF 的 error_code ——
            # 那个一直是 0（包送到了），业务认不认账写在 body 里：
            #   { #1 result, #2 错误说明 }   失败（私聊撤不对时就是
            #   {result:1, "empty msg_list"}），成功则是带 #3=1 / #5 通知的那种。
            from 编解码.线格式层 import 线消息 as _线, WireType_LengthDelimited as _LD
            体 = 应答[1] if isinstance(应答, tuple) else 应答
            码 = 应答[2] if isinstance(应答, tuple) and len(应答) > 2 else 0
            回包 = (体 or b"")
            根 = _线.decode(回包)
            结果, 说明 = 0, ""
            for f in (根.全部字段 if 根 is not None else []):
                if f.类型 == _LD:
                    if f.字段号 == 2:
                        说明 = (f.字节 or b"").decode("utf-8", "replace")
                elif f.字段号 == 1:
                    结果 = f.整数
            诊断 = {"msf_code": int(码), "result": 结果, "说明": 说明,
                    "回包字节": len(回包), "回包": 回包.hex()[:120]}
            if 码 or 结果:
                return {"status": "failed", "retcode": int(码 or 结果 or 1500),
                        "message": "撤回被拒：%s（MSF errorCode=%d，result=%d）"
                                   % (说明 or "服务端没给说明", int(码), 结果),
                        "data": 诊断}
            return {"status": "ok", "retcode": 0,
                    "data": {"message_id": 0, "诊断": 诊断}}
        if cmd == 消息构造.命令名:
            回执 = 消息构造.解发送回包(应答[1] if isinstance(应答, tuple) else 应答)
            if 回执["result"]:
                return {"status": "failed", "retcode": int(回执["result"]),
                        "message": "发送被拒（result=%d）%s"
                                   % (回执["result"], 回执["errMsg"]), "data": None}
            发信 = getattr(self, "_发信参数", {}) or {}
            序号 = int(回执["群序号"] or 回执["私聊序号"] or 0)
            mid = int(发信.get("随机") or 0) & 0x7FFFFFFF or 序号
            if mid:
                记 = {"群号": params.get("group_id"), "序号": 序号,
                     "发送者": int(self.账号) if str(self.账号).isdigit() else 0,
                     "时间": int(回执["时间"] or 发信.get("时间") or time.time()),
                     "私聊": not params.get("group_id"),
                     "随机": int(发信.get("随机") or 0),
                     "客户端序号": int(发信.get("客户端序号") or 0),
                     "用户号": params.get("user_id")}
                with self._索引锁:
                    self._消息索引[int(mid)] = 记
            return {"status": "ok", "retcode": 0,
                    "data": {"message_id": mid, "message_seq": 序号}}

        # 只有 OidbSvcTrpcTcp.* 的应答才有 {1:cmd,2:sub,3:errorCode} 这个头。
        # MessageSvc.PbSendMsg 的应答 #3 是**时间戳**，拿它当 errorCode 会把
        # 每一条发出去的消息都判成失败（errorCode=1795xxxxxx 就是这么来的）。
        if cmd.startswith("OidbSvcTrpcTcp."):
            回 = 消息构造.解Oidb回包(应答[1] if isinstance(应答, tuple) else 应答)
            if 回 and 回[0]:
                return {"status": "failed", "retcode": int(回[0]),
                        "message": "服务端拒绝（errorCode=%d）%s" % (回[0], 回[1]),
                        "data": None}
        return {"status": "ok", "retcode": 0, "data": {"message_id": 0}}

    def _桥接执行(self, 脚本, 等回调=None, 超时=8.0):
        """在 QQ 进程里跑一段 JS；给 等回调 就去 bridge-callbacks.jsonl 等那条回调。

        QQ 这些 API 大多是「发起 + 回调给结果」（getGroupList / getAllMemberList /
        getMultiMsg 都是），返回值是空对象，结果只能从 listener 回调里拿。
        """
        根 = os.environ.get("QQHOOK_RUNTIME_DIR") or "/run/user/1000/qqprobe"
        入 = os.path.join(根, "js-in.js")
        出 = os.path.join(根, "js-out.txt")
        回调口 = os.path.join(根, "bridge-callbacks.jsonl")
        前缀 = ("function __qh取会话(){if(globalThis.__qhS)return globalThis.__qhS;"
                "var 试=[];try{var W=globalThis.__qhW||(globalThis.__qhW=E.NodeIQQNTStartupSessionWrapper.create());"
                "var ids=W.getSessionIdList();if(ids&&ids.get&&ids.get('nt'))试.push(ids.get('nt'));}catch(e){}"
                "for(var i=1;i<=12;i++)试.push('nt_'+i);"
                "for(var k=0;k<试.length;k++){var t=null;try{t=E.NodeIQQNTWrapperSession.getNTWrapperSession(试[k]);}catch(e){continue;}"
                "if(!t)continue;try{if(t.getMsgService()){globalThis.__qhS=t;globalThis.__qhSid=试[k];return t;}}catch(e){}}return null;}"
                "var S=__qh取会话();\n")
        with self._桥接锁:
            try:
                旧出 = os.stat(出).st_mtime
            except OSError:
                旧出 = 0
            try:
                旧回调 = os.stat(回调口).st_size
            except OSError:
                旧回调 = 0
            with open(入, "w", encoding="utf-8") as f:
                f.write(前缀 + 脚本)
            截止 = time.time() + 超时
            if 等回调:
                while time.time() < 截止:
                    try:
                        st = os.stat(回调口)
                        if st.st_size > 旧回调:
                            with open(回调口, "rb") as f:
                                f.seek(旧回调)
                                块 = f.read(st.st_size - 旧回调)
                            旧回调 = st.st_size
                            for 行 in 块.splitlines():
                                if not 行.strip():
                                    continue
                                try:
                                    条 = json.loads(行)
                                except ValueError:
                                    continue
                                if 条.get("回调") == 等回调:
                                    return 条.get("数据")
                    except OSError:
                        pass
                    time.sleep(0.05)
                return None
            # 没指定回调就只等脚本跑完
            while time.time() < 截止:
                try:
                    if os.stat(出).st_mtime > 旧出:
                        return True
                except OSError:
                    pass
                time.sleep(0.05)
            return None

    def _注入桥接(self):
        """把监听器重新挂到 QQ 里（QQ 一重启 session 就换了，listener 跟着没）。

        走的就是 构建/桥接调用.py 那套文件管道：写 js-in.js，等 js-out.txt。
        注入失败就返回 False，调用方负责降级 —— 千万别「消息源写桥接但桥接没挂上」，
        那样会一条消息都收不到，比慢一点严重得多。
        """
        根 = os.environ.get("QQHOOK_RUNTIME_DIR") or "/run/user/1000/qqprobe"
        入 = os.path.join(根, "js-in.js")
        出 = os.path.join(根, "js-out.txt")
        引导 = 层路径.桥接引导
        try:
            脚本 = open(引导, encoding="utf-8").read()
            try:
                旧 = os.stat(出).st_mtime
            except OSError:
                旧 = 0
            with open(入, "w", encoding="utf-8") as f:
                f.write(脚本)
            截止 = time.time() + 10
            while time.time() < 截止:
                try:
                    if os.stat(出).st_mtime > 旧:
                        内容 = open(出, encoding="utf-8", errors="replace").read()
                        if 内容.startswith("OK"):
                            日志控制.打("常规", "桥接已注入：%s" % 内容.strip().split("\n")[-1])
                            return True
                        日志控制.打("错误", "桥接注入失败：%s" % 内容[:200])
                        return False
                except OSError:
                    pass
                time.sleep(0.1)
            日志控制.打("错误", "桥接注入超时")
            return False
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "桥接注入出错：%s" % e)
            return False

    def _桥接线程(self):
        """跟读 bridge-events.jsonl：QQ 的 listener 写一行，我们翻一条 OneBot 事件。

        用文件跟读而不是 socket，是因为桥接通道现在是 js-in.js/js-out.txt 的文件管道
        （200ms 轮询），先让链路跑起来；以后再换 socket。
        """
        路 = 桥接转换.事件文件()
        位 = 0
        ino = None
        提示过 = False
        while not getattr(self, "_关闭", False):
            try:
                st = os.stat(路)
                if ino != st.st_ino:
                    是轮转 = ino is not None      # 之前接过一个文件 → 这个是新轮转出来的
                    ino = st.st_ino
                    # 首次接上从**文件末尾**开始：文件里是上个进程留下的历史，
                    # 从头读会整段重放一遍（bot 那边会刷一串「重复消息已忽略」）。
                    # 轮转出来的新文件才从头读。
                    位 = 0 if 是轮转 else st.st_size
                    if not 提示过:
                        日志控制.打("常规", "桥接事件源已接上：%s" % 路)
                        提示过 = True
                if st.st_size > 位:
                    with open(路, "rb") as f:
                        f.seek(位)
                        块 = f.read(st.st_size - 位)
                    位 = st.st_size
                    for 行 in 块.splitlines():
                        if not 行.strip():
                            continue
                        try:
                            条 = json.loads(行)
                        except ValueError:
                            continue
                        if 条.get("类") != "msg":
                            continue
                        自号 = int(self.账号) if str(self.账号).isdigit() else 0
                        ev = 桥接转换.转事件(条.get("数据"), 自号=自号)
                        if not ev:
                            continue
                        _本地化图片(ev)
                        self._记消息(ev)
                        self._本地化at(ev)
                        self._本地化引用(ev)
                        发 = ev.get("sender") or {}
                        if 发.get("uid"):
                            self.编解码.记uid(发.get("user_id"), 发.get("uid"))
                        self.桥接最近投递 = time.time()
                        self.投递(ev)
            except FileNotFoundError:
                pass
            except Exception as e:  # noqa: BLE001
                日志控制.打("错误", "桥接线程出错：%s" % e)
            time.sleep(0.1)

    def 跑(self):
        if self.钩子:
            self.钩子.上行回调 = self._上行
        threading.Thread(target=self._登录态轮询, daemon=True).start()
        threading.Thread(target=self._心跳, daemon=True).start()
        if self.消息源 == "桥接":
            if self._注入桥接():
                threading.Thread(target=self._桥接线程, daemon=True, name="bridge").start()
                日志控制.打("常规", "消息源＝桥接「QQ 自己解析的 elements」")
            else:
                # 注入不上就老老实实用字节解析：宁可慢、宁可字段不全，
                # 也不能因为「桥接没起来」把消息全丢了。
                self.消息源 = "字节"
                日志控制.打("常规", "桥接不可用，已降级为字节解析")
        threading.Thread(target=self._看护连接, daemon=True).start()

    def _心跳(self):
        """每 30 秒给机器人一条 meta_event/heartbeat —— 没有它，机器人会判我们死了。

        2026-11-23 补：心跳里多带一个 `载荷`（= 钩子.健康()）。
        那天载荷在 QQ 进程里静默死了：协议端自己活得好好的、心跳照跳，
        机器人只看心跳，于是从早上 07:1x 到晚上都没人发现 QQ 其实发不出话。
        `good` 仍然恒 True（那是"登录态还不错"的意思，跟链路没关系），
        载荷健康单独一个字段，谁需要谁看。
        """
        while True:
            time.sleep(30)
            st = self.钩子.登录态 if self.钩子 else {"loggedIn": False}
            try:
                载荷 = bool(self.钩子.健康()) if self.钩子 else False
            except Exception:  # noqa: BLE001
                载荷 = False
            try:
                self.投递({
                    "post_type": "meta_event", "meta_event_type": "heartbeat",
                    "time": int(time.time()),
                    "self_id": int(self.账号) if str(self.账号).isdigit() else 0,
                    "status": {"online": bool(st.get("loggedIn")), "good": True,
                               "载荷": 载荷},
                    "interval": 30000,
                })
            except Exception:  # noqa: BLE001
                pass

    def _看护连接(self):
        """QQ 会重启（换 pid 就换一套 socket）。断了就重新找主进程再连，别等人来救。"""
        if not self.钩子:
            return
        while True:
            time.sleep(8)
            try:
                if not self.钩子.健康():
                    日志控制.打("错误", "载荷连接断了，重连中…")
                    self.钩子.close()
                    if self.钩子.重连(重试=20):
                        self.钩子.上行回调 = self._上行
                        日志控制.打("常规", "已重连")
                        self._报登录态()
            except Exception as e:  # noqa: BLE001
                日志控制.打("错误", "看护出错：%s" % e)

    def _登录态轮询(self):
        while True:
            self._报登录态()
            if (not getattr(self, "_预热过了", False)
                    and getattr(self, "钩子", None)
                    and (self.钩子.登录态 or {}).get("loggedIn")):
                self._预热过了 = True
                threading.Thread(target=self._预热名单, daemon=True,
                                 name="roster-warmup").start()
            time.sleep(0.5)

    def _预热名单(self):
        """登录后建全量 uid 表：好友 + **每个群的成员**。

        这是参照物 `runRosterWarmup` 干的事。不预热的话，本地表里只有好友的 uid，
        于是「给谁点赞」「设谁的名片/头衔」「设输入状态」对**群里的人**一律报
        「还不知道 user_id 的 uid」——2026-11-20 查点赞那次卡在这。
        群成员列表 0xfe7_3 一条就给 uid，遍历一遍就齐了。
        """
        时间 = time.time()
        try:
            组 = self.处理动作("get_group_list", {}) or {}
            群们 = 组.get("data") or []
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "预热：拉群列表失败 %s" % e)
            return
        加 = 0
        for g in 群们:
            gid = g.get("group_id")
            if not gid:
                continue
            try:
                成员 = self.处理动作("get_group_member_list", {"group_id": int(gid)}) or {}
            except Exception:  # noqa: BLE001
                continue
            for mm in (成员.get("data") or []):
                uin, uid = mm.get("user_id"), mm.get("uid")
                if uin and uid:
                    self.编解码.记uid(uin, uid)
                    加 += 1
        # 落盘：uid 表已由 记uid → 持久化.存uid 自动写进 SQLite，这里只打日志
        日志控制.打("常规", "预热名单：%d 个群，补了 %d 条 uid，耗时 %.1fs"
                      % (len(群们), 加, time.time() - 时间))


# ---------------------------------------------------------------- 假后端
class 假钩子:
    """--mock 用：不连 QQ，只为把 OneBot 那一侧测通。"""

    def __init__(self):
        self.登录态 = {"loggedIn": True, "uin": "10000"}
        self.上行回调 = None
        self.调用记录 = []

    def 发包(self, service_cmd, body, 想要回包=True, 超时=5.0):
        self.调用记录.append((service_cmd, body))
        return {"error": 0, "message": "", "body": b""}

    # 看护线程会问这两样 —— 假钩子永远「在线且健康」，
    # 少一个就每轮打一行「看护出错」，跑 mock 的人会以为是故障
    @property
    def pid(self):
        return 0

    def 健康(self):
        return True

    def close(self):
        pass




def 定位账号目录(账号=""):
    """标签 / uin 都认，返回 (账号目录, 标签)；找不到返回 (None, "")。

    一个号一个目录，配置只有一份：连接/账号/<平台>/<账号>/账号信息.yaml。
    以前是 数据/账号配置.yaml 里按缩进分节，注释一多就读错行、也没法一眼看出
    「这个号的 QQ 数据到底在哪」——目录化就是这个教训。
    """
    if not 账号:
        return (None, "")
    账号 = str(账号)
    直 = 层路径.账号目录(账号)          # 目录名就是 uin/标签，先直查
    if 直:
        return (直, 账号)
    for _软, 名, 目 in 层路径.账号们():   # 再按 yaml 里的 uin/标签/别称认
        值 = 读平铺yaml(os.path.join(目, "账号信息.yaml"))
        if 账号 in (值.get("uin"), 值.get("标签"), 值.get("别称")):
            return (目, 名)
    return (None, "")


def 读平铺yaml(路径):
    """只认 `键: 值` 这种平铺格式，不引 yaml 依赖（`#` 后面是注释）。"""
    结果 = {}
    try:
        with open(路径, encoding="utf-8") as f:
            for 行 in f:
                行 = 行.split("#")[0].rstrip()
                if not 行.strip() or ":" not in 行:
                    continue
                缩进 = len(行) - len(行.lstrip())
                if 缩进:
                    continue
                k, v = 行.strip().split(":", 1)
                结果[k.strip()] = v.strip().strip("'\"")
    except Exception:  # noqa: BLE001
        pass
    return 结果


def 读账号配置(账号=""):
    """多账号：账号目录里的 账号信息.yaml 覆盖全局网络配置。

    为什么要按账号分：每个 QQ 号要有自己的**端口、token、载荷运行时目录**，
    否则两个号会抢同一个 3000 端口、收同一份事件。

    现在的格式（一个号一个目录，推荐）：

        账号/1000000001/账号信息.yaml
            标签: 1000000001
            uin: 1000000001
            端口: 3000
            token: xxx
            运行时: <XDG_RUNTIME_DIR>/qqprobe-1000000001
            QQ配置: ~/.config-QQ-1000000001
            投递: http://127.0.0.1:8080/onebot

    **只有这一个来源**：没有这个目录／没这个号 → 返回空字典，退回全局配置。
    以前还有一份「数据/账号配置.yaml 按缩进分节」的老格式当兜底，2026-11-20 删掉了：
    同一个东西两种写法，出问题时要猜是哪一份生效，不值当。
    """
    if not 账号:
        return {}
    目, _ = 定位账号目录(账号)
    if not 目:
        return {}
    return 读平铺yaml(os.path.join(目, "账号信息.yaml"))


def 端点默认值():
    """协议端的默认端点：**只有自己的默认**，不再去读机器人的 网络配置.yaml。

    一个号的端口/token/投递都在 `账号信息.yaml` 里（那是连接实例的配置），
    账号没写就按这里的默认来：`http://127.0.0.1:3000`，投递 off。
    以前这里会读 `数据/网络配置.yaml` 拿机器人那边的监听地址当兜底 ——
    那是「她」的配置，协议端不该知道，也解释不通「为什么协议端的投递地址在机器人文件里」。
    """
    return {"onebot_url": "http://127.0.0.1:3000", "onebot_token": "",
            "listen_host": "", "listen_port": "", "listen_path": ""}


def 等载荷(钩子对象, 间隔=3, 提醒=60):
    """等 QQ 起来并被注入 —— 等到为止，**不因此退出**。

    2026-11-22 15:25 用户重启 QQ；15:27 协议端被拉起时载荷还没挂上，
    `钩子.连接()` 抛「找不到 QQ 主进程」→ 进程退出 → systemd 在 120 秒内连撞
    5 次 `StartLimitBurst` → **永久 failed**，机器人静默离线到 15:33 我去看才发现。
    运行中掉线有 `_看护连接` 管，**启动那一刻没人等** —— 这就是补上的那一环。

    判据和 C 宿主一致：pid 要 comm=qq、非子进程、且运行时目录里真有
    `mojo.<pid>.control.sock`（没 socket 的旧进程不算），所以这里找不到就是真没挂上。
    """
    开始 = time.time()
    下次提醒 = 开始
    原因 = "还没开始找"
    while True:
        if not 钩子对象.pid:
            钩子对象.pid = 钩子._找主进程(钩子对象.运行时目录)
        if 钩子对象.pid:
            try:
                钩子对象.连接(重试=2)
                日志控制.打("常规", "载荷管道已连上「等了 %d 秒」" % int(time.time() - 开始))
                return
            except Exception as e:  # noqa: BLE001
                原因 = "管道连不上：%s" % e
                # 可能挑中了一个正要退出的旧进程，下一轮重挑
                钩子对象.pid = None
        else:
            原因 = "找不到挂着载荷的 QQ 主进程"
        if time.time() >= 下次提醒:
            下次提醒 = time.time() + 提醒
            日志控制.打("常规", "等 QQ「%s」已等 %d 秒" % (原因, int(time.time() - 开始)))
        time.sleep(间隔)


def main():
    ap = argparse.ArgumentParser(description="自研 OneBot 11 协议端")
    ap.add_argument("--mock", action="store_true", help="不连 QQ，用假后端")
    ap.add_argument("--端口", type=int, default=0, help="动作服务端口（默认取 onebot_url）")
    ap.add_argument("--主机", default="127.0.0.1")
    ap.add_argument("--账号", default="",
                    help="只服务这一个号（uin 或标签都行）。读 协议原生/账号/<标签>/账号信息.yaml，"
                         "里面的 运行时/端口/token/投递 覆盖全局")
    ap.add_argument("--日志级别", default="",
                    help="临时压一个档位「静默/错误/常规/详细/追踪」，不改文件；"
                         "不写就用 账号/<uin>/日志/日志级别.yaml 里的，面板上改")
    args = ap.parse_args()

    net = 端点默认值()
    # 按账号覆盖：端口 / token / 载荷运行时目录 / 投递地址
    投递关 = False
    账号值 = 读账号配置(args.账号)
    真标签 = ""
    if args.账号:
        目, 真标签 = 定位账号目录(args.账号)
        if not 目:
            日志控制.打("错误", "账号 %s 在 账号/ 下没有目录，"
                              "回落全局配置「多个号会抢同一个端口」" % args.账号)
        elif 真标签 != args.账号:
            日志控制.打("常规", "账号 %s 归到目录 %s" % (args.账号, 真标签))
    # 日志级别按号说话：先绑定，后面每一条 日志控制.打 才知道该看哪个文件
    号 = 真标签 if args.账号 else ""
    if not 号 and str(args.账号 or "").isdigit():
        号 = str(args.账号)
    日志控制.绑定(号)
    if args.日志级别:
        日志控制.强制(args.日志级别)
    日志控制.打("常规", "日志级别＝%s「%s」"
                 % (日志控制.级别(), 日志控制.说明.get(日志控制.级别(), "")))
    if 账号值:
        if 账号值.get("端口"):
            net["onebot_url"] = "http://%s:%s" % (net.get("listen_host", "127.0.0.1"),
                                                  账号值["端口"])
        if 账号值.get("token"):
            net["onebot_token"] = 账号值["token"]
        if 账号值.get("运行时"):
            os.environ["QQHOOK_RUNTIME_DIR"] = 账号值["运行时"]
        if str(账号值.get("投递") or "").strip().lower() in ("off", "none", "-"):
            投递关 = True
            日志控制.打("常规", "账号 %s 的事件不投递「off」" % args.账号)
        elif 账号值.get("投递"):
            地址 = 账号值["投递"].rstrip("/")
            头, _, 尾 = 地址.partition("//")[2].partition("/")
            主, _, 端 = 头.partition(":")
            net["listen_host"] = 主 or "127.0.0.1"
            net["listen_port"] = 端 or "8080"
            net["listen_path"] = "/" + 尾 if 尾 else "/onebot"
        日志控制.打("常规", "账号 %s 用独立配置：端口 %s 运行时 %s"
                          % (args.账号, 账号值.get("端口") or "默认",
                             os.environ.get("QQHOOK_RUNTIME_DIR")))
    url = net.get("onebot_url") or "http://127.0.0.1:3000"
    端口 = args.端口 or int(url.rsplit(":", 1)[-1].strip("/") or 3000)
    token = net.get("onebot_token") or ""
    # 投递去哪儿由**这个号的账号信息.yaml** 决定；没写就是 off（不往任何地方推）。
    # 不再拿机器人的监听地址当兜底：协议端不该知道机器人开在哪个端口。
    投递 = ""
    if net.get("listen_host") and net.get("listen_port"):
        投递 = "http://%s:%s%s" % (net["listen_host"], net["listen_port"],
                                   net.get("listen_path") or "/onebot")

    if 投递关:
        投递 = "off"

    钩子对象 = 假钩子() if args.mock else 钩子()
    if not args.mock:
        等载荷(钩子对象)
        日志控制.打("常规", "QQ 主进程 pid=%s" % 钩子对象.pid)

    # 事件按哪一代推给机器人：协议是 OneBot 12，默认就推 12。
    # 对端只认老格式时，在 账号信息.yaml 写 协议版本: 11 回落。
    协议版本 = str(账号值.get("协议版本") or "12").strip() or "12"
    端 = 协议端(钩子对象, 投递, 协议版本=协议版本)
    # 多开时不必等收包才知道自己是谁；标签（非纯数字）只用来选配置，不当 uin
    if args.账号 and str(args.账号).isdigit():
        端.账号 = str(args.账号)
    服务 = 动作服务(端, args.主机, 端口, token)
    服务.启动()

    # WebSocket 网络层（可选，按账号配置开启）
    # 账号信息.yaml 可写 WS端口 / WS路径 / WS反向（逗号分隔多个 ws://url，支持 token@url 格式）
    WS端口 = int(账号值.get("WS端口", 0) or 0)
    WS路径 = str(账号值.get("WS路径", "/")).strip() or "/"
    WS反向列表 = []
    for 条 in str(账号值.get("WS反向", "") or "").split(","):
        条 = 条.strip()
        if not 条:
            continue
        # 格式：token@ws://host:port/path 或 ws://host:port/path
        if "@" in 条 and not 条.startswith("ws"):
            tok, _, url = 条.partition("@")
        else:
            tok, url = "", 条
        WS反向列表.append({"url": url, "token": tok, "角色": "Universal"})
    if WS端口 or WS反向列表:
        端.启动WS(主机="0.0.0.0", 端口=WS端口, token=token,
                 路径=WS路径, 反向列表=WS反向列表)

    端.跑()

    日志控制.打("常规", "动作服务 http://%s:%d 「token %s」"
                      % (args.主机, 端口, "已启用" if token else "未设"))
    日志控制.打("常规", "事件投递 %s（OneBot %s 格式）" % (投递, 协议版本))
    日志控制.打("常规", "登录态：%s" % json.dumps(钩子对象.登录态, ensure_ascii=False))
    try:
        while True:
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        服务.停()
        钩子对象.close()


def _落盘base64(串):
    """把 base64:// 的图片落到临时文件，回路径。

    用内容的 md5 当文件名 —— 同一张图发多次只写一次盘。
    后缀按魔数判，因为上传时要靠后缀定 picFormat。
    """
    import base64 as _b64
    import hashlib as _hash
    import tempfile as _tmp

    try:
        原 = _b64.b64decode(串, validate=False)
    except Exception:  # noqa: BLE001
        return None
    if not 原:
        return None
    if 原[:8] == b"\x89PNG\r\n\x1a\n":
        后 = ".png"
    elif 原[:6] in (b"GIF87a", b"GIF89a"):
        后 = ".gif"
    elif 原[:4] == b"RIFF" and 原[8:12] == b"WEBP":
        后 = ".webp"
    else:
        后 = ".jpg"
    名 = _hash.md5(原).hexdigest() + 后
    路 = os.path.join(_tmp.gettempdir(), "qqbot-img-" + 名)
    if not os.path.isfile(路):
        try:
            with open(路, "wb") as f:
                f.write(原)
        except OSError:
            return None
    return 路


if __name__ == "__main__":
    main()
