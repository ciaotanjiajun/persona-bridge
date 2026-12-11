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

// ================================ 群管延伸（2026-12-10）：群扩展信息 + 群头像 ================================

/// 群的扩展开关 oidb_fetch_group_ext_info —— 0xef0_1（uinForm → 保留位=1）。
/// 请求 { 1 groupCodes[], 2 filter{ 1 inviteRobotMemberSwitch, 2 inviteRobotMemberExamine } }。
/// 回包 items[]{ 1 群号, 2 resultCode, 3 ext{ 1 开关, 2 审核 } }。
pub fn 群扩展信息(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    use crate::wire_format::字段值;
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 过滤 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 1));
        v.extend(造::变长(2, 1));
        v
    };
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    体.extend(造::字节段(2, &过滤));
    let (cmd, 外壳) = 造::构造Oidb(3824, 1, &体, 1); // 保留位=1
    match oidb::发包(端, &cmd, &外壳, 8.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return json!({"status": "failed", "retcode": r.业务码, "message": format!("群扩展信息被拒：{}", r.文案), "data": null});
            }
            let 根 = crate::wire_format::线消息::解码(&r.正文).unwrap_or_else(|_| crate::wire_format::线消息::new());
            let mut 条目 = Vec::new();
            for f in 根.全部字段() {
                if f.字段号 != 1 { continue; }
                let 条 = match &f.值 { 字段值::Bytes(b) => match crate::wire_format::线消息::解码(b) { Ok(m) => m, Err(_) => continue }, _ => continue };
                let 扩展 = 条.取bytes(3).and_then(|b| crate::wire_format::线消息::解码(b).ok());
                let 扩展 = 扩展.as_ref();
                条目.push(json!({
                    "group_id": 条.取varint(1).unwrap_or(0),
                    "result_code": 条.取varint(2).unwrap_or(0),
                    "robot_member_switch": 扩展.and_then(|e| e.取varint(1)).unwrap_or(0),
                    "robot_member_examine": 扩展.and_then(|e| e.取varint(2)).unwrap_or(0),
                }));
            }
            json!({"status": "ok", "retcode": 0, "data": 条目})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("群扩展信息无应答：{}", e), "data": null}),
    }
}

/// 把本地图片设成群头像 set_group_portrait —— 纯 highway 上传，命令号 3000。
/// 扩展 GroupAvatarExtra{1:101, 2:群号, 3:{1:1}, 5:3, 6:1}，传完就生效，没有后续 OIDB 提交。
/// ⚠ 换头像全群可见且旧头像拿不回来。
pub fn 改群头像(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 路 = params.get("file").or_else(|| params.get("path")).and_then(|v| v.as_str()).unwrap_or("").to_string();
    if 群号 == 0 || 路.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file（本地图片路径）", "data": null});
    }
    if 路.starts_with("file://") { 路 = 路[7..].to_string(); }
    let 路 = std::fs::canonicalize(&路).map(|p| p.to_string_lossy().to_string()).unwrap_or(路);
    let 数据 = match std::fs::read(&路) {
        Ok(d) if !d.is_empty() => d,
        Ok(_) => return json!({"status": "failed", "retcode": 1400, "message": "图片是空的", "data": null}),
        Err(_) => return json!({"status": "failed", "retcode": 1404, "message": format!("本地找不到这个文件：{}", 路), "data": null}),
    };
    use md5::Digest as _;
    let 文件md5 = { let mut h = md5::Md5::new(); h.update(&数据); h.finalize().to_vec() };
    let uin = 端.取自己账号().parse::<i64>().unwrap_or(0);
    let 会话 = crate::actions::media::高速会话(端, &serde_json::Value::Null);
    if 会话.get("status").and_then(|v| v.as_str()) != Some("ok") {
        return json!({"status": "failed", "retcode": 1500, "message": "取 highway 会话失败（HttpConn.0x6ff_501 没给 sigSession）", "data": null});
    }
    let d = &会话["data"];
    let sig: Vec<u8> = d["sigSession"].as_array().map(|a| a.iter().filter_map(|v| v.as_u64()).map(|v| v as u8).collect()).unwrap_or_default();
    let 服务器 = match d["servers"].as_array() { Some(s) if !s.is_empty() => s.clone(), _ => return json!({"status": "failed", "retcode": 1500, "message": "highway 没服务器", "data": null}) };
    let 扩展 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 101));
        v.extend(造::变长(2, 群号 as u64));
        v.extend(造::字节段(3, &造::变长(1, 1)));
        v.extend(造::变长(5, 3));
        v.extend(造::变长(6, 1));
        v
    };
    let 总长 = 数据.len() as u64;
    const 块大小: usize = 1024 * 1024;
    let mut 序号 = 0u64;
    let mut 起点 = 0usize;
    while 起点 < 数据.len() {
        let 块 = &数据[起点..std::cmp::min(起点 + 块大小, 数据.len())];
        let 块md5 = crate::actions::media::算md5(块);
        let mut 错们 = Vec::new();
        let mut 成功 = false;
        for s in &服务器 {
            let ip = s["ip"].as_str().unwrap_or("");
            let 口 = s["port"].as_u64().unwrap_or(0);
            let 头 = crate::actions::media::组头(uin, 3000, 总长, 起点 as u64, 块.len() as u64, &块md5, &文件md5, &sig, &扩展, 序号);
            let 帧 = crate::actions::media::打包帧(&头, 块);
            match crate::actions::media::发一帧(ip, 口, uin, &帧, 40) {
                Ok(体段) => {
                    let 回头 = crate::actions::media::解帧(&体段).map(|(h, _)| h);
                    match 回头 {
                        Some(回头) => {
                            let 根 = crate::wire_format::线消息::解码(&回头).unwrap_or_else(|_| crate::wire_format::线消息::new());
                            let 错误码 = 根.取varint(3).unwrap_or(0);
                            let 段码 = 根.取bytes(2).and_then(|b| crate::wire_format::线消息::解码(b).ok()).map(|m| m.取varint(5).unwrap_or(0)).unwrap_or(0);
                            if 错误码 == 0 && 段码 == 0 { 成功 = true; break; }
                            错们.push(format!("{}:{} errorCode={} segRetCode={}", ip, 口, 错误码, 段码));
                        }
                        None => 错们.push(format!("{}:{} 回包不是 highway 帧", ip, 口)),
                    }
                }
                Err(e) => 错们.push(format!("{}:{} {}", ip, 口, e)),
            }
        }
        if !成功 {
            return json!({"status": "failed", "retcode": 1500, "message": format!("群头像第 {} 块失败（offset={}/{}）：{}", 序号 + 1, 起点, 总长, 错们.join(" | ")), "data": null});
        }
        起点 += 块.len();
        序号 += 1;
    }
    json!({"status": "ok", "retcode": 0, "data": {"群号": 群号, "字节": 总长, "块数": 序号, "md5": hex::encode(&文件md5)}})
}

#[cfg(test)]
mod 测试群管延伸 {
    use super::*;

    #[test]
    fn 测试群扩展信息构造() {
        let 过滤 = {
            let mut v = Vec::new();
            v.extend(造::变长(1, 1));
            v.extend(造::变长(2, 1));
            v
        };
        let mut 体 = Vec::new();
        体.extend(造::变长(1, 888));
        体.extend(造::字节段(2, &过滤));
        let (cmd, 外壳) = 造::构造Oidb(3824, 1, &体, 1);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0xef0_1");
        let m = crate::wire_format::线消息::解码(&外壳).unwrap();
        assert_eq!(m.取varint(12), Some(1)); // uinForm 保留位
        let body = crate::wire_format::线消息::解码(m.取bytes(4).unwrap()).unwrap();
        assert_eq!(body.取varint(1), Some(888)); // groupCodes[0]
        let filt = crate::wire_format::线消息::解码(body.取bytes(2).unwrap()).unwrap();
        assert_eq!(filt.取varint(1), Some(1));
        assert_eq!(filt.取varint(2), Some(1));
    }

    #[test]
    fn 测试群头像扩展构造() {
        let 扩展 = {
            let mut v = Vec::new();
            v.extend(造::变长(1, 101));
            v.extend(造::变长(2, 777));
            v.extend(造::字节段(3, &造::变长(1, 1)));
            v.extend(造::变长(5, 3));
            v.extend(造::变长(6, 1));
            v
        };
        let m = crate::wire_format::线消息::解码(&扩展).unwrap();
        assert_eq!(m.取varint(1), Some(101)); // type=群头像
        assert_eq!(m.取varint(2), Some(777)); // 群号
        assert_eq!(m.取varint(5), Some(3));
        assert_eq!(m.取varint(6), Some(1));
    }
}

// ================================ 网页抓取收尾：群荣誉 + 今日签到名单 ================================
// 对照 Python 接口/群管.py 取群荣誉 + 群今日签到名单。只认 p_skey（荣誉/签到名单不要 bkn，签到 URL 要 g_tk=p_skey）。


/// 群荣誉 get_group_honor_info / oidb_get_group_honor_info —— qun.qq.com/interactive/honorlist。
/// GET HTML，解析 `window.__INITIAL_STATE__=(...);` JSON，取 talkativeList/actorList。
/// 参数：group_id · type（talkative/performer/legend/emotion/all，默认 all）。
pub fn 取群荣誉(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 类型 = params.get("type").and_then(|v| v.as_str()).unwrap_or("all").trim().to_lowercase();
    let 想要: Vec<u64> = match 类型.as_str() {
        "talkative" => vec![1],
        "performer" => vec![2],
        "legend" => vec![3],
        "emotion" => vec![6],
        _ => vec![1, 2, 3, 6],
    };
    let (罐, 串, 调试) = web_cred::换cookie罐(端, "qun.qq.com");
    let 罐 = match 罐 { Some(g) => g, None => return json!({"status": "failed", "retcode": 1403, "message": format!("拿不到 qun.qq.com 的 cookie：{}", 调试), "data": null}) };
    let _ = 罐;

    let mut 头 = std::collections::HashMap::new();
    头.insert("Cookie".to_string(), 串);
    头.insert("User-Agent".to_string(), "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36".to_string());
    头.insert("Referer".to_string(), "https://qun.qq.com/".to_string());

    let 拉 = |类型号: u64| -> (Option<serde_json::Value>, String) {
        let 址 = format!("https://qun.qq.com/interactive/honorlist?gc={}&type={}", 群号, 类型号);
        let 文本 = crate::services::web_cred::_取网页原文(&址, &头, 15);
        match 文本 {
            Some(文) => {
                let re = regex_提取(&文, "window.__INITIAL_STATE__=", ";");
                match re {
                    Some(js) => {
                        match serde_json::from_str::<serde_json::Value>(js.trim()) {
                            Ok(raw) => {
                                let 列 = if 类型号 == 1 { raw.get("talkativeList") } else { raw.get("actorList") };
                                (Some(列.cloned().unwrap_or(json!([]))), String::new())
                            }
                            Err(e) => (None, format!("__INITIAL_STATE__ 不是 JSON：{}", e)),
                        }
                    }
                    None => (None, "页面里没找到 __INITIAL_STATE__（可能被风控）".to_string()),
                }
            }
            None => (None, "HTTP 请求失败".to_string()),
        }
    };

    let mut 结果 = json!({
        "group_id": 群号, "current_talkative": serde_json::Value::Null,
        "talkative_list": [], "performer_list": [], "legend_list": [], "emotion_list": [], "strong_newbie_list": []
    });
    let mut 错们 = Vec::new();
    for 号 in 想要 {
        let (列, 错) = 拉(号);
        if !错.is_empty() { 错们.push(format!("type={}: {}", 号, 错)); continue; }
        let 条们: Vec<serde_json::Value> = 列.and_then(|v| v.as_array().cloned()).unwrap_or_default()
            .iter()
            .map(|i| json!({
                "user_id": i.get("uin").and_then(|v| v.as_i64()).unwrap_or(0),
                "nickname": i.get("name").and_then(|v| v.as_str()).unwrap_or(""),
                "avatar": i.get("avatar").and_then(|v| v.as_str()).unwrap_or(""),
                "description": i.get("desc").and_then(|v| v.as_str()).unwrap_or(""),
            }))
            .collect();
        match 号 {
            1 => {
                if let Some(首) = 条们.first() { 结果["current_talkative"] = 首.clone(); }
                结果["talkative_list"] = json!(条们);
            }
            2 => 结果["performer_list"] = json!(条们),
            3 => 结果["legend_list"] = json!(条们),
            6 => 结果["emotion_list"] = json!(条们),
            _ => {}
        }
    }
    let 全空 = ["talkative_list", "performer_list", "legend_list", "emotion_list"]
        .iter().all(|k| 结果[k].as_array().map(|a| a.is_empty()).unwrap_or(true));
    if !错们.is_empty() && 全空 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("群荣誉全部拉取失败：{}", 错们.join("; ")), "data": null});
    }
    json!({"status": "ok", "retcode": 0, "data": 结果})
}

/// 从文本里取 [起] 到 [止] 之间的子串（贪婪到最后一个止，照 Python re.search 的 .*?）。
fn regex_提取<'a>(文: &'a str, 起: &str, 止: &str) -> Option<&'a str> {
    let s = 文.find(起)? + 起.len();
    let e = 文[s..].find(止)? + s;
    Some(&文[s..e])
}

/// 今日群打卡名单 get_group_signed_list —— qun.qq.com/v2/signin/trpc/GetDaySignedList。
/// POST JSON + Cookie(p_skey) + g_tk=p_skey。回 response.page 缺失=凭据失效，response.data.infos 是名单。
pub fn 群今日签到名单(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 自己 = 端.取自己账号();
    if 自己.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "还不知道自己的账号", "data": null});
    }
    let mut 日 = params.get("date").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if 日.is_empty() {
        日 = chrono_今日();
    }
    let (罐, 串, 调试) = web_cred::换cookie罐(端, "qun.qq.com");
    let 罐 = match 罐 { Some(g) => g, None => return json!({"status": "failed", "retcode": 1500, "message": format!("拿不到 qun.qq.com 的 cookie（{}）", 调试), "data": null}) };
    let p_skey = 罐.get("p_skey").or_else(|| 罐.get("skey")).cloned().unwrap_or_default();
    let gtk = web_cred::算令牌(&p_skey);

    let mut 头 = std::collections::HashMap::new();
    头.insert("Cookie".to_string(), 串);
    头.insert("Content-Type".to_string(), "application/json".to_string());
    头.insert("User-Agent".to_string(), "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36".to_string());

    let 载荷 = json!({
        "dayYmd": 日, "offset": 0, "limit": 100, "uid": 自己, "groupId": 群号.to_string()
    });
    let 址 = format!("https://qun.qq.com/v2/signin/trpc/GetDaySignedList?g_tk={}", gtk);
    let (码, 数据) = web_cred::取网页文本(&址, Some(&载荷.to_string()), &头, 15);
    if 码 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("qun.qq.com 签到 HTTP {}：{}", 码, 数据), "data": null});
    }
    let 页 = 数据.get("response").and_then(|v| v.get("page"));
    if 页.is_none() {
        return json!({"status": "failed", "retcode": 1500, "message": "签到接口回包里没有 response.page（凭据失效？）", "data": 数据});
    }
    let 条们 = 数据.get("response").and_then(|v| v.get("data")).and_then(|v| v.get("infos")).and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let 名单: Vec<serde_json::Value> = 条们.iter().map(|条| json!({
        "user_id": 条.get("uin").and_then(|v| v.as_i64()).unwrap_or(0),
        "nick": 条.get("nick").and_then(|v| v.as_str()).unwrap_or(""),
        "time": 条.get("time").and_then(|v| v.as_i64()).unwrap_or(0),
        "rank": 条.get("rank").and_then(|v| v.as_i64()).unwrap_or(0),
    })).collect();
    let 共 = 名单.len();
    json!({"status": "ok", "retcode": 0, "data": 名单, "message": format!("共 {} 人签到", 共)})
}

/// 取今天的 YYYYMMDD（本地时区）。
fn chrono_今日() -> String {
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    // 简化：用 UTC 近似（本地时区差异不影响签到日的容错，Python 那边也是 strftime 本地）
    let 秒 = now + 8 * 3600; // 东八区近似
    let 日序 = 秒 / 86400;
    // 1970-01-01 起算年月日（公历，够用）
    let mut 年 = 1970i64;
    let mut 剩 = 日序 as i64;
    loop {
        let 闰 = (年 % 4 == 0 && 年 % 100 != 0) || 年 % 400 == 0;
        let 天 = if 闰 { 366 } else { 365 };
        if 剩 < 天 { break; }
        剩 -= 天;
        年 += 1;
    }
    let 闰 = (年 % 4 == 0 && 年 % 100 != 0) || 年 % 400 == 0;
    let 月天 = [31, if 闰 { 29 } else { 28 }, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    let mut 月 = 0usize;
    while 剩 >= 月天[月] { 剩 -= 月天[月]; 月 += 1; }
    format!("{:04}{:02}{:02}", 年, 月 + 1, 剩 + 1)
}

#[cfg(test)]
mod 测试网页抓取 {
    use super::*;

    #[test]
    fn 测试regex提取初始状态() {
        let 文 = r#"xx window.__INITIAL_STATE__={"talkativeList":[{"uin":1}]}; yy"#;
        let 提 = regex_提取(文, "window.__INITIAL_STATE__=", ";").unwrap();
        assert_eq!(提, r#"{"talkativeList":[{"uin":1}]}"#);
        let v: serde_json::Value = serde_json::from_str(提).unwrap();
        assert_eq!(v["talkativeList"][0]["uin"], json!(1));
    }

    #[test]
    fn 测试regex提取无匹配() {
        assert_eq!(regex_提取("没有标记", "window.__INITIAL_STATE__=", ";"), None);
    }

    #[test]
    fn 测试今日格式() {
        let 日 = chrono_今日();
        assert_eq!(日.len(), 8);
        assert!(日.chars().all(|c| c.is_ascii_digit()));
    }
}
