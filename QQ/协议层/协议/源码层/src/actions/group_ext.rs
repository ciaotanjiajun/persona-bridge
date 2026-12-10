//! 群管剩余域 —— 精华 / 签到 / 荣誉 / 禁言名单 / 群申请 / 群公告
//!
//! 对照 Python 接口/群管.py 的后半段。分两类：
//! - **OIDB 直连**：精华(0xeac)、签到(0xeb7_1)、群申请列表(0x10c0_1)、群申请处理(0x10c8_1)
//! - **网页 CGI**：群公告(web.qun.qq.com announce)、精华列表(qun.qq.com group_digest)、
//!   群荣誉(qun.qq.com interactive/honorlist)、今日签到名单(qun.qq.com v2/signin/trpc)
//!
//! 网页那几个只认 p_skey（荣誉/精华/签到名单**不要 bkn**，公告要 skey 算 body bkn）。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::services::web_cred;
use serde_json::json;

/// 精华命令 0xeac：sub 1=设 / 2=撤
const 精华命令: u64 = 0xeac;

/// 从参数里拿 (群号, 序号, 随机)。优先 message_id（本地索引里有 序号+随机）。
fn 精华定位(端: &协议端, params: &serde_json::Value) -> Result<(i64, i64, i64), String> {
    let mut 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 序号 = params
        .get("sequence")
        .or_else(|| params.get("message_seq"))
        .and_then(|v| v.as_i64())
        .unwrap_or(0);
    let mut 随机 = params.get("random").and_then(|v| v.as_i64()).unwrap_or(0);
    if let Some(mid) = params.get("message_id").and_then(|v| v.as_i64()) {
        if let Some(记) = 端.持久.as_ref().and_then(|p| p.查索引(mid)) {
            if 群号 == 0 {
                群号 = 记.get("群号").and_then(|v| v.as_i64()).unwrap_or(0);
            }
            if 序号 == 0 {
                序号 = 记.get("序号").and_then(|v| v.as_i64()).unwrap_or(0);
            }
            if 随机 == 0 {
                随机 = 记.get("随机").and_then(|v| v.as_i64()).unwrap_or(0);
            }
        }
    }
    if 群号 == 0 || 序号 == 0 {
        return Err("缺 group_id / sequence（或给一条本地索引里有的 message_id）".to_string());
    }
    Ok((群号, 序号, 随机))
}

fn 发精华(端: &协议端, 子命令: u64, 群号: i64, 序号: i64, 随机: i64) -> Result<u32, String> {
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    体.extend(造::变长(2, 序号 as u64));
    体.extend(造::变长(3, 随机 as u64));
    let (cmd, body) = 造::构造Oidb(精华命令, 子命令, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => Ok(r.业务码),
        Err(e) => Err(format!("0xeac_{} 无应答：{}", 子命令, e)),
    }
}

/// 设群精华 set_essence_msg
pub fn 设群精华(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let (群号, 序号, 随机) = match 精华定位(端, params) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1400, "message": e, "data": null}),
    };
    match 发精华(端, 1, 群号, 序号, 随机) {
        Ok(0) => json!({"status": "ok", "retcode": 0,
            "data": {"group_id": 群号, "sequence": 序号, "random": 随机}}),
        Ok(码) => json!({"status": "failed", "retcode": 码,
            "message": format!("设精华被拒（业务码={}）", 码),
            "data": {"group_id": 群号, "sequence": 序号, "random": 随机}}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}

/// 撤群精华 delete_essence_msg
pub fn 撤群精华(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let (群号, 序号, 随机) = match 精华定位(端, params) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1400, "message": e, "data": null}),
    };
    match 发精华(端, 2, 群号, 序号, 随机) {
        Ok(0) => json!({"status": "ok", "retcode": 0, "data": {"group_id": 群号, "sequence": 序号}}),
        Ok(码) => json!({"status": "failed", "retcode": 码,
            "message": format!("撤精华被拒（业务码={}）", 码), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}

/// 群精华列表 get_essence_msg_list —— 走 qun.qq.com group_digest（不是 0xeac_0）
pub fn 群精华列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let (罐, 串, 调试) = web_cred::换cookie罐(端, "qun.qq.com");
    let 罐 = match 罐 {
        Some(x) => x,
        None => {
            return json!({"status": "failed", "retcode": 1404,
                "message": format!("拿不到 qun.qq.com 的 cookie（{}）",
                    调试.get("_原文").and_then(|v| v.as_str()).unwrap_or("p_skey 都没有")),
                "data": null})
        }
    };
    let 令牌 = web_cred::算令牌(罐.get("p_skey").or(罐.get("skey")).map(|s| s.as_str()).unwrap_or(""));
    let 起 = params.get("page_start").or_else(|| params.get("start")).and_then(|v| v.as_i64()).unwrap_or(0);
    let 限 = params.get("page_limit").or_else(|| params.get("count")).and_then(|v| v.as_i64()).unwrap_or(50);
    let 址 = format!(
        "https://qun.qq.com/cgi-bin/group_digest/digest_list?bkn={}&page_start={}&page_limit={}&group_code={}",
        令牌, 起, 限, 群号
    );
    let mut 头 = std::collections::HashMap::new();
    头.insert("Cookie".to_string(), 串);
    头.insert("User-Agent".to_string(), web_ua());
    let (码, 数据) = web_cred::取网页文本(&址, None, &头, 15);
    if 码 != 200 {
        return json!({"status": "failed", "retcode": 1500,
            "message": format!("群精华接口 HTTP {}：{}", 码, 短(&数据)), "data": null});
    }
    if 数据.get("retcode").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
        return json!({"status": "failed",
            "retcode": 数据.get("retcode").and_then(|v| v.as_i64()).unwrap_or(1),
            "message": format!("群精华被拒：{}",
                数据.get("retmsg").or(数据.get("retcode")).map(|v| v.to_string()).unwrap_or_default()),
            "data": {"原始": 数据}});
    }
    let 内 = 数据.get("data").cloned().unwrap_or(json!({}));
    let mut 条们 = Vec::new();
    for 条 in 内.get("msg_list").and_then(|v| v.as_array()).cloned().unwrap_or_default() {
        let mut 段们 = Vec::new();
        for 段 in 条.get("msg_content").and_then(|v| v.as_array()).cloned().unwrap_or_default() {
            if let Some(t) = 段.get("text").and_then(|v| v.as_str()) {
                段们.push(t.to_string());
            } else if 段.get("image_url").is_some() {
                段们.push("[图片]".to_string());
            } else if let Some(f) = 段.get("file_name").and_then(|v| v.as_str()) {
                段们.push(format!("[文件:{}]", f));
            } else if let Some(s) = 段.get("share_title").and_then(|v| v.as_str()) {
                段们.push(format!("[分享:{}]", s));
            }
        }
        条们.push(json!({
            "group_id": 条.get("group_code").and_then(|v| v.as_i64()).unwrap_or(群号),
            "message_seq": 条.get("msg_seq").and_then(|v| v.as_i64()).unwrap_or(0),
            "random": 条.get("msg_random").and_then(|v| v.as_i64()).unwrap_or(0),
            "sender_id": 条.get("sender_uin").and_then(|v| v.as_i64()).unwrap_or(0),
            "sender_name": 条.get("sender_nick").and_then(|v| v.as_str()).unwrap_or(""),
            "operator_id": 条.get("add_digest_uin").and_then(|v| v.as_i64()).unwrap_or(0),
            "operator_name": 条.get("add_digest_nick").and_then(|v| v.as_str()).unwrap_or(""),
            "time": 条.get("sender_time").and_then(|v| v.as_i64()).unwrap_or(0),
            "digest_time": 条.get("add_digest_time").and_then(|v| v.as_i64()).unwrap_or(0),
            "content": 段们.join(""),
            "can_be_removed": 条.get("can_be_removed").and_then(|v| v.as_bool()).unwrap_or(false),
            "片段": 条.get("msg_content").cloned().unwrap_or(json!([])),
        }));
    }
    json!({"status": "ok", "retcode": 0, "data": {
        "messages": 条们,
        "is_end": 内.get("is_end").and_then(|v| v.as_bool()).unwrap_or(false),
        "total": 内.get("total_count").and_then(|v| v.as_i64()).unwrap_or(条们.len() as i64),
    }})
}

/// 群签到 send_group_sign —— 0xeb7_1。uin/群号编码成**字符串**，不是 varint。
pub fn 群签到(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 自号 = 端.取自己账号();
    let 版本 = params.get("version").and_then(|v| v.as_str()).unwrap_or("9.0.90");
    let mut 内 = Vec::new();
    内.extend(造::字节段(1, 自号.as_bytes()));
    内.extend(造::字节段(2, 群号.to_string().as_bytes()));
    内.extend(造::字节段(3, 版本.as_bytes()));
    let 体 = 造::字节段(2, &内);
    let (cmd, body) = 造::构造Oidb(0xeb7, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0, "data": {"group_id": 群号}}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群签到被拒（业务码={}）", r.业务码), "data": {"group_id": 群号}}),
        Err(e) => json!({"status": "failed", "retcode": 1500,
            "message": format!("0xeb7_1 无应答：{}", e), "data": null}),
    }
}

/// 群禁言名单 get_group_shut_list —— 成员列表派生（无独立 cmd），过滤 shut_up_timestamp
pub fn 群禁言名单(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 出 = crate::actions::query::取群成员列表(端, &json!({"group_id": 群号}));
    if 出.get("status").and_then(|v| v.as_str()) != Some("ok") {
        return 出;
    }
    let 现在 = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let mut 名单 = Vec::new();
    if let Some(arr) = 出.get("data").and_then(|v| v.as_array()) {
        for m in arr {
            let 到期 = m.get("shut_up_timestamp").and_then(|v| v.as_i64()).unwrap_or(0);
            if 到期 > 现在 {
                名单.push(json!({
                    "user_id": m.get("user_id").cloned().unwrap_or(json!(0)),
                    "nickname": m.get("nickname").or(m.get("card")).and_then(|v| v.as_str()).unwrap_or(""),
                    "shut_up_time": 到期,
                }));
            }
        }
    }
    json!({"status": "ok", "retcode": 0,
        "data": 名单, "message": format!("共 {} 人禁言中", 名单.len())})
}

/// 群申请列表 get_group_system_msg —— 0x10c0_1 FetchGroupRequests
pub fn 群申请列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 条数 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(50);
    let 游标 = params.get("cursor").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 条数 as u64));
    if 游标 != 0 {
        体.extend(造::变长(2, 游标 as u64));
    }
    let (cmd, body) = 造::构造Oidb(0x10c0, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let data = crate::wire_format::线消息::解码(&r.正文)
                .map(|m| oidb::线消息转字典(&m))
                .unwrap_or(json!({}));
            json!({"status": "ok", "retcode": 0, "data": data})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群申请列表被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 群申请处理 set_group_add_request —— 0x10c8_1 SetGroupNotification
pub fn 群申请处理(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 序号 = params.get("sequence").and_then(|v| v.as_i64()).unwrap_or(0);
    let 同意 = params.get("approve").and_then(|v| v.as_bool()).unwrap_or(false);
    let 类型 = params.get("type").and_then(|v| v.as_i64()).unwrap_or(1);
    let 理由 = params.get("reason").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 序号 == 0 {
        return json!({"status": "failed", "retcode": 1400,
            "message": "缺 group_id / sequence", "data": null});
    }
    let mut 体内 = Vec::new();
    体内.extend(造::变长(1, 序号 as u64));
    体内.extend(造::变长(2, 类型 as u64));
    体内.extend(造::变长(3, 群号 as u64));
    体内.extend(造::字节段(4, 理由.as_bytes()));
    let mut 体 = Vec::new();
    体.extend(造::变长(1, if 同意 { 1 } else { 2 }));
    体.extend(造::字节段(2, &体内));
    let (cmd, body) = 造::构造Oidb(0x10c8, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0,
            "data": {"done": true, "approve": 同意}}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群申请处理被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

// ================================ 网页 CGI ================================

fn web_ua() -> String {
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36".to_string()
}

fn 短(v: &serde_json::Value) -> String {
    v.to_string().chars().take(200).collect()
}

/// POST 一个 web.qun.qq.com 的表单 CGI（body bkn=skey，URL bkn=p_skey）
fn 群网页(
    端: &协议端,
    路径: &str,
    表单: &serde_json::Value,
    来源: &str,
) -> Result<serde_json::Value, String> {
    let (罐, 串, 调试) = web_cred::换cookie罐(端, "qun.qq.com");
    let 罐 = 罐.ok_or_else(|| {
        format!(
            "拿不到 qun.qq.com 的 cookie（{}）",
            调试.get("_原文").and_then(|v| v.as_str()).unwrap_or("p_skey 都没有")
        )
    })?;
    let 体bkn = web_cred::算令牌(罐.get("skey").map(|s| s.as_str()).unwrap_or(""));
    let 址bkn = web_cred::算令牌(
        罐.get("p_skey")
            .or(罐.get("skey"))
            .map(|s| s.as_str())
            .unwrap_or(""),
    );
    let mut 头 = std::collections::HashMap::new();
    头.insert("Cookie".to_string(), 串);
    头.insert("Content-Type".to_string(), "application/x-www-form-urlencoded".to_string());
    头.insert("Referer".to_string(), 来源.to_string());
    头.insert("User-Agent".to_string(), web_ua());
    let mut 表 = 表单.clone();
    if let Some(obj) = 表.as_object_mut() {
        obj.insert("bkn".to_string(), json!(体bkn));
    }
    let 址 = format!("https://web.qun.qq.com/cgi-bin/announce/{}?bkn={}", 路径, 址bkn);
    let (码, 数据) = web_cred::取网页文本(&址, Some(&表.to_string()), &头, 15);
    if 码 != 200 {
        return Err(format!("群公告接口 HTTP {}：{}", 码, 短(&数据)));
    }
    Ok(数据)
}

/// 取群公告 get_group_notice
pub fn 取群公告(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 表单 = json!({
        "qid": 群号, "ft": 23,
        "s": params.get("start").and_then(|v| v.as_i64()).unwrap_or(-1),
        "n": params.get("count").and_then(|v| v.as_i64()).unwrap_or(20),
        "i": 1, "ni": 1,
    });
    match 群网页(端, "list_announce", &表单, "https://web.qun.qq.com/mannounce/index.html?_wv=1031&_bid=148") {
        Ok(数据) => {
            if 数据.get("ec").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
                let 说明 = 数据.get("em").or(数据.get("ec")).map(|v| v.to_string()).unwrap_or_default();
                return json!({"status": "failed",
                    "retcode": 数据.get("ec").and_then(|v| v.as_i64()).unwrap_or(1),
                    "message": format!("群公告被拒：{}", 说明), "data": {"原始": 数据}});
            }
            let mut 条们 = Vec::new();
            let arr = 数据.get("notice").or(数据.get("notices")).and_then(|v| v.as_array()).cloned().unwrap_or_default();
            for 条 in arr {
                条们.push(json!({
                    "id": 条.get("fid").or(条.get("id")).map(|v| v.to_string()).unwrap_or_default(),
                    "text": 条.get("msg").or(条.get("text")).and_then(|v| v.as_str()).unwrap_or(""),
                    "time": 条.get("t").or(条.get("time")).or(条.get("pubt")).and_then(|v| v.as_i64()).unwrap_or(0),
                    "pinned": 条.get("pinned").or(条.get("pin")).and_then(|v| v.as_i64()).unwrap_or(0) != 0,
                    "sender": 条.get("u").or(条.get("sender")).and_then(|v| v.as_str()).unwrap_or(""),
                }));
            }
            json!({"status": "ok", "retcode": 0, "data": {"notices": 条们}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}

/// 发群公告 send_group_notice
pub fn 发群公告(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 正文 = params.get("content").or_else(|| params.get("text")).and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 正文.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / content", "data": null});
    }
    let 设置 = json!({"is_show_edit_card": 0, "tip_window_type": 1, "confirm_required": 0});
    let 表单 = json!({
        "qid": 群号, "text": 正文,
        "pinned": params.get("pinned").and_then(|v| v.as_i64()).unwrap_or(0),
        "type": params.get("type").and_then(|v| v.as_i64()).unwrap_or(1),
        "settings": 设置.to_string(),
    });
    let 路径 = if params.get("to_new_members").and_then(|v| v.as_bool()).unwrap_or(false) {
        "add_qun_instruction"
    } else {
        "add_qun_notice"
    };
    match 群网页(端, 路径, &表单, "https://web.qun.qq.com/mannounce/index.html?_wv=1031&_bid=148") {
        Ok(数据) => {
            if 数据.get("ec").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
                return json!({"status": "failed",
                    "retcode": 数据.get("ec").and_then(|v| v.as_i64()).unwrap_or(1),
                    "message": format!("群公告被拒：{}",
                        数据.get("em").map(|v| v.to_string()).unwrap_or_default()), "data": null});
            }
            json!({"status": "ok", "retcode": 0,
                "data": {"notice_id": 数据.get("fid").map(|v| v.to_string()).unwrap_or_default()}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}

/// 删群公告 delete_group_notice（要 fid）
pub fn 删群公告(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let fid = params.get("notice_id").or_else(|| params.get("fid")).and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || fid.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / notice_id", "data": null});
    }
    let 表单 = json!({"qid": 群号, "fid": fid});
    match 群网页(端, "del_feed", &表单, "https://web.qun.qq.com/mannounce/index.html?_wv=1031&_bid=148") {
        Ok(数据) => {
            if 数据.get("ec").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
                return json!({"status": "failed",
                    "retcode": 数据.get("ec").and_then(|v| v.as_i64()).unwrap_or(1),
                    "message": format!("删公告被拒：{}",
                        数据.get("em").map(|v| v.to_string()).unwrap_or_default()), "data": null});
            }
            json!({"status": "ok", "retcode": 0, "data": {"原始": 数据}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}
