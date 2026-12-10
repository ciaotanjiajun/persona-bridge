//! 消息动作
//!
//! 对应 Python 接口/消息.py 的发消息主链路 + 查询.py 的撤回/历史。
//! 发送链路：段 → Elem 字节 → PbSendMsg → 发包 → 等应答 → 解回执 → 记索引。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;

/// 生成一个 31 位随机数（客户端序号/随机用）
fn _随机31() -> u64 {
    use std::time::{SystemTime, UNIX_EPOCH};
    let 纳秒 = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.subsec_nanos() as u64)
        .unwrap_or(0);
    // xorshift 混一下时间，够用即可（撤回凭据只需要唯一性）
    let mut x = 纳秒 | 1;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    x & 0x7FFFFFFF
}

/// 把一个 OneBot 消息段编成 Elem 字节。不认识的段如实报错，别静默丢。
fn _段转元素(端: &协议端, 段: &serde_json::Value) -> Result<Vec<u8>, String> {
    let 类 = 段.get("type").and_then(|v| v.as_str()).unwrap_or("");
    let 数据 = 段.get("data").cloned().unwrap_or(serde_json::Value::Null);
    match 类 {
        "text" => {
            let 文 = 数据
                .get("text")
                .and_then(|v| v.as_str())
                .or_else(|| 段.get("text").and_then(|v| v.as_str()))
                .unwrap_or("");
            Ok(造::文本元素(文))
        }
        "face" => {
            let id = 数据.get("id").and_then(|v| v.as_i64()).unwrap_or(0);
            // 表情 Elem{ 2: { 1: id } }
            let mut 内 = Vec::new();
            内.extend(造::变长(1, id as u64));
            Ok(造::字节段(2, &内))
        }
        "at" => {
            let qq = 数据.get("qq").and_then(|v| v.as_str()).unwrap_or("");
            // 按 Text 带 #12 的 @ 形状发：Elem{ 1: Text{ 1: 文, 12: { 3: 2, 4: uin } } }
            let mut m12 = Vec::new();
            m12.extend(造::变长(3, 2));
            m12.extend(造::变长(4, qq.parse::<u64>().unwrap_or(0)));
            let mut 文 = Vec::new();
            文.extend(造::字节段(1, qq.as_bytes()));
            文.extend(造::字节段(12, &m12));
            Ok(造::字节段(1, &文))
        }
        "reply" => {
            let id = 数据.get("id").and_then(|v| v.as_str()).unwrap_or("");
            let seq: u64 = id.parse().unwrap_or(0);
            let mut 内 = Vec::new();
            内.extend(造::变长(1, seq));
            Ok(造::字节段(45, &内))
        }
        "custom_face" => {
            // 收藏表情：emoji_id 形如 <uin>_0_0_0_<MD5HEX>_0_0，取 MD5 段
            let mut md5_hex = 数据
                .get("md5")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            if md5_hex.is_empty() {
                if let Some(eid) = 数据.get("emoji_id").and_then(|v| v.as_str()) {
                    let 件: Vec<&str> = eid.split('_').collect();
                    if 件.len() >= 5 {
                        md5_hex = 件[4].to_string();
                    }
                }
            }
            if md5_hex.len() != 32 {
                return Err("custom_face 段缺 md5 或 emoji_id".to_string());
            }
            let md5 = (0..16)
                .map(|i| u8::from_str_radix(&md5_hex[i * 2..i * 2 + 2], 16).unwrap_or(0))
                .collect::<Vec<u8>>();
            let mut 内 = Vec::new();
            内.extend(造::字节段(13, &md5));
            // Elem{ 8: customFace{ 13: md5 } }
            Ok(造::字节段(8, &内))
        }
        _ => Err(format!("还不支持 {} 段", 类)),
    }
}

/// 发消息 (send_msg / send_group_msg / send_private_msg)
pub fn 发消息(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 动作名 = params.get("_action").and_then(|v| v.as_str()).unwrap_or("send_msg");
    let 文本 = params
        .get("message")
        .or_else(|| params.get("raw_message"))
        .cloned()
        .unwrap_or(serde_json::Value::Null);

    // 收段
    let mut 元素们: Vec<Vec<u8>> = Vec::new();
    if let Some(arr) = 文本.as_array() {
        for seg in arr {
            match _段转元素(端, seg) {
                Ok(e) => 元素们.push(e),
                Err(错) => {
                    return serde_json::json!({
                        "status": "failed", "retcode": 1400, "message": 错, "data": null
                    })
                }
            }
        }
    } else if let Some(s) = 文本.as_str() {
        if !s.is_empty() {
            元素们.push(造::文本元素(s));
        }
    }
    if 元素们.is_empty() {
        return serde_json::json!({
            "status": "failed", "retcode": 1400, "message": "消息是空的", "data": null
        });
    }

    // 群/私聊判定：给了 group_id 又没给 user_id 就当群
    let 群号 = params.get("group_id").and_then(|v| v.as_i64());
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64());
    let 是群 = 动作名 == "send_group_msg"
        || (动作名 == "send_msg"
            && (params.get("message_type").and_then(|v| v.as_str()) == Some("group")
                || (群号.is_some() && 用户号.is_none())));

    if 是群 && 群号.is_none() {
        return serde_json::json!({
            "status": "failed", "retcode": 1400, "message": "群消息缺 group_id", "data": null
        });
    }
    if !是群 && 用户号.is_none() {
        return serde_json::json!({
            "status": "failed", "retcode": 1400, "message": "私聊消息缺 user_id", "data": null
        });
    }

    // 私聊要对方 uid
    let mut 对方uid = String::new();
    if !是群 {
        let uid = 端.编解码.lock().取uid(用户号.unwrap_or(0));
        match uid {
            Some(u) => 对方uid = u,
            None => {
                return serde_json::json!({
                    "status": "failed", "retcode": 1404,
                    "message": "私聊发消息要先知道对方 uid（先让 TA 发条消息）", "data": null
                })
            }
        }
    }

    let 随机 = _随机31();
    let 客户端序号 = _随机31();
    let 时间戳 = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let body = 造::构造请求多段(
        &元素们,
        if 是群 { 群号 } else { None },
        if 是群 { None } else { 用户号 },
        &对方uid,
        随机,
        客户端序号,
        时间戳,
    );
    _发(端, 造::命令名, &body)
}

/// 发消息收尾：发包 → 等应答 → 解回执 → 记消息索引 → 给 message_id
pub fn _发(端: &协议端, cmd: &str, body: &[u8]) -> serde_json::Value {
    let 起 = std::time::Instant::now();
    // 发包（不要回包，应答走 _等应答）
    if let Some(钩子) = 端.钩子() {
        let r = _跑异步(钩子.发包(cmd, body, false));
        match r {
            Ok(v) => {
                if let Some(err) = v.get("error").and_then(|x| x.as_i64()) {
                    if err != 0 {
                        return serde_json::json!({
                            "status": "failed", "retcode": 1500,
                            "message": format!("发包失败 error={}", err), "data": null
                        });
                    }
                }
            }
            Err(e) => {
                return serde_json::json!({
                    "status": "failed", "retcode": 1500,
                    "message": format!("发包失败：{}", e), "data": null
                })
            }
        }
    } else {
        return serde_json::json!({
            "status": "failed", "retcode": 1500, "message": "钩子未连接", "data": null
        });
    }
    let _ = 起;

    let 应答 = 端._等应答(cmd, 8.0);
    let (体, 码) = match 应答 {
        Some(x) => x,
        None => {
            return serde_json::json!({
                "status": "failed", "retcode": 1500,
                "message": "发出去了但 8 秒没等到应答", "data": null
            })
        }
    };
    if 码 != 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 码,
            "message": format!("发送被拒（errorCode={}）", 码), "data": null
        });
    }

    // 发信参数（私聊撤回凭据）+ 回执
    let 发信 = 造::取发送参数(body);
    let 回执 = 造::解发送回包(&体);
    if 回执.get("result").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
        let r = 回执.get("result").and_then(|v| v.as_i64()).unwrap_or(0);
        let 说明 = 回执.get("errMsg").and_then(|v| v.as_str()).unwrap_or("");
        return serde_json::json!({
            "status": "failed", "retcode": r,
            "message": format!("发送被拒（result={}）{}", r, 说明), "data": null
        });
    }
    let 序号 = 回执
        .get("群序号")
        .and_then(|v| v.as_i64())
        .or_else(|| 回执.get("私聊序号").and_then(|v| v.as_i64()))
        .unwrap_or(0);
    let 随机 = 发信.get("随机").and_then(|v| v.as_i64()).unwrap_or(0);
    let mid = (随机 & 0x7FFFFFFF) | 0;
    let mid = if mid != 0 { mid } else { 序号 };
    let 时间 = 回执
        .get("时间")
        .and_then(|v| v.as_i64())
        .or_else(|| 发信.get("时间").and_then(|v| v.as_i64()))
        .unwrap_or(0);

    // 记进消息索引（撤回/引用要用）
    if mid != 0 {
        if let Some(持) = &端.持久 {
            let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
            持.存索引(mid, 0, 序号, 自号, 时间, false);
        }
    }

    serde_json::json!({
        "status": "ok", "retcode": 0,
        "data": {"message_id": mid, "message_seq": 序号, "sent": true}
    })
}

/// 在同步上下文里跑一次异步钩子调用
fn _跑异步<F, T>(f: F) -> T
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

/// 撤回 delete_msg：群 group_id+message_seq 或 message_id（查索引换）。
/// 私聊撤回要 (随机/客户端序号/时间/序号) 四元组，只有本机发的才有。
pub fn 撤回(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mut 群号 = params.get("group_id").and_then(|v| v.as_i64());
    let mut 序号 = params.get("message_seq").and_then(|v| v.as_i64());
    let mid = params.get("message_id").and_then(|v| v.as_i64());

    let mut 记 = serde_json::Value::Null;
    if (群号.is_none() || 序号.is_none()) && mid.is_some() {
        let m = mid.unwrap();
        let hit = 端.持久.as_ref().and_then(|p| p.查索引(m));
        match hit {
            Some(条) => {
                群号 = Some(条.get("群号").and_then(|v| v.as_i64()).unwrap_or(0));
                序号 = Some(条.get("序号").and_then(|v| v.as_i64()).unwrap_or(0));
                记 = 条;
            }
            None => {
                return serde_json::json!({
                    "status": "failed", "retcode": 1404,
                    "message": format!(
                        "撤回不了：message_id={} 不在本地索引里；也可以直接给 group_id + message_seq", m),
                    "data": null
                })
            }
        }
    }

    // 私聊撤回
    if 记.get("私聊").and_then(|v| v.as_bool()).unwrap_or(false) {
        let 随机 = 记.get("随机").and_then(|v| v.as_i64()).unwrap_or(0);
        if 随机 == 0 {
            return serde_json::json!({
                "status": "failed", "retcode": 1404,
                "message": "这条私聊不是本机发的（收到的消息不带 随机/客户端序号），撤回不了",
                "data": null
            });
        }
        let 用户号 = 记.get("用户号").and_then(|v| v.as_i64()).unwrap_or(0);
        let uid = 端.编解码.lock().取uid(用户号).unwrap_or_default();
        if uid.is_empty() {
            return serde_json::json!({
                "status": "failed", "retcode": 1404,
                "message": "私聊撤回还不知道对方 uid（先让 TA 发条消息）", "data": null
            });
        }
        let body = 造::构造私聊撤回(
            &uid,
            序号.unwrap_or(0),
            随机,
            记.get("时间").and_then(|v| v.as_i64()).unwrap_or(0),
            记.get("客户端序号").and_then(|v| v.as_i64()).unwrap_or(0),
        );
        return oidb::发包(端, 造::命令名_私聊撤回, &body, 8.0, true)
            .map(|_| serde_json::json!({"status": "ok", "retcode": 0, "data": {"done": true}}))
            .unwrap_or_else(|e| serde_json::json!({
                "status": "failed", "retcode": 1500, "message": e.to_string(), "data": null
            }));
    }

    let (g, s) = (群号.unwrap_or(0), 序号.unwrap_or(0));
    if g == 0 || s == 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 1400,
            "message": "撤回不了：缺 group_id 或 message_seq（或给 message_id）", "data": null
        });
    }
    let body = 造::构造群撤回(g, s);
    oidb::发包(端, 造::命令名_群撤回, &body, 8.0, true)
        .map(|_| serde_json::json!({"status": "ok", "retcode": 0, "data": {"done": true}}))
        .unwrap_or_else(|e| serde_json::json!({
            "status": "failed", "retcode": 1500, "message": e.to_string(), "data": null
        }))
}
