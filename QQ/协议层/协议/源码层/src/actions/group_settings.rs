//! 群管延伸域 —— 0x89a_0 settings 族 + 分类标签 + 管理员接验证 + 群待办 + 管理员细分权限
//!
//! 对照 Python 服务/群管/*.py + 接口/群管.py 后段。
//! **0x89a_0 (2202) 一个命令做多件事**，靠 settings 里不同字段号区分：
//!   #17 全员禁言 · #16 入群方式 · #23/#24 成员权限 · #35/#36 搜索开关 · #42/#43 新成员历史

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format::线消息;
use serde_json::json;

/// 发一个 0x89a_0 settings 包（体 { 1 群号, 2 settings, 12 保留? }）
fn 发89a(端: &协议端, 群号: i64, settings: &[u8], 保留: u64) -> serde_json::Value {
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    体.extend(造::字节段(2, settings));
    if 保留 != 0 {
        体.extend(造::变长(12, 保留));
    }
    let (cmd, body) = 造::构造Oidb(2202, 0, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let tip = 线消息::解码(&r.正文).ok().and_then(|g| g.取string(5).map(|s| s.to_string()));
            json!({"status": "ok", "retcode": 0, "data": {"ok": true, "tip": tip.unwrap_or_default()}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("0x89a_0 被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

// ================================ 成员权限（0x89a_0 settings #23/#24）================

/// 权限位（deny 位语义：设=禁止、清=允许）
fn 权限位(名: &str) -> Option<u64> {
    match 名 {
        "upload_album" => Some(0x1),
        "create_group" => Some(0x8000),
        "temporary_session" => Some(0x10000),
        _ => None,
    }
}

/// 设成员权限 set_group_member_permission —— 一次改一位
pub fn 设成员权限(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 位名 = params.get("permission").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 掩 = match 权限位(位名) {
        Some(x) => x,
        None => return json!({"status": "failed", "retcode": 1400,
            "message": "permission 要是 upload_album / create_group / temporary_session 之一", "data": null}),
    };
    let 当前 = params.get("current_privilege_flag").and_then(|v| v.as_i64()).unwrap_or(0) as u64;
    let 允许 = params.get("allow").and_then(|v| v.as_bool()).unwrap_or(true);
    let 新 = if 允许 { 当前 & !掩 } else { 当前 | 掩 };
    let mut settings = Vec::new();
    settings.extend(造::含零变长(23, 新));
    settings.extend(造::含零变长(24, 掩));
    // NRM 的 SetMemberPermission **不带 #12**（带了业务码 319）
    发89a(端, 群号, &settings, 0)
}

// ================================ 入群方式（0x89a_0 settings #16）================

/// 设入群方式 set_group_add_option
pub fn 设入群方式(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 类型 = params.get("add_type").and_then(|v| v.as_i64()).unwrap_or(0);
    if !matches!(类型, 0 | 1 | 2 | 3 | 4 | 5 | 55) {
        return json!({"status": "failed", "retcode": 1400, "message": "add_type 只能是 0/1/2/3/4/5/55", "data": null});
    }
    let wire = if 类型 == 55 { 5 } else { 类型 as u64 };
    let 题 = params.get("group_question").and_then(|v| v.as_str()).unwrap_or("");
    let 答 = params.get("group_answer").and_then(|v| v.as_str()).unwrap_or("");
    let mut settings = Vec::new();
    settings.extend(造::含零变长(16, wire));
    if matches!(类型, 4 | 5 | 55) {
        settings.extend(造::字节段(30, 题.as_bytes()));
        // type=4 留 answer；type=5/55 是"只发问题"，answer 清空
        settings.extend(造::字节段(31, if wire == 4 { 答.as_bytes() } else { b"" }));
    }
    发89a(端, 群号, &settings, 0)
}

// ================================ 新成员历史（0x89a_0 settings #42/#43）================

const 历史掩码: u64 = 0x4;

/// 设新成员可看历史 set_new_member_history_visibility
pub fn 设新成员历史(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 当前 = params.get("current_group_flag_ext4").and_then(|v| v.as_i64()).unwrap_or(0) as u64;
    let 允许 = params.get("visible").and_then(|v| v.as_bool()).unwrap_or(true);
    let 新 = if 允许 { 当前 | 历史掩码 } else { 当前 & !历史掩码 };
    let mut settings = Vec::new();
    settings.extend(造::含零变长(42, 新));
    settings.extend(造::含零变长(43, 历史掩码));
    发89a(端, 群号, &settings, 1)
}

// ================================ 搜索开关（0x89a_0 settings #35/#36）================

/// 设群搜索开关 set_group_search
pub fn 设群搜索开关(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let mut settings = Vec::new();
    if let Some(v) = params.get("no_finger_open").and_then(|v| v.as_i64()) {
        settings.extend(造::含零变长(35, v as u64));
    }
    if let Some(v) = params.get("no_code_finger_open").and_then(|v| v.as_i64()) {
        settings.extend(造::含零变长(36, v as u64));
    }
    if settings.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
            "message": "至少给一个：no_finger_open / no_code_finger_open（空 settings 是 no-op）", "data": null});
    }
    发89a(端, 群号, &settings, 0)
}

// ================================ 群分类标签（0x967d / 0x967e）================

fn 发分类标签(端: &协议端, 命令: u64, params: &serde_json::Value) -> serde_json::Value {
    let 名 = params.get("name").and_then(|v| v.as_str()).unwrap_or("");
    let 类 = params.get("group_class").and_then(|v| v.as_i64()).unwrap_or(1);
    if 名.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 name", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 类 as u64));
    体.extend(造::字节段(2, 名.as_bytes()));
    let (cmd, body) = 造::构造Oidb(命令, 0, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0, "data": {"ok": true}}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群分类标签被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 加群分类标签 add_group_tag
pub fn 加群分类标签(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    发分类标签(端, 0x967d, params)
}

/// 删群分类标签 delete_group_tag
pub fn 删群分类标签(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    发分类标签(端, 0x967e, params)
}

// ================================ 管理员接验证（0x904_1）================

/// 设管理员接验证 set_group_admin_receive_verify
pub fn 设管理员接验证(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || 用户号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / user_id", "data": null});
    }
    let 启用 = params.get("enable").and_then(|v| v.as_bool()).unwrap_or(true);
    let mut 操作 = Vec::new();
    操作.extend(造::变长(1, 用户号 as u64));
    操作.extend(造::变长(2, 1)); // authority
    操作.extend(造::变长(3, if 启用 { 1 } else { 0 }));
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    体.extend(造::字节段(2, &操作));
    let (cmd, body) = 造::构造Oidb(0x904, 1, &体, 1);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            // 回包 #2[]{ 1 uin } = 成功名单
            let mut 成功 = Vec::new();
            if let Ok(根) = 线消息::解码(&r.正文) {
                for f in 根.全部字段() {
                    if f.字段号 == 2 {
                        if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                            if let Ok(结果) = 线消息::解码(b) {
                                if let Some(u) = 结果.取varint(1) {
                                    成功.push(u);
                                }
                            }
                        }
                    }
                }
            }
            json!({"status": "ok", "retcode": 0, "data": {"successful_uins": 成功}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群管理员接验证被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

// ================================ 群待办 CRUD（0xf90_1/2/3）================

fn 群待办(端: &协议端, params: &serde_json::Value, 子命令: u64) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 序号 = params.get("message_seq").or_else(|| params.get("sequence")).and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || 序号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / message_seq", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    体.extend(造::变长(2, 序号 as u64));
    let (cmd, body) = 造::构造Oidb(0xf90, 子命令, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0,
            "data": {"group_id": 群号, "message_seq": 序号}}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群待办被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 设群待办 set_group_todo
pub fn 设群待办(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    群待办(端, params, 1)
}

/// 完成群待办 complete_group_todo
pub fn 完成群待办(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    群待办(端, params, 2)
}

/// 取消群待办 cancel_group_todo
pub fn 取消群待办(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    群待办(端, params, 3)
}

// ================================ 管理员细分权限（0x9c1c_2）================
// 真机实测（78物业）：get 通、set 业务码 319（服务端侧规则不匹配，不是构造错）。
// value：**1=启用 / 2=禁用**（不是 0/1）。

const 踢人每日上限: [i64; 7] = [0, 5, 10, 20, 50, 100, 200];

/// 设管理员细分权限 set_group_admin_permissions
pub fn 设管理员细分权限(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let uin = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || uin == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / user_id", "data": null});
    }
    let 撤 = params.get("recall_member_message").and_then(|v| v.as_bool());
    let 踢 = params.get("kick_member").and_then(|v| v.as_bool());
    let 每日 = params.get("kick_member_per_day").and_then(|v| v.as_i64());
    let 开关 = |开: bool| if 开 { 1u64 } else { 2 };
    let mut 项们: Vec<Vec<u8>> = Vec::new();
    if let Some(踢) = 踢 {
        let mut 项 = Vec::new();
        项.extend(造::变长(1, 1));
        项.extend(造::变长(2, 开关(踢)));
        if 踢 {
            match 每日 {
                Some(d) if 踢人每日上限.contains(&d) => {
                    let mut extra = Vec::new();
                    extra.extend(造::变长(1, d as u64));
                    项.extend(造::字节段(3, &extra));
                }
                _ => {
                    return json!({"status": "failed", "retcode": 1400,
                        "message": "kick_member=true 时 kick_member_per_day 必须是 0/5/10/20/50/100/200 之一",
                        "data": null})
                }
            }
        }
        项们.push(项);
    }
    if let Some(撤) = 撤 {
        let mut 项 = Vec::new();
        项.extend(造::变长(1, 2));
        项.extend(造::变长(2, 开关(撤)));
        项们.push(项);
    }
    if 项们.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
            "message": "至少给一个：kick_member / recall_member_message", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    体.extend(造::变长(2, uin as u64));
    for 项 in &项们 {
        体.extend(造::字节段(3, 项));
    }
    let (cmd, body) = 造::构造Oidb(39964, 2, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0, "data": {"ok": true}}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("管理员细分权限被拒（业务码={}，真机 319 是服务端规则不匹配）：{}", r.业务码, r.文案),
            "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}
