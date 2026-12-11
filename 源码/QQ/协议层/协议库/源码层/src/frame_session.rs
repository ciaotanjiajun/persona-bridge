//! 帧会话层 - 40字节帧编解码
//! 替代 协议端.py 的帧会话部分

use tokio::net::UnixStream;
use tokio::io::{AsyncReadExt, AsyncWriteExt};

/// QHP1 帧协议
pub const MAGIC: u32 = 0x31504851;

/// 帧头
#[derive(Debug, Clone)]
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

/// 帧
#[derive(Debug, Clone)]
pub struct 帧 {
    pub 头: 帧头,
    pub cmd: Vec<u8>,
    pub msg: Vec<u8>,
    pub body: Vec<u8>,
}

impl 帧 {
    pub fn new(op: u16, request_id: u32) -> Self {
        Self {
            头: 帧头 {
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
            },
            cmd: Vec::new(),
            msg: Vec::new(),
            body: Vec::new(),
        }
    }

    /// 编码为二进制
    pub fn 编码(&self) -> Vec<u8> {
        let mut r = Vec::new();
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

    /// 从二进制解码
    pub fn 解码(data: &[u8]) -> Result<Self, String> {
        if data.len() < 40 {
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
            value0: u64::from_le_bytes([data[32], data[33], data[34], data[35], data[36], data[37], data[38], data[39]]),
        };

        let (c, m, b) = (头.cmd_len as usize, 头.msg_len as usize, 头.body_len as usize);
        if data.len() < 40 + c + m + b {
            return Err("数据不足".to_string());
        }

        Ok(Self {
            头,
            cmd: data[40..40 + c].to_vec(),
            msg: data[40 + c..40 + c + m].to_vec(),
            body: data[40 + c + m..40 + c + m + b].to_vec(),
        })
    }

    /// 获取命令名
    pub fn 命令名(&self) -> String {
        String::from_utf8_lossy(&self.cmd).to_string()
    }
}

/// 帧会话 - 连接到 QQ 载荷层
pub struct 帧会话 {
    stream: Option<UnixStream>,
    /// 收包流（mojo.<pid>.recv.sock）—— 上行/应答从这里进来
    recv流: Option<UnixStream>,
    运行时目录: String,
}

impl 帧会话 {
    pub fn new(运行时目录: &str) -> Self {
        Self {
            stream: None,
            recv流: None,
            运行时目录: 运行时目录.to_string(),
        }
    }

    /// 连接到载荷层（control.sock，发包用）
    pub async fn 连接(&mut self) -> Result<(), String> {
        let socket_path = self._找socket("control.sock")?;
        let stream = UnixStream::connect(&socket_path)
            .await
            .map_err(|e| format!("连接失败: {}", e))?;
        self.stream = Some(stream);
        Ok(())
    }

    /// 连接收包通道（recv.sock，收包/应答用）。
    /// **必须单独接** —— control.sock 只发包，上行与应答全走 recv.sock，
    /// 少接这条就「收包:0、所有发包等应答全超时」。
    pub async fn 连接recv(&mut self) -> Result<(), String> {
        let socket_path = self._找socket("recv.sock")?;
        let stream = UnixStream::connect(&socket_path)
            .await
            .map_err(|e| format!("连接recv失败: {}", e))?;
        self.recv流 = Some(stream);
        Ok(())
    }

    /// 发送帧
    pub async fn 发送(&mut self, 帧: &帧) -> Result<(), String> {
        let stream = match self.stream.as_mut() {
            Some(s) => s,
            None => return Err("未连接".to_string()),
        };
        let data = 帧.编码();
        stream.write_all(&data).await.map_err(|e| format!("发送失败: {}", e))?;
        Ok(())
    }

    /// 接收帧
    pub async fn 接收(&mut self) -> Result<帧, String> {
        // 读取帧头
        let mut 头数据 = [0u8; 40];
        self._读取(&mut 头数据).await?;
        
        // 解析帧头
        let 头 = Self::解析帧头(&头数据)?;
        
        // 读取正文
        let (c, m, b) = (头.cmd_len as usize, 头.msg_len as usize, 头.body_len as usize);
        let mut 正文 = vec![0u8; c + m + b];
        self._读取(&mut 正文).await?;

        Ok(帧 {
            头,
            cmd: 正文[..c].to_vec(),
            msg: 正文[c..c + m].to_vec(),
            body: 正文[c + m..].to_vec(),
        })
    }

    /// 从收包流（recv.sock）接收一帧 —— 上行/应答都从这里读
    pub async fn 接收recv(&mut self) -> Result<帧, String> {
        let stream = self.recv流.as_mut().ok_or("未连接recv")?;
        // 读帧头
        let mut 头数据 = [0u8; 40];
        stream.read_exact(&mut 头数据).await.map_err(|e| format!("读recv头失败: {}", e))?;
        let 头 = Self::解析帧头(&头数据)?;
        let (c, m, b) = (头.cmd_len as usize, 头.msg_len as usize, 头.body_len as usize);
        let mut 正文 = vec![0u8; c + m + b];
        stream.read_exact(&mut 正文).await.map_err(|e| format!("读recv正文失败: {}", e))?;
        Ok(帧 {
            头,
            cmd: 正文[..c].to_vec(),
            msg: 正文[c..c + m].to_vec(),
            body: 正文[c + m..].to_vec(),
        })
    }

    async fn _读取(&mut self, buf: &mut [u8]) -> Result<(), String> {
        let stream = self.stream.as_mut().ok_or("未连接")?;
        // 数据先读出来，避免借用冲突
        stream.read_exact(buf).await.map_err(|e| format!("读取失败: {}", e))?;
        Ok(())
    }

    /// 断开连接
    pub fn 断开(&mut self) {
        self.stream = None;
    }

    /// 检查是否已连接
    pub fn 已连接(&self) -> bool {
        self.stream.is_some()
    }

    fn _找socket(&self, 后缀: &str) -> Result<String, String> {
        let pattern = format!("{}/mojo.*.{}", self.运行时目录, 后缀);
        let paths = glob::glob(&pattern).map_err(|e| format!("glob 失败: {}", e))?;
        
        for path in paths.flatten() {
            // Unix socket 不是普通文件，is_file() 永远 false → 之前一直找不到 socket、
            // 协议端连不上载荷 → 没心跳 → 看门狗误报"掉线"。glob 已限定 *.control.sock，
            // 这里只要存在就认（socket 不是 regular file，is_file 会误判 false）。
            if path.exists() {
                return Ok(path.to_string_lossy().to_string());
            }
        }
        
        Err(format!("找不到 socket: {}", pattern))
    }

    /// 从 40 字节解出帧头（关联函数，不借 self，避免 recv 流可变借用冲突）
    fn 解析帧头(data: &[u8]) -> Result<帧头, String> {
        if data.len() < 40 {
            return Err("帧头不足 40 字节".to_string());
        }
        Ok(帧头 {
            magic: u32::from_le_bytes([data[0], data[1], data[2], data[3]]),
            version: u16::from_le_bytes([data[4], data[5]]),
            op: u16::from_le_bytes([data[6], data[7]]),
            request_id: u32::from_le_bytes([data[8], data[9], data[10], data[11]]),
            status: i32::from_le_bytes([data[12], data[13], data[14], data[15]]),
            flags: u32::from_le_bytes([data[16], data[17], data[18], data[19]]),
            cmd_len: u32::from_le_bytes([data[20], data[21], data[22], data[23]]),
            msg_len: u32::from_le_bytes([data[24], data[25], data[26], data[27]]),
            body_len: u32::from_le_bytes([data[28], data[29], data[30], data[31]]),
            value0: u64::from_le_bytes([data[32], data[33], data[34], data[35], data[36], data[37], data[38], data[39]]),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试帧编解码() {
        let mut 帧 = 帧::new(1, 100);
        帧.cmd = b"test_cmd".to_vec();
        帧.body = b"test_body".to_vec();
        帧.头.cmd_len = 帧.cmd.len() as u32;
        帧.头.body_len = 帧.body.len() as u32;

        let encoded = 帧.编码();
        assert_eq!(encoded.len(), 40 + 帧.cmd.len() + 帧.body.len());

        let decoded = 帧::解码(&encoded).unwrap();
        assert_eq!(decoded.头.op, 1);
        assert_eq!(decoded.头.request_id, 100);
        assert_eq!(decoded.cmd, b"test_cmd");
        assert_eq!(decoded.body, b"test_body");
        assert_eq!(decoded.命令名(), "test_cmd");
    }

    #[test]
    fn 测试帧头() {
        let 帧 = 帧::new(2, 200);
        assert_eq!(帧.头.magic, MAGIC);
        assert_eq!(帧.头.version, 1);
    }

    #[test]
    fn 测试无效magic() {
        let data = vec![0u8; 40];
        assert!(帧::解码(&data).is_err());
    }
}
