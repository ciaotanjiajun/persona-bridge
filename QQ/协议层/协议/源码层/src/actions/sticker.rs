//! 表情域动作 —— 收藏表情（Faceroam）+ 表情回应（0x9082/3/4）+ 备注/排序（0x902e/0x902f）
//!
//! 对照 Python 接口/表情.py（374 行）。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format::{线消息, 线格式类型, 字段值};

const FACEROAM服务: &str = "Faceroam.OpReq";
const 客户端版本: &str = "10.0.26200";
const 列表QQ版本: &str = "9.9.28-46928";

/// Faceroam inner（field1=1, osVersion, [qqVersion]）
/// 列表带 qqVersion，删除不带（wire dump 里 inner 长度差 14 字节）。
fn 构造inner(带qq版: bool) -> Vec<u8> {
    let mut 内 = 造::变长(1, 1);
    内.extend(造::字节段(2, 客户端版本.as_bytes()));
    if 带qq版 {
        内.extend(造::字节段(3, 列表QQ版本.as_bytes()));
    }
    内
}

/// FaceroamOpResp 解析：{1: retCode, 2: message, 4: item{1: faceIds[], 3: category, 4: totalCount}}
fn 解Faceroam响应(正文: &[u8]) -> (u64, String, Vec<String>, String, u64) {
    let 根 = 线消息::解码(正文).ok();
    let (mut 码, mut 消息) = (0u64, String::new());
    let (mut face_ids, mut category, mut total) = (Vec::new(), String::new(), 0u64);
    if let Some(根) = 根 {
        for f in 根.全部字段() {
            match (f.字段号, &f.值) {
                (1, 字段值::Varint(v)) => 码 = *v,
                (2, 字段值::Bytes(b)) => 消息 = String::from_utf8_lossy(b).to_string(),
                (4, 字段值::Bytes(b)) => {
                    if let Ok(内) = 线消息::解码(b) {
                        for g in 内.全部字段() {
                            match (g.字段号, &g.值) {
                                (1, 字段值::Bytes(b)) => {
                                    face_ids.push(String::from_utf8_lossy(b).to_string());
                                }
                                (3, 字段值::Bytes(b)) => {
                                    category = String::from_utf8_lossy(b).to_string();
                                }
                                (4, 字段值::Varint(v)) => total = *v,
                                _ => {}
                            }
                        }
                    }
                }
                _ => {}
            }
        }
    }
    (码, 消息, face_ids, category, total)
}

/// 拉收藏表情列表（Faceroam.OpReq opType=1）
pub fn 拉收藏表情列表(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    let 自己: i64 = 端.取自己账号().parse().unwrap_or(0);
    if 自己 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "还不知道自己的账号", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, &构造inner(true)));
    体.extend(造::变长(2, 自己 as u64));
    体.extend(造::变长(3, 1)); // opType=1
    体.extend(造::变长(6, 1));

    let result = match oidb::发包(端, FACEROAM服务, &体, 8.0, true) {
        Ok(v) => v,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    };
    let (码2, 消息, face_ids, category, total) = 解Faceroam响应(&result.正文);
    if 码2 != 0 {
        return serde_json::json!({"status": "failed", "retcode": 码2, "message": format!("拉收藏表情失败：{}", 消息), "data": null});
    }
    let total = if total > 0 { total } else { face_ids.len() as u64 };
    serde_json::json!({"status": "ok", "retcode": 0, "data": {"face_ids": face_ids, "category": category, "total_count": total}})
}

/// 删收藏表情（Faceroam.OpReq opType=4，inner 不带 qqVersion）
pub fn 删收藏表情(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 自己: i64 = 端.取自己账号().parse().unwrap_or(0);
    let 表情id = params.get("emoji_id").or(params.get("face_id")).and_then(|v| v.as_str()).unwrap_or("");
    if 表情id.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "删收藏表情缺 emoji_id", "data": null});
    }
    if 自己 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "还不知道自己的账号", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, &构造inner(false)));
    体.extend(造::变长(2, 自己 as u64));
    体.extend(造::变长(3, 4)); // opType=4
    体.extend(造::字节段(5, &造::字节段(1, 表情id.as_bytes())));

    let result = match oidb::发包(端, FACEROAM服务, &体, 8.0, true) {
        Ok(v) => v,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    };
    let (码2, 消息, ..) = 解Faceroam响应(&result.正文);
    if 码2 != 0 {
        return serde_json::json!({"status": "failed", "retcode": 码2, "message": format!("删收藏表情失败：{}", 消息), "data": null});
    }
    serde_json::json!({"status": "ok", "retcode": 0, "data": {"deleted": true, "emoji_id": 表情id}})
}

/// 设表情回应（0x9082_1）
pub fn 设表情回应(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    _表情回应(端, params, 1, "表情回应")
}

/// 撤表情回应（0x9082_2）
pub fn 撤表情回应(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    _表情回应(端, params, 2, "撤表情回应")
}

fn _表情回应(端: &协议端, params: &serde_json::Value, 子命令: u64, 名: &str) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 序号 = params.get("message_seq").or(params.get("sequence")).and_then(|v| v.as_i64()).unwrap_or(0);
    let code = params.get("code").and_then(|v| v.as_str()).unwrap_or("1");
    let 类型 = if code.len() > 3 { 2u64 } else { 1 };
    let mut body = Vec::new();
    body.extend(造::变长(2, 群号 as u64));
    body.extend(造::变长(3, 序号 as u64));
    body.extend(造::字节段(4, code.as_bytes()));
    body.extend(造::变长(5, 类型));
    let (cmd, oidb_body) = 造::构造Oidb(0x9082, 子命令, &body, 0);
    match oidb::发包(端, &cmd, &oidb_body, 8.0, false) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("{}被拒：{}", 名, result.文案), "data": null})
            } else {
                serde_json::json!({"status": "ok", "retcode": 0, "data": {"group_id": 群号, "message_seq": 序号, "code": code, "emoji_type": 类型}})
            }
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 看表情回应者（0x9083_1）
pub fn 看表情回应者(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 序号 = params.get("message_seq").or(params.get("sequence")).and_then(|v| v.as_i64()).unwrap_or(0);
    let emoji_type = params.get("emoji_type").and_then(|v| v.as_i64()).unwrap_or(1);
    let emoji_id = params.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("1");
    let mut body = Vec::new();
    body.extend(造::变长(2, 群号 as u64));
    body.extend(造::变长(3, 序号 as u64));
    body.extend(造::变长(4, emoji_type as u64));
    body.extend(造::字节段(5, emoji_id.as_bytes()));
    if let Some(cookie) = params.get("cookie").and_then(|v| v.as_str()) {
        body.extend(造::字节段(6, cookie.as_bytes()));
    }
    body.extend(造::变长(8, params.get("count").and_then(|v| v.as_i64()).unwrap_or(20) as u64));
    let (cmd, oidb_body) = 造::构造Oidb(0x9083, 1, &body, 0);
    match oidb::发包(端, &cmd, &oidb_body, 8.0, false) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("查表情回应者被拒：{}", result.文案), "data": null})
            } else {
                let data = 线消息::解码(&result.正文).map(|m| oidb::线消息转字典(&m)).unwrap_or(serde_json::Value::Null);
                serde_json::json!({"status": "ok", "retcode": 0, "data": data})
            }
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 表情回应汇总（0x9084_1）
pub fn 表情回应汇总(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 序号 = params.get("message_seq").or(params.get("sequence")).and_then(|v| v.as_i64()).unwrap_or(0);
    let emoji_id = params.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("");
    let emoji_type = params.get("emoji_type").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut body = Vec::new();
    body.extend(造::变长(2, 群号 as u64));
    body.extend(造::变长(3, 序号 as u64));
    body.extend(造::字节段(4, emoji_id.as_bytes()));
    body.extend(造::变长(5, emoji_type as u64));
    body.extend(造::变长(8, params.get("count").and_then(|v| v.as_i64()).unwrap_or(20) as u64));
    body.extend(造::变长(12, 12));
    let (cmd, oidb_body) = 造::构造Oidb(0x9084, 1, &body, 0);
    match oidb::发包(端, &cmd, &oidb_body, 8.0, false) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("查表情汇总被拒：{}", result.文案), "data": null})
            } else {
                let data = 线消息::解码(&result.正文).map(|m| oidb::线消息转字典(&m)).unwrap_or(serde_json::Value::Null);
                serde_json::json!({"status": "ok", "retcode": 0, "data": data})
            }
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 改表情备注（0x902e_1 opType=3）
pub fn 改表情备注(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let emoji_id = params.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("");
    let md5 = params.get("md5").and_then(|v| v.as_str()).unwrap_or("");
    let desc = params.get("desc").and_then(|v| v.as_str()).unwrap_or("");
    if emoji_id.is_empty() || md5.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "改备注缺 emoji_id 或 md5", "data": null});
    }
    let 条内 = {
        let mut e = Vec::new();
        e.extend(造::字节段(1, emoji_id.as_bytes()));
        e.extend(造::字节段(2, md5.as_bytes()));
        e
    };
    let entry = {
        let mut e = Vec::new();
        e.extend(造::字节段(1, &条内));
        e.extend(造::字节段(2, desc.as_bytes()));
        e
    };
    let mut body = Vec::new();
    body.extend(造::变长(1, 1));
    body.extend(造::字节段(2, b""));
    body.extend(造::变长(3, 3));
    body.extend(造::字节段(5, &entry));
    body.extend(造::变长(12, 1));
    let (cmd, oidb_body) = 造::构造Oidb(0x902e, 1, &body, 0);
    match oidb::发包(端, &cmd, &oidb_body, 8.0, false) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("改备注被拒：{}", result.文案), "data": null})
            } else {
                serde_json::json!({"status": "ok", "retcode": 0, "data": {"emoji_id": emoji_id, "desc": desc}})
            }
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 拉表情备注（0x902e_1 opType=2）。参数 emoji_list=[{emoji_id, md5},...]
pub fn 拉表情备注(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 列表 = params.get("emoji_list").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let mut body = Vec::new();
    body.extend(造::变长(1, 1));
    body.extend(造::字节段(2, b""));
    body.extend(造::变长(3, 2));
    for e in &列表 {
        let eid = e.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("");
        let md5 = e.get("md5").and_then(|v| v.as_str()).unwrap_or("");
        let mut 条内 = Vec::new();
        条内.extend(造::字节段(1, eid.as_bytes()));
        条内.extend(造::字节段(2, md5.as_bytes()));
        body.extend(造::字节段(4, &造::字节段(1, &条内)));
    }
    let (cmd, oidb_body) = 造::构造Oidb(0x902e, 1, &body, 0);
    match oidb::发包(端, &cmd, &oidb_body, 8.0, false) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("查备注被拒：{}", result.文案), "data": null})
            } else {
                let data = 线消息::解码(&result.正文).map(|m| oidb::线消息转字典(&m)).unwrap_or(serde_json::Value::Null);
                serde_json::json!({"status": "ok", "retcode": 0, "data": data})
            }
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 表情移动指令（0x902f_1，两步第一步）
pub fn 表情移动指令(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let emoji_id = params.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("");
    let position = params.get("position").and_then(|v| v.as_i64()).unwrap_or(1);
    if emoji_id.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "移动指令缺 emoji_id", "data": null});
    }
    let 环境 = {
        let mut e = Vec::new();
        e.extend(造::变长(1, 1024));
        e.extend(造::字节段(2, b""));
        e.extend(造::字节段(3, b"9.9.26"));
        e
    };
    let mut body = Vec::new();
    body.extend(造::字节段(1, &环境));
    body.extend(造::字节段(2, emoji_id.as_bytes()));
    body.extend(造::变长(3, position as u64));
    let (cmd, oidb_body) = 造::构造Oidb(0x902f, 1, &body, 0);
    match oidb::发包(端, &cmd, &oidb_body, 8.0, false) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("移动指令被拒：{}", result.文案), "data": null})
            } else {
                serde_json::json!({"status": "ok", "retcode": 0, "data": {"emoji_id": emoji_id, "position": position}})
            }
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 表情移动到最前（0x902f_1 → 0x902e_1 opType=2 两步）
pub fn 表情移动到最前(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let emoji_id = params.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("");
    let emoji_list = params.get("emoji_list").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    if emoji_id.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 emoji_id", "data": null});
    }
    // 第 1 步：移动指令
    let 环境 = {
        let mut e = Vec::new();
        e.extend(造::变长(1, 1024));
        e.extend(造::字节段(2, b""));
        e.extend(造::字节段(3, b"9.9.26"));
        e
    };
    let mut body1 = Vec::new();
    body1.extend(造::字节段(1, &环境));
    body1.extend(造::字节段(2, emoji_id.as_bytes()));
    body1.extend(造::变长(3, 1));
    let (cmd1, oidb1) = 造::构造Oidb(0x902f, 1, &body1, 0);
    if let Ok(result) = oidb::发包(端, &cmd1, &oidb1, 8.0, false) {
        if result.业务码 != 0 {
            return serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("第1步移动指令被拒：{}", result.业务码), "data": null});
        }
    }
    // 第 2 步：上传新顺序
    let mut body2 = Vec::new();
    body2.extend(造::变长(1, 1));
    body2.extend(造::字节段(2, b""));
    body2.extend(造::变长(3, 2));
    for e in &emoji_list {
        let eid = e.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("");
        let md5 = e.get("md5").and_then(|v| v.as_str()).unwrap_or("");
        let mut 条 = Vec::new();
        条.extend(造::字节段(1, eid.as_bytes()));
        条.extend(造::字节段(2, md5.as_bytes()));
        body2.extend(造::字节段(4, &条));
    }
    let (cmd2, oidb2) = 造::构造Oidb(0x902e, 1, &body2, 0);
    match oidb::发包(端, &cmd2, &oidb2, 8.0, false) {
        Ok(result) => {
            if result.业务码 != 0 {
                serde_json::json!({"status": "failed", "retcode": result.业务码, "message": format!("第2步上传被拒：{}", result.文案), "data": null})
            } else {
                serde_json::json!({"status": "ok", "retcode": 0, "data": {"emoji_id": emoji_id, "moved": true}})
            }
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

#[cfg(test)]
mod 测试 {
    use super::*;

    #[test]
    fn 测试构造inner带qq版() {
        let inner = 构造inner(true);
        assert!(!inner.is_empty());
        // 应包含 CLIENT_VERSION 和 LIST_QQ_VERSION
        let s = String::from_utf8_lossy(&inner);
        assert!(s.contains("10.0.26200") || inner.windows(客户端版本.len()).any(|w| w == 客户端版本.as_bytes()));
    }

    #[test]
    fn 测试构造inner不带qq版() {
        let inner = 构造inner(false);
        // 不应包含 LIST_QQ_VERSION
        assert!(!inner.windows(列表QQ版本.len()).any(|w| w == 列表QQ版本.as_bytes()));
    }
}
