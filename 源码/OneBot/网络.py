#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""网络.py —— OneBot WebSocket 网络层（正向 WS 服务端 + 反向 WS 客户端）

SnowLuma 等生态的 OneBot 实现都提供 WS 接入，机器人框架（NapCat/Lagrange/NoneBot 等）
普遍优先走 WS。HTTP 只走「发请求 → 等响应」，WS 能双向推事件 + 收 API，
延迟更低、连接更稳。

三个角色：
  WS服务端   ws://host:port/  —— Universal（API+事件）、/api（纯 API）、/event（纯事件）
  WS客户端   ws://host:port/  —— 反向连接，支持 X-Client-Role: Universal/Api/Event
  HTTP投递   POST 给多个对端（已有的投递地址复用）

协议（与 SnowLuma/OneBot 生态对齐）：
  · 事件帧   {post_type, message_type, ...}     ← 服务端推给客户端
  · API 帧   {action, params, echo}             ← 客户端发给服务端
  · 响应帧   {status, retcode, data, echo}      ← 服务端回给客户端（echo 透传）
  · 生命周期 {meta_event_type: "lifecycle", sub_type: "connect"/"enable"}
  · 心跳     {meta_event_type: "heartbeat", interval: 30000}
"""

import asyncio
import json
import threading
import time

import 日志控制

try:
    import websockets
    from websockets.exceptions import ConnectionClosed
    _WS_OK = True
except ImportError:
    _WS_OK = False

# 心跳间隔（毫秒），与 SnowLuma OneBotInstance.HEARTBEAT_INTERVAL 一致
心跳毫秒 = 30_000


# ================================================================ 工具
def _跑异步(协程, 超时=10):
    """从同步代码里跑一个协程，返回结果。"""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        # 已在事件循环里，用线程跑（极少见）
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            return ex.submit(asyncio.run, 协程).result(timeout=超时)
    return asyncio.run(asyncio.wait_for(协程, 超时))


# ================================================================ 事件广播总线
class 事件总线:
    """事件分发给所有已连接的 WS 客户端。线程安全。"""

    def __init__(self):
        self._连接集 = set()       # asyncio 任务所在 loop 的连接
        self._环 = None            # 事件循环引用（WS 服务端启动时绑定）
        self._锁 = threading.Lock()

    def 绑定环(self, 环):
        self._环 = 环

    def 注册(self, 连接):
        with self._锁:
            self._连接集.add(连接)

    def 注销(self, 连接):
        with self._锁:
            self._连接集.discard(连接)

    def 广播(self, 帧: str, 角色过滤=None):
        """向所有匹配角色的连接推帧。同步调用（从任意线程）。"""
        if not self._环:
            return
        asyncio.run_coroutine_threadsafe(self._广播异步(帧, 角色过滤), self._环)

    async def _广播异步(self, 帧, 角色过滤):
        with self._锁:
            目标 = [c for c in self._连接集
                    if not 角色过滤 or c.角色 in (角色过滤, "Universal")]
        for 连接 in 目标:
            try:
                await 连接.ws.send(帧)
            except Exception:
                pass  # 连接关闭后自动从集合移除

    @property
    def 连接数(self):
        with self._锁:
            return len(self._连接集)


# ================================================================ 全局总线
总线 = 事件总线()


# ================================================================ 生命周期帧
def _生命周期帧(子类, self_id=0):
    return {
        "time": int(time.time()),
        "self_id": int(self_id),
        "post_type": "meta_event",
        "meta_event_type": "lifecycle",
        "sub_type": 子类,   # connect / enable / disable
    }


def _心跳帧(self_id=0):
    return {
        "time": int(time.time()),
        "self_id": int(self_id),
        "post_type": "meta_event",
        "meta_event_type": "heartbeat",
        "interval": 心跳毫秒,
    }


# ================================================================ WS 服务端（正向）
class WS服务端:
    """OneBot WS 服务端：接受一个或多个机器人框架连接。

    路径规则（与 SnowLuma 对齐）：
      /         → Universal（可收 API、会推事件）
      /api      → 纯 API（可收 API、不推事件）
      /event    → 纯事件（不收 API、会推事件）
      其它      → 400

    鉴权：`Authorization: Bearer <token>`（token 为空则不鉴权）
    """

    def __init__(self, 协议端, 主机="0.0.0.0", 端口=0, token="", 路径="/"):
        self.协议端 = 协议端
        self.主机 = 主机
        self.端口 = 端口
        self.token = token
        self.路径 = 路径 or "/"
        self._环 = None
        self._server = None
        self._线程 = None

    def 启动(self):
        if not _WS_OK:
            日志控制.打("警告", "websockets 库未安装，WS 服务端不可用（pip install websockets）")
            return
        self._环 = asyncio.new_event_loop()
        总线.绑定环(self._环)
        self._线程 = threading.Thread(target=self._跑环, daemon=True, name="ws-server")
        self._线程.start()
        # 等服务就绪
        for _ in range(50):
            if self._server:
                break
            time.sleep(0.05)
        if self._server:
            日志控制.打("常规", "WS 服务端 ws://%s:%d%s 「token %s」"
                              % (self.主机, self.端口, self.路径,
                                 "已启用" if self.token else "未设"))
        else:
            日志控制.打("错误", "WS 服务端启动失败（端口 %d 被占用？）" % self.端口)

    def _跑环(self):
        asyncio.set_event_loop(self._环)
        self._环.run_until_complete(self._启动协程())
        self._环.run_forever()

    async def _启动协程(self):
        self._server = await websockets.serve(
            self._处理连接,
            self.主机,
            self.端口,
            max_size=20 * 1024 * 1024,   # 20MB，和 SnowLuma 一致
        )

    def 停(self):
        if self._环:
            self._环.call_soon_threadsafe(self._环.stop)

    # ---- 连接处理
    async def _处理连接(self, ws):
        # 路径校验
        路径 = ws.request.path if hasattr(ws.request, "path") else "/"
        角色 = self._判定角色(路径)
        if not 角色:
            await ws.close(1008, "bad path")
            return

        # token 校验
        if self.token:
            头 = ws.request.headers.get("Authorization", "") if hasattr(ws.request, "headers") else ""
            if 头 != "Bearer " + self.token:
                await ws.close(1008, "invalid access token")
                return

        连接 = WS连接(ws, 角色, self.协议端)
        总线.注册(连接)

        # 发 bootstrap 生命周期帧（connect + enable + heartbeat）
        self_id = self._取self_id()
        for 帧 in [_生命周期帧("connect", self_id),
                   _生命周期帧("enable", self_id),
                   _心跳帧(self_id)]:
            try:
                await ws.send(json.dumps(帧, ensure_ascii=False))
            except Exception:
                break

        日志控制.打("常规", "WS 客户端已连接「%s」%s" % (角色, 路径))

        try:
            async for 消息 in ws:
                await 连接.处理(消息)
        except ConnectionClosed:
            pass
        except Exception as e:
            日志控制.打("错误", "WS 连接异常：%s" % e)
        finally:
            总线.注销(连接)
            日志控制.打("常规", "WS 客户端已断开「%s」" % 角色)

    def _判定角色(self, 路径):
        路径 = 路径.rstrip("/") or "/"
        基 = self.路径.rstrip("/") or "/"
        if 路径 == 基:
            return "Universal"
        if 路径 == "/api":
            return "Api"
        if 路径 == "/event":
            return "Event"
        return None

    def _取self_id(self):
        return int(self.协议端.账号) if str(getattr(self.协议端, "账号", "")).isdigit() else 0


# ================================================================ WS 连接包装
class WS连接:
    """一条 WS 连接的封装：收 API 帧、过滤角色。"""

    def __init__(self, ws, 角色, 协议端):
        self.ws = ws
        self.角色 = 角色      # Universal / Api / Event
        self.协议端 = 协议端

    async def 处理(self, 消息):
        """处理收到的 API 帧。Event 角色忽略 API。"""
        if self.角色 == "Event":
            return  # 纯事件连接不收 API
        try:
            if isinstance(消息, bytes):
                消息 = 消息.decode("utf-8", "replace")
            请求 = json.loads(消息)
        except Exception:
            return
        动作 = 请求.get("action", "")
        参数 = 请求.get("params", {}) or {}
        echo = 请求.get("echo")
        if not 动作:
            return
        try:
            结果 = self.协议端.处理动作(动作, 参数)
        except NotImplementedError as e:
            结果 = {"status": "failed", "retcode": 1404, "message": str(e), "data": None}
        except Exception as e:
            结果 = {"status": "failed", "retcode": 1500,
                    "message": "%s: %s" % (type(e).__name__, e), "data": None}
        if echo is not None:
            结果["echo"] = echo
        try:
            await self.ws.send(json.dumps(结果, ensure_ascii=False, default=str))
        except Exception:
            pass


# ================================================================ WS 客户端（反向）
class WS客户端:
    """反向 WS：主动连接对端机器人框架。

    对端是 NapCat/NoneBot 等，我们当 OneBot 端，推事件 + 接 API。
    连接头带 `X-Client-Role: Universal|Api|Event`（和 SnowLuma 一致）。
    断线自动重连（默认 5s）。
    """

    def __init__(self, 协议端, url, token="", 角色="Universal", 重连毫秒=5000):
        self.协议端 = 协议端
        self.url = url
        self.token = token
        self.角色 = 角色
        self.重连毫秒 = 重连毫秒
        self._环 = None
        self._线程 = None
        self._ws = None
        self._已停 = False

    def 启动(self):
        if not _WS_OK:
            日志控制.打("警告", "websockets 库未安装，WS 客户端不可用")
            return
        self._环 = asyncio.new_event_loop()
        self._线程 = threading.Thread(target=self._跑环, daemon=True, name="ws-client")
        self._线程.start()
        日志控制.打("常规", "WS 反向连接 %s「%s」" % (self.url, self.角色))

    def _跑环(self):
        asyncio.set_event_loop(self._环)
        self._环.run_until_complete(self._主协程())

    async def _主协程(self):
        while not self._已停:
            try:
                头 = {"X-Client-Role": self.角色}
                if self.token:
                    头["Authorization"] = "Bearer " + self.token
                async with websockets.connect(self.url, additional_headers=头,
                                               max_size=20 * 1024 * 1024) as ws:
                    self._ws = ws
                    日志控制.打("常规", "WS 反向连接已建立 %s" % self.url)
                    # 发生命周期帧
                    self_id = self._取self_id()
                    for 帧 in [_生命周期帧("connect", self_id),
                               _生命周期帧("enable", self_id),
                               _心跳帧(self_id)]:
                        await ws.send(json.dumps(帧, ensure_ascii=False))
                    # 接收 API
                    async for 消息 in ws:
                        await self._处理入站(消息)
            except Exception as e:
                日志控制.打("错误", "WS 反向连接失败 %s：%s" % (self.url, e))
            finally:
                self._ws = None
            if not self._已停:
                await asyncio.sleep(self.重连毫秒 / 1000.0)

    async def _处理入站(self, 消息):
        if self.角色 == "Event":
            return  # 纯事件连接不收 API
        try:
            if isinstance(消息, bytes):
                消息 = 消息.decode("utf-8", "replace")
            请求 = json.loads(消息)
        except Exception:
            return
        动作 = 请求.get("action", "")
        参数 = 请求.get("params", {}) or {}
        echo = 请求.get("echo")
        if not 动作 or not self._ws:
            return
        try:
            结果 = self.协议端.处理动作(动作, 参数)
        except NotImplementedError as e:
            结果 = {"status": "failed", "retcode": 1404, "message": str(e), "data": None}
        except Exception as e:
            结果 = {"status": "failed", "retcode": 1500,
                    "message": "%s: %s" % (type(e).__name__, e), "data": None}
        if echo is not None:
            结果["echo"] = echo
        try:
            await self._ws.send(json.dumps(结果, ensure_ascii=False, default=str))
        except Exception:
            pass

    def 发事件(self, 帧: str):
        """同步调用：推一帧事件到对端。"""
        if not self._ws or self.角色 == "Api":
            return
        if self._环:
            asyncio.run_coroutine_threadsafe(self._发帧(帧), self._环)

    async def _发帧(self, 帧):
        if self._ws:
            try:
                await self._ws.send(帧)
            except Exception:
                pass

    def _取self_id(self):
        return int(self.协议端.账号) if str(getattr(self.协议端, "账号", "")).isdigit() else 0

    def 停(self):
        self._已停 = True
        if self._环:
            self._环.call_soon_threadsafe(self._环.stop)
