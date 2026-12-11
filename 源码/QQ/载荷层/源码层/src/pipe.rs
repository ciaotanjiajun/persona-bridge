//! 进程间通信 - 自研 Rust 载荷（替代 管道.c）
//!
//! 通过 unix socket 与协议端通信，说 QHP1 线格式（跟协议端 frame_session.rs 逐字节一致）：
//!   帧 = 40 字节头 + cmd + msg + body（全小端）
//!
//! 双通道：
//!   {运行时}/mojo.{pid}.control.sock —— 控制（客户端发 sendRequest → 转 QQ 发包）
//!   {运行时}/mojo.{pid}.recv.sock    —— 接收（QQ 收到推送 → 转 recvPacket 帧给客户端）
//!
//! 批次1（管道通信）：只做帧编解码 + socket 监听/接受/读写 + on_packet 分发骨架。
//! 不碰内存/钩子（那些是批次2/3）。

use std::io::{Read, Write};
use std::os::unix::io::{FromRawFd, RawFd};

/// QHP1 帧魔数（跟协议端 frame_session.rs 的 MAGIC 一致）
pub const MAGIC: u32 = 0x31504851;

/// 帧头长度（字节）
pub const 帧头长: usize = 40;

/// 帧操作码（跟协议端对齐）
pub mod op {
    // 逆向 libqqhook.so client_main + 协议端 hook.rs 确认：**op=2 才是发请求**（入 job 队列 → 真发）。
    // pipe.rs 地图早先写 op=1 有误。op=1 保留兼容（有的客户端也发 1）。
    pub const 发请求: u16 = 2; // sendRequest：客户端 → 载荷 → QQ（协议端实际发 2）
    pub const 发请求旧: u16 = 1; // sendRequest 旧值（兼容）
    pub const 发确认: u16 = 2; // sendAck：载荷确认收到
    pub const 发应答: u16 = 3; // sendReply：QQ 服务器应答 → 客户端
    pub const 收包: u16 = 6; // recvPacket：QQ 推送 → 客户端
    pub const 登录态: u16 = 7; // loginState：登录态变化
    pub const 回执: u16 = 21; // receipt：发送回执
}

/// QHP1 帧头（40 字节，全小端）
#[derive(Debug, Clone, Copy)]
pub struct 帧头 {
    pub magic: u32,
    pub version: u16,
    pub op: u16,
    pub request_id: u32,
    pub status: i32,
    pub flags: u32,
    pub cmd_len: u32,
    pub msg_len: u32,
    pub body_len: u32,
    pub value0: u64,
}

/// QHP1 帧
#[derive(Debug, Clone)]
pub struct 帧 {
    pub 头: 帧头,
    pub cmd: Vec<u8>,
    pub msg: Vec<u8>,
    pub body: Vec<u8>,
}

impl 帧头 {
    pub fn new(op: u16, request_id: u32) -> Self {
        Self {
            magic: MAGIC,
            version: 1,
            op,
            request_id,
            status: 0,
            flags: 0,
            cmd_len: 0,
            msg_len: 0,
            body_len: 0,
            value0: 0,
        }
    }
}

impl 帧 {
    pub fn new(op: u16, request_id: u32) -> Self {
        Self {
            头: 帧头::new(op, request_id),
            cmd: Vec::new(),
            msg: Vec::new(),
            body: Vec::new(),
        }
    }

    /// 编码为二进制（跟协议端 编码 逐字节一致）
    pub fn 编码(&self) -> Vec<u8> {
        let mut r = Vec::with_capacity(帧头长 + self.cmd.len() + self.msg.len() + self.body.len());
        r.extend_from_slice(&self.头.magic.to_le_bytes());
        r.extend_from_slice(&self.头.version.to_le_bytes());
        r.extend_from_slice(&self.头.op.to_le_bytes());
        r.extend_from_slice(&self.头.request_id.to_le_bytes());
        r.extend_from_slice(&self.头.status.to_le_bytes());
        r.extend_from_slice(&self.头.flags.to_le_bytes());
        r.extend_from_slice(&self.头.cmd_len.to_le_bytes());
        r.extend_from_slice(&self.头.msg_len.to_le_bytes());
        r.extend_from_slice(&self.头.body_len.to_le_bytes());
        r.extend_from_slice(&self.头.value0.to_le_bytes());
        r.extend_from_slice(&self.cmd);
        r.extend_from_slice(&self.msg);
        r.extend_from_slice(&self.body);
        r
    }

    /// 从二进制解码（跟协议端 解码 逐字节一致）
    pub fn 解码(data: &[u8]) -> Result<Self, String> {
        if data.len() < 帧头长 {
            return Err("数据不足".to_string());
        }
        let magic = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
        if magic != MAGIC {
            return Err("无效的 magic".to_string());
        }
        let 头 = 帧头 {
            magic,
            version: u16::from_le_bytes([data[4], data[5]]),
            op: u16::from_le_bytes([data[6], data[7]]),
            request_id: u32::from_le_bytes([data[8], data[9], data[10], data[11]]),
            status: i32::from_le_bytes([data[12], data[13], data[14], data[15]]),
            flags: u32::from_le_bytes([data[16], data[17], data[18], data[19]]),
            cmd_len: u32::from_le_bytes([data[20], data[21], data[22], data[23]]),
            msg_len: u32::from_le_bytes([data[24], data[25], data[26], data[27]]),
            body_len: u32::from_le_bytes([data[28], data[29], data[30], data[31]]),
            value0: u64::from_le_bytes([
                data[32], data[33], data[34], data[35], data[36], data[37], data[38], data[39],
            ]),
        };
        let (c, m, b) = (头.cmd_len as usize, 头.msg_len as usize, 头.body_len as usize);
        if data.len() < 帧头长 + c + m + b {
            return Err("数据不足".to_string());
        }
        Ok(Self {
            头,
            cmd: data[帧头长..帧头长 + c].to_vec(),
            msg: data[帧头长 + c..帧头长 + c + m].to_vec(),
            body: data[帧头长 + c + m..帧头长 + c + m + b].to_vec(),
        })
    }

    /// 命令名
    pub fn 命令名(&self) -> String {
        String::from_utf8_lossy(&self.cmd).to_string()
    }

    /// 设命令（同步 cmd_len）
    pub fn 设命令(&mut self, cmd: &str) {
        self.cmd = cmd.as_bytes().to_vec();
        self.头.cmd_len = self.cmd.len() as u32;
    }

    /// 设正文（同步 body_len）
    pub fn 设正文(&mut self, body: &[u8]) {
        self.body = body.to_vec();
        self.头.body_len = self.body.len() as u32;
    }
}

/// 载荷管道（替代 管道.c 的 qh_通道/qh_conn_* 系）
///
/// 管 fd 收发原始字节；帧编解码在 帧 层。批次1 只做 fd 通道 + 帧收发，
/// 监听/接受由上层（批次2 的 start_service）调。
pub struct Pipe {
    fd: RawFd,
}

impl Pipe {
    pub fn new(fd: RawFd) -> Self {
        Self { fd }
    }

    /// 发原始字节
    pub fn send(&mut self, data: &[u8]) -> std::io::Result<usize> {
        // 用 libc send + MSG_NOSIGNAL：对端（协议端）断开后 write 触发 SIGPIPE 会把 QQ 整个崩掉
        // （2026-12-11 真机崩溃根因：signal 13 SIGPIPE，栈是 载荷层 write → SIGPIPE）。
        // MSG_NOSIGNAL 让 write 失败返回 EPIPE 而不是发 SIGPIPE，钩子线程吞掉即可。
        if self.fd < 0 {
            return Err(std::io::Error::from_raw_os_error(libc::EBADF));
        }
        let n = unsafe {
            libc::send(self.fd, data.as_ptr() as *const libc::c_void, data.len(), libc::MSG_NOSIGNAL)
        };
        if n < 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(n as usize)
    }

    /// 收原始字节
    pub fn recv(&mut self, buf: &mut [u8]) -> std::io::Result<usize> {
        let mut f = unsafe { std::fs::File::from_raw_fd(self.fd) };
        let n = f.read(buf);
        std::mem::forget(f);
        n
    }

    /// 发一帧
    pub fn 发帧(&mut self, 帧: &帧) -> std::io::Result<usize> {
        self.send(&帧.编码())
    }

    /// 读满 n 字节（帧头定长，得读满）
    fn 读满(&mut self, buf: &mut [u8]) -> std::io::Result<()> {
        let mut 已读 = 0;
        while 已读 < buf.len() {
            match self.recv(&mut buf[已读..]) {
                Ok(0) => {
                    return Err(std::io::Error::new(
                        std::io::ErrorKind::UnexpectedEof,
                        "连接已关闭",
                    ))
                }
                Ok(n) => 已读 += n,
                Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
                Err(e) => return Err(e),
            }
        }
        Ok(())
    }

    /// 收一帧（先读 40 字节头，再按长读 cmd/msg/body）
    pub fn 收帧(&mut self) -> Result<帧, String> {
        let 头字节 = {
            let mut h = [0u8; 帧头长];
            self.读满(&mut h).map_err(|e| format!("读帧头失败: {}", e))?;
            h
        };
        let magic = u32::from_le_bytes([头字节[0], 头字节[1], 头字节[2], 头字节[3]]);
        if magic != MAGIC {
            return Err("无效的 magic".to_string());
        }
        let cmd_len = u32::from_le_bytes([头字节[20], 头字节[21], 头字节[22], 头字节[23]]) as usize;
        let msg_len = u32::from_le_bytes([头字节[24], 头字节[25], 头字节[26], 头字节[27]]) as usize;
        let body_len = u32::from_le_bytes([头字节[28], 头字节[29], 头字节[30], 头字节[31]]) as usize;
        let 体长 = cmd_len + msg_len + body_len;
        let mut 体 = vec![0u8; 体长];
        self.读满(&mut 体).map_err(|e| format!("读帧体失败: {}", e))?;
        let mut 全 = Vec::with_capacity(帧头长 + 体长);
        全.extend_from_slice(&头字节);
        全.extend_from_slice(&体);
        帧::解码(&全)
    }

    pub fn close(&mut self) {
        unsafe { libc::close(self.fd) };
        self.fd = -1;
    }
}

impl Drop for Pipe {
    fn drop(&mut self) {
        if self.fd >= 0 {
            self.close();
        }
    }
}


// ============ on_packet 分发 + socket 服务（批次3） ============

/// on_packet：收到客户端帧后按 op 分发（照源码地图「五、op 处理」）。
///
/// 处理 **发请求 op=2**（协议端实际发 2）+ op=1（兼容旧）：把 cmd+body 交给 `调发包` 真发到 QQ。
/// 其他 op（发应答/收包/登录态）暂不处理（收包/应答属收包钩子）。
///
/// 返回 true = 已处理（继续读下一帧）；false = 要断开。
pub fn on_packet(帧: &帧, 回写: &mut Pipe) -> bool {
    match 帧.头.op {
        // op=2 是协议端的发请求（逆向 client_main 确认）；op=1 兼容旧值
        2 | 1 => {
            // cmd = 服务名（如 "OidbSvcTrpcTcp.0xfd4_1"），body = protobuf 包体。
            // 真发包走 真发包（5 参 ABI 照 SnowNative send）。
            let cmd = 帧.命令名();
            let cmd = String::from_utf8_lossy(cmd.as_bytes()).to_string();
            let ok = unsafe {
                crate::hook::真发包(0, &cmd, &帧.body)
            };
            // 回发确认 op=3（status=0 真发成功 / -1 没发出去）
            let mut 确认 = 帧::new(op::发应答, 帧.头.request_id);
            确认.头.status = if ok { 0 } else { -1 };
            确认.设命令(&cmd);
            let _ = 回写.发帧(&确认);
            true
        }
        op::发确认 => {
            // 客户端的确认，忽略
            true
        }
        _ => {
            // 其他 op（收包/应答/登录态）暂不处理
            true
        }
    }
}

/// unix socket 服务循环骨架：接受一个 control 连接，循环 on_packet。
///
/// **批次3 骨架**：只处理 control（发请求）。recv 通道（收包/应答推送）属收包钩子，未做。
/// 真机绑定 `{runtime}/mojo.{pid}.control.sock`，QHP1 帧逐字节跟协议端一致。
///
/// 用 libc socket/bind/listen/accept（管道层是 no_std 味的裸 fd，不用 std UnixListener）。
pub struct 服务 {
    listen_fd: RawFd,
    运行时目录: String,
}

impl 服务 {
    /// 绑定 control.sock 并监听
    pub fn 起(运行时目录: &str) -> Result<Self, String> {
        let 路 = format!("{}/mojo.{}.control.sock", 运行时目录, unsafe { libc::getpid() });
        let _ = std::fs::remove_file(&路); // 清旧 socket
        let fd = unsafe { libc::socket(libc::AF_UNIX, libc::SOCK_STREAM, 0) };
        if fd < 0 {
            return Err("socket 建失败".into());
        }
        let mut addr: libc::sockaddr_un = unsafe { std::mem::zeroed() };
        addr.sun_family = libc::AF_UNIX as libc::sa_family_t;
        let bytes = 路.as_bytes();
        if bytes.len() >= addr.sun_path.len() {
            unsafe { libc::close(fd) };
            return Err("socket 路径过长".into());
        }
        for (i, b) in bytes.iter().enumerate() {
            addr.sun_path[i] = *b as libc::c_char;
        }
        let r = unsafe {
            libc::bind(fd, &addr as *const _ as *const libc::sockaddr, std::mem::size_of::<libc::sockaddr_un>() as u32)
        };
        if r != 0 {
            unsafe { libc::close(fd) };
            return Err("bind 失败".into());
        }
        if unsafe { libc::listen(fd, 4) } != 0 {
            unsafe { libc::close(fd) };
            return Err("listen 失败".into());
        }
        Ok(Self { listen_fd: fd, 运行时目录: 运行时目录.to_string() })
    }

    /// 接受一个连接，返回 Pipe（阻塞）
    pub fn 接受(&self) -> Result<Pipe, String> {
        let fd = unsafe { libc::accept(self.listen_fd, std::ptr::null_mut(), std::ptr::null_mut()) };
        if fd < 0 {
            return Err("accept 失败".into());
        }
        Ok(Pipe::new(fd))
    }

    /// 运行时目录
    pub fn 目录(&self) -> &str {
        &self.运行时目录
    }
}

impl Drop for 服务 {
    fn drop(&mut self) {
        unsafe { libc::close(self.listen_fd) };
    }
}

// ============ recv 推送通道（收包钩子 → 协议端，批次3 收包侧） ============
//
// 约定：发包走 control.sock，收包/应答走 recv.sock。协议端连 recv.sock 读 op::收包 帧。
// 自研载荷：服务线程 bind/listen recv.sock → accept 协议端连接 → 存全局 → 收包钩子推帧。
//
// 收包钩子在 QQ 钩子线程里跑，不能阻塞；用全局 Pipe（Mutex<Option<Pipe>>）写帧。

/// 全局 recv 推送连接（协议端连上来后 accept 存这里，收包钩子往里写）
static recv连接: std::sync::Mutex<Option<Pipe>> = std::sync::Mutex::new(None);

/// 绑定并监听 recv.sock，返回 listen fd（服务线程 accept 用）
pub fn 绑recv(运行时目录: &str) -> Result<RawFd, String> {
    let 路 = format!("{}/mojo.{}.recv.sock", 运行时目录, unsafe { libc::getpid() });
    let _ = std::fs::remove_file(&路); // 清旧 socket
    let fd = unsafe { libc::socket(libc::AF_UNIX, libc::SOCK_STREAM, 0) };
    if fd < 0 {
        return Err("recv socket 建失败".into());
    }
    let mut addr: libc::sockaddr_un = unsafe { std::mem::zeroed() };
    addr.sun_family = libc::AF_UNIX as libc::sa_family_t;
    let bytes = 路.as_bytes();
    if bytes.len() >= addr.sun_path.len() {
        unsafe { libc::close(fd) };
        return Err("recv socket 路径过长".into());
    }
    for (i, b) in bytes.iter().enumerate() {
        addr.sun_path[i] = *b as libc::c_char;
    }
    let r = unsafe {
        libc::bind(fd, &addr as *const _ as *const libc::sockaddr, std::mem::size_of::<libc::sockaddr_un>() as u32)
    };
    if r != 0 {
        unsafe { libc::close(fd) };
        return Err("recv bind 失败".into());
    }
    if unsafe { libc::listen(fd, 4) } != 0 {
        unsafe { libc::close(fd) };
        return Err("recv listen 失败".into());
    }
    Ok(fd)
}

/// accept 协议端的 recv 连接，存全局（服务线程调，阻塞 accept）
pub fn 接recv连接(listen_fd: RawFd) -> Result<(), String> {
    let fd = unsafe { libc::accept(listen_fd, std::ptr::null_mut(), std::ptr::null_mut()) };
    if fd < 0 {
        return Err("recv accept 失败".into());
    }
    if let Ok(mut g) = recv连接.lock() {
        *g = Some(Pipe::new(fd));
    }
    Ok(())
}

/// 推一帧收包给协议端（收包钩子调）。cmd=命令名（如 MsgPush），body=包体。
/// 没有 recv 连接时静默丢弃（不崩）。
pub fn 推收包(cmd: &str, body: &[u8]) {
    推收包带序(cmd, body, 0);
}

/// 推一帧收包（带包序号 seq，填进帧 request_id）。
pub fn 推收包带序(cmd: &str, body: &[u8], seq: u32) {
    if let Ok(mut g) = recv连接.lock() {
        if let Some(p) = g.as_mut() {
            let mut f = 帧::new(op::收包, seq);
            f.设命令(cmd);
            f.设正文(body);
            let _ = p.发帧(&f);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试op处理发请求不崩() {
        // op=1 发请求，on_packet 不该崩（发包地址=0 时不真发，只回确认）
        let mut f = 帧::new(op::发请求, 42);
        f.设命令("OidbSvcTrpcTcp.0xfe5_2");
        f.设正文(b"\x08\x01");
        // 用 socketpair 造个回写管道
        let mut sv = [0 as i32; 2];
        let r = unsafe { libc::socketpair(libc::AF_UNIX, libc::SOCK_STREAM, 0, sv.as_mut_ptr()) };
        assert_eq!(r, 0);
        let mut w = Pipe::new(sv[0]);
        // 发包地址=0 → 调发包 返回 false，但 on_packet 应仍回发确认、不崩
        let cont = on_packet(&f, &mut w);
        assert!(cont);
        // 读回应答 op=3（on_packet 回 发应答）
        let mut reader = Pipe::new(sv[1]);
        let 确认 = reader.收帧().expect("应收到回执帧");
        assert_eq!(确认.头.op, op::发应答);
        assert_eq!(确认.头.request_id, 42);
        w.close(); reader.close();
    }

    use super::*;

    #[test]
    fn 测试帧编解码回环() {
        let mut f = 帧::new(op::发请求, 123);
        f.设命令("MessageSvc.PbSendMsg");
        f.设正文(&[0x01, 0x02, 0x03]);
        let bytes = f.编码();
        assert_eq!(bytes.len(), 帧头长 + "MessageSvc.PbSendMsg".len() + 3);
        let g = 帧::解码(&bytes).unwrap();
        assert_eq!(g.头.magic, MAGIC);
        assert_eq!(g.头.op, op::发请求);
        assert_eq!(g.头.request_id, 123);
        assert_eq!(g.命令名(), "MessageSvc.PbSendMsg");
        assert_eq!(g.body, vec![0x01, 0x02, 0x03]);
    }

    #[test]
    fn 测试帧头魔数() {
        let f = 帧::new(op::收包, 1);
        let b = f.编码();
        assert_eq!(u32::from_le_bytes([b[0], b[1], b[2], b[3]]), MAGIC);
    }

    #[test]
    fn 测试解码坏魔数() {
        let mut b = 帧::new(op::发请求, 1).编码();
        b[0] = 0xFF;
        assert!(帧::解码(&b).is_err());
    }

    #[test]
    fn 测试pipe创建() {
        let mut pipe = Pipe::new(-1);
        assert_eq!(pipe.fd, -1);
        pipe.close();
    }
}
