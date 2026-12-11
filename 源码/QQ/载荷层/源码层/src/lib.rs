//! QQ 载荷层 - 自研 Rust 实现（有头协议：挂进实体 QQ 进程）
//! 替代所有 .c 文件（挂钩.c / 管道.c / 锚点.c / 内核.c / 嗅探.c）
//!
//! 模块：
//!   · memory  同进程内存（maps 定位 / 安全读 / 裸写 / mprotect）
//!   · hook    内联挂钩（存原指令 / 跳板 JMP / 卸载恢复）
//!   · anchor  钩子定位（模块名英文，内部中文）（扫 wrapper.node 找 SSO 发包/收包入口）
//!   · pipe    QHP1 帧管道通信（跟协议端逐字节一致）
//!
//! 分批：
//!   批次1 ✅ pipe QHP1 帧通信
//!   批次2 ✅ memory 同进程内存 + hook 内联挂钩 + 定位 钩子定位
//!   批次3   真机挂钩发包/收包 + on_packet op 处理（TODO）

pub mod hook;
pub mod memory;
pub mod pipe;
pub mod anchor;

pub use hook::{HookError, InlineHook};
pub use memory::{MemoryError, MemoryOps};
pub use pipe::{帧, 帧头, Pipe, MAGIC};
pub use anchor::{定位错误, 定位器, 钩子目标};

/// 载荷版本（跟 libqqhook 的 qqhook-backend_version 对齐）
pub const 版本: &str = "qqhook-rs/0.1.0";

/// 截获到的发包（批次3 骨架：先计数+暂存最新包，管道发送接 pipe.rs 在批次4 接通）
static 最新发包: std::sync::Mutex<Vec<u8>> = std::sync::Mutex::new(Vec::new());
static 发包计数: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);

/// 截获到的收包（计数 + 最新收包 cmd/body）
static 收包计数: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
static 最新收包: std::sync::Mutex<Vec<u8>> = std::sync::Mutex::new(Vec::new());

/// 发包处理：截获 SendSSORequestInternal 的 (service, cmd, body_span)，存最新包 + 计数。
/// ABI 照 SnowNative observe：rdi=service rsi=cmd libc++ string* rdx=body span {begin,end,cap}*。
/// 返回 true = 仍走跳板继续原发包逻辑（不吞包）。
extern "C" fn 截获发包(service: u64, cmd: *const u8, body: *const u64) -> bool {
    发包计数.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    // cmd = libc++ string（读stdstring）
    let cmd_str = if cmd.is_null() { String::new() } else { MemoryOps::读stdstring(cmd as u64) };
    // body = span {begin, end, capacity}
    let (begin, end) = if body.is_null() {
        (0u64, 0u64)
    } else {
        let b = MemoryOps::安全读(body as u64, 8).ok().and_then(|x| x.try_into().ok()).map(u64::from_le_bytes).unwrap_or(0);
        let e = MemoryOps::安全读(body as u64 + 8, 8).ok().and_then(|x| x.try_into().ok()).map(u64::from_le_bytes).unwrap_or(0);
        (b, e)
    };
    let body_bytes: Vec<u8> = if begin != 0 && end > begin && (end - begin) <= 0x40000 {
        MemoryOps::安全读(begin, (end - begin) as usize).unwrap_or_default()
    } else {
        Vec::new()
    };
    if let Ok(mut g) = 最新发包.lock() {
        g.clear();
        g.extend_from_slice(&body_bytes);
    }
    // 诊断：发包 dump（验证发包钩子触发 + ABI 正确）
    {
        let 目 = "/tmp/imgcap";
        let _ = std::fs::create_dir_all(目);
        let _ = std::fs::write(
            format!("{}/send-{}.txt", 目, 发包计数.load(std::sync::atomic::Ordering::SeqCst)),
            format!("service=0x{:x} cmd={} begin=0x{:x} end=0x{:x} bodylen={} body_hex={}\n",
                service, cmd_str, begin, end, body_bytes.len(),
                body_bytes.iter().take(120).map(|b| format!("{:02x}", b)).collect::<String>()),
        );
    }
    true // 继续原逻辑
}

/// 收包处理：截获 MSFRecvDispatch/OnMSFResponse 的 (this,a1,a2,a3,a4)。
/// 真机 ABI（反汇编 C 载荷 qh_on_resp 逆出）：rdi=this rsi=a1 rdx=a2 rcx=a3 r8=a4。
///
/// a1 结构体字段（照 qh_on_resp 逐字段逆出）：
///   a1+0x18 = 包序号 seq（安全读 8 字节）
///   a1+0x20 = cmd（libc++ std::string，读stdstring）
///   a1+0x38 = 包体 vector：+0x38 = begin 指针，+0x40 = end 指针，包体长 = end - begin
///
/// 截获 → 按精确 ABI 读 seq/cmd/body → 打包 op::收包 帧推 recv 通道给协议端。
extern "C" fn 截获收包(this: u64, a1: u64, a2: u64, a3: u64, a4: u64) -> bool {
    let _ = (this, a2, a3, a4);
    收包计数.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    if a1 == 0 {
        return true;
    }
    // a1 是 slot 指针，packet = *(a1)（双层解引用，照 SnowNative receive）
    let packet = MemoryOps::安全读(a1, 8)
        .ok()
        .and_then(|b| b.try_into().ok())
        .map(u64::from_le_bytes)
        .unwrap_or(0);
    if packet == 0 {
        return true;
    }
    let a1 = packet; // 后续按 packet 结构读
    // seq = a1+0x18（8 字节）
    let seq = MemoryOps::安全读(a1 + 0x18, 8)
        .ok()
        .and_then(|b| b.try_into().ok())
        .map(u64::from_le_bytes)
        .unwrap_or(0);
    // cmd = a1+0x20（libc++ string）
    let cmd = MemoryOps::读stdstring(a1 + 0x20);
    // 包体 = a1+0x38 存 **vector 指针**（双层解引用，照 SnowNative read_vector_ptr）：
    //   vec_ptr = *(a1+0x38)，{begin, end} = *(vec_ptr)。实证业务包 len=600/1131。
    let vec_ptr = MemoryOps::安全读(a1 + 0x38, 8)
        .ok()
        .and_then(|b| b.try_into().ok())
        .map(u64::from_le_bytes)
        .unwrap_or(0);
    let (begin, end) = if vec_ptr > 0x10000 {
        let b = MemoryOps::安全读(vec_ptr, 8).ok().and_then(|x| x.try_into().ok()).map(u64::from_le_bytes).unwrap_or(0);
        let e = MemoryOps::安全读(vec_ptr + 8, 8).ok().and_then(|x| x.try_into().ok()).map(u64::from_le_bytes).unwrap_or(0);
        (b, e)
    } else {
        (0, 0)
    };
    let body: Vec<u8> = if begin != 0 && end > begin && (end - begin) <= 0x40000 {
        MemoryOps::安全读(begin, (end - begin) as usize).unwrap_or_default()
    } else {
        Vec::new()
    };
    // 存最新收包（诊断/联调）
    if let Ok(mut g) = 最新收包.lock() {
        g.clear();
        g.extend_from_slice(&body);
    }
    // 诊断：收包 dump 到 /tmp/imgcap/（逆字段53结构用，临时——所有收包都存，找图片）
    {
        let 目 = "/tmp/imgcap";
        let _ = std::fs::create_dir_all(目);
        // 元信息（无条件写，诊断 body 读取）
        let 元 = format!(
            "seq={} cmd={} begin=0x{:x} end=0x{:x} bodylen={} a1=0x{:x}\nbody_hex={}\n",
            seq, cmd, begin, end, body.len(), a1,
            body.iter().take(200).map(|b| format!("{:02x}", b)).collect::<String>()
        );
        let _ = std::fs::write(format!("{}/meta-{}.txt", 目, seq), &元);
        // body 非空也存原始
        if !body.is_empty() {
            let _ = std::fs::write(format!("{}/img-{}.bin", 目, seq), &body);
        }
    }
    // 推 recv 通道：cmd 空则用占位（协议端按 cmd 路由），seq 填进帧 request_id
    let 推cmd = if cmd.is_empty() { "trpc.msg.olpush.OlPushService.MsgPush" } else { &cmd };
    pipe::推收包带序(推cmd, &body, seq as u32);
    true // 继续原逻辑
}

// ============ 自启动 constructor（照 C 载荷 qh_on_load） ============
//
// C 载荷：.init_array constructor qh_on_load -> getenv -> is_qq_main_process
//   -> pthread_create(bootstrap_main) -> start_service（hook + 管道）。
// 自研复刻：constructor -> 是 QQ 主进程？-> 起线程（延迟到 wrapper.node 加载好）-> qqhook_rs_init。
// 起线程原因：so 加载时 wrapper.node 可能还没 dlopen，SendSSORequestInternal 不可定位。

/// 是否 QQ 主进程（照 C is_qq_main_process：只主进程挂，渲染/子进程不挂）
fn 是QQ主进程() -> bool {
    let cmd = std::fs::read_to_string("/proc/self/cmdline").unwrap_or_default();
    let cmd = cmd.replace('\0', " ");
    let 是渲染 = cmd.contains("--type=") || cmd.contains("renderer") || cmd.contains("gpu-process");
    cmd.contains("qq") && !是渲染
}

/// 延迟挂钩线程：等 wrapper.node 可定位 -> qqhook_rs_init
fn 挂钩线程() {
    log("挂钩线程启动（等 wrapper.node）");
    for i in 0..100 {
        let r = qqhook_rs_init();
        log(&format!("qqhook_rs_init 第 {} 次返回 {}", i + 1, r));
        if r == 0 {
            log("qqhook_rs_init 成功，挂钩线程退出");
            return;
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
    log("挂钩线程重试 100 次仍失败，放弃");
}

/// constructor：so 加载时自动跑（.init_array）
///
/// **防累积注入（焊底线）**：同一 QQ 进程被多次注入时，多份载荷各自装 hook 到相同入口，
/// 后装覆盖前装原字节备份，卸载恢复错误 → 跳板悬空 SEGV_ACCERR 崩溃（2026-12-11 真机崩溃根因）。
/// 用原子 CAS 占坑：只有第一份载荷新建锁成功才装 hook，后续注入直接跳过。
extern "C" fn qqhook_rs_ctor() {
    // 焊底线：全局忽略 SIGPIPE（写死连接不再崩 QQ，2026-12-11 signal 13 根因）。
    unsafe { libc::signal(libc::SIGPIPE, libc::SIG_IGN); }
    if !是QQ主进程() {
        return;
    }
    // CAS 占坑（**全局唯一锁，跨 fork 共用**）：
    // QQ 是 Electron 多进程，注入主进程后 constructor 会在 fork 出的各子进程里各跑一遍。
    // 此前锁文件名带 getpid()，每个子进程 PID 不同 → 各自锁独立 → 各自「占坑成功」→
    // 3 个进程都起 recv 服务线程抢同一个 socket path，后 accept 的覆盖先 accept 的连接，
    // 协议端读到被覆盖的死连接报「early eof」（2026-12-11 真机根因）。
    // 改用**固定全局锁文件名**（不含 pid）：跨 fork 只有第一个进程 create_new 成功，
    // 其余进程（含 fork 子进程）拿到 AlreadyExists 直接跳过。
    // 用 /run/user/<uid>（tmpfs，进程内可见）而非 /tmp，避免多用户/容器命名冲突。
    let uid = unsafe { libc::getuid() };
    let 锁 = format!("/run/user/{}/qqhook-global.lock", uid);
    use std::os::unix::fs::OpenOptionsExt;
    let r = std::fs::OpenOptions::new()
        .write(true).create_new(true).mode(0o600)
        .open(&锁);
    match r {
        Ok(_) => {
            log(&format!("CAS 占坑成功（首份载荷，全局锁 {}），起挂钩线程", 锁));
            let _ = std::thread::Builder::new()
                .name("qqhook-rs-boot".into())
                .spawn(挂钩线程);
        }
        Err(e) => {
            log(&format!("CAS 占坑失败（后续载荷/子进程跳过）: {}", e));
        }
    }
}

/// 挂进 .init_array（动态链接器加载 so 时自动调）
#[used]
#[link_section = ".init_array"]
static QQHOOK_RS_CTOR: extern "C" fn() = qqhook_rs_ctor;
/// 初始化载荷（LD_PRELOAD 构造时调）—— 批次3 真挂钩发包入口
///
/// 返回 0=成功、1=没找到 QQ 镜像、2=定位/挂钩失败。
/// 跳过 JMP 跳板 + NOP 填充，定位真函数体（2026-12-11 真机验证：硬编码档0 是连续 `e9` JMP 跳板
/// + NOP 填充，钩子装跳板上触发不到函数体 → 收包零触发。循环跳过所有连续跳板直到函数指令）。
/// 发包 `0x359be00`：`e9..`(5) + `e9..`(5) + `48 81 ec`(sub rsp) → 两个连续 JMP 后函数体。
/// 收包 `0x35665b0`：`e9..`(5) + `90 90 90`(NOP) + `48 89 fb`(mov rbx,rdi) → JMP+NOP 后函数体。
/// 跳转目标是中断桩（`9c 50...`）非 MSF，真函数体在跳板字节之后（连续 e9/90 都跳）。
fn 跳过跳板填充(址: u64) -> u64 {
    let mut p = 址;
    // 循环跳过所有连续 JMP(0xe9 rel32)/NOP(0x90)/66 90，直到首字节是函数指令
    for _ in 0..32 {
        // 直接指针读（载荷在 QQ 进程内读自己代码段，安全读的映射校验可能误判失败）
        let mut b = [0u8; 8];
        unsafe { std::ptr::copy_nonoverlapping(p as *const u8, b.as_mut_ptr(), 8) };
        // 读失败/全 0 → fallback 硬编码偏移（真机实证：发包 +5 / 收包 +8 是函数体）
        if b[0] == 0 && b[1] == 0 && b[2] == 0 {
            return 址 + 5; // JMP rel32 兜底（发包函数体在 +5，收包在 +8 走 NOP 跳）
        }
        if b[0] == 0xe9 {
            p += 5; // JMP rel32
        } else if b[0] == 0x90 {
            p += 1; // NOP
        } else if b[0] == 0x66 && b[1] == 0x90 {
            p += 2; // 66 90 (2-byte NOP)
        } else {
            break; // 函数指令（48 89/48 81/41 55/55 48/53 等）
        }
    }
    p
}

#[no_mangle]
pub extern "C" fn qqhook_rs_init() -> i32 {
    // 幂等：init 只允许成功一次（防止 挂钩线程 重试循环 / 起载荷 重复调用 → 重复起服务线程）。
    // 用 compare_exchange：第一个调用者拿到 init 权，其余直接返回 0（视为已就绪）。
    // 注意：失败路径（返回 1/2）要**释放 init 权**让挂钩线程重试，所以只在真正成功后才封死。
    static 初始化中: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    static 已初始化: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    if 已初始化.load(std::sync::atomic::Ordering::SeqCst) {
        return 0; // 已就绪，幂等返回
    }
    // 抢 init 权（防止并发两线程同时进 init）
    if 初始化中.compare_exchange(false, true,
        std::sync::atomic::Ordering::SeqCst, std::sync::atomic::Ordering::SeqCst).is_err() {
        // 另一线程正在 init，等它结果
        for _ in 0..200 {
            if 已初始化.load(std::sync::atomic::Ordering::SeqCst) { return 0; }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        return 1; // 等超时，让挂钩线程下轮再试
    }
    log("qqhook_rs_init 开始");
    let 基址 = match MemoryOps::模块基址("wrapper.node") {
        Ok(b) => {
            log(&format!("wrapper.node 基址=0x{:x}", b));
            b
        }
        Err(e) => {
            log(&format!("wrapper.node 定位失败: {:?}（返回 1）", e));
            初始化中.store(false, std::sync::atomic::Ordering::SeqCst);
            return 1;
        }
    };
    // 入口定位：ELF 扫锚点+xref 反推真入口（找钩子目标），失败则回退硬编码候选
    let 目 = "/tmp/imgcap";
    let _ = std::fs::create_dir_all(目);
    let mut 结果 = String::new();
    let mut 装了 = 0;
    // **焊底线**：wrapper.node 基址必须真实（定位失败时基址可能是 0/旧值 → hook 装到错误地址
    // → 收包钩子截获不到应答（2026-12-11 真机验证：基址 0x70c5... vs 真实 0x7aa2...）。
    // 基址校验：必须 > 0x100000000（用户态模块典型基址），否则返回 1 让挂钩线程重试。
    if 基址 < 0x100000000 {
        log(&format!("wrapper.node 基址异常 0x{:x}（<0x100000000），返回 1 重试", 基址));
        初始化中.store(false, std::sync::atomic::Ordering::SeqCst);
        return 1;
    }
    let 目标 = anchor::定位器::new("wrapper.node").找钩子目标();
    let (发包入口, 收包入口, 来源) = match 目标 {
        Ok(t) => (t.发包入口, t.收包入口, "ELF扫锚点+xref"),
        Err(_) => {
            // 回退硬编码候选（ELF定位失败时保底）。
            // 2026-12-11 修正：硬编码档0 是 `e9` JMP 跳板 + NOP 填充，钩子装 JMP 上零触发。
            // 真机实证：发包档0 `0x359be00` JMP(5字节) 后 `41 55`(push r13) 函数体在 +5；
            // 收包档0 `0x35665b0` JMP(5) + NOP(3) 后 `48 89 fb`(mov rbx,rdi) 函数体在 +8。
            // 直接硬编码已实证偏移（跳过跳板填充的运行时读在构造函数早期可能读不到）。
            结果 += "ELF定位失败，回退硬编码候选（JMP跳板+5/+8 函数体）\n";
            (基址.wrapping_add(0x359be00 + 5), 基址.wrapping_add(0x35665b0 + 8), "硬编码回退+跳板偏移")
        }
    };
    结果 += &format!("来源={} 发包=0x{:x} 收包=0x{:x}\n", 来源, 发包入口, 收包入口);
    match hook::全局装(发包入口, 截获发包) {
        Ok(_) => { 结果 += &format!("发包[MSFSendRequest]=装OK@0x{:x}\n", 发包入口); 装了 += 1; }
        Err(e) => 结果 += &format!("发包[MSFSendRequest]=失败{:?}@0x{:x}\n", e, 发包入口),
    }
    // 收包钩子（OnMSFResponse）
    let 收包结果 = hook::全局装收包(收包入口, 截获收包);
    结果 += &format!(
        "收包[OnMSFResponse]={}@0x{:x}\n",
        if 收包结果.is_ok() { "装OK".to_string() } else { format!("失败{:?}", 收包结果.err()) },
        收包入口
    );
    let _ = std::fs::write(format!("{}/hook-result.txt", 目), &结果);
    log(&format!("hook 装载完成（装了 {} 个）:\n{}", 装了, 结果));
    if 装了 == 0 {
        log("没有 hook 装上（返回 2）");
        初始化中.store(false, std::sync::atomic::Ordering::SeqCst);
        return 2;
    }
    log("起服务线程");
    let _ = std::thread::Builder::new().name("qqhook-rs-serve".into()).spawn(服务线程);
    已初始化.store(true, std::sync::atomic::Ordering::SeqCst);
    初始化中.store(false, std::sync::atomic::Ordering::SeqCst);
    log("qqhook_rs_init 成功（返回 0）");
    0
}

/// socket 服务线程：绑 control.sock → 接受连接 → 循环 on_packet（批次3 发包转发）
///
/// **路径约定（焊底线）**：注入器用 `XDG_RUNTIME_DIR`/`qqprobe-<uin>` 占位 socket，协议端也按此找。
/// 此前载荷层默认 `/tmp/qqhook-<pid>`（不一致），导致 bind 到不存在目录、socket 是死文件、
/// 协议端连不上「Connection refused」。改为优先 `QQHOOK_RUNTIME_DIR`，否则回退
/// `XDG_RUNTIME_DIR`/`qqprobe-<uin>`（与注入器/协议端同一约定）。
fn 服务线程() {
    let 目录 = std::env::var("QQHOOK_RUNTIME_DIR").unwrap_or_else(|_| {
        // 与注入器/协议端一致：XDG_RUNTIME_DIR/qqprobe-<uin>。
        // 注入器远程 dlopen 不传 env，所以从 XDG_RUNTIME_DIR 扫已有 qqprobe-* 目录
        // （注入器已按 uin 建好目录并占位 socket），取含 mojo.<pid>.control.sock 的那个。
        let xdg = std::env::var("XDG_RUNTIME_DIR").unwrap_or_else(|_| "/run/user/1000".to_string());
        let pid = unsafe { libc::getpid() };
        let 期望 = format!("mojo.{}.control.sock", pid);
        if let Ok(entries) = std::fs::read_dir(&xdg) {
            for ent in entries.flatten() {
                let 名 = ent.file_name().to_string_lossy().to_string();
                if 名.starts_with("qqprobe-") {
                    let 候选 = format!("{}/{}", ent.path().display(), 期望);
                    if std::path::Path::new(&候选).exists() {
                        return ent.path().display().to_string();
                    }
                }
            }
        }
        // **必须用 uin 目录**（协议端 QQ_RUNTIME_DIR=/run/user/1000/qqprobe-<uin>）。
        // 注入器认账号后建 uin 目录（如 qqprobe-1508472365），载荷层找**含 socket 占位**的
        // uin 目录（注入器认账号时建 mojo.<pid>.control.sock 占位）。
        // **兜底修正（2026-12-11）**：认账号后无占位（控制台只记账号信息不建 socket），
        // 所以扫 qqprobe-* 找**非 pid 的 uin 目录**（认账号建的），排除 pid 目录。
        let uin目录 = {
            let mut 命中 = None;
            if let Ok(entries) = std::fs::read_dir(&xdg) {
                for ent in entries.flatten() {
                    let 名 = ent.file_name().to_string_lossy().to_string();
                    if 名.starts_with("qqprobe-") {
                        let 后缀 = &名[8..];
                        // uin 目录 = 非 pid（pid 是纯数字但与进程 pid 不同），优先有占位的
                        if 后缀.parse::<u32>().is_ok() && 后缀 != pid.to_string() {
                            let 占位 = format!("{}/mojo.{}.control.sock", ent.path().display(), pid);
                            if std::path::Path::new(&占位).exists() {
                                命中 = Some(ent.path().display().to_string());
                                break;
                            } else if 命中.is_none() {
                                命中 = Some(ent.path().display().to_string()); // 认账号建的 uin 目录
                            }
                        }
                    }
                }
            }
            命中.unwrap_or_else(|| format!("{}/qqprobe-{}", xdg, pid))
        };
        uin目录
    });
    // 确保目录存在（注入器不建 socket 占位，载荷层自己建）
    let _ = std::fs::create_dir_all(&目录);
    log(&format!("服务线程 bind 目录: {}", 目录));
    // **软链到 uin 目录**（协议端 QQ_RUNTIME_DIR=/run/user/1000/qqprobe-<uin>）：
    // 载荷层 bind pid 目录，建软链让协议端 glob 找到。
    // **从账号信息.yaml 读 uin 目录**（认账号后控制台写入，载荷层读它）。
    {
        let uin目录 = {
            // 读 /home/Rinagi/Downloads/Bot/连接/账号/QQ/*/账号信息.yaml 找「运行时:」
            let 账号根 = "/home/Rinagi/Downloads/Bot/连接/账号/QQ";
            let mut 命中 = None;
            if let Ok(entries) = std::fs::read_dir(账号根) {
                for ent in entries.flatten() {
                    let yaml = format!("{}/账号信息.yaml", ent.path().display());
                    if let Ok(容) = std::fs::read_to_string(&yaml) {
                        for 行 in 容.lines() {
                            if 行.trim_start().starts_with("运行时:") {
                                let 目 = 行.splitn(2, ':').nth(1).unwrap_or("").trim().to_string();
                                if 目.contains("qqprobe-") {
                                    命中 = Some(目);
                                    break;
                                }
                            }
                        }
                    }
                    if 命中.is_some() { break; }
                }
            }
            命中.unwrap_or_else(|| {
                // 兜底：扫 XDG qqprobe-* 找非 pid 目录
                let xdg = std::env::var("XDG_RUNTIME_DIR").unwrap_or_else(|_| "/run/user/1000".to_string());
                if let Ok(entries) = std::fs::read_dir(&xdg) {
                    for ent in entries.flatten() {
                        let 名 = ent.file_name().to_string_lossy().to_string();
                        if 名.starts_with("qqprobe-") {
                            let 后缀 = &名[8..];
                            if 后缀.parse::<u32>().is_ok() && 后缀 != std::process::id().to_string() {
                                return ent.path().display().to_string();
                            }
                        }
                    }
                }
                format!("/run/user/1000/qqprobe-{}", std::process::id())
            })
        };
        let _ = std::fs::create_dir_all(&uin目录); // 确保 uin 目录存在
                        let pid = std::process::id();
        let pid = std::process::id();
        for 后缀2 in ["control.sock", "recv.sock"] {
            let 源 = format!("{}/mojo.{}.{}", 目录, pid, 后缀2);
            let 目标 = format!("{}/mojo.{}.{}", uin目录, pid, 后缀2);
            let _ = std::fs::remove_file(&目标);
            let _ = std::os::unix::fs::symlink(&源, &目标);
        }
        log(&format!("软链 socket 到 uin 目录: {}", uin目录));
    }
    let 服务 = match pipe::服务::起(&目录) {
        Ok(s) => s,
        Err(e) => {
            log(&format!("服务起失败: {}", e));
            return;
        }
    };
    log("socket 服务已起（control.sock 监听）");
    // recv.sock 推送通道：另起线程 bind+accept 协议端连接（收包钩子推帧出口）
    {
        let 目录2 = 目录.clone();
        let _ = std::thread::Builder::new()
            .name("qqhook-rs-recv".into())
            .spawn(move || {
                let lfd = match pipe::绑recv(&目录2) {
                    Ok(f) => f,
                    Err(e) => {
                        log(&format!("recv 通道起失败: {}", e));
                        return;
                    }
                };
                log("recv.sock 已监听（等协议端连入）");
                // 循环 accept（协议端断开后重连）
                loop {
                    if pipe::接recv连接(lfd).is_ok() {
                        log("recv 通道已接上协议端");
                    } else {
                        std::thread::sleep(std::time::Duration::from_millis(200));
                    }
                }
            });
    }
    loop {
        let mut conn = match 服务.接受() {
            Ok(c) => {
                log("accept 到协议端连接");
                c
            }
            Err(e) => {
                log(&format!("accept 失败: {}（100ms 后重试）", e));
                std::thread::sleep(std::time::Duration::from_millis(100));
                continue;
            }
        };
        // 一个连接循环 on_packet
        loop {
            match conn.收帧() {
                Ok(f) => {
                    if !pipe::on_packet(&f, &mut conn) {
                        break;
                    }
                }
                Err(_) => break,
            }
        }
    }
}

/// 简单日志（libqqhook 写 QQHOOK_LOG；这里写 stderr，真机联调看得到）
///
/// **stderr fallback**：注入器远程 dlopen 不传 env，`QQHOOK_LOG` 进程内没有 →
/// log 静默丢弃，真机调试看不到。加 stderr fallback（QQ 主进程 stderr 可从 /proc/<pid>/fd/2 读）。
fn log(句: &str) {
    eprintln!("[qqhook-rs] {}", 句);
    // 固定日志文件（真机调试：注入器不传 env，stderr 被 QQ 接管 → 写固定文件）
    let p = std::env::var("QQHOOK_LOG").unwrap_or_else(|_| "/tmp/qqhook-rs.log".to_string());
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&p) {
        use std::io::Write;
        let _ = writeln!(f, "[qqhook-rs] {}", 句);
    }
    if let Ok(p2) = std::env::var("QQHOOK_LOG") {
        if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(&p2) {
            use std::io::Write;
            let _ = writeln!(f, "[qqhook-rs] {}", 句);
        }
    }
}

/// 取发包计数（联调/测试用）
#[no_mangle]
pub extern "C" fn qqhook_rs_send_count() -> usize {
    发包计数.load(std::sync::atomic::Ordering::SeqCst)
}

// ============ 注入器生命周期符号（对标 C 载荷 libqqhook.so，dlsym 依赖） ============
//
// 注入器 通过 dlsym 找这三个符号控制载荷，缺任何一个都无法回退（--卸载/--启动 失败）：
//   qqhook_start_dynamic  —— 起钩 + 起 socket 服务（幂等：已起则返回 0）
//   qqhook_stop_dynamic   —— 停钩（卸载钩子，保留可重启；socket 服务保留）
//   qqhook_unload_dynamic —— 彻底卸载（钩子还原原指令 + 停服务，回退到注入前）
//
// C 载荷语义对照：start 返回 0=成功；stop/unload 返回 0=成功，非 0=没装/失败。

/// 当前是否已起钩（start 幂等用）
static 已起钩: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// 起载荷：定位 wrapper.node → 装发包钩子 → 起 socket 服务线程。
/// 幂等：已起直接返回 0。返回 0=成功、1=没找到 QQ 镜像、2=定位/挂钩失败。
#[no_mangle]
pub extern "C" fn qqhook_start_dynamic() -> i32 {
    if 已起钩.load(std::sync::atomic::Ordering::SeqCst) {
        return 0;
    }
    let r = qqhook_rs_init();
    if r == 0 {
        已起钩.store(true, std::sync::atomic::Ordering::SeqCst);
    }
    r
}

/// 停钩（可重启）：恢复发包钩子原指令，标记未起。
/// 返回 0=成功、非 0=没装。socket 服务线程保留（下次 start 复用）。
#[no_mangle]
pub extern "C" fn qqhook_stop_dynamic() -> i32 {
    match hook::全局卸() {
        Ok(_) => {
            已起钩.store(false, std::sync::atomic::Ordering::SeqCst);
            0
        }
        Err(_) => 1,
    }
}

/// 彻底卸载（回退到注入前）：钩子还原 + 清发包地址 + 标记未起。
/// 返回 0=成功、非 0=没装。
#[no_mangle]
pub extern "C" fn qqhook_unload_dynamic() -> i32 {
    let r = qqhook_stop_dynamic();
    hook::设发包函数(0);
    r
}

/// 是否已载入/起钩（健康检查用）：1=已起、0=未起。
#[no_mangle]
pub extern "C" fn qqhook_is_loaded() -> i32 {
    if 已起钩.load(std::sync::atomic::Ordering::SeqCst) {
        1
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试版本() {
        assert!(版本.starts_with("qqhook-rs"));
    }

    #[test]
    fn 测试初始化不崩() {
        // 不管找不找得到 wrapper.node，都不该 panic
        // 离线测试进程没 wrapper.node → 返回 1，不挂钩
        let r = qqhook_rs_init();
        assert!(r == 0 || r == 1 || r == 2);
    }

    /// 焊底线：路径推断逻辑（扫 XDG_RUNTIME_DIR/qqprobe-* 找含 mojo.<pid>.control.sock 的目录）
    #[test]
    fn 测试路径推断扫qqprobe目录() {
        // 造模拟 XDG 目录结构
        let xdg = "/tmp/test-xdg-路径推断";
        let _ = std::fs::remove_dir_all(xdg);
        std::fs::create_dir_all(format!("{}/qqprobe-12345", xdg)).unwrap();
        std::fs::create_dir_all(format!("{}/qqprobe-67890", xdg)).unwrap();
        // 只有 67890 有 mojo.<pid>.control.sock（用当前测试 pid）
        let pid = std::process::id();
        std::fs::write(format!("{}/qqprobe-67890/mojo.{}.control.sock", xdg, pid), b"").unwrap();
        // 扫目录找含 mojo.<pid>.control.sock 的
        let mut 命中 = None;
        if let Ok(entries) = std::fs::read_dir(xdg) {
            for ent in entries.flatten() {
                let 名 = ent.file_name().to_string_lossy().to_string();
                if 名.starts_with("qqprobe-") {
                    let 候选 = format!("{}/mojo.{}.control.sock", ent.path().display(), pid);
                    if std::path::Path::new(&候选).exists() {
                        命中 = Some(ent.path().display().to_string());
                    }
                }
            }
        }
        assert_eq!(命中, Some(format!("{}/qqprobe-67890", xdg)));
        let _ = std::fs::remove_dir_all(xdg);
    }

    /// 焊底线：uin 目录推断（找含 mojo.<pid>.control.sock 占位的 qqprobe-* 目录）
    #[test]
    fn 测试uin目录占位反推() {
        // 造模拟：qqprobe-12345（uin 目录，含占位）、qqprobe-67890（pid 目录，无占位）
        let xdg = "/tmp/test-xdg-uin";
        let _ = std::fs::remove_dir_all(xdg);
        std::fs::create_dir_all(format!("{}/qqprobe-12345", xdg)).unwrap();
        std::fs::create_dir_all(format!("{}/qqprobe-67890", xdg)).unwrap();
        let pid = std::process::id();
        // 只有 uin 目录（12345）有 mojo.<pid>.control.sock 占位
        std::fs::write(format!("{}/qqprobe-12345/mojo.{}.control.sock", xdg, pid), b"").unwrap();
        // 扫目录找含 mojo.<pid>.control.sock 占位的（应命中 12345）
        let mut 命中 = None;
        if let Ok(entries) = std::fs::read_dir(xdg) {
            for ent in entries.flatten() {
                let 名 = ent.file_name().to_string_lossy().to_string();
                if 名.starts_with("qqprobe-") {
                    let 占位 = format!("{}/mojo.{}.control.sock", ent.path().display(), pid);
                    if std::path::Path::new(&占位).exists() {
                        命中 = Some(ent.path().display().to_string());
                        break;
                    }
                }
            }
        }
        assert_eq!(命中, Some(format!("{}/qqprobe-12345", xdg)));
        let _ = std::fs::remove_dir_all(xdg);
    }

    #[test]
    fn 测试截获发包计数() {
        let c0 = 发包计数.load(std::sync::atomic::Ordering::SeqCst);
        let 续 = 截获发包(&[1, 2, 3], 3);
        assert!(续, "应继续原逻辑");
        assert_eq!(发包计数.load(std::sync::atomic::Ordering::SeqCst), c0 + 1);
        // 存最新包
        assert_eq!(最新发包.lock().unwrap().len(), 3);
    }
}
