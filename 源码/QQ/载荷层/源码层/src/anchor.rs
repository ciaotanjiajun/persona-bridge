//! 钩子定位 - 自研 Rust 载荷（替代 锚探针/嗅探.c 的 qh_discover/scan_xrefs）
//!
//! 有头协议：载荷挂进实体 QQ 进程（LD_PRELOAD），要找 QQ 自己的 SSO 发包/收包入口
//! 才能挂钩。QQ 版本不写死地址，靠**镜像里现找**：
//!   · 读 /proc/self/maps 找 wrapper.node 的 .text（可执行段）
//!   · 在 .text / .rodata 里扫锚点串（如 "MSFSDK_sendPacket" / "SendSSORequestInternal"）
//!   · 由锚点串交叉引用推出函数地址
//!
//! 批次2 提供：镜像扫描 + 锚点串查找 + 字节模式匹配的骨架。真机挂钩验证是批次3。

use crate::memory::{MemoryOps, 内存段};
use thiserror::Error;

#[derive(Debug, Error)]
pub enum 定位错误 {
    #[error("找不到模块: {0}")]
    找不到模块(String),
    #[error("找不到锚点: {0}")]
    找不到锚点(String),
    #[error("读失败: {0}")]
    读失败(String),
}

/// 钩子目标（找到的 QQ 函数地址）
#[derive(Debug, Clone, Copy)]
pub struct 钩子目标 {
    pub 发包入口: u64,
    pub 收包入口: u64,
}

/// SSO 发包入口的锚点串（镜像里出现的符号名/日志串，照源码地图）
pub const 发包锚点: &[&str] = &[
    "MSFSDK_sendPacket",
    "SendSSORequestInternal",
    "SendSSORequestWithECDH",
    "MSFSendRequest",
    "msf.SendMsfRequest",
    "SendMsfReq",
];

/// SSO 收包入口的锚点串
pub const 收包锚点: &[&str] = &[
    "MSFRecvDispatch",
    "OnMSFResponse",
    "MSF recv seq:",
    "registerMSFPushCmd",
];

/// 镜像扫描器
pub struct 定位器 {
    模块片段: String,
    pid: String,
}

impl 定位器 {
    /// 默认扫自己进程（载荷真跑时 self = QQ）
    pub fn new(模块片段: &str) -> Self {
        Self { 模块片段: 模块片段.to_string(), pid: "self".to_string() }
    }

    /// 扫指定进程（离线测试读 QQ 进程用）
    pub fn 指定进程(模块片段: &str, pid: i32) -> Self {
        Self { 模块片段: 模块片段.to_string(), pid: pid.to_string() }
    }

    /// 取模块的可执行段（.text）
    pub fn 代码段(&self) -> Result<内存段, 定位错误> {
        MemoryOps::模块代码段进程(&self.pid, &self.模块片段).map_err(|_| 定位错误::找不到模块(self.模块片段.clone()))
    }

    /// 在模块所有段里找某个锚点串（返回字符串所在地址）
    /// 离线可测：直接在给定字节里找
    pub fn 找串(数据: &[u8], 串: &str) -> Option<usize> {
        let 模式 = 串.as_bytes();
        if 模式.is_empty() || 数据.len() < 模式.len() {
            return None;
        }
        数据.windows(模式.len()).position(|w| w == 模式)
    }

    /// 在模块所有段里找锚点串（逐段 + 大段分块，容错）
    pub fn 找锚点(&self, 锚: &[&str]) -> Result<u64, 定位错误> {
        let 段们 = MemoryOps::读进程内存表(&self.pid).map_err(|e| 定位错误::读失败(e.to_string()))?;
        for 段 in 段们.iter().filter(|s| s.路径.contains(&self.模块片段)) {
            if 段.止 <= 段.起 {
                continue;
            }
            if let Some(址) = self.扫段(段, 锚) {
                return Ok(址);
            }
        }
        Err(定位错误::找不到锚点(锚.first().unwrap_or(&"").to_string()))
    }

    /// 扫一个段（分块，避免一次读几十 MB；跨块留 64 字节尾巴）
    fn 扫段(&self, 段: &内存段, 锚: &[&str]) -> Option<u64> {
        let 块: u64 = 1024 * 1024;
        let mut pos = 段.起;
        while pos < 段.止 {
            let 这次 = (段.止 - pos).min(块) as usize;
            let 数据 = MemoryOps::安全读进程(&self.pid, pos, 这次).ok()?;
            for 串 in 锚 {
                if let Some(偏) = Self::找串(&数据, 串) {
                    return Some(pos + 偏 as u64);
                }
            }
            pos += (这次 as u64).saturating_sub(64);
        }
        None
    }


    pub fn 找函数入口(&self, 锚点串址: u64) -> Result<u64, 定位错误> {
        let 段们 = MemoryOps::读进程内存表(&self.pid).map_err(|e| 定位错误::读失败(e.to_string()))?;
        let mut 命中lea = Vec::new();
        // 扫所有可执行段（wrapper.node 有多个 r-xp 段，LEA 可能在任意一个）
        for 段 in 段们.iter().filter(|s| s.路径.contains(&self.模块片段) && s.权限.contains('x')) {
            if 段.止 <= 段.起 { continue; }
            let 长 = (段.止 - 段.起) as usize;
            let 数据 = match MemoryOps::安全读进程(&self.pid, 段.起, 长) {
                Ok(d) => d, Err(_) => continue,
            };
            for i in 0..数据.len().saturating_sub(7) {
                if 数据[i] == 0x48 && 数据[i + 1] == 0x8d
                    && matches!(数据[i + 2], 0x05|0x0d|0x15|0x1d|0x25|0x2d|0x35|0x3d) {
                    let rel = i32::from_le_bytes([数据[i + 3], 数据[i + 4], 数据[i + 5], 数据[i + 6]]);
                    let 指令址 = 段.起 + i as u64;
                    let 目标 = (指令址 as i64 + 7 + rel as i64) as u64;
                    if 目标 == 锚点串址 {
                        命中lea.push((指令址, 段.clone()));
                    }
                }
            }
        }
        let (lea, 段) = 命中lea.first().cloned().ok_or_else(|| 定位错误::找不到锚点("LEA 引用".to_string()))?;
        self.回溯序言(lea, &段)
    }

    /// 从代码地址向上回溯找函数序言（endbr64 f3 0f 1e fa / push rbp 55）
    pub fn 回溯序言(&self, 址: u64, 代码段: &内存段) -> Result<u64, 定位错误> {
        let 起 = 址.saturating_sub(0x1000).max(代码段.起);
        let 长 = (址 - 起 + 16) as usize;
        let 数据 = MemoryOps::安全读进程(&self.pid, 起, 长).map_err(|e| 定位错误::读失败(e.to_string()))?;
        // 1. 优先找 endbr64（f3 0f 1e fa）—— 最可靠的函数入口
        for i in (0..数据.len().saturating_sub(4)).rev() {
            if 数据[i..i + 4] == [0xf3, 0x0f, 0x1e, 0xfa] {
                return Ok(起 + i as u64);
            }
        }
        // 2. 找完整序言模式：push rbp(55) + mov rbp,rsp(48 89 e5) 或 push rbp + sub rsp(48 83 ec)
        //    排除假 55（数据里混的，如 55 f7 ff 后接无效指令）
        for i in (0..数据.len().saturating_sub(4)).rev() {
            if 数据[i] != 0x55 {
                continue;
            }
            // 后续必须是 mov rbp,rsp (48 89 e5) 或 sub rsp,imm (48 83 ec) 或 push r12+ (41 54-57)
            let n = &数据[i + 1..];
            let 合法 = (n.len() >= 3 && n[0] == 0x48 && n[1] == 0x89 && n[2] == 0xe5) // mov rbp,rsp
                || (n.len() >= 2 && n[0] == 0x48 && n[1] == 0x83 && n.len() >= 3 && n[2] == 0xec) // sub rsp
                || (n.len() >= 2 && n[0] == 0x48 && n[1] == 0x8d) // lea
                || (n.len() >= 2 && n[0] == 0x41 && (0x54..=0x57).contains(&n[1])); // push r12-r15
            if 合法 {
                return Ok(起 + i as u64);
            }
        }
        Err(定位错误::找不到锚点("函数序言".to_string()))
    }

    /// 找 SSO 发包/收包入口（真机逆 C 载荷 qh_discover：锚点名 → 档0 文件偏移）。
    ///
    /// **关键**：LEA 回溯找的是错函数（真机验证：自研找 0x...8de845d6，C 真入口 0x...8e99be00 不是一个）。
    /// C 载荷真机日志逆出的档0（文件偏移）是硬编码正确值，直接用：运行时 = wrapper.node 加载基址 + 档0。
    /// 发包 = MSFSendRequest（档0 0x359be00）、收包 = OnMSFResponse（档0 0x35665b0）。
    /// 2026-12-11 真机联调修正：改用 C 的档0 规则，弃 LEA 回溯。
    /// 找 SSO 发包/收包入口（照 C 载荷 qh_discover 算法：ELF 字符串表扫描 + 交叉引用反推函数入口）。
    ///
    /// **关键修正（2026-12-11）**：此前硬编码"档0 文件偏移"（0x359af30 等）装钩不触发，
    /// 根因是那些档0是 C 日志里的**内部参考点/日志偏移**，不是真正函数入口（实测字节是函数中部，
    /// 不是序言）。改为：镜像字符串表扫锚点串（C g_rules 变体）→ 交叉引用（LEA/引用指令）
    /// 反推真正函数入口（沿指令边界回溯到序言 55 48 89 e5 等）。
    pub fn 找钩子目标(&self) -> Result<钩子目标, 定位错误> {
        let 基址 = MemoryOps::模块基址(&self.模块片段)
            .map_err(|_| 定位错误::找不到模块(self.模块片段.clone()))?;
        // 发包锚点变体（照 C g_rules rule[11] MSFSendRequest + rule[5] SendSSORequestInternal）
        let 发包变体: &[&str] = &["msf.SendMsfRequest", "SendMsfRequest", "SendMsfReq",
                                  "SendSSORequestInternal", "SendSSORequestIntern"];
        // 收包锚点变体（照 C g_rules rule[7] OnMSFResponse + rule[10] MSFRecvDispatch）
        let 收包变体: &[&str] = &["MSF recv seq:{} cmd:{} data_size:{}, error_code:{}",
                                  "MSF recv seq:{} cmd:{}", "MSF recv seq:",
                                  "OnMSFResponse", "MSFResponse", "MSFResp"];
        // 发包入口：eh_frame 锚点反推（带函数边界校验，照 SnowNative function_span）
        let 发包 = self.扫锚点反推入口(发包变体, 基址)?;
        let 收包 = self.扫锚点反推入口(收包变体, 基址)?;
        // 诊断
        {
            let 目 = "/tmp/imgcap";
            let _ = std::fs::create_dir_all(目);
            let _ = std::fs::write(
                format!("{}/hook-locate.txt", 目),
                format!(
                    "wrapper.node 基址=0x{:x}\n发包(MSFSendRequest/xref)=0x{:x} (档0 0x{:x})\n收包(OnMSFResponse/xref)=0x{:x} (档0 0x{:x})\n",
                    基址, 发包, 发包.wrapping_sub(基址), 收包, 收包.wrapping_sub(基址)
                ),
            );
        }
        Ok(钩子目标 { 发包入口: 发包, 收包入口: 收包 })
    }

    /// .eh_frame_hdr 解析：函数起始地址表（照 SnowNative elf.rs eh_frame_starts）。
    /// .eh_frame_hdr 是 DWARF 二分查找表（version=1, 3 指针编码 + 3 指针 + FDE 表）。
    fn eh_frame_starts(&self, 数据: &[u8], 头址: u64) -> Vec<u64> {
        if 数据.len() < 12 || 数据[0] != 1 { return Vec::new(); } // version=1
        // 头 4 字节 + eh_ptr(4) + fde_count(4) = 12 字节
        let fde_count = u32::from_le_bytes(数据[8..12].try_into().unwrap_or([0;4])) as usize;
        if fde_count == 0 || fde_count > 4_000_000 { return Vec::new(); }
        // FDE 表 @ offset 12，每条目 8 字节（start_v i32, fde_v i32），datarel(基址=头址)
        let mut starts = Vec::with_capacity(fde_count);
        for k in 0..fde_count {
            let off = 12 + k * 8;
            if off + 4 > 数据.len() { break; }
            let start_v = i32::from_le_bytes(数据[off..off+4].try_into().unwrap_or([0;4]));
            starts.push(头址.wrapping_add(start_v as u64));
        }
        starts
    }

    /// DWARF 指针解码（照 SnowNative decode_pointer，GCC/Clang 编码）。
    /// format = 低4位，application = bits4..6。照 SnowNative：0x03=u32 0x0b=i32 0x04=u64 0x0c=i64。
    fn decode_pointer(&self, 数据: &[u8], at: usize, enc: u8, 头址: u64) -> Option<(u64, usize)> {
        if enc == 0xFF { return Some((0, 0)); }
        let format = enc & 0x0f;
        let application = enc & 0x70;
        let (v, used) = match format {
            0x03 => { let r = 数据.get(at..at+4)?; (u32::from_le_bytes(r.try_into().ok()?) as i64, 4) }
            0x0b => { let r = 数据.get(at..at+4)?; (i32::from_le_bytes(r.try_into().ok()?) as i64, 4) }
            0x04 => { let r = 数据.get(at..at+8)?; (u64::from_le_bytes(r.try_into().ok()?) as i64, 8) }
            0x0c => { let r = 数据.get(at..at+8)?; (i64::from_le_bytes(r.try_into().ok()?), 8) }
            0x00 => { let r = 数据.get(at..at+8)?; (u64::from_le_bytes(r.try_into().ok()?) as i64, 8) }
            0x01 => { let r = 数据.get(at..at+4)?; (u32::from_le_bytes(r.try_into().ok()?) as i64, 4) }
            0x02 => { let r = 数据.get(at..at+8)?; (u64::from_le_bytes(r.try_into().ok()?) as i64, 8) }
            0x05|0x07 => { let (v,u) = sleb128(数据,at)?; (v, u) }
            0x06|0x08 => { let (v,u) = uleb128(数据,at)?; (v as i64, u) }
            0x09 => { let r = 数据.get(at)?; (*r as i64, 1) }
            _ => return None,
        };
        let base: i64 = match application {
            0x00 => 0,
            0x10 => 头址 as i64 + at as i64,
            0x30 => 头址 as i64,
            _ => return None,
        };
        Some(((v + base) as u64, used))
    }

    /// .eh_frame_hdr 函数表：含地址的函数范围 (start, end)（照 SnowNative function_at）。
    fn eh_frame_函数入口(&self, 目标址: u64, 标签: &str) -> Option<u64> {
        let 基址 = MemoryOps::模块基址(&self.模块片段).ok()?;
        // .eh_frame_hdr 段偏移（readelf 实证，wrapper.node 3.2.36-55173 固定）
        let eh_hdr_addr = 基址.wrapping_add(0x17e20bc);
        let 数据 = MemoryOps::安全读进程(&self.pid, eh_hdr_addr, 0x400000).ok()?; // 4MB 覆盖 FDE 表 (324720*8=2.5MB)
        let mut starts = self.eh_frame_starts(&数据, eh_hdr_addr);
        starts.sort_unstable();
        starts.dedup();
        let 计 = starts.len();
        let 二分 = starts.binary_search(&目标址);
        let _ = std::fs::write("/tmp/imgcap/eh-frame-diag.txt", format!("目标址=0x{:x} FDE数={} 二分={:?} 前3={:?}\n", 目标址, 计, 二分, starts.iter().take(3).collect::<Vec<_>>()));
        if starts.is_empty() { return None; }
        // **函数边界校验（照 SnowNative span_in）**：LEA 必须在 [starts[i], starts[i+1]) 内。
        // eh_frame FDE start 二分后校验，不在则用相邻 FDE 起始（下一个才是 LEA 所在函数）。
        let 入口 = {
            let i = match 二分 {
                Ok(i) => i,
                Err(0) => return None,
                Err(i) => i - 1,
            };
            // 校验 目标址 ∈ [starts[i], starts[i+1])，不在则试 i+1
            let 在i = starts.get(i+1).map_or(true, |&next| 目标址 < next);
            if 在i {
                starts[i]
            } else if let Some(&next) = starts.get(i+1) {
                next
            } else {
                starts[i]
            }
        };
        // **序言对齐（2026-12-11）**：eh_frame FDE 起始可能是前函数尾 JMP（e9 rel32），
        // 真序言在 JMP 后（如 0x359be00=e9跳转，0x359be05=push r13; push r12; push rbx; sub rsp）。
        // 先跳过开头 JMP(e9/eb) 找后续序言，再往前找（兼容中部）。
        {
            let 前4 = unsafe { std::slice::from_raw_parts(入口 as *const u8, 16) };
            { use std::io::Write; let _ = std::fs::OpenOptions::new().create(true).append(true).open(format!("/tmp/imgcap/pralign-{}.txt", 标签)).and_then(|mut f| writeln!(f, "跳过JMP检查 入口=0x{:x} 首字节=0x{:02x}", 入口, 前4[0])); }
            // **入口本身是序言？**（back=0）：endbr64 / push rbp(55) / push r12-r15(41 54-57) / sub rsp
            let 入口是序言 = (前4.len() >= 4 && 前4[0] == 0xf3 && 前4[1] == 0x0f && 前4[2] == 0x1e && 前4[3] == 0xfa)
                || (前4[0] == 0x55)
                || (前4.len() >= 2 && 前4[0] == 0x41 && (0x54..=0x57).contains(&前4[1]))
                || (前4.len() >= 3 && 前4[0] == 0x48 && 前4[1] == 0x81 && 前4[2] == 0xec)
                || (前4.len() >= 3 && 前4[0] == 0x48 && 前4[1] == 0x83 && 前4[2] == 0xec);
            if 入口是序言 {
                let _ = std::fs::write(format!("/tmp/imgcap/pralign-{}.txt", 标签), format!("入口本身序言 保持 0x{:x}", 入口));
                return Some(入口);
            }
            if 前4[0] == 0xe9 || 前4[0] == 0xeb {
                let 跳过 = if 前4[0] == 0xe9 { 5 } else { 2 };
                let 候选 = 入口 + 跳过 as u64;
                let 后 = unsafe { std::slice::from_raw_parts(候选 as *const u8, 16) };
                // 候选是序言？endbr64 / push rbp(55) / push r12-r15(41 54-57) / 多 push + sub rsp
                let 是序言 = (后.len() >= 4 && 后[0] == 0xf3 && 后[1] == 0x0f && 后[2] == 0x1e && 后[3] == 0xfa)
                    || (后[0] == 0x55)
                    || (后.len() >= 2 && 后[0] == 0x41 && (0x54..=0x57).contains(&后[1]))
                    || (后.len() >= 3 && 后[0] == 0x48 && 后[1] == 0x81 && 后[2] == 0xec)
                    || (后.len() >= 3 && 后[0] == 0x48 && 后[1] == 0x83 && 后[2] == 0xec);
                if 是序言 {
                    let _ = std::fs::write(format!("/tmp/imgcap/pralign-{}.txt", 标签), format!("跳过JMP 对齐 0x{:x} -> 0x{:x} (跳过{})", 入口, 候选, 跳过));
                    return Some(候选);
                }
            }
        }
        // 往前最多 32 字节找完整序言（endbr64 / push rbp / 多 push + sub rsp），命中则对齐。
        // 直接读（入口-32 在 wrapper.node .text 段内，安全；绕过 安全读进程 跨段校验失败）
        let 读前: Option<Vec<u8>> = {
            let addr = 入口.saturating_sub(32);
            let mut buf = vec![0u8; 32];
            let mut ok = true;
            if addr > 0x10000 {
                unsafe { std::ptr::copy_nonoverlapping(addr as *const u8, buf.as_mut_ptr(), 32) };
            } else { ok = false; }
            use std::io::Write; let _ = std::fs::OpenOptions::new().create(true).append(true).open(format!("/tmp/imgcap/pralign-{}.txt", 标签)).and_then(|mut f| writeln!(f, "读前诊断 addr=0x{:x} ok={} 入口=0x{:x}", addr, ok, 入口));
            if ok { Some(buf) } else { None }
        };
        if let Some(前) = 读前 {
            use std::io::Write; let _ = std::fs::OpenOptions::new().create(true).append(true).open(format!("/tmp/imgcap/pralign-{}.txt", 标签)).and_then(|mut f| writeln!(f, "读前OK 0x{:x} 前32={:02x?}", 入口, &前[..16.min(前.len())]));
            for back in 1..=32usize {
                let i = 32 - back;
                if i + 5 > 前.len() { continue; }
                let p = &前[i..];
                // endbr64: f3 0f 1e fa
                if p.len() >= 4 && p[0] == 0xf3 && p[1] == 0x0f && p[2] == 0x1e && p[3] == 0xfa {
                    let _ = std::fs::write(&format!("/tmp/imgcap/pralign-{}.txt", 标签), format!("endbr64 对齐 0x{:x} -> 0x{:x} (back={})\n", 入口, 入口 - back as u64, back));
                    return Some(入口 - back as u64);
                }
                // push rbp(55) 或多 push(rbp+r15..rbx)+sub rsp 序言：55 41 57 41 56 41 55 41 54 53 48 81 ec
                if p[0] == 0x55 {
                    // 后续 41 5x(push r12-r15) 或 48 89 e5(mov rbp,rsp) 或 48 83 ec(sub rsp) 或 48 81 ec
                    let n = &p[1..];
                    if (n.len() >= 2 && n[0] == 0x41 && (0x54..=0x57).contains(&n[1]))
                        || (n.len() >= 3 && n[0] == 0x48 && n[1] == 0x89 && n[2] == 0xe5)
                        || (n.len() >= 3 && n[0] == 0x48 && n[1] == 0x83 && n[2] == 0xec)
                        || (n.len() >= 3 && n[0] == 0x48 && n[1] == 0x81 && n[2] == 0xec)
                    {
                        use std::io::Write; let _ = std::fs::OpenOptions::new().create(true).append(true).open(format!("/tmp/imgcap/pralign-{}.txt", 标签)).and_then(|mut f| writeln!(f, "push序言 对齐 0x{:x} -> 0x{:x} (back={})", 入口, 入口 - back as u64, back));
                        return Some(入口 - back as u64);
                    }
                }
            }
        }
        use std::io::Write; let _ = std::fs::OpenOptions::new().create(true).append(true).open(format!("/tmp/imgcap/pralign-{}.txt", 标签)).and_then(|mut f| writeln!(f, "未找到序言 保持 0x{:x}", 入口));
        Some(入口)
    }

    /// 解析 wrapper.node ELF 段表，找 .eh_frame_hdr 的虚拟地址（相对基址）。
    fn eh_frame_hdr_vaddr(&self, 基址: u64) -> Option<u64> {
        // 读 ELF 头（64字节）+ 段表，找名字为 ".eh_frame_hdr" 的段，返回 sh_addr
        let 头 = MemoryOps::安全读进程(&self.pid, 基址, 64).ok()?;
        if 头.len() < 64 || 头[0] != 0x7f || &头[1..4] != b"ELF" || 头[4] != 2 { return None; } // ELF64
        let e_shoff = u64::from_le_bytes(头[40..48].try_into().ok()?) as usize;
        let e_shentsize = u16::from_le_bytes(头[58..60].try_into().ok()?) as usize;
        let e_shnum = u16::from_le_bytes(头[60..62].try_into().ok()?) as usize;
        let e_shstrndx = u16::from_le_bytes(头[62..64].try_into().ok()?) as usize;
        if e_shoff == 0 || e_shentsize < 64 { return None; }
        // 段表
        let 段表 = MemoryOps::安全读进程(&self.pid, 基址.wrapping_add(e_shoff as u64), e_shnum * e_shentsize).ok()?;
        // 段名字符串表（shstrndx）
        let shstr_hdr = &段表[e_shstrndx * e_shentsize..(e_shstrndx + 1) * e_shentsize];
        let shstr_off = u64::from_le_bytes(shstr_hdr[24..32].try_into().ok()?) as usize;
        let shstr_size = u64::from_le_bytes(shstr_hdr[32..40].try_into().ok()?) as usize;
        let shstr = MemoryOps::安全读进程(&self.pid, 基址.wrapping_add(shstr_off as u64), shstr_size).ok()?;
        // 遍历段找 .eh_frame_hdr
        for i in 0..e_shnum {
            let 段 = &段表[i * e_shentsize..(i + 1) * e_shentsize];
            let sh_name = u32::from_le_bytes(段[0..4].try_into().ok()?) as usize;
            let sh_addr = u64::from_le_bytes(段[16..24].try_into().ok()?);
            if sh_name >= shstr.len() { continue; }
            let 名字 = &shstr[sh_name..];
            let 名字 = 名字.iter().position(|&b| b == 0).map(|e| &名字[..e]).unwrap_or(名字);
            if 名字 == b".eh_frame_hdr" {
                return Some(sh_addr);
            }
        }
        None
    }

    /// 扫锚点串 → LEA 引用 → .eh_frame_hdr 函数入口（照 SnowNative resolve）。
    fn 扫锚点反推入口(&self, 变体: &[&str], 基址: u64) -> Result<u64, 定位错误> {
        let 段们 = MemoryOps::读进程内存表(&self.pid).map_err(|e| 定位错误::读失败(e.to_string()))?;
        let 模块段们: Vec<_> = 段们.iter().filter(|s| s.路径.contains(&self.模块片段)).collect();
        // 1. 找锚点串地址（含 rodata，C 字符串边界：找字节串，允许合并字符串尾部命中）
        let mut 锚址: Option<u64> = None;
        for 段 in 模块段们.iter() {
            if 段.止 <= 段.起 { continue; }
            if let Some(址) = self.扫段(段, 变体) { 锚址 = Some(址); break; }
        }
        let 锚址 = 锚址.ok_or_else(|| 定位错误::找不到锚点(变体.first().unwrap_or(&"").to_string()))?;
        // 诊断日志（真机定位失败排查）
        let _ = std::fs::write("/tmp/imgcap/anchor-diag.txt", format!("锚点址=0x{:x}\n", 锚址));
        // 2. 扫 LEA 引用（48 8d/4c 8d，modrm&0xC7==0x05）→ 引用指令地址
        //    扫全部 wrapper.node 段（含 rodata，LEA 可能在任意段），不限可执行段
        let mut 引用址: Option<u64> = None;
        for 段 in 模块段们.iter() {
            if 段.止 <= 段.起 { continue; }
            if let Some(址) = self.扫段找引用址(段, 锚址)? { 引用址 = Some(址); break; }
        }
        let 引用址 = 引用址.ok_or_else(|| 定位错误::找不到锚点("LEA 引用".to_string()))?;
        // 诊断日志
        let _ = std::fs::write("/tmp/imgcap/anchor-diag.txt", format!("锚点址=0x{:x} LEA引用址=0x{:x}\n", 锚址, 引用址));
        // 3. .eh_frame_hdr 函数表定位函数入口（替代 LEA 回溯）
        let 标 = if 变体.first().map(|s| s.contains("Msf") || s.contains("SSO")).unwrap_or(false) { "发包" } else { "收包" };
        {
            let r = self.eh_frame_函数入口(引用址, 标);
            let _ = std::fs::write("/tmp/imgcap/anchor-diag.txt", format!("锚点址=0x{:x} LEA引用址=0x{:x} eh_frame结果={:?}\n", 锚址, 引用址, r));
            // 区分发包/收包诊断（序言对齐验证）
            let 标 = if 变体.first().map(|s| s.contains("Msf") || s.contains("SSO")).unwrap_or(false) { "发包" } else { "收包" };
            let _ = std::fs::write(format!("/tmp/imgcap/anchor-{}.txt", 标),
                format!("{} 锚点=0x{:x} LEA引用=0x{:x} eh_frame入口={:?}\n", 标, 锚址, 引用址, r));
            r.ok_or_else(|| 定位错误::找不到锚点("eh_frame 函数入口".to_string()))
        }
    }

    /// 扫可执行段找引用锚点串的 LEA 指令地址（只找引用址，不回溯）。
    fn 扫段找引用址(&self, 段: &内存段, 锚址: u64) -> Result<Option<u64>, 定位错误> {
        let 块: u64 = 1024 * 1024;
        let mut pos = 段.起;
        let 最大块 = 200u64;
        let mut 扫了 = 0u64;
        while pos < 段.止 && 扫了 < 最大块 {
            扫了 += 1;
            let 这次 = (段.止 - pos).min(块) as usize;
            let 数据 = MemoryOps::安全读进程(&self.pid, pos, 这次).map_err(|e| 定位错误::读失败(e.to_string()))?;
            for i in 0..数据.len().saturating_sub(7) {
                if (数据[i] == 0x48 || 数据[i] == 0x4c) && 数据[i+1] == 0x8d {
                    let modrm = 数据[i+2];
                    if modrm & 0xC7 == 0x05 {
                        let disp = i32::from_le_bytes([数据[i+3], 数据[i+4], 数据[i+5], 数据[i+6]]);
                        let 指令址 = pos + i as u64;
                        let 目标址 = 指令址.wrapping_add(7).wrapping_add(disp as u64);
                        if 目标址 == 锚址 {
                            return Ok(Some(指令址));
                        }
                    }
                }
            }
            pos += (这次 as u64).saturating_sub(16);
        }
        Ok(None)
    }
}

fn sleb128(数据: &[u8], at: usize) -> Option<(i64, usize)> {
    let mut r = 0i64; let mut s = 0; let mut u = 0;
    loop {
        if at + u >= 数据.len() { return None; }
        let b = 数据[at + u];
        r |= ((b & 0x7f) as i64) << s;
        u += 1;
        if b & 0x80 == 0 { break; }
        s += 7;
    }
    if 数据[at + u - 1] & 0x40 != 0 { r |= -1i64 << s; }
    Some((r, u))
}

fn uleb128(数据: &[u8], at: usize) -> Option<(u64, usize)> {
    let mut r = 0u64; let mut s = 0; let mut u = 0;
    loop {
        if at + u >= 数据.len() { return None; }
        let b = 数据[at + u];
        r |= ((b & 0x7f) as u64) << s;
        u += 1;
        if b & 0x80 == 0 { break; }
        s += 7;
    }
    Some((r, u))
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试找串命中() {
        let 数据 = b"xxxx MSFSDK_sendPacket yyyy";
        let pos = 定位器::找串(数据, "MSFSDK_sendPacket").unwrap();
        assert_eq!(pos, 5);
    }

    #[test]
    fn 测试找串未命中() {
        let 数据 = b"nothing here";
        assert!(定位器::找串(数据, "MSFSDK_sendPacket").is_none());
    }

    #[test]
    fn 测试找串空模式() {
        assert!(定位器::找串(b"abc", "").is_none());
    }

    #[test]
    fn 测试锚点表非空() {
        assert!(!发包锚点.is_empty());
        assert!(!收包锚点.is_empty());
        assert!(发包锚点.contains(&"MSFSDK_sendPacket"));
    }

    #[test]
    fn 测试定位器建() {
        let l = 定位器::new("wrapper.node");
        assert_eq!(l.模块片段, "wrapper.node");
    }

    /// 真机定位回归（#[ignore]，真机 QQ 在跑时单独跑）：
    /// cargo test 真机定位 -- --ignored --nocapture
    fn _找QQ进程() -> Option<i32> {
        // 扫 /proc 找 cmdline 含 /usr/bin/qq 且 maps 含 wrapper.node 的
        for ent in std::fs::read_dir("/proc").ok()? {
            let ent = ent.ok()?;
            let name = ent.file_name().to_string_lossy().to_string();
            if let Ok(pid) = name.parse::<i32>() {
                let cmd = std::fs::read_to_string(format!("/proc/{}/cmdline", pid)).unwrap_or_default();
                let maps = std::fs::read_to_string(format!("/proc/{}/maps", pid)).unwrap_or_default();
                if cmd.contains("qq") && maps.contains("wrapper.node") && cmd.contains("/usr/bin/qq") {
                    return Some(pid);
                }
            }
        }
        None
    }

    /// 焊底线：ELF 扫锚点反推入口 - 真机离线验证（读 wrapper.node 镜像）
    #[test]
    fn 测试扫锚点反推入口存在() {
        // 该函数在真机 QQ 进程内才能跑通（读 /proc/self/maps），离线只验签名/不 panic
        let l = 定位器::new("nonexistent_module_xyz");
        // 模块不存在应报错不 panic
        assert!(l.找钩子目标().is_err());
    }

    /// 焊底线：锚点变体表非空且含 C g_rules 关键变体
    #[test]
    fn 测试锚点变体含关键项() {
        // 这些常量是内部实现细节，通过找钩子目标路径间接验证；此处只验公开锚点常量
        assert!(发包锚点.contains(&"msf.SendMsfRequest") || 发包锚点.contains(&"MSFSendRequest"));
    }

    #[test]
    #[ignore]
    fn 真机定位发包入口() {
        // 找真机 QQ 主进程（有 wrapper.node 的）
        let pid = _找QQ进程().expect("该有真机 QQ 进程");
        println!("QQ 进程 pid={}", pid);
        let l = 定位器::指定进程("wrapper.node", pid);
        let 锚 = l.找锚点(&["SendSSORequestInternal"]).expect("该找到发包锚点串");
        let fn入口 = l.找函数入口(锚).expect("该推出函数入口");
        println!("SendSSORequestInternal 锚点串 @ {:#x}", 锚);
        println!("函数入口 @ {:#x}", fn入口);
        // 函数入口在代码段内、且不是 0
        assert!(fn入口 != 0);
    }



}
