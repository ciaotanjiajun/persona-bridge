//! 媒体服务 - 图片/语音/文件上传下载

use crate::protocol::协议端;
use crate::oidb;
use crate::wire_format::{线消息, 字段, 字段值, 线格式类型};
use std::sync::Arc;

/// 媒体服务
pub struct 媒体服务 {
    端: Arc<协议端>,
}

impl 媒体服务 {
    pub fn new(端: Arc<协议端>) -> Self {
        Self { 端 }
    }

    /// 上传图片
    pub async fn 上传图片(&self, 路径: &str, 群号: Option<i64>) -> Result<serde_json::Value, String> {
        let 数据 = std::fs::read(路径).map_err(|e| format!("读取文件失败: {}", e))?;
        let md5 = self.计算md5(&数据);
        
        // 构造上传请求
        let 请求 = self.构造上传请求(&md5, 数据.len() as i64, 群号);
        
        // 发送请求并获取应答
        let 响应 = oidb::发包解析(&self.端, "PicUp.DataUp", &请求, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("图片上传失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(serde_json::json!({
            "md5": md5,
            "size": 数据.len(),
            "url": 响应.get("data").and_then(|d| d.get("url")).unwrap_or(&serde_json::Value::Null)
        }))
    }

    /// 上传语音
    pub async fn 上传语音(&self, 路径: &str, 群号: Option<i64>) -> Result<serde_json::Value, String> {
        let 数据 = std::fs::read(路径).map_err(|e| format!("读取文件失败: {}", e))?;
        let md5 = self.计算md5(&数据);
        
        let 请求 = self.构造上传请求(&md5, 数据.len() as i64, 群号);
        let 响应 = oidb::发包解析(&self.端, "PttCenterSvr.pb_pttCenter_CMD_REQ_UPLOAD_MSG", &请求, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("语音上传失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(serde_json::json!({
            "md5": md5,
            "size": 数据.len(),
            "url": 响应.get("data").and_then(|d| d.get("url")).unwrap_or(&serde_json::Value::Null)
        }))
    }

    /// 上传文件
    pub async fn 上传文件(&self, 路径: &str, 群号: Option<i64>) -> Result<serde_json::Value, String> {
        let 数据 = std::fs::read(路径).map_err(|e| format!("读取文件失败: {}", e))?;
        let md5 = self.计算md5(&数据);
        
        let 请求 = self.构造上传请求(&md5, 数据.len() as i64, 群号);
        let 响应 = oidb::发包解析(&self.端, "FileUpload", &请求, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("文件上传失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(serde_json::json!({
            "md5": md5,
            "size": 数据.len(),
            "url": 响应.get("data").and_then(|d| d.get("url")).unwrap_or(&serde_json::Value::Null)
        }))
    }

    /// 下载媒体
    pub async fn 下载媒体(&self, url: &str, 保存路径: &str) -> Result<(), String> {
        let response = reqwest::get(url).await.map_err(|e| format!("下载失败: {}", e))?;
        let bytes = response.bytes().await.map_err(|e| format!("读取响应失败: {}", e))?;
        std::fs::write(保存路径, &bytes).map_err(|e| format!("写入文件失败: {}", e))?;
        Ok(())
    }

    /// 获取图片信息
    pub fn 看图(&self, 路径: &str) -> Result<serde_json::Value, String> {
        let 数据 = std::fs::read(路径).map_err(|e| format!("读取文件失败: {}", e))?;
        let md5 = self.计算md5(&数据);
        
        Ok(serde_json::json!({
            "md5": md5,
            "size": 数据.len(),
            "path": 路径
        }))
    }

    /// 获取语音信息
    pub fn 看语音(&self, 路径: &str) -> Result<serde_json::Value, String> {
        let 数据 = std::fs::read(路径).map_err(|e| format!("读取文件失败: {}", e))?;
        let md5 = self.计算md5(&数据);
        
        Ok(serde_json::json!({
            "md5": md5,
            "size": 数据.len(),
            "path": 路径
        }))
    }

    fn 计算md5(&self, 数据: &[u8]) -> String {
        计算md5(数据)
    }

    fn 构造上传请求(&self, md5: &str, size: i64, 群号: Option<i64>) -> Vec<u8> {
        let mut msg = 线消息::new();
        
        // 字段1: md5
        msg.字段们.push(字段 {
            字段号: 1,
            类型: 线格式类型::LengthDelimited,
            值: 字段值::String(md5.to_string()),
        });
        
        // 字段2: size
        msg.字段们.push(字段 {
            字段号: 2,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(size as u64),
        });
        
        // 字段3: group_id (可选)
        if let Some(gid) = 群号 {
            msg.字段们.push(字段 {
                字段号: 3,
                类型: 线格式类型::Varint,
                值: 字段值::Varint(gid as u64),
            });
        }
        
        msg.编码()
    }
}

/// 内联 MD5 实现（RFC 1321），避免外部 crate 依赖
fn 计算md5(数据: &[u8]) -> String {
    // 初始状态
    let mut a0: u32 = 0x67452301;
    let mut b0: u32 = 0xefcdab89;
    let mut c0: u32 = 0x98badcfe;
    let mut d0: u32 = 0x10325476;

    // 填充
    let 消息长 = 数据.len() as u64 * 8;
    let mut buf = 数据.to_vec();
    buf.push(0x80);
    while buf.len() % 64 != 56 {
        buf.push(0);
    }
    buf.extend_from_slice(&消息长.to_le_bytes());

    // 常量表
    #[rustfmt::skip]
    const K: [u32; 64] = [
        0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee,
        0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
        0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be,
        0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
        0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa,
        0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
        0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed,
        0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
        0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c,
        0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
        0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05,
        0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
        0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039,
        0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
        0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1,
        0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391,
    ];
    #[rustfmt::skip]
    const S: [u32; 64] = [
        7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
        5,  9, 14, 20, 5,  9, 14, 20, 5,  9, 14, 20, 5,  9, 14, 20,
        4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
        6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
    ];

    for chunk in buf.chunks(64) {
        let mut m = [0u32; 16];
        for i in 0..16 {
            m[i] = u32::from_le_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }

        let (mut a, mut b, mut c, mut d) = (a0, b0, c0, d0);

        for i in 0..64 {
            let (f, g) = match i {
                0..=15 => ((b & c) | (!b & d), i),
                16..=31 => ((d & b) | (!d & c), (5 * i + 1) % 16),
                32..=47 => (b ^ c ^ d, (3 * i + 5) % 16),
                _ => (c ^ (b | !d), (7 * i) % 16),
            };
            let tmp = d;
            d = c;
            c = b;
            let f = f.wrapping_add(a).wrapping_add(K[i]).wrapping_add(m[g]);
            b = b.wrapping_add(f.rotate_left(S[i]));
            a = tmp;
        }

        a0 = a0.wrapping_add(a);
        b0 = b0.wrapping_add(b);
        c0 = c0.wrapping_add(c);
        d0 = d0.wrapping_add(d);
    }

    let mut out = [0u8; 16];
    out[..4].copy_from_slice(&a0.to_le_bytes());
    out[4..8].copy_from_slice(&b0.to_le_bytes());
    out[8..12].copy_from_slice(&c0.to_le_bytes());
    out[12..16].copy_from_slice(&d0.to_le_bytes());
    hex::encode(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试md5() {
        // RFC 1321 标准测试向量
        assert_eq!(计算md5(b""), "d41d8cd98f00b204e9800998ecf8427e");
        assert_eq!(计算md5(b"a"), "0cc175b9c0f1b6a831c399e269772661");
        assert_eq!(计算md5(b"abc"), "900150983cd24fb0d6963f7d28e17f72");
        assert_eq!(
            计算md5(b"message digest"),
            "f96b697d7cb7938d525a2f31aaf161d0"
        );
    }
}
