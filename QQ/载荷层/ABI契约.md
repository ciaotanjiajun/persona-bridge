# SnowLuma 原生层 ABI 契约

本文件是从 `SnowLuma-v2.4.2-linux-x64-lite` 逆向 + 其 TS 源码（`packages/core/src/hook/`）
推导出的**唯一权威契约**。自研实现必须逐字节对齐，否则 TS 层无法对接。

---

## 一、`.node` 宿主（由 Node 侧 `process.dlopen` 加载）

`packages/core/src/hook/injector.ts` 通过 `process.dlopen(mod, addonPath)` 加载，
然后调用 `mod.exports` 上的三个函数。

### 1.1 `getAllMainProcess(): number[]`

返回目标进程（QQ 主进程）的 pid 列表。

- 原实现：按 `kProcessHints` 扫 `/proc/*/comm`、`/proc/*/exe`，
  命中 `ntqq` / `qqnt` / `linuxqq` / `libqq` / `/opt/QQ/`。
- 本机实际路径：`/opt/apps/linux.qq.com/files/qq`，comm 为 `qq`。
- 必须**排除子进程**：Electron 的 `--type=zygote` / `--type=renderer` / `--type=gpu-process`
  在 `/proc/PID/cmdline` 里带 `--type=`，主进程不带。

### 1.2 `loadModuleManual(pid: number, dylibPath: string): ManualMapHandle`

```ts
export interface ManualMapHandle {
  base: bigint;            // 模块加载基址
  entry: bigint;           // 入口点
  exceptionTable: bigint;  // Win 专用，Linux 返回 0n
  size: number;            // 模块大小
}
```

原实现：把 `.so` 手工映射进 QQ（`parse_manual_elf` → `remote_mmap` →
`apply_rela_table` → 调 entry）。

**本实现的策略变更**：载荷改为 `LD_PRELOAD` 注入（见《架构说明》），
因此本函数不再做映射，而是**校验载荷已就位**：
检测 `mojo.<pid>.control.sock` 是否存在，存在则返回哑 handle，否则抛错。

### 1.3 `unloadModuleManual(pid: number, handle: ManualMapHandle): void`

原实现：远程 `munmap`。本实现：空操作（载荷随 QQ 进程生命周期回收）。

---

## 二、`.so` 载荷（被注入 QQ 进程内）

七个 C 导出，**全部零参数**。名字用本项目前缀 `qqhook_`，注入器与联调台按名字 dlsym
取地址，改名字必须同步改 `构建/注入器.c`、`构建/联调台.c`：

```c
const char* qqhook_backend_version(void);   // 返回 rodata 静态串
int         qqhook_is_loaded(void);         // g_loaded != 0
const char* qqhook_control_socket(void);    // g_control_path.data
const char* qqhook_recv_socket(void);       // g_recv_path.data
int         qqhook_start_dynamic(void);     // start_service_for_pid(getpid(), true)
int         qqhook_stop_dynamic(void);      // stop_service_impl(false)；恒返回 1
int         qqhook_unload_dynamic(void);    // stop_service + dlclose；返回前已离开本镜像
```

注入完成后，宿主只需在目标进程里调用 `start_dynamic()`，其余全部由载荷自理
（开 socket、起解析线程、装 hook）。

### 2.1 卸载/重挂的三条契约（2026-11-22 加，防「卸完再挂就崩」）

这三个文件都在运行时目录（`<运行时>/`）里，是载荷与注入器之间的约定：

| 文件 | 谁写 | 干什么 |
|---|---|---|
| `qqhook.slot` | 载荷 `start_service` 时 `flock(LOCK_EX\|LOCK_NB)` | **槽位独占**：一个进程只认一份在跑的载荷。抢不到 → 本份直接不启动（日志「槽位被另一份载荷占着」），并且**不许 unlink 别人的 socket** |
| `qqhook.current` | 载荷起来后写一行 `pid\t世代\t自己.so 的路径` | 注入器靠它**找对镜像**。进程里可能同时映射着好几份 qqhook（半卸载放不掉的那些），符号偏移各不相同，猜错就会把「卸载/启动」打到别人的地址上 |
| `qqhook.log` | 载荷全程 | 起不来的真正原因（槽位被占、钩子序言不符）都在这儿，上层出错时贴尾巴 |

配套语义（对齐 SnowLuma / SnowNative）：

- **`start_dynamic` 幂等**：每次调用 `世代 + 1`，先把残留钩子原字节写回去再整表重装，
  线程带自己的世代、换代就退。所以 `stop_dynamic` 之后可以再 `start_dynamic`，不用退出进程。
- **`stop_dynamic` 会清场**：还原钩子 → 叫醒并断开客户端连接 → 清空任务队列 → join 线程 →
  关闭并 unlink 两个 socket → **让出槽位** → 标记保留（镜像还在，随时能热启动）。
- **`unload_dynamic` 的 dlclose 是异步的**：远程调用返回 ≠ 镜像走了。注入器必须自己等
  基址从 `/proc/<pid>/maps` 消失（最多 5 秒）再回话，结论只有「镜像已释放」和「半卸载」两种。
- **同路径 `dlopen` 会命中旧句柄**，构造函数不重跑。所以「要复活」用 `start_dynamic`，
  「要换新载荷」必须换内容（暂存名跟着变），不能指望再 dlopen 一次同名文件。

---

## 三、Unix Socket 协议（TS `qq-hook-client.ts` 权威定义）

### 3.1 路径

```
运行时目录：$QQHOOK_RUNTIME_DIR  ||  $XDG_RUNTIME_DIR  ||  /tmp/qqhook-<uid>
控制通道：  <dir>/mojo.<pid>.control.sock
接收通道：  <dir>/mojo.<pid>.recv.sock
```

两条通道，**载荷是服务端**（`bind` + `listen`），TS 侧是客户端。

### 3.2 帧格式（`HEADER_SIZE = 40`，小端）

| 偏移 | 宽度 | 字段 | 说明 |
|---|---|---|---|
| 0 | u32 | magic | 固定 `0x31504851`（ASCII `"QHP1"`） |
| 4 | u16 | version | 固定 `1` |
| 6 | u16 | op | 见 3.3 |
| 8 | u32 | requestId | 请求关联号 |
| 12 | i32 | status | 错误码 / 登录标志 |
| 16 | u32 | flags | 位标志 |
| 20 | u32 | cmdLen | 紧随头部的 cmd 字节数 |
| 24 | u32 | msgLen | 紧随 cmd 的 msg 字节数 |
| 28 | u32 | bodyLen | 紧随 msg 的 body 字节数 |
| 32 | u64 | value0 | seq / uin / pid（按 op 解释） |

载荷区顺序固定：`cmd`(UTF-8) → `msg`(UTF-8) → `body`(裸字节)。

### 3.3 op 枚举

```
1 hello        2 sendRequest   3 sendAck    4 sendReply
5 error        6 recvPacket    7 loginState
```

flags：`1<<0 = wantReply`，`1<<2 = loggedIn`。

`sendRequest.flags` 由 TS 侧置位；载荷回 `sendAck` 后，
若 `wantReply` 为真再回 `sendReply`（`status` = 错误码，`msg` = 错误文本，`body` = 回包）。

### 3.4 各 op 的载荷语义

| op | 方向 | cmd | msg | value0 | status | body |
|---|---|---|---|---|---|---|
| `hello` | 载荷→TS | — | 管道名 | pid | — | — |
| `loginState` | 载荷→TS | — | uin 字符串 | uin | 0/1 | — |
| `sendRequest` | TS→载荷 | serviceCmd | — | — | — | 业务包体 |
| `sendAck` | 载荷→TS | — | — | — | 0 | — |
| `sendReply` | 载荷→TS | — | 错误文本 | — | 错误码 | 回包体 |
| `error` | 载荷→TS | — | 错误文本 | — | 错误码 | — |
| `recvPacket` | 载荷→TS | 命令字 | uin | 包序号 | 错误码 | 包体 |

### 3.5 连接流程

1. TS 连 `control.sock` → 等 `hello`（`recvPipe=false`）。
2. TS 连 `recv.sock` → 等 `hello`（`recvPipe=true`）。
3. 载荷主动推 `loginState`，之后状态变化也推。
4. TS 发 `sendRequest`，超时：ack 5000ms / reply 30000ms。

`probePipe(pid)` 只 `readdir` 运行时目录看 `mojo.<pid>.control.sock` 在不在，
**不会连接**——所以指纹文件必须由载荷在 listen 之后才出现。

---

## 四、行为约束

- `hello` 必须是客户端连上后，**载荷主动发**的第一帧，否则 TS 侧 `waitForHello` 永远挂起。
- `loginState` 未登录时也要发（`loggedIn=false`），否则 `connectAll` 后状态一直 `loaded`。
- 载荷**没有**登录状态时不得伪造 uin。
- 所有帧必须一次 `write`，或由载荷自身保证不被交错（单连接单写者）。
