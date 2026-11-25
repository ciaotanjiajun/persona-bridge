#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""桥接调用 —— 在**正在运行的 QQ 进程里**执行一段 JS，把结果拿回来。

这条路是参照物（NapCat / SnowLuma）走的路：不自己在字节流里逆 protobuf，
而是问 QQ 自己「这条消息解析成什么了」。它们的坑少就是因为这个。

我们已经打通的部分（2026-11-19 10:2x 在本机 QQ 3.2.35 实测）：

    E = globalThis.__qqhook_exports        // wrapper.node 的 104 个导出
    W = E.NodeIQQNTStartupSessionWrapper.create()
    ids = W.getSessionIdList()             // Map{ 'nt': 'nt_1', 'gpro': 'gpro_1' }
    S = E.NodeIQQNTWrapperSession.getNTWrapperSession('nt_1')   // ← 正在跑的那个
    S.getMsgService()                      // 304 个方法：addKernelMsgListener / sendMsg / recallMsg …

注意两个坑：
  · `create()` 每调一次就会多出一个空壳 session（nt_2、nt_3…），
    真正的那个一直是 **nt_1**（判据：getMsgService() 返回 object）。要缓存，别反复建。
  · 管道是文件轮询（200ms），所以脚本必须**同步返回**；异步结果得自己另外落盘。

用法：
    python3 构建/桥接调用.py 'return 1+1'
    python3 构建/桥接调用.py -f /tmp/探针.js
    python3 构建/桥接调用.py --检查        # 报一下桥接通道是否活着
"""

import os
import sys
import time


def 目录():
    return os.environ.get("QQHOOK_RUNTIME_DIR") or "/run/user/1000/qqprobe"


def 调用(脚本, 超时=10.0):
    根 = 目录()
    入 = os.path.join(根, "js-in.js")
    出 = os.path.join(根, "js-out.txt")
    try:
        旧 = os.stat(出).st_mtime
    except OSError:
        旧 = 0
    with open(入, "w", encoding="utf-8") as f:
        f.write(脚本)
    截止 = time.time() + 超时
    while time.time() < 截止:
        try:
            if os.stat(出).st_mtime > 旧:
                内容 = open(出, encoding="utf-8", errors="replace").read()
                if 内容.startswith("OK"):
                    return True, 内容[2:].lstrip("\n")
                return False, 内容[4:].lstrip("\n") if 内容.startswith("ERR") else 内容
        except OSError:
            pass
        time.sleep(0.1)
    return False, "超时：%d 秒内没等到 js-out.txt（桥接没跑起来？）" % int(超时)


# 取「正在跑的那个 session」：判据是 getMsgService() 返回 object。
# 不能只看 ids.get('nt') —— 我们自己 create() 出来的空壳也会占着那个位置（sid=0）。
前缀 = """function __qh取会话() {
  if (globalThis.__qhS) return globalThis.__qhS;
  var 试 = [];
  try { var W = globalThis.__qhW || (globalThis.__qhW = E.NodeIQQNTStartupSessionWrapper.create());
        var ids = W.getSessionIdList();
        if (ids && ids.get && ids.get('nt')) 试.push(ids.get('nt')); } catch (e) {}
  for (var i = 1; i <= 12; i++) 试.push('nt_' + i);
  for (var k = 0; k < 试.length; k++) {
    var t = null;
    try { t = E.NodeIQQNTWrapperSession.getNTWrapperSession(试[k]); } catch (e) { continue; }
    if (!t) continue;
    try { if (t.getMsgService()) { globalThis.__qhS = t; globalThis.__qhSid = 试[k]; return t; } } catch (e) {}
  }
  return null;
}
var S = __qh取会话();
"""


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "--检查":
        ok, 出 = 调用("return '活着的，导出数=' + Object.keys(E).length;", 5)
        print(("OK  " if ok else "失败 ") + 出)
        return 0 if ok else 1
    if args[0] == "-f":
        脚本 = open(args[1], encoding="utf-8").read()
    else:
        脚本 = args[0]
    # 脚本可以用 S（会话）和 E（导出），也可以完全不碰它们
    ok, 出 = 调用(前缀 + 脚本)
    print(出)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
