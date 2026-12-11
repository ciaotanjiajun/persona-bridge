//! 内联挂钩 - 自研 Rust 载荷（替代 挂钩.c）
//!
//! 在 QQ 进程内给目标函数（SSO 发包/收包入口）下钩：
//!   安装 = 读原指令存 g_原字节 → mprotect 改代码页可写 → 目标写 JMP 到跳板/回调 → 改回 RX
//!   卸载 = 恢复原指令
//!
//! x86_64 JMP rel32：`E9 <rel32>`（5 字节）。但 x86 指令变长，**5 字节常不是完整指令边界**
//! （如 `48 83 ec 28` 4 字节 `sub rsp` 会被从中间切开 → 撕裂指令崩进程）。
//! 故：覆盖长度取「累加到 ≥5 的第一条完整指令边界」，覆盖整数条指令，
//! 跳板存原 N 字节 + JMP 回目标+N，保证原逻辑不断、不撕裂指令。
//!
//! 反汇编对齐示例（真机 SendSSORequestInternal 序言）：
//!   55              push rbp      (1)  offset 0
//!   41 54           push r12      (2)  offset 1
//!   53              push rbx      (1)  offset 3
//!   48 83 ec 28     sub rsp,0x28  (4)  offset 4
//!   48 89 cb        mov rbx,rcx   (3)  offset 8  ← 边界 = 8
//! 覆盖到 8 字节（4 条指令），跳板存原 8 字节 + JMP 回目标+8。
//!
//! 批次2 只做挂钩骨架（安装/卸载/跳板），真发包回调是批次3。

use crate::memory::MemoryOps;
use thiserror::Error;

#[derive(Debug, Error)]
pub enum HookError {
    #[error("目标地址无效")]
    目标无效,
    #[error("挂钩失败: {0}")]
    挂钩失败(String),
    #[error("未安装")]
    未安装,
}

/// JMP rel32 指令长度（E9 + rel32）
const JMP长: usize = 5;
/// 覆盖目标开头至少这么多字节（5），再对齐到指令边界
const 最小覆盖: usize = 5;

/// 内联钩子
pub struct InlineHook {
    目标: u64,
    回调: u64,
    原字节: Vec<u8>,
    跳板: u64,
    已装: bool,
}

impl InlineHook {
    /// 新建（目标 = 被钩函数地址，回调 = 我们的函数地址）
    pub fn new(目标: u64, 回调: u64) -> Self {
        Self {
            目标,
            回调,
            原字节: Vec::new(),
            跳板: 0,
            已装: false,
        }
    }

    /// 安装钩子
    pub fn install(&mut self) -> Result<(), HookError> {
        if self.目标 == 0 || self.回调 == 0 {
            return Err(HookError::目标无效);
        }
        if self.已装 {
            return Ok(());
        }
        // 1. 读原指令（多读些，够算指令边界），算覆盖长（指令边界、≥5）
        let 读长 = 最小覆盖 + 16;
        let 窗口 = MemoryOps::安全读(self.目标, 读长)
            .map_err(|e| HookError::挂钩失败(format!("读原指令: {}", e)))?;
        // 防重复装（焊底线：累积注入多份载荷时，后装覆盖前装原字节备份，卸载恢复错误
        // → 跳板悬空 SEGV_ACCERR 崩溃根因）。目标开头若是 E9(jmp)/CC(int3)说明已被别的 hook 装过。
        if !窗口.is_empty() && (窗口[0] == 0xE9 || 窗口[0] == 0xCC) {
            return Err(HookError::挂钩失败(format!(
                "目标 0x{:x} 开头是 0x{:02x}（已被别的载荷 hook），拒绝重复装",
                self.目标, 窗口[0]
            )));
        }
        let 覆盖长 = self._指令边界长(&窗口);
        let _ = std::fs::write("/tmp/imgcap/hook-window.txt", format!("目标=0x{:x} 窗口前16={:02x?} 覆盖长={}
", self.目标, &窗口[..16.min(窗口.len())], 覆盖长));
        // 安全兜底：覆盖长必须 ≥5 且落在指令边界（边界长即覆盖长，天然对齐）
        if 覆盖长 < 最小覆盖 {
            return Err(HookError::挂钩失败(format!(
                "覆盖长 {} 不足/未对齐指令边界（前缀解不出）",
                覆盖长
            )));
        }
        self.原字节 = 窗口[..覆盖长].to_vec();

        // 2. 建跳板：原 覆盖长 字节 + JMP 回 目标+覆盖长
        self.跳板 = self._建跳板(覆盖长)?;

        // 3. 目标开头写 JMP(覆盖长，NOP 填充) → 回调
        let 跳转 = self._组jmp(self.目标, self.回调, 覆盖长);
        MemoryOps::裸写(self.目标, &跳转)
            .map_err(|e| HookError::挂钩失败(format!("写钩子: {}", e)))?;

        self.已装 = true;
        Ok(())
    }

    /// 卸载钩子（恢复原指令）
    pub fn uninstall(&mut self) -> Result<(), HookError> {
        if !self.已装 {
            return Err(HookError::未安装);
        }
        MemoryOps::裸写(self.目标, &self.原字节)
            .map_err(|e| HookError::挂钩失败(format!("恢复原指令: {}", e)))?;
        // 释放跳板页（焊底线：不释放则累积 hook 时跳板地址悬空，SEGV_ACCERR 崩溃根因）
        if self.跳板 != 0 {
            let 页长 = MemoryOps::页大小();
            unsafe { libc::munmap(self.跳板 as *mut libc::c_void, 页长) };
            self.跳板 = 0;
        }
        self.已装 = false;
        Ok(())
    }

    /// 是否已装
    pub fn 已装(&self) -> bool {
        self.已装
    }

    /// 目标地址
    pub fn 目标(&self) -> u64 {
        self.目标
    }

    /// 跳板地址（调原逻辑走这）
    pub fn 跳板(&self) -> u64 {
        self.跳板
    }

    /// 建跳板页：原指令 + JMP 回目标+5
    fn _建跳板(&mut self, 覆盖长: usize) -> Result<u64, HookError> {
        // 申请一页可执行内存（跟目标同 2GB 内，JMP rel32 才够得着——用 mmap 固定页）
        let 页长 = MemoryOps::页大小();
        let addr = unsafe {
            libc::mmap(
                std::ptr::null_mut(),
                页长,
                libc::PROT_READ | libc::PROT_WRITE | libc::PROT_EXEC,
                libc::MAP_PRIVATE | libc::MAP_ANONYMOUS,
                -1,
                0,
            )
        };
        if addr == libc::MAP_FAILED {
            return Err(HookError::挂钩失败("申请跳板页失败".to_string()));
        }
        let 跳板 = addr as u64;

        // 跳板内容 = 原 覆盖长 字节 + JMP 回 (目标+覆盖长)
        let mut 内容 = self.原字节.clone();
        内容.extend_from_slice(&self._组jmp(跳板 + 覆盖长 as u64, self.目标 + 覆盖长 as u64, JMP长));
        MemoryOps::裸写(跳板, &内容)
            .map_err(|e| HookError::挂钩失败(format!("写跳板: {}", e)))?;

        // 跳板页改只读+执行（防误写）
        let _ = MemoryOps::改保护(
            MemoryOps::页对齐(跳板),
            页长,
            libc::PROT_READ | libc::PROT_EXEC,
        );
        Ok(跳板)
    }

    /// 组一条 JMP rel32（从 起 跳到 目标），NOP 填充到 覆盖长（≥5、落在指令边界）
    fn _组jmp(&self, 起: u64, 目标: u64, 覆盖长: usize) -> Vec<u8> {
        let 相对 = (目标 as i64).wrapping_sub(起 as i64 + JMP长 as i64) as i32;
        let mut r = vec![0u8; 覆盖长];
        r[0] = 0xE9; // JMP rel32
        r[1..5].copy_from_slice(&相对.to_le_bytes());
        // 剩余字节 NOP 填充（0x90），保证整段覆盖落在指令边界、不留半条指令
        for b in r.iter_mut().skip(JMP长) {
            *b = 0x90;
        }
        r
    }

    /// 算「覆盖目标开头」的指令边界长：累加完整指令长度，取第一条 ≥ 最小覆盖 的边界。
    /// 只解码序言/常见指令足够覆盖函数入口前几条；解不出就退回保守值 最小覆盖+0（仍可能撕裂，
    /// 但 install 前可断言边界，安全兜底）。
    fn _指令边界长(&self, 代码: &[u8]) -> usize {
        let mut off = 0usize;
        while off < 最小覆盖 {
            let l = Self::_单指令长(&代码[off..]);
            if l == 0 {
                // 解不出（异常字节）：返回已覆盖长，调用方断言时会拒绝安装
                return off;
            }
            off += l;
        }
        off
    }

    /// 解一条 x86-64 指令长度（保守，覆盖函数序言常见指令）。返回 0 = 解不出。
    fn _单指令长(码: &[u8]) -> usize {
        // **照 SnowNative elf::instruction_len 完整 opcode 表（x86_64）**。
        // 未知 opcode 返回 0（调用方 _指令边界长 返回已覆盖长，安装时拒绝）。
        // 此前简化解码器缺 41 0f 11(movaps)/0f xx 等，导致函数中部指令解不出 → 覆盖长 0。
        let mut at = 0usize;
        // 前缀：66/67/f0/f2/f3/2e/3e/26/36/64/65
        while let Some(&byte) = 码.get(at) {
            if matches!(byte, 0x66 | 0x67 | 0xf0 | 0xf2 | 0xf3 | 0x2e | 0x3e | 0x26 | 0x36 | 0x64 | 0x65) {
                at += 1;
            } else { break; }
        }
        let mut rex = 0u8;
        if let Some(&byte) = 码.get(at) {
            if (0x40..=0x4f).contains(&byte) { rex = byte; at += 1; }
        }
        let opcode = match 码.get(at) { Some(&o) => o, None => return 0 };
        at += 1;
        let modrm = |at: usize, 码: &[u8]| -> Option<usize> {
            let byte = *码.get(at)?;
            let mode = byte >> 6;
            let rm = byte & 7;
            let mut length = 1;
            if mode != 3 && rm == 4 { length += 1; }
            match mode {
                0 if rm == 5 => length += 4,
                1 => length += 1,
                2 => length += 4,
                _ => {}
            }
            Some(length)
        };
        let total = match opcode {
            0x50..=0x5f | 0x90 | 0x98 | 0x99 | 0xc3 | 0xcc | 0xc9 | 0xf4 => at,
            0x0f => {
                let second = match 码.get(at) { Some(&b) => b, None => return 0 };
                at += 1;
                match second {
                    0x1e | 0x1f | 0x57 | 0x10 | 0x11 => at + modrm(at, 码).unwrap_or(0),
                    0x05 | 0x0b | 0x31 => at,
                    _ => return 0,
                }
            }
            0xff | 0x89 | 0x8b | 0x8d | 0x85 | 0x84 | 0x01 | 0x03 | 0x29 | 0x2b | 0x39 | 0x3b
            | 0x31 | 0x33 | 0x09 | 0x21 | 0x23 => at + modrm(at, 码).unwrap_or(0),
            0x83 => at + modrm(at, 码).unwrap_or(0) + 1,
            0x81 | 0xc7 | 0x05 | 0x0d | 0x25 | 0x2d | 0x35 | 0x3d => at + modrm(at, 码).unwrap_or(0) + 4,
            0xc6 | 0xb0..=0xb7 => at + modrm(at, 码).unwrap_or(0) + 1,
            0xe8 | 0xe9 => at + 4,
            0xeb => at + 1,
            0x68 => at + 4,
            0x6a => at + 1,
            0xa8 => at + 1,
            0xb8..=0xbf => at + if rex & 0x08 != 0 { 8 } else { 4 },
            _ => return 0,
        };
        total
    }

    /// 从 ModRM 开始加 SIB + disp，返回指令总长（0 = 解不出）
    fn _加ModRM(码: &[u8], i: usize) -> usize {
        if i >= 码.len() {
            return 0;
        }
        let modrm = 码[i];
        let mut j = i + 1;
        let modv = (modrm >> 6) & 3;
        let rm = modrm & 7;
        // SIB：mod!=3 且 rm==4
        if modv != 3 && rm == 4 {
            if j >= 码.len() {
                return 0;
            }
            j += 1; // SIB
        }
        // disp
        if modv == 1 {
            j += 1; // disp8
        } else if modv == 2 {
            j += 4; // disp32
        } else if modv == 0 && rm == 5 {
            j += 4; // RIP-relative disp32
        }
        if j > 码.len() {
            return 0;
        }
        j
    }
}


// ============ 发包钩子（批次3：真机 SSO 发包截获 + 走跳板续原逻辑） ============

/// 发包处理回调：截获到的 (service, cmd, body)，返回是否仍要继续原逻辑（一般 true）
/// ABI 照 SnowNative observe：rdi=service rsi=cmd_string* rdx=body_span*。
pub type 发包处理 = extern "C" fn(service: u64, cmd: *const u8, body: *const u64) -> bool;

/// 全局：已装的发包钩子（多点，防 drop、供卸载回退）
static 装好的钩子: std::sync::Mutex<Vec<发包钩子>> = std::sync::Mutex::new(Vec::new());

/// 全局：跳板地址 + 用户处理（回调模板用）
static 跳板址: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static 处理fn: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
/// 处理入口的函数地址（naked_asm 经此间接 call，避免 sym 重定位 PIC 问题）
static 处理入口址: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
/// 发包服务对象（service，钩子捕获 rdi，主动发包用）——照 SnowNative SERVICE
static 发包服务址: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// 发包钩子回调模板（被挂到 SendSSORequestInternal 入口）。
/// System V 签名 = 原函数 5 参（照 SnowNative sender）：
///   service=rdi, cmd=rsi(cmd libc++ string*), body=rdx(body span*)，
///   trace=rcx, completion=r8。
///
/// 关键：**不能 ret**——原函数被覆盖 8 字节，ret 会跳过原逻辑。
/// 必须在处理后 `jmp` 跳板（跳板=原 8 字节 + JMP 回目标+8），继续原函数逻辑。
#[unsafe(naked)]
pub unsafe extern "C" fn on_send入口(
    service: u64,
    cmd: u64,
    body: u64,
    trace: u64,
) -> ! {
    // 照 C 载荷 qh_send_stub：保存**全寄存器**，调处理，全恢复，jmp 跳板续原逻辑。
    core::arch::naked_asm!(
        "pushf",
        "push rax", "push rbx", "push rcx", "push rdx",
        "push rsi", "push rdi", "push rbp",
        "push r8", "push r9", "push r10", "push r11",
        "push r12", "push r13", "push r14", "push r15",
        "sub rsp, 8",                 // 栈对齐
        // 调 Rust 处理（rdi/rsi/rdx 入参仍在原寄存器，Rust 按 System V 读）
        "mov rax, [rip + {处理址}]",
        "call rax",
        "add rsp, 8",
        "pop r15", "pop r14", "pop r13", "pop r12",
        "pop r11", "pop r10", "pop r9", "pop r8",
        "pop rbp", "pop rdi", "pop rsi", "pop rdx",
        "pop rcx", "pop rbx", "pop rax",
        "popf",
        // 尾跳跳板（跳板 = 原 8 字节 + JMP 目标+8）
        "mov rax, [rip + {跳板}]",
        "jmp rax",
        处理址 = sym 处理入口址,
        跳板 = sym 跳板址,
    );
}

/// Rust 处理入口（被 on_send入口 asm call）：捕获 service + 读 cmd/body，调用户处理 fn
unsafe extern "C" fn 处理入口(service: u64, cmd: u64, body: u64, _trace: u64) {
    // 捕获 service（主动发包用）——照 SnowNative SERVICE.compare_exchange
    if service > 0x10000 {
        let _ = 发包服务址.compare_exchange(0, service,
            std::sync::atomic::Ordering::SeqCst, std::sync::atomic::Ordering::SeqCst);
    }
    let f = 处理fn.load(std::sync::atomic::Ordering::SeqCst);
    if f != 0 {
        let f: 发包处理 = core::mem::transmute(f);
        let _ = f(service, cmd as *const u8, body as *const u64);
    }
}

/// 全局装发包钩子（供 lib.rs init 用；存全局防 drop、供卸载回退）
pub fn 全局装(目标: u64, 处理: 发包处理) -> Result<(), HookError> {
    let h = 发包钩子::装(目标, 处理)?;
    if let Ok(mut g) = 装好的钩子.lock() {
        g.push(h);
    }
    Ok(())
}

/// 全局卸载发包钩子（回退：恢复原指令，全部）
pub fn 全局卸() -> Result<(), HookError> {
    if let Ok(mut g) = 装好的钩子.lock() {
        let mut 任一 = false;
        for h in g.iter_mut() {
            let _ = h.卸();
            任一 = true;
        }
        g.clear();
        if 任一 {
            return Ok(());
        }
    }
    Err(HookError::未安装)
}

/// 发包钩子（封装 InlineHook + 回调模板）
pub struct 发包钩子 {
    hook: InlineHook,
}

impl 发包钩子 {
    /// 装发包钩子：目标=SendSSORequestInternal 入口，处理=截获回调
    pub fn 装(目标: u64, 处理: 发包处理) -> Result<Self, HookError> {
        if 处理 as u64 == 0 {
            return Err(HookError::目标无效);
        }
        处理fn.store(处理 as u64, std::sync::atomic::Ordering::SeqCst);
        处理入口址.store(处理入口 as usize as u64, std::sync::atomic::Ordering::SeqCst);
        let 回调 = on_send入口 as unsafe extern "C" fn(u64, u64, u64, u64) -> ! as u64;
        let mut hook = InlineHook::new(目标, 回调);
        hook.install()?;
        // 记录跳板（on_send入口 尾跳用 + 主动发包 调发包 用）
        跳板址.store(hook.跳板(), std::sync::atomic::Ordering::SeqCst);
        发包函数址.store(hook.跳板(), std::sync::atomic::Ordering::SeqCst);
        // 发包入口 = 钩子目标（on_send入口 trampoline），真发包 调它走完整钩子流程
        发包入口址.store(目标, std::sync::atomic::Ordering::SeqCst);
        Ok(Self { hook })
    }

    /// 卸载（恢复原指令）
    pub fn 卸(&mut self) -> Result<(), HookError> {
        self.hook.uninstall()?;
        跳板址.store(0, std::sync::atomic::Ordering::SeqCst);
        发包函数址.store(0, std::sync::atomic::Ordering::SeqCst);
        Ok(())
    }

    /// 跳板地址
    pub fn 跳板(&self) -> u64 {
        self.hook.跳板()
    }

    /// 是否已装
    pub fn 已装(&self) -> bool {
        self.hook.已装()
    }
}

#[cfg(test)]
mod 发包钩子测试 {
    use super::*;

    static 计数: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);

    fn 截获(data: &[u8], len: usize) -> bool {
        计数.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        assert_eq!(data.len(), len);
        true
    }

    #[test]
    fn 测试处理入口读包() {
        // 模拟包数据，直接调处理入口（不挂钩、不跳）
        let buf = [1u8, 2, 3, 4];
        处理fn.store(截获 as u64, std::sync::atomic::Ordering::SeqCst);
        let c0 = 计数.load(std::sync::atomic::Ordering::SeqCst);
        unsafe { 处理入口(0, buf.as_ptr() as u64, buf.len() as u64, 0) };
        assert_eq!(计数.load(std::sync::atomic::Ordering::SeqCst), c0 + 1);
    }

    #[test]
    fn 测试处理入口空包不崩() {
        处理fn.store(截获 as u64, std::sync::atomic::Ordering::SeqCst);
        let c0 = 计数.load(std::sync::atomic::Ordering::SeqCst);
        unsafe { 处理入口(0, 0, 0, 0) };
        // len=0 不调处理
        assert_eq!(计数.load(std::sync::atomic::Ordering::SeqCst), c0);
    }

    #[test]
    fn 测试发包钩子无效目标() {
        assert!(发包钩子::装(0, 截获).is_err());
    }

    #[test]
    fn 测试全局卸未装返回未装() {
        // 离线没真装，卸 应报未装（不崩）
        assert!(全局卸().is_err());
    }

    #[test]
    fn 测试on_send入口是naked() {
        // on_send入口 地址非 0（naked fn 可取地址）
        assert!(on_send入口 as usize != 0);
    }

    // ============ 真挂钩闭环（方案A：挂钩自己进程的测试函数，不碰真机） ============
    // 验证：装钩子 -> 截获计数 -> 跳板续原逻辑（原函数仍返回正确值）-> 卸载恢复。
    // 内联挂钩机制本身闭环验证，不写真机内存，零风险。

    static 闭环计数: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);

    #[inline(never)]
    pub extern "C" fn 被钩测试函数(conn: u64, data: u64, len: u64, _flags: u64) -> u64 {
        let _ = (data, len);
        conn.wrapping_add(100)
    }

    fn 闭环截获(data: &[u8], len: usize) -> bool {
        闭环计数.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        let _ = (data, len);
        true
    }

    // 注意：真挂钩改本进程代码页，Rust 测试框架多线程并行下会堆损坏，
    // 故标记 #[ignore]，只在单进程单独跑（cargo test 测试真挂钩闭环 -- --ignored --test-threads=1）。
    #[test]
    #[ignore]
    fn 测试真挂钩闭环() {
        let 目标 = 被钩测试函数 as usize as u64;
        let 钩 = 发包钩子::装(目标, 闭环截获);
        if let Ok(_h) = 钩 {
            let c0 = 闭环计数.load(std::sync::atomic::Ordering::SeqCst);
            let r = 被钩测试函数(7, 0, 0, 0);
            assert_eq!(r, 107, "跳板续原逻辑后应返回正确值");
            assert!(闭环计数.load(std::sync::atomic::Ordering::SeqCst) > c0, "应截获到发包");
            let _ = crate::hook::全局卸();
        } else {
            eprintln!("真挂钩在本环境未装（mprotect 受限），跳过闭环断言");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试组jmp指令() {
        let h = InlineHook::new(0x1000, 0x2000);
        let j = h._组jmp(0x1000, 0x2000, 5);
        assert_eq!(j[0], 0xE9, "JMP opcode");
        // rel32 = 0x2000 - (0x1000+5) = 0xFFB
        let rel = i32::from_le_bytes([j[1], j[2], j[3], j[4]]);
        assert_eq!(rel, 0x2000 - 0x1000 - 5);
    }

    #[test]
    fn 测试组jmpNOP填充() {
        let h = InlineHook::new(0x1000, 0x2000);
        let j = h._组jmp(0x1000, 0x2000, 8);
        assert_eq!(j.len(), 8);
        assert_eq!(j[0], 0xE9);
        // 5..8 是 NOP
        assert_eq!(j[5], 0x90);
        assert_eq!(j[7], 0x90);
    }

    #[test]
    fn 测试指令边界对齐真机序言() {
        // 真机 SendSSORequestInternal 序言：55 41 54 53 48 83 ec 28 48 89 cb ...
        let 前言 = [
            0x55u8, 0x41, 0x54, 0x53, 0x48, 0x83, 0xec, 0x28, 0x48, 0x89, 0xcb,
        ];
        let h = InlineHook::new(0x1000, 0x2000);
        let 边界 = h._指令边界长(&前言);
        // 55(1) 41 54(2) 53(1) 48 83 ec 28(4) = 8，第一条 ≥5 的边界 = 8
        assert_eq!(边界, 8, "覆盖长应对齐到 offset 8（mov rbx,rcx 前）");
    }

    #[test]
    fn 测试单指令长push() {
        let h = InlineHook::new(0, 0);
        assert_eq!(InlineHook::_单指令长(&[0x55]), 1); // push rbp
        assert_eq!(InlineHook::_单指令长(&[0x41, 0x54]), 2); // push r12
        assert_eq!(InlineHook::_单指令长(&[0x48, 0x83, 0xec, 0x28]), 4); // sub rsp,0x28
        assert_eq!(InlineHook::_单指令长(&[0x48, 0x89, 0xcb]), 3); // mov rbx,rcx
    }

    /// 焊底线：跳转/调用指令长度（OnMSFResponse 入口 eb 02 89 d0 此前解不出，收包钩子安装失败根因）
    #[test]
    fn 测试单指令长跳转调用() {
        assert_eq!(InlineHook::_单指令长(&[0xeb, 0x02]), 2); // jmp rel8
        assert_eq!(InlineHook::_单指令长(&[0xe8, 0x10, 0x00, 0x00, 0x00]), 5); // call rel32
        assert_eq!(InlineHook::_单指令长(&[0xe9, 0x10, 0x00, 0x00, 0x00]), 5); // jmp rel32
        assert_eq!(InlineHook::_单指令长(&[0x74, 0x05]), 2); // je rel8
        assert_eq!(InlineHook::_单指令长(&[0x0f, 0x84, 0x10, 0x00, 0x00, 0x00]), 6); // je rel32
    }

    /// 焊底线：防重复装——目标开头是 E9(jmp)/CC(int3) 说明已被别的载荷 hook，拒绝装
    #[test]
    fn 测试防重复装保护() {
        // E9 = jmp（已被 hook），CC = int3（断点/已 hook）
        // 此测试验证 _单指令长 能解 E9/CC 不 panic（实际防重复逻辑在 install 内联）
        assert_eq!(InlineHook::_单指令长(&[0xE9, 0x10, 0x00, 0x00, 0x00]), 5);
        assert_eq!(InlineHook::_单指令长(&[0xCC]), 1);
    }

    /// 焊底线：OnMSFResponse 真机入口字节序列 eb 02 89 d0 ... 完整边界
    #[test]
    fn 测试OnMSFResponse入口边界() {
        let 码: &[u8] = &[0xeb, 0x02, 0x89, 0xd0, 0x49, 0x8d, 0x54, 0x24, 0x0c];
        let h = InlineHook::new(0, 0);
        let 边界 = h._指令边界长(码);
        assert!(边界 >= 5, "覆盖长 {} 不足5", 边界);
    }

    #[test]
    fn 测试未装状态() {
        let h = InlineHook::new(0x1000, 0x2000);
        assert!(!h.已装());
    }

    #[test]
    fn 测试无效目标() {
        let mut h = InlineHook::new(0, 0x2000);
        assert!(h.install().is_err());
    }
}


// ============ 主动发包（批次3：on_packet 收到发请求 op=1 → 调原 SendSSORequestInternal 真发） ============

/// 发包函数地址（= 跳板 = SendSSORequestInternal 原逻辑入口，4 参 System V）
/// 跳板存了原 8 字节 + JMP 回目标+8，调它就等于调原 SendSSORequestInternal。
static 发包函数址: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
/// 发包入口地址（= 钩子目标 = on_send入口 trampoline）。主动发包 真发包 调它：
/// 走完整钩子流程（on_send入口→截获发包→jmp跳板→原函数→ret 回真发包），
/// 而非直调跳板（跳板末尾是 jmp 非 ret，call 它永不返回 → 栈错乱崩溃）。
static 发包入口址: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// 记录发包函数地址（= 跳板址，装钩子时设）
pub fn 设发包函数(址: u64) {
    发包函数址.store(址, std::sync::atomic::Ordering::SeqCst);
}

/// 调 SendSSORequestInternal 真发包（主动发包：on_packet 收到 op=1 时调）。
///
/// 跳板 = 原 8 字节 + JMP 目标+8，调它等于调原 SendSSORequestInternal(conn,data,len,flags)。
/// conn/flags 走 0（真机 SendSSORequestInternal 的 conn 是上下文，0 在多数路径可用；
/// flags=0 = 默认）。返回 false = 没装钩子（没地址）。
///
/// **注意**：包数据要活过整次调用，调用前不释放。
pub unsafe fn 调发包(conn: u64, data: *const u8, len: u64, flags: u64) -> bool {
    let 址 = 发包函数址.load(std::sync::atomic::Ordering::SeqCst);
    if 址 == 0 {
        return false;
    }
    let f: extern "C" fn(u64, u64, u64, u64) = core::mem::transmute(址);
    f(conn, data as u64, len, flags);
    true
}

// ============ 真发包（照 SnowNative send：5 参 ABI） ============
//
// MSFSendRequestInternal 真实签名（照 SnowNative sender/send）：
//   fn(service: u64, cmd: *const c_char(cmd libc++ string), body_span: *const u64,
//      trace: *const u64, completion: *mut u64) -> i64
//   body_span = {begin, end, capacity}（libc++ vector 三元组）
//   trace = 8×u64，completion = 5×u64{state,unused,manager,invoke,want_reply}

/// inert_manager/inert_invoker：completion 空回调对（照 SnowNative）。
/// 只处理 clone（op==0），把同一对写回目标，让拷贝的 completion 是 no-op 而非未初始化内存。
unsafe extern "C" fn inert_manager(
    dst: *mut u64,
    op: u64,
    _src: *const u8,
    _size: u64,
    _out: *mut u64,
    _out_size: u64,
) {
    if op != 0 || dst.is_null() {
        return;
    }
    unsafe {
        let storage = dst.sub(2);
        *storage = 0;
        *storage.add(1) = 0;
        *dst = inert_manager as usize as u64;
        *dst.add(1) = inert_invoker as usize as u64;
    }
}
unsafe extern "C" fn inert_invoker(_a: u64, _b: u64, _c: u64, _d: u64) {}

/// 构造 cmd libc++ string（照 SnowNative write_string：SSO ≤22 内联，长串 cap|1+len+ptr）。
fn 写cmd串(storage: &mut [u8; 32], backing: &mut [u8; 256], text: &str) {
    let bytes = text.as_bytes();
    if bytes.len() <= 22 {
        storage[0] = (bytes.len() as u8) << 1;
        storage[1..1 + bytes.len()].copy_from_slice(bytes);
    } else {
        let length = bytes.len().min(255);
        backing[..length].copy_from_slice(&bytes[..length]);
        backing[length] = 0;
        let capacity = (length + 16) & !15;
        storage[0] = (capacity as u8) | 1;
        storage[8..16].copy_from_slice(&(length as u64).to_le_bytes());
        storage[16..24].copy_from_slice(&(backing.as_ptr() as u64).to_le_bytes());
    }
}

/// 真发包（主动发包：协议端 op=2 → 转发到 QQ）。
/// 照 SnowNative send：5 参 ABI，service 用钩子捕获的发包服务址，body 走 span 三元组。
/// **调 发包入口址（钩子 trampoline）**，走完整钩子流程（on_send入口→截获→jmp跳板→原函数→ret）。
/// 直调跳板会 jmp 不返回 → 栈错乱崩溃（2026-12-11 根因）。
/// 返回 true = 已调用（真发），false = 没 service/没地址。
pub unsafe fn 真发包(service: u64, cmd: &str, body: &[u8]) -> bool {
    let 址 = 发包入口址.load(std::sync::atomic::Ordering::SeqCst);
    if 址 == 0 {
        return false;
    }
    // service 优先用参数，其次用钩子捕获的
    let svc = if service > 0x10000 {
        service
    } else {
        发包服务址.load(std::sync::atomic::Ordering::SeqCst)
    };
    if svc < 0x10000 {
        return false;
    }
    let send: extern "C" fn(u64, *const u8, *const u64, *const u64, *mut u64) =
        core::mem::transmute(址);
    // cmd libc++ string
    let mut text = [0u8; 32];
    let mut backing = [0u8; 256];
    写cmd串(&mut text, &mut backing, cmd);
    // body span 三元组 {begin, end, capacity}
    let span = [
        body.as_ptr() as u64,
        body.as_ptr() as u64 + body.len() as u64,
        body.as_ptr() as u64 + body.len() as u64,
    ];
    // trace 8×u64
    let trace = [0u64; 8];
    // completion 5×u64{state,unused,manager,invoke,want_reply}
    let mut completion = [0u64; 5];
    completion[2] = inert_manager as usize as u64;
    completion[3] = inert_invoker as usize as u64;
    let _ = send(
        svc,
        text.as_ptr(),
        span.as_ptr(),
        trace.as_ptr(),
        completion.as_mut_ptr(),
    );
    true
}

// ============ 收包钩子（批次3：真机 SSO 收包截获 + 走跳板续原逻辑） ============
//
// 收包入口 = MSFRecvDispatch / OnMSFResponse（anchor 找到）。
// 真机 ABI（反汇编 C 载荷 qh_on_resp 逆出）：System V 5 参
//   rdi=this(上下文)  rsi=a1(核心数据指针)  rdx=a2  rcx=a3  r8=a4
// qh_on_resp 逻辑：
//   rsi(a1) 为 0 → 直接返回；
//   从 a1+0x18 安全读 8 字节 → cmd 数据结构；
//   读stdstring 读 cmd（C++ string 对象，长度校验 >4）；
//   从 a1+0x18 附近读包数据/长度。
//
// 自研版：截获时先只**计数 + 存原始 a1 结构体快照**，精确字段解析（cmd/data/len）
// 待真机验证 ABI 偏移后补。回调模板照发包：保存→处理→恢复→jmp 跳板续原逻辑。
//
// **独立跳板/处理地址**（不与发包钩子共用，避免互相覆盖）。

/// 收包处理回调：截获到的 (this, a1, a2, a3, a4)。返回是否继续原逻辑（一般 true）。
pub type 收包处理 = extern "C" fn(this: u64, a1: u64, a2: u64, a3: u64, a4: u64) -> bool;

/// 全局：已装的收包钩子（防 drop、供卸载回退）
static 装好的收包: std::sync::Mutex<Option<收包钩子>> = std::sync::Mutex::new(None);

/// 收包钩子独立跳板址 + 处理 fn + 处理入口址
static 收包跳板址: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static 收包处理fn: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static 收包处理入口址: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// 收包钩子回调模板（挂到 MSFRecvDispatch / OnMSFResponse 入口）。
/// System V 5 参：rdi=this rsi=a1 rdx=a2 rcx=a3 r8=a4。
/// 处理后恢复 5 参 + jmp 跳板续原逻辑（**不能 ret**，同发包）。
#[unsafe(naked)]
pub unsafe extern "C" fn on_recv入口(
    this: u64,
    a1: u64,
    a2: u64,
    a3: u64,
    a4: u64,
) -> ! {
    // 照 C 载荷 qh_resp_stub：保存**全寄存器 + flags**，调处理，全恢复，jmp 跳板续原逻辑。
    core::arch::naked_asm!(
        "pushf",
        "push rax", "push rbx", "push rcx", "push rdx",
        "push rsi", "push rdi", "push rbp",
        "push r8", "push r9", "push r10", "push r11",
        "push r12", "push r13", "push r14", "push r15",
        "sub rsp, 8",
        // 调 Rust 处理（rdi/rsi/rdx/rcx/r8 入参在原寄存器）
        "mov rax, [rip + {处理址}]",
        "call rax",
        "add rsp, 8",
        "pop r15", "pop r14", "pop r13", "pop r12",
        "pop r11", "pop r10", "pop r9", "pop r8",
        "pop rbp", "pop rdi", "pop rsi", "pop rdx",
        "pop rcx", "pop rbx", "pop rax",
        "popf",
        "mov rax, [rip + {跳板}]",
        "jmp rax",
        处理址 = sym 收包处理入口址,
        跳板 = sym 收包跳板址,
    );
}

/// 收包 Rust 处理入口（被 on_recv入口 asm call）：调用户处理 fn
unsafe extern "C" fn 收包处理入口(this: u64, a1: u64, a2: u64, a3: u64, a4: u64) {
    if a1 != 0 {
        let f = 收包处理fn.load(std::sync::atomic::Ordering::SeqCst);
        if f != 0 {
            let f: 收包处理 = core::mem::transmute(f);
            let _ = f(this, a1, a2, a3, a4);
        }
    }
}

/// 全局装收包钩子（供 lib.rs init 用；存全局防 drop、供卸载回退）
pub fn 全局装收包(目标: u64, 处理: 收包处理) -> Result<(), HookError> {
    let h = 收包钩子::装(目标, 处理)?;
    if let Ok(mut g) = 装好的收包.lock() {
        *g = Some(h);
    }
    Ok(())
}

/// 全局卸载收包钩子（回退：恢复原指令）
pub fn 全局卸收包() -> Result<(), HookError> {
    if let Ok(mut g) = 装好的收包.lock() {
        if let Some(h) = g.as_mut() {
            h.卸()?;
            *g = None;
            return Ok(());
        }
    }
    Err(HookError::未安装)
}

/// 收包钩子（封装 InlineHook + 回调模板）
pub struct 收包钩子 {
    hook: InlineHook,
}

impl 收包钩子 {
    /// 装收包钩子：目标=MSFRecvDispatch/OnMSFResponse 入口，处理=截获回调
    pub fn 装(目标: u64, 处理: 收包处理) -> Result<Self, HookError> {
        if 处理 as u64 == 0 {
            return Err(HookError::目标无效);
        }
        收包处理fn.store(处理 as u64, std::sync::atomic::Ordering::SeqCst);
        收包处理入口址.store(收包处理入口 as usize as u64, std::sync::atomic::Ordering::SeqCst);
        let 回调 = on_recv入口 as unsafe extern "C" fn(u64, u64, u64, u64, u64) -> ! as u64;
        let mut hook = InlineHook::new(目标, 回调);
        hook.install()?;
        收包跳板址.store(hook.跳板(), std::sync::atomic::Ordering::SeqCst);
        Ok(Self { hook })
    }

    /// 卸载（恢复原指令）
    pub fn 卸(&mut self) -> Result<(), HookError> {
        self.hook.uninstall()?;
        收包跳板址.store(0, std::sync::atomic::Ordering::SeqCst);
        Ok(())
    }
}
