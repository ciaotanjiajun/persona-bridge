//! 内存操作 - Rust 实现

use libc::{process_vm_readv, process_vm_writev, iovec};
use thiserror::Error;

#[derive(Debug, Error)]
pub enum MemoryError {
    #[error("read failed")]
    ReadFailed,
    #[error("write failed")]
    WriteFailed,
}

pub struct MemoryOps {
    pid: i32,
}

impl MemoryOps {
    pub fn new(pid: i32) -> Self {
        Self { pid }
    }
    
    pub fn read(&self, addr: u64, size: usize) -> Result<Vec<u8>, MemoryError> {
        let mut buf = vec![0u8; size];
        let local = iovec {
            iov_base: buf.as_mut_ptr() as *mut _,
            iov_len: size,
        };
        let remote = iovec {
            iov_base: addr as *mut _,
            iov_len: size,
        };
        
        let ret = unsafe {
            process_vm_readv(self.pid, &local, 1, &remote, 1, 0)
        };
        
        if ret == size as isize {
            Ok(buf)
        } else {
            Err(MemoryError::ReadFailed)
        }
    }
    
    pub fn write(&self, addr: u64, data: &[u8]) -> Result<(), MemoryError> {
        let local = iovec {
            iov_base: data.as_ptr() as *mut _,
            iov_len: data.len(),
        };
        let remote = iovec {
            iov_base: addr as *mut _,
            iov_len: data.len(),
        };
        
        let ret = unsafe {
            process_vm_writev(self.pid, &local, 1, &remote, 1, 0)
        };
        
        if ret == data.len() as isize {
            Ok(())
        } else {
            Err(MemoryError::WriteFailed)
        }
    }
}
