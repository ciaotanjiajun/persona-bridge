//! QQ 线格式层 - Protocol Buffers 编解码
//! 替代 编解码/线格式层


/// Protocol Buffers 线格式类型
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum 线格式类型 {
    Varint = 0,
    Fixed64 = 1,
    LengthDelimited = 2,
    StartGroup = 3,
    EndGroup = 4,
    Fixed32 = 5,
}

/// 字段
#[derive(Debug, Clone)]
pub struct 字段 {
    pub 字段号: u32,
    pub 类型: 线格式类型,
    pub 值: 字段值,
}

/// 字段值
#[derive(Debug, Clone)]
pub enum 字段值 {
    Varint(u64),
    Fixed64(u64),
    Bytes(Vec<u8>),
    String(String),
    Fixed32(u32),
}

/// 线消息
#[derive(Debug, Clone)]
pub struct 线消息 {
    pub 字段们: Vec<字段>,
}

impl 线消息 {
    pub fn new() -> Self {
        Self {
            字段们: Vec::new(),
        }
    }

    /// 解码二进制数据
    pub fn 解码(data: &[u8]) -> Result<Self, String> {
        let mut 字段们 = Vec::new();
        let mut pos = 0;

        while pos < data.len() {
            let (tag, new_pos) = Self::读varint(data, pos)?;
            pos = new_pos;

            let 字段号 = (tag >> 3) as u32;
            let 类型 = match tag & 0x7 {
                0 => 线格式类型::Varint,
                1 => 线格式类型::Fixed64,
                2 => 线格式类型::LengthDelimited,
                3 => 线格式类型::StartGroup,
                4 => 线格式类型::EndGroup,
                5 => 线格式类型::Fixed32,
                _ => return Err(format!("未知线格式类型: {}", tag & 0x7)),
            };

            let (值, new_pos) = match 类型 {
                线格式类型::Varint => {
                    let (v, p) = Self::读varint(data, pos)?;
                    (字段值::Varint(v), p)
                }
                线格式类型::Fixed64 => {
                    if pos + 8 > data.len() {
                        return Err("数据不足".to_string());
                    }
                    let v = u64::from_le_bytes(data[pos..pos + 8].try_into().unwrap());
                    (字段值::Fixed64(v), pos + 8)
                }
                线格式类型::LengthDelimited => {
                    let (len, p) = Self::读varint(data, pos)?;
                    if (p + (len as usize)) > data.len() {
                        return Err("数据不足".to_string());
                    }
                    let bytes = data[p..(p + (len as usize))].to_vec();
                    (字段值::Bytes(bytes), p + (len as usize))
                }
                线格式类型::Fixed32 => {
                    if pos + 4 > data.len() {
                        return Err("数据不足".to_string());
                    }
                    let v = u32::from_le_bytes(data[pos..pos + 4].try_into().unwrap());
                    (字段值::Fixed32(v), pos + 4)
                }
                _ => return Err("不支持的类型".to_string()),
            };

            pos = new_pos;
            字段们.push(字段 { 字段号, 类型, 值 });
        }

        Ok(线消息 { 字段们 })
    }

    /// 编码为二进制
    pub fn 编码(&self) -> Vec<u8> {
        let mut result = Vec::new();

        for 字段 in &self.字段们 {
            let tag = ((字段.字段号 as u64) << 3) | ((字段.类型 as u64));
            Self::写varint(&mut result, tag);

            match &字段.值 {
                字段值::Varint(v) => Self::写varint(&mut result, *v),
                字段值::Fixed64(v) => result.extend_from_slice(&v.to_le_bytes()),
                字段值::Bytes(b) => {
                    Self::写varint(&mut result, b.len() as u64);
                    result.extend_from_slice(b);
                }
                字段值::String(s) => {
                    let bytes = s.as_bytes();
                    Self::写varint(&mut result, bytes.len() as u64);
                    result.extend_from_slice(bytes);
                }
                字段值::Fixed32(v) => result.extend_from_slice(&v.to_le_bytes()),
            }
        }

        result
    }

    /// 获取字段
    pub fn 取字段(&self, 字段号: u32) -> Option<&字段> {
        self.字段们.iter().find(|f| f.字段号 == 字段号)
    }

    /// 获取所有字段
    pub fn 全部字段(&self) -> &[字段] {
        &self.字段们
    }

    /// 获取 varint 字段值
    pub fn 取varint(&self, 字段号: u32) -> Option<u64> {
        self.取字段(字段号).and_then(|f| match &f.值 {
            字段值::Varint(v) => Some(*v),
            _ => None,
        })
    }

    /// 获取 bytes 字段值
    pub fn 取bytes(&self, 字段号: u32) -> Option<&[u8]> {
        self.取字段(字段号).and_then(|f| match &f.值 {
            字段值::Bytes(b) => Some(b.as_slice()),
            _ => None,
        })
    }

    /// 获取 string 字段值
    pub fn 取string(&self, 字段号: u32) -> Option<&str> {
        self.取字段(字段号).and_then(|f| match &f.值 {
            字段值::String(s) => Some(s.as_str()),
            字段值::Bytes(b) => std::str::from_utf8(b).ok(),
            _ => None,
        })
    }

    fn 读varint(data: &[u8], mut pos: usize) -> Result<(u64, usize), String> {
        let mut value = 0u64;
        let mut shift = 0;

        for _ in 0..10 {
            if pos >= data.len() {
                return Err("数据不足".to_string());
            }

            let b = data[pos];
            pos += 1;
            value |= ((b & 0x7F) as u64) << shift;

            if (b & 0x80) == 0 {
                return Ok((value, pos));
            }
            shift += 7;
        }

        Err("varint 太长".to_string())
    }

    fn 写varint(result: &mut Vec<u8>, mut value: u64) {
        loop {
            let b = (value & 0x7F) as u8;
            value >>= 7;
            if value == 0 {
                result.push(b);
                break;
            }
            result.push(b | 0x80);
        }
    }
}

/// OidbBase 协议
#[derive(Debug, Clone)]
pub struct OidbBase {
    pub 业务码: u32,
    pub 正文: Vec<u8>,
    pub 文案: String,
}

impl OidbBase {
    /// 从线消息解码
    pub fn 解码(data: &[u8]) -> Result<Self, String> {
        let msg = 线消息::解码(data)?;

        let 业务码 = msg.取varint(3).unwrap_or(0) as u32;
        let 正文 = msg.取bytes(4).unwrap_or(&[]).to_vec();
        let 文案 = msg.取string(5).unwrap_or("").to_string();

        Ok(OidbBase {
            业务码,
            正文,
            文案,
        })
    }

    /// 编码为二进制
    pub fn 编码(&self) -> Vec<u8> {
        let mut msg = 线消息::new();

        msg.字段们.push(字段 {
            字段号: 3,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(self.业务码 as u64),
        });

        msg.字段们.push(字段 {
            字段号: 4,
            类型: 线格式类型::LengthDelimited,
            值: 字段值::Bytes(self.正文.clone()),
        });

        if !self.文案.is_empty() {
            msg.字段们.push(字段 {
                字段号: 5,
                类型: 线格式类型::LengthDelimited,
                值: 字段值::String(self.文案.clone()),
            });
        }

        msg.编码()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试varint编解码() {
        let mut buf = Vec::new();
        线消息::写varint(&mut buf, 0);
        线消息::写varint(&mut buf, 127);
        线消息::写varint(&mut buf, 128);
        线消息::写varint(&mut buf, 300);

        let (v1, p1) = 线消息::读varint(&buf, 0).unwrap();
        assert_eq!(v1, 0);
        let (v2, p2) = 线消息::读varint(&buf, p1).unwrap();
        assert_eq!(v2, 127);
        let (v3, p3) = 线消息::读varint(&buf, p2).unwrap();
        assert_eq!(v3, 128);
        let (v4, _) = 线消息::读varint(&buf, p3).unwrap();
        assert_eq!(v4, 300);
    }

    #[test]
    fn 测试线消息编解码() {
        let mut msg = 线消息::new();
        msg.字段们.push(字段 {
            字段号: 3,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(42),
        });
        msg.字段们.push(字段 {
            字段号: 4,
            类型: 线格式类型::LengthDelimited,
            值: 字段值::Bytes(b"hello".to_vec()),
        });

        let encoded = msg.编码();
        let decoded = 线消息::解码(&encoded).unwrap();

        assert_eq!(decoded.取varint(3), Some(42));
        assert_eq!(decoded.取bytes(4), Some(b"hello".as_ref()));
    }

    #[test]
    fn 测试oidbbase编解码() {
        let oidb = OidbBase {
            业务码: 0,
            正文: b"body_data".to_vec(),
            文案: "ok".to_string(),
        };

        let encoded = oidb.编码();
        let decoded = OidbBase::解码(&encoded).unwrap();

        assert_eq!(decoded.业务码, 0);
        assert_eq!(decoded.正文, b"body_data");
        assert_eq!(decoded.文案, "ok");
    }
}
