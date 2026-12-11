# 自研载荷层 —— 源码地图（从 libqqhook.so 符号表反推）

> **用途**：自研 Rust 载荷的实现依据。`libqqhook.so` 是我们自己的 C 载荷成品（Deepin GCC 编，
> 符号表没 strip 干净，中文命名），本文档从它的**函数符号 + 全局变量 + 字符串**反推出完整实现骨架。
> 自研 Rust 版照这份地图写，**协议一字不改**，代码自己维护（不依赖 SL/NRM 成品）。
>
> **更新**：2026-12-11

---

## 一、通信协议（照协议端 frame_session.rs，逐字节兼容）

- **帧格式 QHP1**：`MAGIC=0x31504851`(QHP1) + version + op + request_id + status + flags
  + cmd_len + msg_len + body_len + value0（全小端）+ cmd + body
- **双通道 unix socket**：
  - 控制：`{runtime}/mojo.{pid}.control.sock`
  - 接收：`{runtime}/mojo.{pid}.recv.sock`
- **环境变量**：`QQHOOK_RUNTIME_DIR` / `QQHOOK_LOG` / `QQHOOK_DISABLE` / `QQHOOK_SCAN`
- **运行时目录**：`{runtime}/qqhook.runtime`、`/tmp/qqhook-{pid}`、`qqhook.current`、`qqhook.slot`

---

## 二、模块骨架（函数符号分组 = 源码文件划分）

### 1. 通道 / 管道通信（→ `pipe.rs`，批次1）
```
qh_通道监听  qh_通道接受  qh_通道读  qh_通道写  qh_通道关闭  qh_通道设写超时
qh_conn_new  qh_conn_read_frame  qh_conn_send  qh_conn_free  qh_conn_is_recv  qh_conn_fd
qh_frame_free  on_packet  accept_main  client_main  worker_main  start_service  stop_service
```
- QHP1 帧收发：`qh_conn_read_frame`（解帧）/ `qh_conn_send`（发帧）
- `on_packet`：收到客户端帧后分发（op 处理入口）

### 2. SSO 钩子（→ `hook.rs`，批次2/3）
```
qh_hook_install  qh_hook_install_{send,recv,resp,ecdh}  qh_hook_restore  qh_hook_active
qh_hook_target  qh_hook_this  qh_hook_generic  qh_hook_calls
qh_on_{sso,send,resp,ecdh}  qh_send_stub  qh_sso_stub  qh_resp_stub  qh_ecdh_stub  qh_modreg_stub
qh_kernel_{send,emit_packet,login_state,report_state,mod,text,stop,set_packet_cb}
```
- 钩子安装：`g_原字节` 保存原指令 → `mprotect` 改代码页可写 → 写跳板（trampoline）→ 改回只读
- 跳板：`g_跳板`/`g_qh_tramp`/`g_qh_tramp2/3`

### 3. 内存 / 寻址（→ `memory.rs`，批次3）
```
安全读  安全读地址  裸写  读stdstring  写libcxx串  惰性_invoker  惰性_manager
qh_discover  qh_fingerprint  qh_module_base  qh_suggest  qh_rules  qh_rule_count
scan_xrefs  scan_vptr_cands  推导发包入口  挑服务对象  像服务对象  钩符号  解析真注册  自己的路径
```

### 4. 钩子定位（镜像里现找，不写死地址）
- **发包入口**：`MSFSDK_sendPacket` / `SendSSORequestInternal` / `SendSSORequestWithECDH`
  / `MSFSendRequest` / `msf.SendMsfRequest` / `SendMsfReq`
- **收包分发**：`MSFRecvDispatch` / `OnMSFResponse` / `MSF recv seq:{}` / `registerMSFPushCmd`
- **客户端对象**：`MSFSDK_sharedInstance` / `MSFSDK|sharedInstance` / `MSFSDK_isConnected`
  / `MSFServiceRTTI` / `N2nt10MSFServiceE`（vtable RTTI）
- **定位手段**：`wrapper.node` 镜像 + `.eh_frame_hdr`（序言长度）+ 锚点串 `looks_like_anchor_string`
  + `scan_xrefs`（交叉引用）+ `qh_fingerprint`（指纹）

### 5. 初始化 / 生命周期
```
我们的初始化  qh_on_load  qh_嗅探起  qh_自身模块  qh_平台名  qh_槽位占用  qh_槽位释放
bootstrap_main  qh_on_load  is_qq_main_process  reg_broadcast  resolver_main
qqhook_start_dynamic  qqhook_stop_dynamic  qqhook_unload_dynamic  qqhook_is_loaded
```

### 6. NAPI 桥（Node 扩展 qqhook-linux-x64.node）
```
qh_napi_calls  qh_bridge_log  qh_bridge_ran  跑桥  qh_on_modreg  解析真注册
```

---

## 三、全局状态（源码变量清单）

**收发**：`g_qh_包体`/`g_qh_包体长`/`g_qh_包序号`/`g_qh_发包序号`/`g_qh_命令`/`g_qh_头1`/`g_qh_头2`
**钩子**：`g_原字节`/`g_跳板`/`g_qh_tramp`/`g_qh_tramp2`/`g_qh_tramp3`/`g_钩子表`/`g_已挂钩`/`g_已补丁`/`g_已接管`
**发送**：`真send`/`真sendmsg`/`真sendto`/`真write`/`真dlopen`（原始函数指针）
**上下文**：`g_qh_上下文`/`g_qh_发上下文`/`g_qh_r_上下文`/`g_qh_this`/`g_qh_r_this`
**服务**：`g_qh_服务`/`g_发包入口`/`g_发送入口`/`g_目标`/`g_克隆`/`g_世代`/`g_序号`/`g_启用`
**登录**：`g_qh_r账号`/`g_qh_ecdh_响`/`g_qh_send_响`
**ECDH**：`g_qh_a1`/`g_qh_a2`/`g_qh_a3`/`g_qh_a4`（握手参数）
**其它**：`g_锁`/`g_线程`/`g_线程数`/`g_起过`/`g_桥已跑`/`g_主进程`/`g_qh_诊断`/`g_qh_r_诊断`

---

## 四、钩子机制关键（照做，别写错否则崩）

1. **安装**：读目标地址原指令（`安全读`）→ 存 `g_原字节` → `mprotect` 改代码页 RWX
   → 写跳板（原指令搬跳板 + JMP 回）→ 目标写 JMP 到我们的 hook → `mprotect` 改回 RX
2. **跳板页**：`申请跳板页`（`mmap`）+ `跳板页改只读`（防写）；失败会崩（"申请跳板页失败"）
3. **安全**：`安全读`/`安全读地址`（读内存先验证）；`裸写`（写内存）；失败不崩（"不像"/"放弃"）
4. **卸载**：`qh_hook_restore`（恢复 `g_原字节`）→ `全卸载 找不到 dlclose`

---

## 五、op 处理（帧操作码，照协议端 frame_session.rs 对齐）

| op | 语义 | 载荷行为 |
|---|---|---|
| sendRequest | 客户端发请求 | 转 QQ 发包入口（`MSFSDK_sendPacket`）真发 |
| sendAck | 发送确认 | 回 status=0 |
| sendReply | 服务器应答 | `OnMSFResponse` 钩到后回客户端 |
| recvPacket(op=6) | 收到推送 | `MSFRecvDispatch` 钩到后转客户端 |
| loginState(op=7) | 登录态 | `登录态变化 logged=%d uin=%s`，带账号 |
| receipt(op=21) | 发送回执 | 服务器回显后发回执 |

---

## 六、分批实现（每批真机测通再下批）

1. **批次1（离线可测）**：`pipe.rs` 管道通信 —— QHP1 帧收发 + `mojo.*.control/recv` socket，
   能跟协议端建链、收发帧。**不碰内存/钩子，安全**。
2. **批次2（真机）**：`hook.rs` SSO 发包钩子 —— 定位 `MSFSDK_sendPacket`，发包到线上
3. **批次3（真机）**：`hook.rs` 接收钩子 + `memory.rs` 内存读写 + op 码全套
4. **批次4**：替换 C 载荷 `libqqhook.so`，端到端跑通，留源码可维护

**底线**：QHP1 帧格式 / socket 命名 / 环境变量**一字不改**；C 载荷保留兜底；协议端不动。


---

## 六、发包钩子 ABI（2026-12-11 反汇编 C 载荷 + 真机双源核对，非瞎编）

### SendSSORequestInternal 真机签名（System V 4 参）
```
void SendSSORequestInternal(conn=rdi, data=rsi, len=rdx, flags=rcx)
  rdi = 参1 连接/上下文（下游 mov %r13,%rdi 复用）
  rsi = 参2 包数据指针（下游 mov %r12,%rsi）
  rdx = 参3 包长度（下游 mov %r15,%rdx）
  rcx = 参4 标志/回调（下游 mov %rbx → call *0x10(%rbx)）
```
真机序言（`0x72fd22f9ae86`）：
```
55                 push rbp
41 54              push r12
53                 push rbx
48 83 ec 28        sub rsp,0x28    ← 覆盖长 8 字节落在此指令结束
48 89 cb           mov rbx,rcx     ; 参4
49 89 d7           mov r15,rdx     ; 参3 长度
49 89 f4           mov r12,rsi     ; 参2 数据
49 89 fd           mov r13,rdi     ; 参1 连接
```

### 钩子回调模式（照 C 载荷 qh_send_stub / qh_on_send 反推）
```
qh_send_stub:                    ; 挂 SendSSORequestInternal 入口
  pushf; push rax,rbx,rcx,rdx,rsi,rdi,rbp,r8-r15   ; 保存全寄存器（含入参）
  call qh_on_send                ; 处理（入参仍在 rdi/rsi/rdx/rcx/r8）
  pop r15..rax; popf             ; 恢复寄存器
  jmp *g_qh_tramp3               ; 跳板回原逻辑（原 8 字节 + JMP 回 +8）
qh_on_send:
  mov %r8,%r14 / %rcx,%r13 / %rdx,%r12 / %rsi,%rbp / %rdi,%rbx   ; 存参
  ... 用 rsi(rbp)=数据、rdx(r12)=长度 ...
```

### 自研载荷对应实现（hook.rs 指令边界挂钩 + 回调）
- 覆盖长 = 指令边界 8 字节（不撕裂 `sub rsp,0x28`）
- 跳板 = 原 8 字节 + `JMP 目标+8`
- 回调签名 `extern "C" fn(conn, data, len, flags)`，保存/恢复寄存器后调处理，再走跳板
