//! 内存操作 - 自研 Rust 载荷（同进程，替代 挂钩.c 的 安全读/裸写）
//!
//! 载荷是 LD_PRELOAD 挂进 QQ 进程的（跟 QQ 同进程），所以读写 QQ 内存是
//! **本进程内直接操作**，不是跨进程 process_vm_*。
//!
//! 批次2 提供：
//!   · 定位模块基址（读 /proc/self/maps 找 wrapper.node / libqqhook 等）
//!   · 安全读（先验地址再读，不崩）
//!   · 裸写（改页保护 → 写 → 改回）
//!   · mprotect 改页保护（挂钩要改代码页可写）

use std::fs;
use thiserror::Error;

#[derive(Debug, Error)]
pub enum MemoryError {
    #[error("读失败: {0}")]
    读失败(String),
    #[error("写失败: {0}")]
    写失败(String),
    #[error("找不到模块: {0}")]
    找不到模块(String),
    #[error("地址无效")]
    地址无效,
}

/// /proc/self/maps 里的一个内存映射段
#[derive(Debug, Clone)]
pub struct 内存段 {
    pub 起: u64,
    pub 止: u64,
    pub 权限: String,
    pub 路径: String,
}

impl 内存段 {
    pub fn 含(&self, addr: u64) -> bool {
        addr >= self.起 && addr < self.止
    }
}

/// 同进程内存操作
pub struct MemoryOps;

impl MemoryOps {
    /// 解析 /proc/self/maps（自己进程 —— 载荷真跑时 self 就是 QQ）
    pub fn 读内存表() -> Result<Vec<内存段>, MemoryError> {
        Self::读进程内存表("self")
    }

    /// 解析指定进程的 maps（pid 数字，或 "self"）—— 离线测试读 QQ 进程用
    pub fn 读进程内存表(pid: &str) -> Result<Vec<内存段>, MemoryError> {
        let 内容 = fs::read_to_string(format!("/proc/{}/maps", pid)).map_err(|e| MemoryError::读失败(e.to_string()))?;
        let mut 段们 = Vec::new();
        for 行 in 内容.lines() {
            // 形如：7f...-7f... r-xp 00000000 00:00 0  /path/to/wrapper.node
            let 两段: Vec<&str> = 行.split_whitespace().collect();
            if 两段.len() < 2 {
                continue;
            }
            let 地址: Vec<&str> = 两段[0].split('-').collect();
            if 地址.len() != 2 {
                continue;
            }
            let 起 = u64::from_str_radix(地址[0], 16).unwrap_or(0);
            let 止 = u64::from_str_radix(地址[1], 16).unwrap_or(0);
            let 权限 = 两段[1].to_string();
            let 路径 = 两段.get(5).map(|s| s.to_string()).unwrap_or_default();
            段们.push(内存段 { 起, 止, 权限, 路径 });
        }
        Ok(段们)
    }

    /// 找模块基址（按路径片段，如 "wrapper.node" / "libqqhook.so"）
    /// 返回该模块所有段里最低的可执行段起始（即模块加载基址）
    pub fn 模块基址(片段: &str) -> Result<u64, MemoryError> {
        let 段们 = Self::读内存表()?;
        let mut 候选: Vec<u64> = 段们
            .iter()
            .filter(|s| s.路径.contains(片段))
            .map(|s| s.起)
            .collect();
        if 候选.is_empty() {
            return Err(MemoryError::找不到模块(片段.to_string()));
        }
        候选.sort_unstable();
        Ok(候选[0])
    }

    /// 找模块的可执行段（自己进程）
    pub fn 模块代码段(片段: &str) -> Result<内存段, MemoryError> {
        Self::模块代码段进程("self", 片段)
    }
    pub fn 模块代码段进程(pid: &str, 片段: &str) -> Result<内存段, MemoryError> {
        let 段们 = Self::读进程内存表(pid)?;
        段们
            .into_iter()
            .filter(|s| s.路径.contains(片段) && s.权限.contains('x'))
            .min_by_key(|s| s.起)
            .ok_or_else(|| MemoryError::找不到模块(format!("{}(可执行段)", 片段)))
    }

    /// 安全读（自己进程，直接指针）：先确认地址在有效映射里，再读。不崩。
    pub fn 安全读(addr: u64, len: usize) -> Result<Vec<u8>, MemoryError> {
        Self::安全读进程("self", addr, len)
    }

    /// 安全读指定进程（pid 或 "self"）—— 离线测试读 QQ 进程用 /proc/<pid>/mem
    pub fn 安全读进程(pid: &str, addr: u64, len: usize) -> Result<Vec<u8>, MemoryError> {
        if addr == 0 || len == 0 {
            return Err(MemoryError::地址无效);
        }
        if pid == "self" {
            let 段们 = Self::读内存表()?;
            if !段们.iter().any(|s| s.含(addr) && s.含(addr + len as u64 - 1)) {
                return Err(MemoryError::地址无效);
            }
            let mut buf = vec![0u8; len];
            unsafe { std::ptr::copy_nonoverlapping(addr as *const u8, buf.as_mut_ptr(), len); }
            return Ok(buf);
        }
        // 跨进程读（测试用）：/proc/<pid>/mem
        use std::io::{Read, Seek, SeekFrom};
        let 段们 = Self::读进程内存表(pid)?;
        if !段们.iter().any(|s| s.含(addr) && s.含(addr + len as u64 - 1)) {
            return Err(MemoryError::地址无效);
        }
        let mut f = fs::File::open(format!("/proc/{}/mem", pid)).map_err(|e| MemoryError::读失败(e.to_string()))?;
        f.seek(SeekFrom::Start(addr)).map_err(|e| MemoryError::读失败(e.to_string()))?;
        let mut buf = vec![0u8; len];
        f.read_exact(&mut buf).map_err(|e| MemoryError::读失败(e.to_string()))?;
        Ok(buf)
    }

    /// 读 libc++ `std::string`（照 C 载荷 `读stdstring` 逆出的布局）。
    ///
    /// libc++ string 布局（24 字节）：
    ///   首字节 `& 0x1` = `__is_long_`：
    ///     =1（长串）：`+0x8` = 长度，`+0x10` = 数据指针 → 读指针内容
    ///     =0（短串 SSO）：`首字节 >> 1` = 长度，数据从 `+0x1` 内联
    /// 返回解出的字符串（失败返回空串）。
    pub fn 读stdstring(addr: u64) -> String {
        let 对象 = match Self::安全读(addr, 0x18) {
            Ok(b) => b,
            Err(_) => return String::new(),
        };
        let 首 = 对象[0];
        if 首 & 0x1 != 0 {
            // 长串：+0x8=长度，+0x10=数据指针
            let 长 = u64::from_le_bytes(对象[0x08..0x10].try_into().unwrap_or([0; 8]));
            let 指针 = u64::from_le_bytes(对象[0x10..0x18].try_into().unwrap_or([0; 8]));
            if 长 == 0 || 长 > 0x10000 || 指针 == 0 {
                return String::new();
            }
            return match Self::安全读(指针, 长 as usize) {
                Ok(b) => String::from_utf8_lossy(&b).to_string(),
                Err(_) => String::new(),
            };
        }
        // 短串 SSO：首字节 >> 1 = 长度，数据从 +0x1 内联
        let 长 = (首 >> 1) as usize;
        if 长 == 0 || 长 > 0x16 {
            return String::new();
        }
        let 起 = 1;
        let 止 = (起 + 长).min(对象.len());
        if 起 >= 止 {
            return String::new();
        }
        String::from_utf8_lossy(&对象[起..止]).to_string()
    }

    pub fn 裸写(addr: u64, data: &[u8]) -> Result<(), MemoryError> {
        if addr == 0 || data.is_empty() {
            return Err(MemoryError::地址无效);
        }
        let 页 = Self::页对齐(addr);
        let 页长 = Self::页大小();
        // 改 RWX（保险起见含执行，代码页挂钩要）
        Self::改保护(页, 页长, libc::PROT_READ | libc::PROT_WRITE | libc::PROT_EXEC)?;
        unsafe {
            std::ptr::copy_nonoverlapping(data.as_ptr(), addr as *mut u8, data.len());
        }
        // 改回 RX（代码页）
        let _ = Self::改保护(页, 页长, libc::PROT_READ | libc::PROT_EXEC);
        Ok(())
    }

    /// 改页保护
    pub fn 改保护(addr: u64, len: usize, prot: i32) -> Result<(), MemoryError> {
        let r = unsafe { libc::mprotect(addr as *mut libc::c_void, len, prot) };
        if r != 0 {
            return Err(MemoryError::写失败(format!("mprotect 失败 errno={}", std::io::Error::last_os_error())));
        }
        Ok(())
    }

    /// 页大小
    pub fn 页大小() -> usize {
        unsafe { libc::sysconf(libc::_SC_PAGESIZE) as usize }
    }

    /// 页对齐（向下取整）
    pub fn 页对齐(addr: u64) -> u64 {
        let 页 = Self::页大小() as u64;
        addr & !(页 - 1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试读内存表() {
        let 段们 = MemoryOps::读内存表().unwrap();
        assert!(!段们.is_empty(), "至少能读到自己的映射");
    }

    #[test]
    fn 测试定位自己() {
        // 自己（libqq_payload 或测试二进制）应该在 maps 里
        let 段们 = MemoryOps::读内存表().unwrap();
        assert!(段们.iter().any(|s| s.权限.contains('x')), "有可执行段");
    }

    #[test]
    fn 测试安全读自己代码() {
        // 读自己 _start 附近的字节，不该崩
        let 段 = MemoryOps::读内存表()
            .unwrap()
            .into_iter()
            .find(|s| s.权限.contains('x'))
            .unwrap();
        let 字节 = MemoryOps::安全读(段.起, 16).unwrap();
        assert_eq!(字节.len(), 16);
    }

    #[test]
    fn 测试安全读无效地址() {
        // 0 地址该被拒
        assert!(MemoryOps::安全读(0, 8).is_err());
        // 非映射地址该被拒
        assert!(MemoryOps::安全读(0x1, 8).is_err());
    }

    #[test]
    fn 测试页对齐() {
        let 页 = MemoryOps::页大小() as u64;
        assert_eq!(MemoryOps::页对齐(页 + 100), 页);
        assert_eq!(MemoryOps::页对齐(页 * 3), 页 * 3);
    }
}
