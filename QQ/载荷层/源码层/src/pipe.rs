//! 进程间通信 - Rust 实现
//! 替代 管道.c
//!
//! 通过 unix socket 与协议端通信，帧格式：40字节头 + cmd + body

use std::io::{Read, Write};

pub struct Pipe {
    fd: i32,
}

impl Pipe {
    pub fn new(fd: i32) -> Self {
        Self { fd }
    }
    
    pub fn send(&self, data: &[u8]) -> std::io::Result<usize> {
        use std::os::unix::io::FromRawFd;
        let mut f = unsafe { std::fs::File::from_raw_fd(self.fd) };
        let n = f.write_all(data).map(|_| data.len());
        std::mem::forget(f);
        n
    }
    
    pub fn recv(&self, buf: &mut [u8]) -> std::io::Result<usize> {
        use std::os::unix::io::FromRawFd;
        let mut f = unsafe { std::fs::File::from_raw_fd(self.fd) };
        let n = f.read(buf);
        std::mem::forget(f);
        n
    }

    pub fn close(&self) {
        unsafe { libc::close(self.fd) };
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试pipe创建() {
        let pipe = Pipe::new(-1);
        assert_eq!(pipe.fd, -1);
    }
}
