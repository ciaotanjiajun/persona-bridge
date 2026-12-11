//! 空间延伸域 —— 群相册列表 + 空友爱看（公开空间推荐）
//!
//! 对照 Python 服务/群相册/群相册列表.py + 服务/空间/空友爱看.py。
//! 都是 h5.qzone 的 web CGI / gotrpc（p_skey + g_tk），**不走 OIDB**。
//!
//!   qun_list_album_v2        群相册列表（GET，cmd=qunGetAlbumList）
//!   gotrpc GetPublicRecomFeeds   空友爱看推荐流（0x9a38_0）
//!   gotrpc SetFeedLike / CommentFeed   赞/评论推荐动态（0x9a3b_1 / 0x9a3b_2）

use crate::protocol::协议端;
use crate::services::web_cred;
use serde_json::json;
use std::collections::HashMap;

fn web_ua() -> String {
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36".to_string()
}

/// qzone 的 CGI 请求头（Cookie 三件套 + Referer 本号空间）
fn 请求头(凭据: &serde_json::Value) -> HashMap<String, String> {
    let p_skey = 凭据.get("p_skey").and_then(|v| v.as_str()).unwrap_or("");
    let uin = 凭据.get("uin").and_then(|v| v.as_str()).unwrap_or("");
    let mut 头 = HashMap::new();
    头.insert("Cookie".to_string(), format!("p_skey={}; uin=o{}; skey={}", p_skey, uin, p_skey));
    头.insert("Content-Type".to_string(), "application/x-www-form-urlencoded".to_string());
    头.insert("Referer".to_string(), format!("https://user.qzone.qq.com/{}", uin));
    头.insert("User-Agent".to_string(), web_ua());
    头
}

fn 取凭据(端: &协议端) -> Result<serde_json::Value, String> {
    web_cred::取凭据(端, "qzone.qq.com").ok_or_else(|| "拿不到 qzone p_skey".to_string())
}

fn urlenc(s: &str) -> String {
    let mut 出 = String::new();
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => 出.push(b as char),
            b' ' => 出.push_str("%20"),
            _ => 出.push_str(&format!("%{:02X}", b)),
        }
    }
    出
}

// ================================ 群相册列表 ================================

/// 取群相册 get_group_album_list / get_qun_album_list —— qun_list_album_v2（GET）
pub fn 取群相册(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 凭据 = match 取凭据(端) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1404, "message": e, "data": null}),
    };
    let bkn = 凭据.get("bkn").and_then(|v| v.as_i64()).unwrap_or(0);
    let uin = 凭据.get("uin").and_then(|v| v.as_str()).unwrap_or("");
    let 参 = format!(
        "random=7570&g_tk={}&format=json&inCharset=utf-8&outCharset=utf-8\
         &qua=V1_IPH_SQ_6.2.0_0_HDBM_T&cmd=qunGetAlbumList&qunId={}&qunid={}\
         &start=0&num=1000&uin={}&getMemberRole=0",
        bkn, 群, 群, urlenc(uin)
    );
    let 址 = format!("https://h5.qzone.qq.com/proxy/domain/u.photo.qzone.qq.com/cgi-bin/upp/qun_list_album_v2?{}", 参);
    let (状态, 回) = web_cred::取网页文本(&址, None, &请求头(&凭据), 15);
    if 状态 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("取群相册 HTTP {}", 状态), "data": null});
    }
    let data = 回.get("data").cloned().unwrap_or(json!({}));
    json!({"status": "ok", "retcode": 0, "data": data})
}

// ================================ 空友爱看（gotrpc）================

/// 发一个 gotrpc 请求（x-oidb 头 + JSON body）
fn gotrpc(
    端: &协议端,
    service: &str,
    method: &str,
    oidb命令: &str,
    oidb子: &str,
    params: &serde_json::Value,
) -> Result<serde_json::Value, String> {
    let 凭据 = 取凭据(端)?;
    let bkn = 凭据.get("bkn").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 头 = 请求头(&凭据);
    头.insert("Content-Type".to_string(), "application/json".to_string());
    头.insert("Referer".to_string(), "https://h5.qzone.qq.com/pc-qzone/index.html".to_string());
    头.insert("x-web-qua".to_string(), "V1_HT5_QZ_9.9.32_001_IDC_B".to_string());
    头.insert(
        "x-oidb".to_string(),
        format!(r#"{{"uint32_command":"{}","uint32_service_type":"{}"}}"#, oidb命令, oidb子),
    );
    let 址 = format!("https://h5.qzone.qq.com/http2rpc/gotrpc/v1/{}/{}?g_tk={}", service, method, bkn);
    let 体串 = params.to_string();
    let (状态, 回) = web_cred::取网页文本(&址, Some(&体串), &头, 15);
    if 状态 != 200 {
        return Err(format!("qzone-public HTTP {}", 状态));
    }
    if 回.get("retcode").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
        return Err(format!("qzone-public 失败: {}", 回.get("message").and_then(|v| v.as_str()).unwrap_or("")));
    }
    Ok(回.get("data").cloned().unwrap_or(json!({})))
}

/// 拉空友爱看推荐流 get_qzone_public_feeds
pub fn 取空友爱看(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uin = 端.取自己账号();
    let refresh_id = params.get("refresh_id").and_then(|v| v.as_str()).map(|s| s.to_string()).unwrap_or_else(|| {
        let now = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_millis())
            .unwrap_or(0);
        format!("{}_{}", uin, now)
    });
    let mut 参 = json!({"refresh_id": refresh_id});
    if let Some(cur) = params.get("cursor").and_then(|v| v.as_str()) {
        if let Some(obj) = 参.as_object_mut() {
            obj.insert("attach_info".to_string(), json!(cur));
        }
    }
    match gotrpc(端, "trpc.qzone.feeds_reader.FeedsReader", "GetPublicRecomFeeds", "0x9a38", "0", &参) {
        Ok(data) => json!({"status": "ok", "retcode": 0, "data": data}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}

/// 赞/取消赞推荐动态 set_qzone_public_like
pub fn 空友点赞(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let feed = params.get("feed").cloned().unwrap_or(json!({}));
    let 启用 = params.get("enable").and_then(|v| v.as_bool()).unwrap_or(true);
    let 参 = json!({"feed": feed, "enable": 启用});
    match gotrpc(端, "trpc.qzone.interaction_writer.InteractionWriter", "SetFeedLike", "0x9a3b", "1", &参) {
        Ok(data) => json!({"status": "ok", "retcode": 0, "data": data}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}

/// 评论推荐动态 comment_qzone_public_feed
pub fn 空友评论(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let feed = params.get("feed").cloned().unwrap_or(json!({}));
    let 内容 = params.get("content").and_then(|v| v.as_str()).unwrap_or("");
    let 参 = json!({"feed": feed, "content": 内容});
    match gotrpc(端, "trpc.qzone.interaction_writer.InteractionWriter", "CommentFeed", "0x9a3b", "2", &参) {
        Ok(data) => json!({"status": "ok", "retcode": 0, "data": data}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e, "data": null}),
    }
}
