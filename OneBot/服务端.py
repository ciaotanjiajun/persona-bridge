#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""服务端.py —— OneBot 11 这一侧的通用部分（跨连接、与具体平台无关）

哪边归这里、哪边归具体连接（现在的 连接/QQ/协议层）：

    放这里 —— QHP1 帧、载荷通道（POSIX 走 unix socket / Windows 走命名管道）、
              OneBot 11 HTTP 服务端（token 鉴权 + action 路由）、事件投递（POST 给机器人）
    不放这里 —— 某个平台自己的包格式、serviceCmd、protobuf 字段号、
                以及 动作实现 —— 那些归 连接/<平台>/协议层/

具体连接继承 `OneBot端` 并实现 `处理动作()`；帧、通道、HTTP、投递直接复用，
不用再各写一份。这样接第二个平台时，OneBot 这一侧一行都不用改。
"""

import json
import os
import socket
import struct
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import 日志控制  # noqa: E402
import 层路径  # noqa: E402
import v12  # noqa: E402  两代协议的翻译层，见 v12.py
import 网络  # noqa: E402  WebSocket 网络层（WS 服务端 / 反向客户端）


# ---------------------------------------------------------------- 自家流水
# 协议端自己也留一份「投给机器人的事件」，连接控制台的「聊天记录」读这份。
# **不去读 机器/日志/events.jsonl**：那是机器人自己的流水，样本和日志各归
# 各家，别窜目录（2026-11-25 用户明确要求）。
流水路 = os.path.join(层路径.日志根, "事件流水.jsonl")
流水上限 = 8 * 1024 * 1024
_流水锁 = threading.Lock()


def 记流水(事件, 体):
    """把一条投递出去的事件按行落到 日志/事件流水.jsonl（格式与机器人侧
    events.jsonl 一致，控制台那边同一套解析就能用）。"""
    try:
        os.makedirs(os.path.dirname(流水路), exist_ok=True)
        行 = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "type": "%s/%s" % (事件.get("post_type"), 事件.get("message_type")
                               or 事件.get("meta_event_type") or 事件.get("notice_type")),
            "mid": 事件.get("message_id"),
            "uid": 事件.get("user_id"),
            "gid": 事件.get("group_id"),
            "self": 事件.get("self_id"),
            "body": (体.decode("utf-8", "replace") if isinstance(体, bytes) else str(体)),
        }
        with _流水锁:
            if 流水上限 and os.path.exists(流水路) and os.path.getsize(流水路) > 流水上限:
                旧 = 流水路 + ".1"
                if os.path.exists(旧):
                    os.remove(旧)
                os.replace(流水路, 旧)
            with open(流水路, "a", encoding="utf-8") as f:
                f.write(json.dumps(行, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001  流水落不了盘不能影响投递
        日志控制.打("错误", "事件流水落盘失败：%s" % e)


# ---------------------------------------------------------------- 帧协议
# 与 C 载荷（载荷层/管道.c）逐字节对齐：
#   0 u32 magic | 4 u16 ver | 6 u16 op | 8 u32 reqId | 12 i32 status
#  16 u32 flags | 20 u32 cmdLen | 24 u32 msgLen | 28 u32 bodyLen | 32 u64 value0
魔数 = 0x31504851
版本 = 1
头长 = 40
头格式 = "<I" + "H" * 2 + "I" * 6 + "Q"   # 魔数+版本+op+reqId/status/flags/三长度+value0 = 40


class 计数表:
    """收发流量计数「进程内共享一份」。

    为什么放模块级而不是各算各的：发包在 钩子 里（它才是拿管道的那层），
    收包和投递在 协议端 里，两边各存一份就得在 get_status 里拼，迟早拼漏。
    一个进程只管一个号，共享一份最省事。
    """

    def __init__(self):
        self._数 = {"收包": 0, "发包": 0, "事件": 0, "收到字节": 0, "发出字节": 0}
        self._锁 = threading.Lock()

    def 加(self, 键, 量=1, 字节=0):
        with self._锁:
            self._数[键] = self._数.get(键, 0) + 量
            if 字节:
                self._数["发出字节" if 键 == "发包" else "收到字节"] += int(字节)

    def 快照(self):
        with self._锁:
            return dict(self._数)


计数 = 计数表()

OP_HELLO = 1
OP_SEND_REQUEST = 2
OP_SEND_ACK = 3
OP_SEND_REPLY = 4
OP_ERROR = 5
OP_RECV_PACKET = 6
OP_LOGIN_STATE = 7
FLAG_WANT_REPLY = 1 << 0
FLAG_LOGGED_IN = 1 << 2


def 是管道(路径):
    r"""Windows 命名管道长这样：\.\pipe\qqhook-control。"""
    return str(路径).startswith("\\\\") or str(路径).startswith("//./pipe/")


class _文件通道:
    """把命名管道包成"有 sendall/recv 的对象"，让 帧会话 两边共用一套代码。

    为什么要这层：载荷在 Windows 上走的是命名管道（见 载荷层/平台.c），
    但它对外给的还是同一套 QHP1 帧。所以差异只在这一个类里，帧编解码不动。
    """

    def __init__(self, path, 超时=10.0):
        self._f = open(path, "r+b", buffering=0)
        self._超时 = 超时

    def settimeout(self, _秒):
        pass

    def sendall(self, 数据):
        self._f.write(数据)
        self._f.flush()

    def recv(self, n):
        块 = self._f.read(n)
        return 块 if 块 else b""

    def close(self):
        try:
            self._f.close()
        except OSError:
            pass


class 帧会话:
    """一条载荷通道上的帧收发（POSIX：unix socket；Windows：命名管道）。"""

    def __init__(self, path, 超时=10.0):
        self.path = path
        if 是管道(path) or not hasattr(socket, "AF_UNIX"):
            self._sock = _文件通道(path, 超时)
        else:
            self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._sock.settimeout(超时)
            self._sock.connect(path)
        self._wlock = threading.Lock()

    def 发(self, op, request_id=0, status=0, flags=0, value0=0, cmd=b"", msg=b"", body=b""):
        if isinstance(cmd, str):
            cmd = cmd.encode()
        if isinstance(msg, str):
            msg = msg.encode()
        hdr = struct.pack(头格式, 魔数, 版本, op, request_id, status, flags,
                          len(cmd), len(msg), len(body), value0)
        with self._wlock:
            self._sock.sendall(hdr + cmd + msg + body)

    def 收(self):
        """读一帧；返回 dict，对端关闭返回 None。"""
        hdr = self._读满(头长)
        if hdr is None:
            return None
        magic, ver, op, reqid, status, flags, cmdlen, msglen, bodylen, value0 = \
            struct.unpack(头格式, hdr)
        if magic != 魔数 or ver != 版本:
            raise ValueError("帧头不对：magic=0x%x ver=%d" % (magic, ver))
        数据 = self._读满(cmdlen + msglen + bodylen) or b""
        cmd = 数据[:cmdlen].decode("utf-8", "replace")
        msg = 数据[cmdlen:cmdlen + msglen].decode("utf-8", "replace")
        body = 数据[cmdlen + msglen:]
        return {"op": op, "request_id": reqid, "status": status, "flags": flags,
                "value0": value0, "cmd": cmd, "msg": msg, "body": body}

    def _读满(self, n):
        if n == 0:
            return b""
        buf = b""
        while len(buf) < n:
            try:
                chunk = self._sock.recv(n - len(buf))
            except socket.timeout:
                raise
            if not chunk:
                return None
            buf += chunk
        return buf

    def close(self):
        try:
            self._sock.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- 钩子通道
class 钩子:
    """对接 C 载荷：control 通道发请求，recv 通道收上行包。"""

    def __init__(self, pid=None, 运行时目录=None):
        # 默认跟着载荷走：载荷的默认运行时目录是 <XDG_RUNTIME_DIR>/qqprobe
        self.运行时目录 = (运行时目录 or os.environ.get("QQHOOK_RUNTIME_DIR")
                          or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp",
                                          "qqprobe"))
        self.pid = pid or self._找主进程(self.运行时目录)
        self.control = None
        self.recv = None
        self.登录态 = {"loggedIn": False, "uin": "0"}
        self.上行回调 = None
        self._序号 = 1
        self._等待 = {}
        self._锁 = threading.Lock()
        self._关闭 = False
        self._最后收包 = time.time()

    # -- 发现进程 --
    @staticmethod
    def _找主进程(运行时目录=None):
        """和 C 宿主同一套判据：comm=qq、cmdline 无 --type=、父进程不是 qq。
        另外**优先选有 mojo.<pid>.control.sock 的那个** —— QQ 重启后会留一堆旧 socket 文件，
        光看进程会挑中已经不监听的那个。"""
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            pid = int(name)
            try:
                with open("/proc/%d/comm" % pid) as f:
                    comm = f.read().strip()
                if comm.lower() not in ("qq", "qq.exe"):
                    continue
                with open("/proc/%d/cmdline" % pid, "rb") as f:
                    argv = f.read().split(b"\0")
                if any(a.startswith(b"--type=") for a in argv):
                    continue
                ppid = 0
                with open("/proc/%d/status" % pid) as f:
                    for line in f:
                        if line.startswith("PPid:"):
                            ppid = int(line.split()[1])
                            break
                if ppid:
                    with open("/proc/%d/comm" % ppid) as f:
                        if f.read().strip().lower() == "qq":
                            continue
                if 运行时目录:
                    候选 = os.path.join(运行时目录, "mojo.%d.control.sock" % pid)
                    if not os.path.exists(候选):
                        continue        # 没有 socket 的旧进程，跳过
                return pid
            except Exception:  # noqa: BLE001
                continue
        return None

    def 健康(self):
        """进程还在 且 最近 90 秒还有包进来（心跳 10 秒一次，静默 90 秒就是僵了）。"""
        if not self.pid or not os.path.isdir("/proc/%d" % int(self.pid)):
            return False
        if not (self.control and self.recv):
            return False
        return (time.time() - self._最后收包) < 90

    def 重连(self, 重试=20):
        """QQ 重启会换 pid 和 socket，重新找一遍主进程再连。"""
        self._关闭 = False
        新 = self._找主进程(self.运行时目录)
        if not 新:
            return False
        self.pid = 新
        try:
            return self.连接(重试=重试)
        except Exception:  # noqa: BLE001
            return False

    def _路径(self, 后缀):
        # POSIX：运行时目录下的 unix socket；Windows：命名管道（载荷层/平台.c 那边同名）
        if os.name == "nt":
            return r"\\.\pipe\qqhook-%s-%d" % (后缀, self.pid)
        return os.path.join(self.运行时目录, "mojo.%d.%s.sock" % (self.pid, 后缀))

    def 连接(self, 重试=30):
        if not self.pid:
            raise RuntimeError("找不到 QQ 主进程")
        最后 = None
        for _ in range(重试):
            try:
                self.control = 帧会话(self._路径("control"))
                self.recv = 帧会话(self._路径("recv"), 超时=None)
                break
            except Exception as e:  # noqa: BLE001
                最后 = e
                # 半成功（control 通了、recv 没通）时把已开的 socket 关掉再重来，
                # 否则外层反复重试会漏 fd —— 协议端可能在外面等好几分钟。
                for s in (self.control, self.recv):
                    try:
                        if s:
                            s.close()
                    except Exception:  # noqa: BLE001
                        pass
                self.control = None
                self.recv = None
                time.sleep(1)
        if not self.control:
            raise RuntimeError("连不上载荷管道：%s" % 最后)
        threading.Thread(target=self._读控制, daemon=True).start()
        threading.Thread(target=self._读接收, daemon=True).start()
        return True

    def _读控制(self):
        while not self._关闭:
            try:
                f = self.control.收()
            except Exception:  # noqa: BLE001
                break
            if f is None:
                break
            self._处理(f, 接收=False)

    def _读接收(self):
        # 有包进来就刷新健康时间戳（心跳 10 秒一次，长时间静默说明链路僵了）
        while not self._关闭:
            try:
                f = self.recv.收()
                self._最后收包 = time.time()
            except Exception:  # noqa: BLE001
                break
            if f is None:
                break
            self._处理(f, 接收=True)

    def _处理(self, f, 接收):
        op = f["op"]
        if op == OP_HELLO:
            return
        if op == OP_LOGIN_STATE:
            已登录 = bool(f["flags"] & FLAG_LOGGED_IN) or f["status"] != 0
            self.登录态 = {"loggedIn": 已登录, "uin": f["msg"] or str(f["value0"])}
            return
        if op == OP_SEND_ACK:
            with self._锁:
                if f["request_id"] in self._等待:
                    self._等待[f["request_id"]]["acked"] = True
            return
        if op in (OP_SEND_REPLY, OP_ERROR):
            with self._锁:
                槽 = self._等待.get(f["request_id"])
            if 槽:
                槽["error"] = f["status"]
                槽["message"] = f["msg"]
                槽["body"] = f["body"]
                槽["事件"].set()
            return
        if op == OP_RECV_PACKET and self.上行回调:
            try:
                self.上行回调(f["cmd"], f["value0"], f["msg"], f["body"], f["status"])
            except Exception as e:  # noqa: BLE001
                日志控制.打("错误", "上行回调出错：%s" % e)

    def 发包(self, service_cmd, body, 想要回包=True, 超时=30.0):
        try:
            return self._发包(service_cmd, body, 想要回包, 超时)
        except Exception:
            self._最后收包 = 0.0        # 写管道失败=链路已断，让看护去重连
            raise

    def _发包(self, service_cmd, body, 想要回包=True, 超时=30.0):
        if not self.control:
            raise RuntimeError("control 通道没连上")
        计数.加("发包", 字节=len(body or b""))
        # 详细=发什么命令、多大；追踪=连包体 hex 一起「对照 SnowLuma 的 packet_send 就看这行」
        if 日志控制.要("详细"):
            日志控制.打("详细", "发包 serviceCmd=%s %dB"
                              % (service_cmd, len(body or b"")))
        if 日志控制.要("追踪"):
            日志控制.打("追踪", "发包 body=%s" % (body or b"").hex())
        槽 = {"事件": threading.Event(), "acked": False, "error": None,
              "message": "", "body": b""}
        with self._锁:
            # rid 分配必须在锁内：两个线程同时发包时裸读写 _序号 会拿到
            # 同一个 request_id，后到的回包把前一条的槽顶掉（响应串号）。
            rid = self._序号
            self._序号 = (self._序号 + 1) & 0xFFFFFFFF
            self._等待[rid] = 槽
        try:
            self.control.发(OP_SEND_REQUEST, request_id=rid,
                            flags=FLAG_WANT_REPLY if 想要回包 else 0,
                            cmd=service_cmd, body=body)
            if not 想要回包:
                # 写成功就算发出去，**不等 ack**。
                # ack 要经过载荷→control 通道回来，只要那条链路打嗝（读线程退出过一次），
                # 等它就变成 30 秒卡死；而消息其实早发出去了。
                return {"error": 0, "message": "", "body": b""}
            deadline = time.time() + 超时
            while not 槽["acked"] and time.time() < deadline:
                time.sleep(0.005)
            if not 槽["事件"].wait(max(0.0, deadline - time.time())):
                raise TimeoutError("等回包超时")
            return {"error": 槽["error"], "message": 槽["message"], "body": 槽["body"]}
        finally:
            with self._锁:
                self._等待.pop(rid, None)

    def close(self):
        self._关闭 = True
        for s in (self.control, self.recv):
            if s:
                s.close()

# ---------------------------------------------------------------- 动作服务
class 动作服务:
    def __init__(self, 协议端, 主机, 端口, token):
        self.协议端 = 协议端
        self.主机 = 主机
        self.端口 = 端口
        self.token = token
        self._httpd = None

    def 启动(self):
        端 = self

        class 处理(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):  # 静音
                pass

            def _回(self, obj, code=200):
                # default=str：任何没转成字面量的值（bytes、时间对象…）都不会让整个响应炸掉。
                # 之前 群申请列表 就是死在 bytes 上，HTTP 直接超时，什么都看不到。
                体 = json.dumps(obj, ensure_ascii=False, default=str).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(体)))
                self.end_headers()
                self.wfile.write(体)

            def _校验(self):
                if not 端.token:
                    return True
                头 = self.headers.get("Authorization", "")
                return 头 == "Bearer " + 端.token

            def do_GET(self):
                if not self._校验():
                    return self._回({"status": "failed", "retcode": 1403,
                                     "message": "token 不对"}, 401)
                路径 = self.path.strip("/").split("?")[0]
                if 路径 in ("", "status", "get_status"):
                    return self._回(端.协议端.处理动作("get_status", {}))
                return self._回({"status": "failed", "retcode": 1404,
                                 "message": "不认识的路径：%s" % 路径}, 404)

            def do_POST(self):
                if not self._校验():
                    return self._回({"status": "failed", "retcode": 1403,
                                     "message": "token 不对"}, 401)
                长度 = int(self.headers.get("Content-Length") or 0)
                原始 = self.rfile.read(长度) if 长度 else b"{}"
                try:
                    参数 = json.loads(原始.decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    return self._回({"status": "failed", "retcode": 1400,
                                     "message": "请求体不是 JSON"}, 400)
                路径 = self.path.strip("/").split("?")[0]
                动作 = v12.动作名(路径, 参数)
                参数.pop("action", None)
                if not 动作:
                    return self._回({"status": "failed", "retcode": 1400,
                                     "message": "没给 action"}, 400)
                # 这个请求按 12 还是 11 处理：路径 v12 前缀 / X-OneBot-Version 头 /
                # 只有 12 才有的动作名 / 参数里带 detail_type。11 的老调用一条都不命中，
                # 所以 12 是叠加上去的，不是替换 —— 这就是向下兼容。
                十二 = v12.是十二(路径, 参数, self.headers.get("X-OneBot-Version", ""))
                if 日志控制.要("详细"):
                    短 = json.dumps(参数, ensure_ascii=False, default=str)
                    日志控制.打("详细", "动作 %s%s 参数 %s%s"
                                      % (动作, "（12）" if 十二 else "", 短[:300],
                                         "…" if len(短) > 300 else ""))
                try:
                    if 十二 and 动作 == "get_supported_actions":
                        结果 = v12.转结果(动作, {"status": "ok", "retcode": 0, "data": []},
                                          getattr(端.协议端, "平台", None))
                    elif 十二:
                        实动作, 实参 = v12.动作(动作, 参数)
                        结果 = v12.转结果(动作, 端.协议端.处理动作(实动作, 实参),
                                          getattr(端.协议端, "平台", None))
                    else:
                        结果 = 端.协议端.处理动作(动作, 参数)
                except NotImplementedError as e:
                    结果 = {"status": "failed", "retcode": 1404,
                            "message": str(e), "data": None}
                except Exception as e:  # noqa: BLE001
                    结果 = {"status": "failed", "retcode": 1500,
                            "message": "%s: %s" % (type(e).__name__, e), "data": None}
                if 日志控制.要("追踪"):
                    日志控制.打("追踪", "动作 %s 回 status=%s retcode=%s"
                                      % (动作, 结果.get("status"), 结果.get("retcode")))
                return self._回(结果)

        self._httpd = ThreadingHTTPServer((self.主机, self.端口), 处理)
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        return self._httpd

    def 停(self):
        if self._httpd:
            self._httpd.shutdown()

# 投递是**本机回环**调用，绝不能走系统代理：桌面环境下 http_proxy 常被
# 梯子客户端写成 http://127.0.0.1:12334，而 Python 的 no_proxy 不认
# `127.0.0.0/8` 这种 CIDR 写法 —— 于是投递被塞进代理，代理回 502，
# 事件全丢（表现：协议端在收消息，机器人一条也不说话）。
_本机直连 = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---------------------------------------------------------------- OneBot 端基类
class OneBot端:
    """OneBot 侧对具体连接的最小契约：把事件抛给机器人、接一个 action 分给实现。

    具体连接（如 连接/QQ/协议层/协议端.py 的 协议端）继承它：
      · 投递 直接用（所有事件都是「一句话 + 若干段」，与平台无关）
      · 处理动作 必须自己实现（那是平台专属的知识）

    协议版本 决定往机器人推哪一代事件格式：
      "12"  推 OneBot 12 事件（段数组 + 字符串 ID + self 对象），见 v12.转事件。默认
      "11"  回落：原样推 OneBot 11 事件，给只认老格式的对端用
    动作侧不用这个开关：11 和 12 的名字同时都认，谁发谁选代。
    """

    协议版本 = "12"
    # 这个连接是哪个平台。12 事件的 self.platform 就用它 ——
    # 以前这一格写死 qq，哔哩哔哩的事件也被标成 qq，机器人那边分不清是谁。
    平台 = "qq"

    def 启动WS(self, 主机="0.0.0.0", 端口=0, token="", 路径="/",
             反向列表=None):
        """启动 WebSocket 网络层。

        参数：
          主机/端口/token/路径  → WS 服务端（正向），机器人框架连进来
          反向列表              → 反向 WS 客户端列表，每项 {"url": "...", "token": "...", "角色": "Universal"}

        调用一次即可，多次调用只生效一次。
        """
        if getattr(self, "_ws已启动", False):
            return
        self._ws已启动 = True
        self._ws服务端 = 网络.WS服务端(self, 主机, 端口, token, 路径)
        self._ws服务端.启动()
        self._ws客户端集 = []
        for 条 in (反向列表 or []):
            if not 条.get("url"):
                continue
            cli = 网络.WS客户端(self, 条["url"],
                               token=条.get("token", ""),
                               角色=条.get("角色", "Universal"))
            cli.启动()
            self._ws客户端集.append(cli)

    def 投递(self, 事件):
        # 多账号时可以让某个号"只供接口、不喂机器人"：投递写成 off 就行。
        # （否则两个号的事件都进同一个 bot，机器人会拿小号的身份去回大号的私聊）
        if str(self.投递地址 or "").strip().lower() in ("", "off", "none", "-"):
            return
        try:
            体 = json.dumps(事件, ensure_ascii=False, default=str).encode()
            发 = 体
            if str(self.协议版本 or "12").strip() != "11":
                发 = json.dumps(v12.转事件(事件, self.平台), ensure_ascii=False,
                                default=str).encode()

            # 1. HTTP 投递（POST 给机器人）
            req = urllib.request.Request(
                self.投递地址, data=发,
                headers={"Content-Type": "application/json"}, method="POST")
            with _本机直连.open(req, timeout=8) as r:
                r.read()
            计数.加("事件")
            记流水(事件, 体)      # 流水一律记 11 的原形：控制台和排查都按一套字段看

            # 2. WS 广播（推给所有已连接的 WS 客户端）
            网络.总线.广播(发.decode("utf-8"))

            # 3. 反向 WS 客户端（主动连出去的对端）
            for cli in getattr(self, "_ws客户端集", []):
                cli.发事件(发.decode("utf-8"))

        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "投递事件失败：%s" % e)

    def 处理动作(self, action, params):
        """子类必须实现：把 OneBot 的 action 翻译成这个平台的动作。"""
        raise NotImplementedError("这个连接没实现动作 %s" % action)

    # ------------------------------------------------------------ 配置热更新
    def _配置若变则读(self):
        """`账号信息.yaml` 变了就把 cookie 这类配置重读一遍。

        为什么要有（2026-12-06）：协议端启动时读一次 配置，之后再不重读 ——
        登录态补进 yaml 之后进程还拿着旧的空 cookie 天天喊「sessionid/SESSDATA 是空的」，
        人看着登录态明明写进去了，查半天才发现要重启才生效。改文件不重启就生效，
        这才算落了盘就算数。

        只重读一格（cookie），别的键不跟着变：端口、投递地址这类是要稳定的服务参数，
        半路换了会跟已起的 HTTP 服务对不上。mtime 没变就直接返回，一次 stat 的事。
        """
        路 = os.path.join(getattr(self, "账号目录", ""), "账号信息.yaml")
        try:
            时 = os.path.getmtime(路)
        except OSError:
            return                                   # 文件不在，按原来那份跑
        if 时 == getattr(self, "_配置时刻", None):
            return
        self._配置时刻 = 时
        值 = None
        try:
            import yaml
            with open(路, encoding="utf-8") as f:
                值 = yaml.safe_load(f) or {}
        except Exception as e:                      # noqa: BLE001
            日志控制.打("警告", "账号信息.yaml 读不动（%s: %s）—— 还按原来那份 cookie 跑"
                       % (type(e).__name__, e))
            return
        新cookie = (值 or {}).get("cookie")
        旧 = (getattr(self, "配置", {}) or {}).get("cookie")
        if 新cookie is not None and 新cookie != 旧:
            self.配置["cookie"] = 新cookie
            try:
                self.重新拼cookie()
            except Exception as e:                  # noqa: BLE001
                日志控制.打("警告", "cookie 重拼失败：%s: %s" % (type(e).__name__, e))
                return
            日志控制.打("常规", "账号信息.yaml 的登录态变了，已重读 cookie（不用重启）")
