//! 群管写操作 —— 禁言/踢人/设管理/改名/退群/头衔/备注。
//!
//! 对照 Python 接口/群管.py + 服务/群管/*。写操作的目标一律先换成 **uid**：
//! QQ 现在只认 u_xxx，传 uin 会回业务码。
//!
//! 坑（从 Python 注释里对过来的）：
//! - 全员禁言 state 在子消息 **#17**（不是 #1），开=0xFFFFFFFF / 关=0
//! - 改群名片 targetName 在 body **#8**（不是 #2），空串=清名片必须显式发
//! - 改群名 targetName 在 body **#3**（不是 #1）
//! - 设头衔 expireTime -1=永久，#5/#7 都填头衔（QQ 两个字段都看）

use crate::message_builder as 造;
use crate::msgparse;
use crate::oidb;
use crate::protocol::协议端;
use serde_json::json;

/// uin → uid，缺就查群成员列表补一次。
fn 目标uid(端: &协议端, 群号: i64, uin: i64) -> Option<String> {
    // 1. 持久化映射
    if let Some(uid) = 端.持久.as_ref().and_then(|p| p.查uid(uin)) {
        return Some(uid);
    }
    // 2. 群成员列表
    let (cmd, body) = 造::构造群成员列表(群号, b"");
    if let Ok(r) = oidb::发包(端, &cmd, &body, 8.0, false) {
        if r.业务码 == 0 {
            let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
            let 成员们 = msgparse::解群成员列表(&r.正文, 自号);
            for m in &成员们 {
                if m.get("user_id").and_then(|v| v.as_i64()) == Some(uin) {
                    if let Some(uid) = m.get("uid").and_then(|v| v.as_str()) {
                        // 存到持久化，下次不用再查
                        if let Some(p) = &端.持久 {
                            p.存uid(uin, uid);
                        }
                        return Some(uid.to_string());
                    }
                }
            }
        }
    }
    None
}

/// 单人禁言 / 解禁 —— MuteMember 0x1253_1。
/// 请求 { 1 群号, 2 type=1, 3 body{ 1 uid, 2 duration(秒, 0=解禁) } }
pub fn 禁言(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || 用户 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / user_id", "data": null});
    }
    let uid = match 目标uid(端, 群号, 用户) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("还不知道 user_id={} 的 uid", 用户), "data": null}),
    };
    let 时长 = params.get("duration").and_then(|v| v.as_i64()).unwrap_or(0);
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, uid.as_bytes()));
        v.extend(造::变长(2, 时长 as u64));
        v
    };
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::变长(2, 1));
        v.extend(造::字节段(3, &内));
        v
    };
    let (cmd, body) = 造::构造Oidb(4691, 1, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 全员禁言开关 —— MuteAll 0x89a_0。
/// 请求 { 1 群号, 2 muteState{ 17 state: 开=0xFFFFFFFF / 关=0 } }
/// 注意 state 在子消息 **#17**（不是 #1）。
pub fn 全员禁言(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 开 = params.get("enable").and_then(|v| v.as_bool()).unwrap_or(true);
    let 状态: u64 = if 开 { 0xFFFFFFFF } else { 0 };
    // muteState{17 state} — 用变长含零（state 可能是 0，packed 编码会丢）
    let 状态体 = {
        let mut v = Vec::new();
        // #17 = varint，0 也要发（用 _变长含零 的语义：先编码 tag 再编码值）
        v.extend(造::变长(17, 状态));
        v
    };
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(2, &状态体));
        v
    };
    let (cmd, body) = 造::构造Oidb(2202, 0, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 踢出群成员 —— KickMember 0x8a0_1。
/// 请求 { 1 群号, 3 uid, 4 rejectAddRequest, 5 reason }
pub fn 踢人(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || 用户 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / user_id", "data": null});
    }
    let uid = match 目标uid(端, 群号, 用户) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("还不知道 user_id={} 的 uid", 用户), "data": null}),
    };
    let 拒加 = params.get("reject_add_request").and_then(|v| v.as_bool()).unwrap_or(false);
    let 理由 = params.get("reason").and_then(|v| v.as_str()).unwrap_or("");
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(3, uid.as_bytes()));
        v.extend(造::变长(4, if 拒加 { 1 } else { 0 }));
        v.extend(造::字节段(5, 理由.as_bytes()));
        v
    };
    let (cmd, body) = 造::构造Oidb(2208, 1, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 设置 / 取消群管理员 —— SetAdmin 0x1096_1。
/// 请求 { 1 群号, 2 uid, 3 isAdmin }
pub fn 设管理员(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || 用户 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / user_id", "data": null});
    }
    let uid = match 目标uid(端, 群号, 用户) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("还不知道 user_id={} 的 uid", 用户), "data": null}),
    };
    let 开 = params.get("enable").and_then(|v| v.as_bool()).unwrap_or(true);
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(2, uid.as_bytes()));
        v.extend(造::变长(3, if 开 { 1 } else { 0 }));
        v
    };
    let (cmd, body) = 造::构造Oidb(4246, 1, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 改群名片 —— RenameMember 0x8fc_3。
/// 请求 { 1 群号, 3 body{ 1 uid, **8** card } } — targetName 在 **#8**（不是 #2）。
/// 空串=清名片，必须显式发。
pub fn 改群名片(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || 用户 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / user_id", "data": null});
    }
    let uid = match 目标uid(端, 群号, 用户) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("还不知道 user_id={} 的 uid", 用户), "data": null}),
    };
    let 卡 = params.get("card").and_then(|v| v.as_str()).unwrap_or("");
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, uid.as_bytes()));
        v.extend(造::字节段(8, 卡.as_bytes())); // #8 不是 #2！
        v
    };
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(3, &内));
        v
    };
    let (cmd, body) = 造::构造Oidb(2300, 3, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 改群名 —— RenameGroup 0x89a_15。
/// 请求 { 1 群号, 2 body{ **3** name } } — targetName 在 body **#3**（不是 #1）。
pub fn 改群名(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 名 = params.get("group_name").or_else(|| params.get("name")).and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 名.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / group_name", "data": null});
    }
    let 内 = 造::字节段(3, 名.as_bytes()); // #3 不是 #1！
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(2, &内));
        v
    };
    let (cmd, body) = 造::构造Oidb(2202, 15, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 退出群聊 —— LeaveGroup 0x1097_1。请求只有 { 1 群号 }。
pub fn 退群(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 体 = 造::变长(1, 群号 as u64);
    let (cmd, body) = 造::构造Oidb(4247, 1, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 设群头衔 —— SpecialTitle 0x8fc_2。
/// 请求 { 1 群号, 3 body{ 1 uid, 5 title, 6 expireTime(-1=永久), 7 title } }
/// #5/#7 都填头衔（QQ 两个字段都看）。
pub fn 设头衔(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || 用户 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / user_id", "data": null});
    }
    let uid = match 目标uid(端, 群号, 用户) {
        Some(u) => u,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("还不知道 user_id={} 的 uid", 用户), "data": null}),
    };
    let 头衔 = params.get("special_title").and_then(|v| v.as_str()).unwrap_or("");
    let 永久 = params.get("permanent").and_then(|v| v.as_bool()).unwrap_or(true);
    let 过期: i64 = if 永久 { -1 } else { params.get("expire").and_then(|v| v.as_i64()).unwrap_or(0) };
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, uid.as_bytes()));
        v.extend(造::字节段(5, 头衔.as_bytes()));
        v.extend(造::变长(6, 过期 as u64)); // -1 = 永久（two's complement u64）
        v.extend(造::字节段(7, 头衔.as_bytes()));
        v
    };
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(3, &内));
        v
    };
    let (cmd, body) = 造::构造Oidb(2300, 2, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 群备注（只有自己看得到）—— SetGroupRemark 0xf16_1。
/// 请求 { 1 inner{ 1 groupId, 3 remark }, 12 field12=0 }
pub fn 设群备注(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 备注 = params.get("remark").or_else(|| params.get("content")).and_then(|v| v.as_str()).unwrap_or("");
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(3, 备注.as_bytes()));
        v
    };
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, &内));
        v.extend(造::变长(12, 0)); // field12=0
        v
    };
    let (cmd, body) = 造::构造Oidb(3862, 1, &体, 0);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}
