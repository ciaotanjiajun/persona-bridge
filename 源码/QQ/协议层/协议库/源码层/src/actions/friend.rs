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

// ============ 第 3 批：陌生申请（0xd69_0 / 3442）============

/// 解 0xd69_0 应答（OidbDoubtGetResp）→ {状态, 理由, 列表}
/// item #1 不同 QQ 版本类型不同（string uid / varint uin），两种都认。
fn _解陌生申请列表(正文: &[u8]) -> serde_json::Value {
    use crate::wire_format::{字段值, 线格式类型};
    let 根 = match crate::wire_format::线消息::解码(正文) { Ok(m) => m, Err(_) =>
        return json!({"状态": 0, "理由": "", "列表": []}) };
    let mut 状态 = 0u64;
    let mut 理由 = String::new();
    let mut 项字节们: Vec<Vec<u8>> = Vec::new();
    for f in 根.全部字段() {
        if f.字段号 == 2 {
            if let 字段值::Bytes(b) = &f.值 {
                if let Ok(内) = crate::wire_format::线消息::解码(b) {
                    for g in 内.全部字段() {
                        match (g.字段号, &g.值) {
                            (1, 字段值::Bytes(x)) => 项字节们.push(x.clone()),
                            (2, 字段值::Bytes(x)) => 理由 = String::from_utf8_lossy(x).to_string(),
                            _ => {}
                        }
                    }
                }
            }
        } else if f.字段号 == 1 {
            if let 字段值::Varint(v) = &f.值 { 状态 = *v; }
        }
    }
    let mut 项们 = Vec::new();
    for 字节 in 项字节们 {
        let 节点 = match crate::wire_format::线消息::解码(&字节) { Ok(m) => m, Err(_) => continue };
        let mut 项 = serde_json::Map::new();
        for f in 节点.全部字段() {
            match (f.字段号, &f.值) {
                (1, 字段值::Bytes(b)) => { 项.insert("uid".into(), json!(String::from_utf8_lossy(b))); }
                (2, 字段值::Bytes(b)) => { 项.insert("nick".into(), json!(String::from_utf8_lossy(b))); }
                (5, 字段值::Bytes(b)) => { 项.insert("msg".into(), json!(String::from_utf8_lossy(b))); }
                (6, 字段值::Bytes(b)) => { 项.insert("source".into(), json!(String::from_utf8_lossy(b))); }
                (7, 字段值::Bytes(b)) => { 项.insert("reason".into(), json!(String::from_utf8_lossy(b))); }
                (1, 字段值::Varint(v)) => { 项.insert("user_id".into(), json!(v)); }
                (3, 字段值::Varint(v)) => { 项.insert("age".into(), json!(v)); }
                (4, 字段值::Varint(v)) => { 项.insert("sex".into(), json!(v)); }
                (8, 字段值::Varint(v)) => { 项.insert("reqTime".into(), json!(v)); }
                (9, 字段值::Varint(v)) => { 项.insert("group_code".into(), json!(v)); }
                (10, 字段值::Varint(v)) => { 项.insert("comm_friend_num".into(), json!(v)); }
                _ => {}
            }
        }
        if !项.is_empty() { 项们.push(serde_json::Value::Object(项)); }
    }
    json!({"状态": 状态, "理由": 理由, "列表": 项们})
}

/// 陌生申请列表 get_doubt_friends_add_request（0xd69_0）
pub fn 陌生申请列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 条数 = params.get("count").and_then(|v| v.as_u64()).unwrap_or(20);
    let uk = params.get("cookie").and_then(|v| v.as_str()).unwrap_or("").as_bytes().to_vec();
    let (cmd, body) = 造::构造陌生申请列表(条数, &uk);
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => {
            let 解 = _解陌生申请列表(&r.正文);
            json!({"status": "ok", "retcode": 0,
                "data": {"requests": 解["列表"].clone(), "reason": 解["理由"].clone(),
                         "状态": 解["状态"].clone(), "字节数": r.正文.len()}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("陌生申请列表被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("{}", e), "data": null}),
    }
}

/// 陌生申请处理 set_doubt_friends_add_request（同意 3442 / 拒绝 3433）
pub fn 陌生申请处理(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uid = params.get("flag").or(params.get("user_id")).and_then(|v| v.as_str()).unwrap_or("");
    let uid = if uid.is_empty() {
        // flag/user_id 也可能是数字
        params.get("flag").or(params.get("user_id")).and_then(|v| v.as_i64())
            .map(|v| v.to_string()).unwrap_or_default()
    } else { uid.to_string() };
    if uid.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 flag 或 user_id", "data": null});
    }
    let 同意 = params.get("approve").and_then(|v| v.as_bool()).unwrap_or(true);
    let (cmd, body) = if 同意 { 造::构造陌生申请同意(&uid) } else { 造::构造陌生申请拒绝(&uid) };
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0,
            "data": {"done": true, "approve": 同意}}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("陌生申请处理被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("{}", e), "data": null}),
    }
}

// ================================ 好友域延伸（2026-12-10 搬）：按uid查资料 / 在线状态 / 单向好友 ================================

/// 按 uid 查资料 oidb_fetch_user_profile_by_uid —— 0xfe1_2 uid 形态（#1 写字节串，不带保留位）。
/// 省掉 uin→uid 那一步，uid 形如 u_xxx。
pub fn 按uid查资料(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uid = params.get("uid").or_else(|| params.get("user_id")).and_then(|v| v.as_str()).unwrap_or("");
    if !uid.starts_with("u_") {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 uid（形如 u_xxx）", "data": null});
    }
    let (资料, 错) = crate::actions::account::_查资料(端, uid);
    match 资料 {
        Some(项) => json!({"status": "ok", "retcode": 0, "data": 项}),
        None => json!({"status": "failed", "retcode": 1500, "message": format!("0xfe1_2 取资料失败：{}", 错), "data": null}),
    }
}

/// 在线状态 oidb_get_stranger_status —— 0xfe1_2 **uin 形态**（#1 写数字 uin + 保留位=1）。
/// 和取资料同命令同 sub，但 uin 形态要带 OidbBase #12 保留位（不带回 316）。
/// 属性码 27372 是「在线状态字」：v<=10 → status=v*10（10 在线/20 离开/30 忙碌…），否则扩展状态字。
pub fn 在线状态(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    use crate::wire_format as 线;
    use crate::wire_format::字段值;
    let uin = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if uin == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    let mut 体 = 造::变长(1, uin as u64);
    体.extend(造::字节段(3, &造::变长(1, 27372)));
    let (cmd, 外壳) = 造::构造Oidb(4065, 2, &体, 1); // 保留位=1（uin 形态 uinForm）
    match oidb::发包(端, &cmd, &外壳, 8.0, true) {
        Ok(r) if r.业务码 == 0 => {
            let 根 = match 线::线消息::解码(&r.正文) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "0xfe1_2 回包解不开", "data": null}) };
            let mut 值: Option<u64> = None;
            for f in 根.全部字段() {
                if f.字段号 != 1 { continue; }
                let 条目 = match &f.值 { 字段值::Bytes(b) => match 线::线消息::解码(b) { Ok(m) => m, Err(_) => continue }, _ => continue };
                for g in 条目.全部字段() {
                    if g.字段号 != 2 { continue; }
                    let 属性 = match &g.值 { 字段值::Bytes(b) => match 线::线消息::解码(b) { Ok(m) => m, Err(_) => continue }, _ => continue };
                    for h in 属性.全部字段() {
                        if h.字段号 != 1 { continue; }
                        let 一 = match &h.值 { 字段值::Bytes(b) => match 线::线消息::解码(b) { Ok(m) => m, Err(_) => continue }, _ => continue };
                        let 码 = 一.取varint(1).unwrap_or(0);
                        let 数 = 一.取varint(2).unwrap_or(0);
                        if 码 == 27372 { 值 = Some(数); }
                    }
                }
            }
            match 值 {
                Some(值) => {
                    let (状态, 扩展) = if 值 <= 10 { (值 * 10, 0) } else { (10, (值 & 0xFF00) + ((值 >> 16) & 0xFF)) };
                    json!({"status": "ok", "retcode": 0, "data": {"user_id": uin, "status": 状态, "ext_status": 扩展, "原始": 值}})
                }
                None => json!({"status": "failed", "retcode": 1404, "message": "回包里没有在线状态属性（可能对方隐身）", "data": null}),
            }
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码, "message": format!("在线状态被拒：{}", r.文案), "data": null}),
        Err(_) => json!({"status": "failed", "retcode": 1500, "message": "0xfe1_2 无应答", "data": null}),
    }
}

/// 单向好友 get_unidirectional_friend_list / oidb_get_unidirectional_friend_list —— 0xe17_0。
/// **两处照参照物**：
///   1. wireName 不是 `OidbSvcTrpcTcp.0xe17_0`，是 `MQUpdateSvc_com_qq_ti.web.OidbSvc.0xe17_0`。
///   2. 请求体是 `{ #2 subCommand, #3 json 字符串 }`（业务参数是 JSON 不是 protobuf）。
/// 回包 #3 业务码、#4 JSON（ActionStatus=OK 才算成功，rpt_block_list 是名单）。
pub fn 单向好友(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    use crate::wire_format as 线;
    use crate::wire_format::字段值;
    let 自己 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    if 自己 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "还不知道自己的账号", "data": null});
    }
    let 条数 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(99);
    let 请求 = json!({
        "uint64_uin": 自己.to_string(), "uint64_top": "0",
        "uint32_req_num": 条数.to_string(), "bytes_cookies": ""
    });
    let 命令 = "MQUpdateSvc_com_qq_ti.web.OidbSvc.0xe17_0";
    let mut 体 = 造::变长(2, 0);
    体.extend(造::字节段(3, 请求.to_string().as_bytes()));
    match oidb::发包(端, 命令, &体, 8.0, true) {
        Ok(r) => {
            // 回包：#3 业务码、#2 文案、#4 JSON
            let 根 = match 线::线消息::解码(&r.正文) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "单向好友回包解不开", "data": null}) };
            let mut 业务码 = 0u64;
            let mut 文案 = String::new();
            let mut 正文 = String::new();
            for f in 根.全部字段() {
                match (f.字段号, &f.值) {
                    (3, 字段值::Varint(v)) => 业务码 = *v,
                    (2, 字段值::Bytes(b)) => 文案 = String::from_utf8_lossy(b).to_string(),
                    (4, 字段值::Bytes(b)) => 正文 = String::from_utf8_lossy(b).to_string(),
                    _ => {}
                }
            }
            if 业务码 != 0 {
                return json!({"status": "failed", "retcode": 业务码, "message": format!("单向好友被拒：{}", 文案), "data": null});
            }
            let 解: serde_json::Value = serde_json::from_str(&正文).unwrap_or(json!({}));
            let 状态 = 解.get("ActionStatus").and_then(|v| v.as_str()).unwrap_or("");
            let 错误码 = 解.get("ErrorCode").and_then(|v| v.as_i64()).unwrap_or(0);
            if (状态 != "" && 状态 != "OK") || 错误码 != 0 {
                return json!({"status": "failed", "retcode": 错误码, "message": format!("单向好友查询失败：{}", 解.get("ErrorInfo").and_then(|v| v.as_str()).unwrap_or("")), "data": null});
            }
            let mut 出 = Vec::new();
            if let Some(名单) = 解.get("rpt_block_list").and_then(|v| v.as_array()) {
                for 项 in 名单 {
                    let mut 号 = 0i64;
                    for 键 in ["uint64_uin", "uin", "uint64_uid"] {
                        if let Some(值) = 项.get(键).and_then(|v| v.as_str()) {
                            if 值.chars().all(|c| c.is_ascii_digit()) && !值.is_empty() { 号 = 值.parse().unwrap_or(0); break; }
                        } else if let Some(值) = 项.get(键).and_then(|v| v.as_i64()) { 号 = 值; break; }
                    }
                    出.push(json!({"user_id": 号, "原始": 项}));
                }
            }
            json!({"status": "ok", "retcode": 0, "data": 出})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("{} 无应答：{}", 命令, e), "data": null}),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试在线状态构造保留位() {
        // 在线状态 uin 形态必须带 OidbBase #12 保留位=1，否则回 316
        let mut 体 = 造::变长(1, 12345u64);
        体.extend(造::字节段(3, &造::变长(1, 27372)));
        let (_cmd, 外壳) = 造::构造Oidb(4065, 2, &体, 1);
        let m = crate::wire_format::线消息::解码(&外壳).unwrap();
        assert_eq!(m.取varint(1), Some(4065));
        assert_eq!(m.取varint(12), Some(1)); // 保留位必须在
    }

    #[test]
    fn 测试按uid查资料不带保留位() {
        // uid 形态不设 uinForm，保留位不能带（带回不相干条目）
        let mut 体 = 造::字节段(1, b"u_abc");
        for 码 in crate::actions::account::资料键 {
            体.extend(造::字节段(3, &造::变长(1, 码)));
        }
        let (_cmd, 外壳) = 造::构造Oidb(4065, 2, &体, 0);
        let m = crate::wire_format::线消息::解码(&外壳).unwrap();
        assert_eq!(m.取varint(12), None); // 保留位=0 被变长省略，不出现
    }

    #[test]
    fn 测试单向好友JSON体() {
        // 单向好友体是 {#2 subCommand, #3 json}，json 里 req_num 是字符串数字
        let 请求 = json!({"uint64_uin": "10000", "uint64_top": "0", "uint32_req_num": "99", "bytes_cookies": ""});
        let mut 体 = 造::变长(2, 0);
        体.extend(造::字节段(3, 请求.to_string().as_bytes()));
        let m = crate::wire_format::线消息::解码(&体).unwrap();
        assert_eq!(m.取varint(2), None); // subCommand=0 被变长省略
        let json串 = m.取string(3).unwrap();
        let 解: serde_json::Value = serde_json::from_str(json串).unwrap();
        assert_eq!(解["uint32_req_num"], json!("99"));
        assert_eq!(解["uint64_uin"], json!("10000"));
    }
}
