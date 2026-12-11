//! OIDB 发包框架 - 发包→等应答→剥 OidbBase→给 (业务码, 正文, 文案)
//!
//! 对应 Python 的 接口/_跑.py 的 _发包。

use crate::protocol::协议端;
use crate::wire_format::{OidbBase, 字段值, 线消息};
use std::time::Instant;

/// 发包结果
#[derive(Debug)]
pub struct 发包结果 {
    pub 业务码: u32,
    pub 正文: Vec<u8>,
    pub 文案: String,
}

/// 发包错误
#[derive(Debug)]
pub enum 发包错误 {
    发包失败(String),
    超时(String),
}

impl std::fmt::Display for 发包错误 {
    fn fmt(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
        match self {
            发包错误::发包失败(s) => write!(f, "发包失败：{}", s),
            发包错误::超时(s) => write!(f, "{}", s),
        }
    }
}

impl std::error::Error for 发包错误 {}

/// 在同步上下文里跑一次异步调用（避免 runtime 嵌套）
pub(crate) fn _跑异步<F, T>(f: F) -> T
where
    F: std::future::Future<Output = T>,
{
    match tokio::runtime::Handle::try_current() {
        Ok(h) => tokio::task::block_in_place(|| h.block_on(f)),
        Err(_) => {
            let rt = tokio::runtime::Runtime::new().unwrap();
            rt.block_on(f)
        }
    }
}

/// 发一个 OIDB 包、等应答、剥 OidbBase 外壳。
/// 业务码 = 0 是成功，非 0 是腾讯拒了；文案是提示（可能空串）。
/// 裸=true 时不剥 OidbBase 外壳（SsoGetGroupMsg 这类非 OIDB 协议）。
pub fn 发包(
    端: &协议端,
    cmd: &str,
    body: &[u8],
    超时: f64,
    裸: bool,
) -> Result<发包结果, 发包错误> {
    let _起 = Instant::now();

    // 发包
    let 钩子 = match 端.钩子() {
        Some(h) => h,
        None => return Err(发包错误::发包失败("钩子未连接".to_string())),
    };
    {
        let result = _跑异步(钩子.发包(cmd, body, false));
        match result {
            Ok(r) => {
                if let Some(err) = r.get("error").and_then(|v| v.as_i64()) {
                    if err != 0 {
                        return Err(发包错误::发包失败(format!("发包失败 error={}", err)));
                    }
                }
            }
            Err(e) => return Err(发包错误::发包失败(e)),
        }
    }

    // 等应答（用钩子的 hook 缓存 —— 收包循环按原 cmd 填的那份）
    let 应答 = _跑异步(钩子._等应答(cmd, 超时)).ok();
    if 应答.is_none() {
        return Err(发包错误::超时(format!(
            "{} 发出去了但 {:.1} 秒没等到应答",
            cmd, 超时
        )));
    }
    let (体, _error) = 应答.unwrap();
    // 注意：_error 是 MSF ack 的 error，不是服务端业务错。
    // 真正的业务码要看 OidbBase #3 / 服务自己的 retCode。

    if 裸 {
        return Ok(发包结果 {
            业务码: 0,
            正文: 体,
            文案: String::new(),
        });
    }

    // 剥 OidbBase 外壳
    let oidb = OidbBase::解码(&体).map_err(|e| 发包错误::发包失败(e))?;

    Ok(发包结果 {
        业务码: oidb.业务码,
        正文: oidb.正文,
        文案: oidb.文案,
    })
}

/// 发包并解析为 OneBot 格式 (status/retcode/data)
pub fn 发包解析(
    端: &协议端,
    cmd: &str,
    body: &[u8],
    超时: f64,
    裸: bool,
) -> serde_json::Value {
    match 发包(端, cmd, body, 超时, 裸) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({
                    "status": "failed",
                    "retcode": result.业务码,
                    "message": format!("{} 被拒：{}", cmd, result.文案),
                    "data": null
                })
            } else {
                let data = 线消息::解码(&result.正文)
                    .map(|msg| 线消息转字典(&msg))
                    .unwrap_or(serde_json::Value::Null);
                serde_json::json!({
                    "status": "ok",
                    "retcode": 0,
                    "data": data
                })
            }
        }
        Err(e) => serde_json::json!({
            "status": "failed",
            "retcode": 1500,
            "message": e.to_string(),
            "data": null
        }),
    }
}

/// 线消息转字典（字段号 → 值，嵌套字节按 UTF-8 试转）
pub fn 线消息转字典(msg: &线消息) -> serde_json::Value {
    let mut map = serde_json::Map::new();
    for f in msg.全部字段() {
        let key = f.字段号.to_string();
        let val = match &f.值 {
            字段值::Varint(v) => serde_json::json!(v),
            字段值::Fixed64(v) => serde_json::json!(v),
            字段值::Fixed32(v) => serde_json::json!(v),
            字段值::Bytes(b) => {
                if let Ok(s) = std::str::from_utf8(b) {
                    serde_json::json!(s)
                } else {
                    serde_json::json!(b)
                }
            }
            字段值::String(s) => serde_json::json!(s),
        };
        map.insert(key, val);
    }
    serde_json::Value::Object(map)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试oidbbase解码() {
        let oidb = OidbBase {
            业务码: 0,
            正文: b"hello".to_vec(),
            文案: "ok".to_string(),
        };
        let encoded = oidb.编码();
        let decoded = OidbBase::解码(&encoded).unwrap();
        assert_eq!(decoded.业务码, 0);
        assert_eq!(decoded.正文, b"hello");
        assert_eq!(decoded.文案, "ok");
    }

    #[test]
    fn 测试线消息转字典() {
        let mut msg = 线消息::new();
        msg.字段们.push(crate::wire_format::字段 {
            字段号: 1,
            类型: crate::wire_format::线格式类型::Varint,
            值: 字段值::Varint(42),
        });
        let d = 线消息转字典(&msg);
        assert_eq!(d["1"], serde_json::json!(42));
    }
}
