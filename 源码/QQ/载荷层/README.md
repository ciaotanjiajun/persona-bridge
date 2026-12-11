# QQ 载荷层（Rust 自研）

注入到 QQ（Electron + wrapper.node）进程，hook SSO 发包/收包入口，打通
**协议端 ↔ 载荷层 ↔ QQ** 全链路的原生载荷。

- 语言：Rust（cdylib，无 strip）
- 目标：Linux x86_64 / QQ 3.2.36-55173（wrapper.node）
- 参照物：SnowNative（Rust 载荷定位/hook/收发 ABI）

## 目录结构

```
载荷层/
├── 源码层/                Rust 开发主线
│   ├── src/
│   │   ├── lib.rs         constructor、qqhook_rs_init、截获发包/收包、服务线程
│   │   ├── anchor.rs      锚点串 → LEA → .eh_frame_hdr 函数入口定位
│   │   ├── hook.rs        InlineHook 跳板 + 发包/收包钩子模板（5 参 ABI）
│   │   ├── pipe.rs        control.sock/recv.sock QHP1 帧协议 + 真发包
│   │   └── memory.rs      /proc/self/mem 安全读写、读 std::string
│   ├── Cargo.toml
│   └── target/release/libqq_payload.so   编译产物
├── dist/                  成品载荷（部署用）
│   └── libqq_payload-final-1211.so
├── tools/                 注入与调试工具
│   ├── 注入器              注入/卸载/重载（接受 pid + so 绝对路径）
│   ├── 锚探针              ELF 锚点定位探针
│   └── 联调台              收发联调
├── docs/                  设计/攻坚文档
│   ├── 自研载荷源码地图.md
│   └── 攻坚记录-*.md       关键根因与 ABI 实证
└── native/                旧 C 载荷参考（libqqhook.so / 桥接引导.js，已归档不再使用）
```

## 构建

```bash
cd 源码层
cargo build --release
```

## 部署（更新 dist 成品）

```bash
cp 源码层/target/release/libqq_payload.so dist/libqq_payload-final-1211.so
```

## 注入

```bash
# 找到 QQ 主进程（无 --type= 的那个）
tools/注入器 <pid> "$PWD/dist/libqq_payload-final-1211.so"

# 卸载 / 全卸载（清镜像）
tools/注入器 --卸载 <pid> dist/libqq_payload-final-1211.so
tools/注入器 --全卸载 <pid> dist/libqq_payload-final-1211.so
```

> 底线：一次重启 QQ + 单次注入，绝不累积注入。重启 QQ 前删全局锁
> `/run/user/1000/qqhook-global.lock`。

## 协议端对接

QQ 重启后必须重启协议端连上新 socket（载荷 pid 要对上当前 QQ）：

```bash
systemctl --user restart persona-bridge-qq
```

OneBot 适配层调用（Bearer 头，POST JSON）：

```bash
curl -s -X POST -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"action":"get_friend_list","params":{}}' http://127.0.0.1:3000/
```

## 运行时 socket

```
/run/user/1000/qqprobe-<uin>/
├── mojo.<qq_pid>.control.sock   协议端 → 载荷（发请求转发）
└── mojo.<qq_pid>.recv.sock      载荷 → 协议端（收包/应答推送）
```

## 关键实现要点（详见 docs/）

- **发包入口**：锚点 `msf.SendMsfRequest` → LEA → `.eh_frame_hdr` FDE 二分 +
  函数边界校验 + 序言对齐；钩子 ABI 5 参 `(service, cmd, body_span, trace, completion)`
- **收包入口**：`OnMSFResponse`；packet 结构 `+0x00` UIN、`+0x18` seq、
  `+0x20` cmd(std::string)、`+0x38` body vector **双层解引用**
- **真发包**：调发包入口（钩子 trampoline，非跳板），走完整钩子流程再续原逻辑
- **稳定性**：CAS 全局锁（跨 Electron fork 唯一）、`MSG_NOSIGNAL` 防 SIGPIPE

## 诊断

运行日志 `/tmp/qqhook-rs.log`；收发 dump `/tmp/imgcap/send-*.txt`（发包）、
`meta-*.txt`（收包）。
