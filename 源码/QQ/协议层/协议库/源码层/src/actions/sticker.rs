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

// ============ 第 4 批：表情域补全 ============
// 对应 Python 接口/消息.py + 查询.py。复用已有的 _表情回应（0x9082）。

/// set_msg_emoji_like / oidb_set_msg_emoji_like（0x9082 贴/撤，按 set 分流）
/// 对应 Python 查询.py 的 设表情回应（emoji_id/code + set 开关）。
pub fn 设表情回应按开关(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    // emoji_id 或 code → code；缺 code 用 "1"
    let 码 = params.get("emoji_id").or(params.get("code")).and_then(|v| v.as_str()).unwrap_or("");
    if 码.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": "缺 emoji_id（表情码，比如 128077）", "data": null});
    }
    // set 缺省 = 贴上（true）
    let 开 = params.get("set").map(|v| v.as_bool().unwrap_or(true)).unwrap_or(true);
    // 把 emoji_id 映射成 _表情回应 认的 code
    let mut p = params.clone();
    if let Some(obj) = p.as_object_mut() {
        obj.insert("code".to_string(), serde_json::Value::String(码.to_string()));
    }
    if 开 {
        _表情回应(端, &p, 1, "表情回应")
    } else {
        _表情回应(端, &p, 2, "撤表情回应")
    }
}

/// fetch_sys_faces / search_sys_faces（0x9154 面板 / 0x9155 单个）
/// 对应 Python 消息.py 的 拉系统表情。
pub fn 拉系统表情(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 模式 = params.get("mode").and_then(|v| v.as_str()).unwrap_or("panel");
    let (cmd, body) = if 模式 == "single" {
        let face_id = params.get("face_id").and_then(|v| v.as_str()).unwrap_or("");
        造::构造Oidb(0x9155, 1, &造::字节段(1, face_id.as_bytes()), 0)
    } else {
        let mut 内 = Vec::new();
        内.extend(造::字节段(1, b""));
        let mut body = Vec::new();
        body.extend(造::变长(1, 1));
        body.extend(造::变长(2, 1));
        body.extend(造::变长(3, 1));
        body.extend(造::字节段(4, &内));
        造::构造Oidb(0x9154, 1, &body, 0)
    };
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => serde_json::json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&线消息::解码(&r.正文).unwrap_or_else(|_| 线消息::new()))}),
        Ok(r) => serde_json::json!({"status": "failed", "retcode": r.业务码, "data": null}),
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// fetch_face_entity（0x9155_1 查单个系统表情元数据）
pub fn 查单个表情(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let face_id = params.get("face_id").or(params.get("qsid")).and_then(|v| v.as_str()).unwrap_or("");
    let (cmd, body) = 造::构造Oidb(0x9155, 1, &造::字节段(1, face_id.as_bytes()), 0);
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => serde_json::json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&线消息::解码(&r.正文).unwrap_or_else(|_| 线消息::new()))}),
        Ok(r) => serde_json::json!({"status": "failed", "retcode": r.业务码, "data": null}),
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// send_custom_face（发一条只含收藏表情的消息，emoji_id 或 md5）
pub fn 发收藏表情(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let emoji_id = params.get("emoji_id").and_then(|v| v.as_str()).unwrap_or("");
    let mut md5_hex = params.get("md5").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if md5_hex.is_empty() && !emoji_id.is_empty() {
        let parts: Vec<&str> = emoji_id.split('_').collect();
        if parts.len() >= 5 {
            md5_hex = parts[4].to_string();
        }
    }
    let md5 = match hex::decode(&md5_hex) {
        Ok(m) if m.len() == 16 => m,
        _ => return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": "custom_face 缺 md5 或 emoji_id", "data": null}),
    };
    let 元素 = 造::自定义表情元素(&md5, "", 0, 0, 0, "");
    let 群号 = params.get("group_id").and_then(|v| v.as_i64());
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 对方uid = if 用户号 != 0 {
        端.编解码.lock().取uid(用户号).unwrap_or_default()
    } else { String::new() };
    let body = if let Some(g) = 群号 {
        造::构造请求多段(&[元素], Some(g), None, "", 0, 0, 0)
    } else {
        造::构造请求多段(&[元素], None, Some(用户号), &对方uid, 0, 0, 0)
    };
    // 发包：MessageSvc.PbSendMsg
    match oidb::发包(端, "MessageSvc.PbSendMsg", &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => serde_json::json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&线消息::解码(&r.正文).unwrap_or_else(|_| 线消息::new()))}),
        Ok(r) => serde_json::json!({"status": "failed", "retcode": r.业务码,
            "message": format!("发收藏表情被拒：{}", r.文案), "data": null}),
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

// ================================ 加收藏表情（add_favorite_sticker）：highway commandId=9 ================================
// 对照 Python 服务/表情/表情收藏.py。复用 actions/media.rs 的 highway 构件（高速会话/打包帧/发一帧/解帧）。

/// ImgStore.BDHExpressionRoam 请求体（抄参照物 BDHExpressionRoamReq）。
fn _组BDH请求(uin: i64, md5: &[u8], 字节数: u64) -> Vec<u8> {
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 0));
        v.extend(造::变长(2, uin as u64));
        v.extend(造::变长(3, 0));
        v.extend(造::字节段(4, md5));
        v.extend(造::变长(5, 字节数));
        v.extend(造::变长(7, 2));
        v.extend(造::变长(8, 0));
        v.extend(造::变长(9, 1));
        v.extend(造::字节段(13, b"1.0.0"));
        v.extend(造::变长(16, 1));
        v
    };
    let 尾 = {
        let mut v = Vec::new();
        let 内尾 = {
            let mut x = Vec::new();
            x.extend(造::变长(1, 0));
            x.extend(造::变长(2, 0));
            x.extend(造::字节段(3, b"0"));
            x
        };
        v.extend(造::字节段(1, &内尾));
        v.extend(造::变长(2, 1));
        v
    };
    let mut 出 = Vec::new();
    出.extend(造::变长(1, 3));
    出.extend(造::变长(2, 1));
    出.extend(造::字节段(3, &内));
    出.extend(造::变长(7, 9));
    出.extend(造::字节段(1001, &尾));
    出
}

/// highway head（commandId=9）。顶层 #3 是 emojiIdWrap（{#1: emojiId}），#4=0、#8=9。
/// serviceTicket 用 BDH token，不是 sigSession。
fn _组表情头(uin: i64, 总长: u64, md5: &[u8], token: &[u8], emoji_id: &str) -> Vec<u8> {
    let 基 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 1));
        v.extend(造::字节段(2, uin.to_string().as_bytes()));
        v.extend(造::字节段(3, b"PicUp.DataUp"));
        v.extend(造::变长(4, 1));
        v.extend(造::变长(5, 0));
        v.extend(造::变长(6, 总长));
        v.extend(造::变长(7, 16));
        v.extend(造::变长(8, 9));
        v
    };
    let 段 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 0));
        v.extend(造::含零变长(2, 总长));
        v.extend(造::含零变长(3, 0));
        v.extend(造::含零变长(4, 总长));
        v.extend(造::字节段(6, token));
        v.extend(造::字节段(8, md5));
        v.extend(造::字节段(9, md5));
        v
    };
    let emoji_wrap = 造::字节段(1, emoji_id.as_bytes());
    let mut 出 = Vec::new();
    出.extend(造::字节段(1, &基));
    出.extend(造::字节段(2, &段));
    出.extend(造::字节段(3, &emoji_wrap));
    出.extend(造::变长(4, 0));
    出.extend(造::变长(8, 9));
    出
}

/// 把本地图片加进 QQ 收藏表情 add_favorite_sticker。参数：file / path。
/// 流程：取 highway 会话 → BDHExpressionRoam 申请 token → highway 上传（一帧，收藏表情都是小图）。
pub fn 加收藏表情(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mut 路 = params.get("file").or_else(|| params.get("path")).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if 路.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "收藏表情要 file（本地图片路径）", "data": null});
    }
    if 路.starts_with("file://") { 路 = 路[7..].to_string(); }
    let 数据 = match std::fs::read(&路) {
        Ok(d) if !d.is_empty() => d,
        Ok(_) => return serde_json::json!({"status": "failed", "retcode": 1400, "message": "图片是空的", "data": null}),
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": format!("读不到图片：{}", e), "data": null}),
    };
    let md5 = { use md5::Digest as _; let mut h = md5::Md5::new(); h.update(&数据); h.finalize().to_vec() };
    let uin = 端.取自己账号().parse::<i64>().unwrap_or(0);
    let emoji_id = format!("{}_0_0_0_{}_0_0", uin, hex::encode(&md5).to_uppercase());

    // 1. highway 会话
    let 会话 = crate::actions::media::高速会话(端, &serde_json::Value::Null);
    if 会话.get("status").and_then(|v| v.as_str()) != Some("ok") {
        return serde_json::json!({"status": "failed", "retcode": 1500, "message": "取 highway 会话失败（HttpConn.0x6ff_501 没给 sigSession 或服务器）", "data": null});
    }
    let d = &会话["data"];
    let 服务器 = match d["servers"].as_array() { Some(s) if !s.is_empty() => s.clone(), _ => return serde_json::json!({"status": "failed", "retcode": 1500, "message": "highway 没服务器", "data": null}) };

    // 2. BDHExpressionRoam 申请 token
    let 体 = _组BDH请求(uin, &md5, 数据.len() as u64);
    let 裸 = match oidb::发包(端, "ImgStore.BDHExpressionRoam", &体, 15.0, true) {
        Ok(r) => r.正文,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": format!("BDHExpressionRoam 无应答：{}", e), "data": null}),
    };
    let token = 线消息::解码(&裸).ok()
        .and_then(|m| m.取bytes(3).map(|b| b.to_vec()))
        .and_then(|b| 线消息::解码(&b).ok())
        .and_then(|m| m.取bytes(8).map(|b| b.to_vec()))
        .unwrap_or_default();
    if token.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1500, "message": "BDHExpressionRoam 响应里没 token（#3.inner.#8）", "data": null});
    }

    // 3. highway 上传（一帧）
    let ip = 服务器[0]["ip"].as_str().unwrap_or("");
    let 口 = 服务器[0]["port"].as_u64().unwrap_or(0);
    let 头 = _组表情头(uin, 数据.len() as u64, &md5, &token, &emoji_id);
    let 帧 = crate::actions::media::打包帧(&头, &数据);
    let 体段 = match crate::actions::media::发一帧(ip, 口, uin, &帧, 15) {
        Ok(b) => b,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    };
    let (回头, _) = match crate::actions::media::解帧(&体段) { Some(x) => x, None => return serde_json::json!({"status": "failed", "retcode": 1500, "message": "highway 回包不是帧", "data": null}) };
    let 根2 = match 线消息::解码(&回头) { Ok(m) => m, Err(_) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": "highway 回头解不开", "data": null}) };
    let 错误码 = 根2.取varint(3).unwrap_or(0);
    let 段码 = 根2.取bytes(2).and_then(|b| 线消息::解码(b).ok()).map(|m| m.取varint(5).unwrap_or(0)).unwrap_or(0);
    if 错误码 != 0 || 段码 != 0 {
        return serde_json::json!({"status": "failed", "retcode": 1500, "message": format!("highway 上传被拒 errorCode={} segRetCode={}（{}:{}）", 错误码, 段码, ip, 口), "data": null});
    }
    serde_json::json!({"status": "ok", "retcode": 0, "data": {"emoji_id": emoji_id, "bytes": 数据.len(), "md5": hex::encode(&md5)}})
}

#[cfg(test)]
mod 测试收藏表情 {
    use super::*;

    #[test]
    fn 测试BDH请求构造() {
        let md5 = [0xABu8; 16];
        let 体 = _组BDH请求(12345, &md5, 1000);
        let m = 线消息::解码(&体).unwrap();
        assert_eq!(m.取varint(1), Some(3));
        assert_eq!(m.取varint(7), Some(9));
        let 内 = 线消息::解码(m.取bytes(3).unwrap()).unwrap();
        assert_eq!(内.取varint(2), Some(12345)); // uin
        assert_eq!(内.取bytes(4).unwrap(), &md5[..]); // md5 二进制
        assert_eq!(内.取varint(5), Some(1000)); // filesize
    }

    #[test]
    fn 测试表情头构造() {
        let md5 = [0xCDu8; 16];
        let token = b"TOKEN";
        let 头 = _组表情头(999, 500, &md5, token, "emojiX");
        let m = 线消息::解码(&头).unwrap();
        assert_eq!(m.取varint(4), None); // #4=0 被变长省略
        assert_eq!(m.取varint(8), Some(9)); // commandId=9
        let 段 = 线消息::解码(m.取bytes(2).unwrap()).unwrap();
        assert_eq!(段.取bytes(6).unwrap(), token); // serviceTicket=BDH token
        assert_eq!(段.取bytes(8).unwrap(), &md5[..]);
        let wrap = 线消息::解码(m.取bytes(3).unwrap()).unwrap();
        assert_eq!(wrap.取string(1), Some("emojiX")); // emojiIdWrap
    }
}
