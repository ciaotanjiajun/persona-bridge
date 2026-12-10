//! 好友域动作 —— 删好友/设备注/设分组/清备注/申请处理/陌生申请。
//!
//! 对照 Python 接口/好友.py + 编解码/消息构造.py 的构造函数。
//!
//! 坑（从 Python 注释里对过来的）：
//! - 设好友备注 target 是**两层**（{uin, uid}），不是单层
//! - 陌生申请列表请求是**两层**（外层 #1=1，内层 #1=条数 #2=游标）
//! - 好友申请处理 type: 3=同意 / 5=拒绝（不是 0/1）

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use serde_json::json;

/// uin → uid（简版：查持久化）
fn 取uid(端: &协议端, uin: i64) -> Option<String> {
    端.持久.as_ref().and_then(|p| p.查uid(uin))
}

/// 设好友备注 —— SetFriendRemark 0x912e_0。
/// OidbSetFriendRemark { 1: change{ 1: target{ 1: targetUin, 2: targetUid }, 2: remark },
///                       2: scene }
/// 注意 target 是**两层**（{uin, uid}）。
pub fn 设好友备注(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uin = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if uin == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    let uid = match 取uid(端, uin) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("不知道 user_id={} 的 uid", uin), "data": null}),
    };
    let 备注 = params.get("remark").or_else(|| params.get("备注")).and_then(|v| v.as_str()).unwrap_or("");
    let 场景 = params.get("scene").and_then(|v| v.as_i64()).unwrap_or(0);
    // target{1: uin, 2: uid}
    let 目标 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, uin as u64));
        v.extend(造::字节段(2, uid.as_bytes()));
        v
    };
    // change{1: target, 2: remark}
    let 变更 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, &目标));
        v.extend(造::字节段(2, 备注.as_bytes()));
        v
    };
    // {1: change, 2: scene}
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, &变更));
        v.extend(造::变长(2, 场景 as u64));
        v
    };
    let (cmd, body) = 造::构造Oidb(37166, 0, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 设好友分组 —— SetFriendCategory 0x1255_0。
/// { 1: uid, 2: categoryId }
pub fn 设好友分组(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uin = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if uin == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    let uid = match 取uid(端, uin) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("不知道 user_id={} 的 uid", uin), "data": null}),
    };
    let 组id = params.get("category_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, uid.as_bytes()));
        v.extend(造::变长(2, 组id as u64));
        v
    };
    let (cmd, body) = 造::构造Oidb(4693, 0, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 删好友 —— DeleteFriend 0x126b_0。
/// { 1: { 1: targetUid } }
pub fn 删好友(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uin = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if uin == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    let uid = match 取uid(端, uin) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("不知道 user_id={} 的 uid", uin), "data": null}),
    };
    let 内 = 造::字节段(1, uid.as_bytes());
    let 体 = 造::字节段(1, &内);
    let (cmd, body) = 造::构造Oidb(4715, 0, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 清好友备注 —— ClearFriendRemark 0x912f_0。
/// { 1: { 1: targetUid } }
pub fn 清好友备注(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uin = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if uin == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    let uid = match 取uid(端, uin) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("不知道 user_id={} 的 uid", uin), "data": null}),
    };
    let 内 = 造::字节段(1, uid.as_bytes());
    let 体 = 造::字节段(1, &内);
    let (cmd, body) = 造::构造Oidb(37167, 0, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 好友申请处理 —— 0xb65_2c (2909_44)。
/// { 1: type(3=同意/5=拒绝), 2: uid }
pub fn 好友申请处理(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uin = params.get("user_id").or_else(|| params.get("flag")).and_then(|v| v.as_i64()).unwrap_or(0);
    if uin == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    let uid = match 取uid(端, uin) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("不知道 user_id={} 的 uid", uin), "data": null}),
    };
    let 同意 = params.get("approve").and_then(|v| v.as_bool()).unwrap_or(true);
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, if 同意 { 3 } else { 5 }));
        v.extend(造::字节段(2, uid.as_bytes()));
        v
    };
    let (cmd, body) = 造::构造Oidb(2909, 44, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}
