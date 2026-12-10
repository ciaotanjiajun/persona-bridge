//! 别名 / 顺手补 OneBot v11 标准动作 —— 一个动作十几行，别为它单起一套实现。
//!
//! 对照 Python 接口/别名.py。
//!
//! 这些接口看起来「没做」，其实能力早就在了，只是 OneBot 那边叫另一个名字：
//!
//! ```text
//!     get_version_info          → get_version（已在 account::取版本信息 直接注册）
//!     get_group_at_all_remain   → get_at_all_remain（已在 query::艾特全体剩余 注册别名）
//!     get_group_root_files      → get_group_files_by_folder（folder 固定 "/"）
//!     upload_private_file       → send_private_msg 带 file 段
//!     can_send_image / _record  → 恒 true（能力确实有，发图/发语音都实测过）
//! ```
//!
//! 约定：别名**不复制实现**，直接转调真身。这样以后改真身，别名自动跟着变。

use crate::actions::account;
use crate::actions::group_file;
use crate::actions::message;
use crate::oidb;
use crate::protocol::协议端;
use serde_json::json;

/// 能发图 —— 恒 true。发图（新图 highway 真上传 + 秒传）已实测。
pub fn 能发图(_端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    json!({"status": "ok", "retcode": 0, "data": {"yes": true}})
}

/// 能发语音 —— 恒 true。语音 PTT 已实测（commandId 群 1008 私聊 1007）。
pub fn 能发语音(_端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    json!({"status": "ok", "retcode": 0, "data": {"yes": true}})
}

/// 群根目录文件 = get_group_files_by_folder，folder 固定根目录 "/"。
///
/// ⚠ 坑：根目录必须传 "/"，传空串只回总数、entries 空。
/// OneBot 的根目录接口把两类分开给：files / folders。
pub fn 群根目录文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mut 参数 = params.clone();
    if let Some(obj) = 参数.as_object_mut() {
        obj.insert("folder".into(), json!("/"));
        obj.remove("folder_id");
    }
    let 结果 = group_file::群文件列表(端, &参数);
    // 把 data 数组拆成 {files, folders}
    if 结果.get("status").and_then(|v| v.as_str()) == Some("ok") {
        if let Some(条们) = 结果.get("data").and_then(|v| v.as_array()) {
            let files: Vec<&serde_json::Value> = 条们
                .iter()
                .filter(|x| x.get("type").and_then(|t| t.as_i64()) == Some(1))
                .collect();
            let folders: Vec<&serde_json::Value> = 条们
                .iter()
                .filter(|x| x.get("type").and_then(|t| t.as_i64()) != Some(1))
                .collect();
            let mut 出 = 结果.clone();
            if let Some(obj) = 出.as_object_mut() {
                obj.insert("data".into(), json!({"files": files, "folders": folders}));
            }
            return 出;
        }
    }
    结果
}

/// 私聊传文件 = 私聊发文件。参数：user_id · file（本地路径）· name（可选，只用于展示）。
pub fn 私聊传文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 路 = params
        .get("file")
        .or_else(|| params.get("path"))
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if 用户号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    if 路.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 file（本地路径）", "data": null});
    }
    let 转 = json!({
        "user_id": 用户号,
        "message": [{"type": "file", "data": {"file": 路}}],
    });
    message::发消息(端, &转)
}

/// NRM 那边叫 get_web_credentials，我们叫 get_cookies —— 名字不一样能力一样。
///
/// platform: qzone / qun / default → 按域名取，这里做映射。
pub fn 网页凭据(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 平台 = params
        .get("platform")
        .or_else(|| params.get("domain"))
        .and_then(|v| v.as_str())
        .unwrap_or("default")
        .to_lowercase();
    let 域名 = match 平台.as_str() {
        "qzone" => "qzone.qq.com",
        _ => "qun.qq.com",
    };
    account::取cookie(端, &json!({"domain": 域名}))
}

/// 加群请求列表（机器侧 get_group_requests）。
///
/// 两路合并：
///   1. SQLite 请求表（OneBot request 事件到达时 记请求 记的）—— 简单稳
///   2. OIDB 0x10c0（主收件箱）—— 服务端兜底，没事件也能拉到
pub fn 加群请求列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 条数 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(50);
    let mut 转: Vec<serde_json::Value> = Vec::new();
    if let Some(持) = &端.持久 {
        for r in 持.查请求(Some("group"), "pending", 条数) {
            转.push(json!({
                "flag": r.get("flag").and_then(|v| v.as_str()).unwrap_or(""),
                "user_id": r.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0),
                "nickname": r.get("comment").and_then(|v| v.as_str()).unwrap_or(""),
                "group_id": r.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0),
                "sub_type": r.get("sub_type").and_then(|v| v.as_str()).unwrap_or("add"),
                "time": r.get("time").and_then(|v| v.as_i64()).unwrap_or(0),
            }));
        }
    }
    if !转.is_empty() {
        return json!({"status": "ok", "retcode": 0, "data": 转, "来源": "请求表"});
    }
    // 走 OIDB 兜底（FetchGroupRequests 0x10c0_1）
    let 游标 = params.get("cursor").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 体 = crate::message_builder::变长(1, 条数 as u64);
    if 游标 != 0 {
        体.extend(crate::message_builder::变长(2, 游标 as u64));
    }
    let (cmd, body) = crate::message_builder::构造Oidb(0x10c0, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let 原 = oidb::线消息转字典(&crate::wire_format::线消息::解码(&r.正文).unwrap_or_else(|_| crate::wire_format::线消息::new()));
            // #1 重复请求条目：{1 sequence, 2 event_type, 4 群, 5 目标, 6 邀请人, 10 comment}
            let mut 转 = Vec::new();
            if let Ok(根) = crate::wire_format::线消息::解码(&r.正文) {
                for f in 根.全部字段() {
                    if f.字段号 != 1 {
                        continue;
                    }
                    let b = match &f.值 {
                        crate::wire_format::字段值::Bytes(b) => b.as_slice(),
                        _ => continue,
                    };
                    let 条 = match crate::wire_format::线消息::解码(b) {
                        Ok(m) => m,
                        Err(_) => continue,
                    };
                    let 取子 = |号: u32| -> Option<crate::wire_format::线消息> {
                        条.取bytes(号).and_then(|b| crate::wire_format::线消息::解码(b).ok())
                    };
                    let 群 = 取子(4);
                    let 目标 = 取子(5);
                    let 邀 = 取子(6);
                    let 目标uid = 目标.as_ref().and_then(|m| m.取string(1)).unwrap_or("").to_string();
                    // 目标 #1 是 uid（u_xxx），机器侧期望 user_id 是 uin —— 用持久化映射
                    let mut 目标uin: serde_json::Value = json!(目标uid.clone());
                    if 目标uid.starts_with("u_") {
                        if let Some(持) = &端.持久 {
                            if let Some(u) = 持.查uin(&目标uid) {
                                目标uin = json!(u);
                            }
                        }
                    }
                    转.push(json!({
                        "sequence": 条.取varint(1).unwrap_or(0),
                        "event_type": 条.取varint(2).unwrap_or(0),
                        "group_id": 群.as_ref().and_then(|m| m.取varint(1)).unwrap_or(0),
                        "group_name": 群.as_ref().and_then(|m| m.取string(2)).unwrap_or(""),
                        "user_id": 目标uin,
                        "uid": 目标uid,
                        "nickname": 目标.as_ref().and_then(|m| m.取string(2)).unwrap_or(""),
                        "invitor_id": 邀.as_ref().and_then(|m| m.取varint(1)).unwrap_or(0),
                        "invitor_nickname": 邀.as_ref().and_then(|m| m.取string(2)).unwrap_or(""),
                        "comment": 条.取string(10).unwrap_or(""),
                    }));
                    // 顺手记 uid 映射，方便后续 set_group_add_request 能用
                    if 目标uid.starts_with("u_") {
                        if let Some(持) = &端.持久 {
                            let uin = 目标
                                .as_ref()
                                .and_then(|m| m.取string(1))
                                .and_then(|s| {
                                    if s.starts_with("u_") {
                                        持.查uin(s)
                                    } else {
                                        s.parse::<i64>().ok()
                                    }
                                })
                                .unwrap_or(0);
                            if uin != 0 {
                                持.存uid(uin, &目标uid);
                            }
                        }
                    }
                }
            }
            json!({"status": "ok", "retcode": 0, "data": 转, "raw": 原})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群申请列表被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 好友申请列表 —— 从 SQLite 请求表拉 pending 的 friend request。
///
/// 参照物 NRM **没有主动拉的 OIDB**（QQ 只在 friend_request 事件到达时推）。
/// 我们就把事件记到请求表，这里再读出来。没数据就空列表 —— 不假装有。
pub fn 好友申请列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 持 = match &端.持久 {
        Some(p) => p,
        None => {
            return json!({"status": "failed", "retcode": 1500,
                "message": "持久化没起来（协议端.db 没建）", "data": []})
        }
    };
    let 条数 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(50);
    let 行 = 持.查请求(Some("friend"), "pending", 条数);
    let mut out = Vec::new();
    for r in 行 {
        out.push(json!({
            "flag": r.get("flag").and_then(|v| v.as_str()).unwrap_or(""),
            "user_id": r.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0),
            "nickname": r.get("comment").and_then(|v| v.as_str()).unwrap_or(""),
            "comment": r.get("comment").and_then(|v| v.as_str()).unwrap_or(""),
            "sub_type": r.get("sub_type").and_then(|v| v.as_str()).unwrap_or("add"),
            "time": r.get("time").and_then(|v| v.as_i64()).unwrap_or(0),
        }));
    }
    json!({"status": "ok", "retcode": 0, "data": out})
}
