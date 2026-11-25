#!/usr/bin/env python3
"""协议端自测 —— 两条线各测一遍，不需要 QQ 登录态。

  A. 帧协议/钩子：直接连 C 载荷（用 联调台 起的实例），验证握手与请求回包
  B. OneBot 接口：假后端 + 真 HTTP，验证动作响应、token 校验、事件投递
"""
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.dont_write_bytecode = True   # 导入 协议端.py 时不生成 __pycache__
# 目录分了三层：构建/ 在 宿主层/ 下，ROOT 统一指「QQ根」（老脚本的假定）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PASS = FAIL = 0


def check(name, ok, extra=""):
    global PASS, FAIL
    print("%s %s%s" % ("✓" if ok else "✗", name, ("  " + extra) if extra else ""))
    PASS, FAIL = (PASS + 1, FAIL) if ok else (PASS, FAIL + 1)


def 载入协议端():
    spec = importlib.util.spec_from_file_location(
        "协议端模块", os.path.join(ROOT, "协议层", "协议端.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- A 帧协议
def 测帧协议(mod):
    print("\n— A. 帧协议 / 钩子（连真 C 载荷）—")
    目录 = "/tmp/qhtest-selftest"
    os.makedirs(目录, exist_ok=True)
    for f in os.listdir(目录):
        if f.endswith(".sock"):
            os.unlink(os.path.join(目录, f))

    so = os.path.join(ROOT, "载荷层", "产物", "native", "libqqhook.so")
    联调 = os.path.join(ROOT, "载荷层", "产物", "联调台")
    if not (os.path.exists(so) and os.path.exists(联调)):
        check("联调台/载荷存在", False, "先跑 ./构建.sh")
        return

    env = dict(os.environ, QQHOOK_RUNTIME_DIR=目录, QQHOOK_SO=so)
    proc = subprocess.Popen([联调, "25"], cwd=os.path.join(ROOT, "载荷层", "产物"),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, env=env)
    pid = None
    for _ in range(60):
        line = proc.stdout.readline()
        m = re.match(r"PID=(\d+)", line)
        if m:
            pid = int(m.group(1))
            break
        if not line and proc.poll() is not None:
            break
    check("载荷起来了", pid is not None, "pid=%s" % pid)
    if not pid:
        proc.kill()
        return

    try:
        h = mod.钩子(pid=pid, 运行时目录=目录)
        h.连接(重试=5)
        check("连上 control/recv 双通道", h.control is not None and h.recv is not None)

        # 等登录态帧
        for _ in range(40):
            if h.登录态.get("uin") is not None:
                break
            time.sleep(0.05)
        check("收到 loginState", isinstance(h.登录态, dict),
              json.dumps(h.登录态, ensure_ascii=False))
        check("未登录时为 false（内核层故意的保守口径）",
              h.登录态.get("loggedIn") is False)

        t0 = time.time()
        r = h.发包("Test.Cmd", b"hello-python")
        ms = int((time.time() - t0) * 1000)
        check("sendRequest 收到回包", isinstance(r, dict) and "error" in r,
              "error=%s 耗时%dms" % (r.get("error"), ms))
        check("内核未接入时如实报错（不是假装成功）",
              r.get("error") not in (0, None), "msg=%s" % (r.get("message") or "")[:40])

        # 上行回调注册不炸
        got = []
        h.上行回调 = lambda *a: got.append(a)
        check("上行回调可注册", callable(h.上行回调))
        h.close()
    finally:
        proc.kill()


# ---------------------------------------------------------------- B OneBot
def 测OneBot(mod):
    print("\n— B. OneBot 接口（假后端 + 真 HTTP）—")

    # 一个假机器人：只收事件
    事件箱 = []

    class 收事件(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            事件箱.append(json.loads(self.rfile.read(n).decode() or "{}"))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    bot_port = _空闲端口()
    bot = ThreadingHTTPServer(("127.0.0.1", bot_port), 收事件)
    threading.Thread(target=bot.serve_forever, daemon=True).start()

    假 = mod.假钩子()
    端 = mod.协议端(假, "http://127.0.0.1:%d/onebot" % bot_port)
    口 = _空闲端口()
    服务 = mod.动作服务(端, "127.0.0.1", 口, "tok123")
    服务.启动()
    端.跑()
    time.sleep(0.3)

    def 调(action, params=None, token="tok123"):
        req = urllib.request.Request(
            "http://127.0.0.1:%d/%s" % (口, action),
            data=json.dumps(params or {}).encode(),
            headers={"Content-Type": "application/json",
                     **({"Authorization": "Bearer " + token} if token else {})},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read().decode() or "{}"), r.status
        except urllib.error.HTTPError as e:
            return json.loads(e.read().decode() or "{}"), e.code

    d, code = 调("get_version")
    check("get_version", d.get("status") == "ok" and d["data"]["protocol_version"] == "v11",
          str(d.get("data")))

    假uin = int(假.登录态["uin"])
    d, _ = 调("get_login_info")
    check("get_login_info", d.get("status") == "ok" and d["data"]["user_id"] == 假uin,
          str(d.get("data")))

    d, _ = 调("get_status")
    check("get_status", d.get("status") == "ok" and d["data"]["online"] is True)

    d, code = 调("send_msg", {"message_type": "private", "user_id": 1, "message": "hi"})
    check("send_msg 走自研发包（假后端返回成功）", d.get("status") == "ok",
          "retcode=%s %s" % (d.get("retcode"), d.get("message") or ""))

    d, code = 调("send_msg", {"message_type": "private", "user_id": 1, "message": ""})
    check("空消息如实拒绝", d.get("status") == "failed", "retcode=%s" % d.get("retcode"))

    d, code = 调("no_such_action_xyz")
    check("未知动作不返回假成功", d.get("status") == "failed")

    d, code = 调("get_version", token="wrong-token")
    check("token 不对被拒", code == 401, "HTTP %s" % code)

    事件箱.clear()   # 登录态轮询也会推事件，先清掉再单独验投递
    端.投递({"post_type": "meta_event", "meta_event_type": "lifecycle",
             "sub_type": "connect", "self_id": 假uin, "time": int(time.time())})
    time.sleep(0.5)
    check("事件能投递到机器人", len(事件箱) >= 1
          and any(e.get("meta_event_type") == "lifecycle" for e in 事件箱),
          "收到 %d 条" % len(事件箱))

    服务.停()
    bot.shutdown()


def _空闲端口():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    mod = 载入协议端()
    测帧协议(mod)
    测OneBot(mod)
    print("\n结果：通过 %d，失败 %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
