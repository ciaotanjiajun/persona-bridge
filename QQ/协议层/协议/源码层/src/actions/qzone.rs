//! 空间域 —— 说说发/删/赞/详情/改权限
//!
//! 对照 Python 接口/空间.py + 服务/空间/空间说说.py。这一片**不走 trpc**，
//! 全是 h5.qzone 的 HTTP CGI，只认 p_skey + g_tk（bkn = djb2(p_skey)）。
//!
//!   emotion_cgi_publish_v6   发说说
//!   emotion_cgi_delete_v6   按 tid 删
//!   emotion_cgi_msglist_v6   列表（主路由撞限流 → 备用 user→taotao.qq.com）
//!   likes/internal_*_app    赞/取消赞
//!   http2rpc gotrpc GetFeedDetail   详情（0x97b1_1）
//!   emotion_cgi_msgdetail_v6 + emotion_cgi_update   改权限（两步全量重建）

use crate::protocol::协议端;
use crate::services::web_cred;
use serde_json::json;
use std::collections::HashMap;

const 发布口: &str = "https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com/cgi-bin/emotion_cgi_publish_v6";
const 删除口: &str = "https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com/cgi-bin/emotion_cgi_delete_v6";
const 点赞口: &str = "https://h5.qzone.qq.com/proxy/domain/w.qzone.qq.com/cgi-bin/likes";
const 详情口: &str = "https://h5.qzone.qq.com/http2rpc/gotrpc/v1/GetFeedDetail/GetFeedDetail";
const 改口: &str = "https://h5.qzone.qq.com/proxy/domain/taotao.qzone.qq.com/cgi-bin/emotion_cgi_update";
const 详情入口: &str = "https://h5.qzone.qq.com/proxy/domain/taotao.qq.com/cgi-bin/emotion_cgi_msgdetail_v6";

const 权限值: [i64; 5] = [1, 4, 16, 64, 128];

fn web_ua() -> String {
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36".to_string()
}

/// 带 g_tk 令牌的 URL
fn 带令牌(口: &str, bkn: u64) -> String {
    format!("{}?g_tk={}", 口, bkn)
}

/// qzone 的 CGI 请求头（Referer 挑本号空间）
fn 请求头(凭据: &serde_json::Value, uin: &str, 来源: Option<&str>) -> HashMap<String, String> {
    let p_skey = 凭据.get("p_skey").and_then(|v| v.as_str()).unwrap_or("");
    let mut 头 = HashMap::new();
    头.insert("Cookie".to_string(), format!("p_skey={}; uin=o{}; skey={}", p_skey, uin, p_skey));
    头.insert("Content-Type".to_string(), "application/x-www-form-urlencoded".to_string());
    头.insert("Referer".to_string(), 来源.map(|s| s.to_string()).unwrap_or_else(|| format!("https://user.qzone.qq.com/{}", uin)));
    头.insert("User-Agent".to_string(), web_ua());
    头
}

/// 取 qzone 凭据（p_skey + bkn + uin）
fn 取qzone凭据(端: &协议端) -> Result<serde_json::Value, String> {
    web_cred::取凭据(端, "qzone.qq.com").ok_or_else(|| "拿不到 p_skey（0x102a_0 没回东西），空间接口用不了".to_string())
}

/// 发说说 send_qzone_msg / post_qzone_feed
pub fn 发说说(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 内容 = params.get("content").or_else(|| params.get("text")).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if 内容.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "说说内容不能为空", "data": null});
    }
    let 权限 = params.get("ugc_right").and_then(|v| v.as_i64()).unwrap_or(1);
    if !权限值.contains(&权限) {
        return json!({"status": "failed", "retcode": 1400, "message": "ugc_right 只能是 1/4/16/64/128", "data": null});
    }
    let mut 名单 = String::new();
    if 权限 == 16 || 权限 == 128 {
        let arr = params.get("target_uins").and_then(|v| v.as_array()).cloned().unwrap_or_default();
        let 数们: Vec<String> = arr.iter().filter_map(|x| x.as_str().map(|s| s.to_string()))
            .filter(|s| s.chars().all(|c| c.is_ascii_digit())).collect();
        if 数们.is_empty() {
            return json!({"status": "failed", "retcode": 1400, "message": "ugc_right=16/128 时必须给 target_uins", "data": null});
        }
        名单 = 数们.join("|");
    }
    let 凭据 = match 取qzone凭据(端) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1404, "message": e, "data": null}),
    };
    let uin = 凭据.get("uin").and_then(|v| v.as_str()).unwrap_or("");
    let bkn = 凭据.get("bkn").and_then(|v| v.as_i64()).unwrap_or(0) as u64;
    let mut 体 = HashMap::new();
    for (k, v) in [
        ("syn_tweet_verson", "1"), ("paramstr", "1"), ("pic_template", ""),
        ("richtype", ""), ("richval", ""), ("special_url", ""), ("subrichtype", ""),
        ("con", 内容.as_str()), ("feedversion", "1"), ("ver", "1"),
        ("ugc_right", &权限.to_string()), ("to_sign", "0"), ("who", "1"),
        ("hostuin", uin), ("code_version", "1"), ("format", "json"),
        ("qzreferrer", &format!("https://user.qzone.qq.com/{}", uin)),
    ] {
        体.insert(k.to_string(), v.to_string());
    }
    if !名单.is_empty() {
        体.insert("allow_uins".to_string(), 名单);
    }
    // 表单体
    let 表单: String = 体.iter().map(|(k, v)| format!("{}={}", urlenc(k), urlenc(v))).collect::<Vec<_>>().join("&");
    let (状态, 回) = web_cred::取网页文本(&带令牌(发布口, bkn), Some(&表单), &请求头(&凭据, uin, Some(&format!("https://user.qzone.qq.com/{}", uin))), 20);
    if 状态 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("发布被拒：HTTP {}", 状态), "data": null});
    }
    if let Some(码) = 回.get("code").and_then(|v| v.as_i64()) {
        if 码 != 0 {
            return json!({"status": "failed", "retcode": 码,
                "message": format!("发布被拒：code={} {}", 码, 回.get("message").and_then(|v| v.as_str()).unwrap_or("")), "data": null});
        }
    }
    let tid = 回.get("t1_tid").or(回.get("tid")).map(|v| v.to_string()).unwrap_or_default();
    if tid.is_empty() {
        return json!({"status": "failed", "retcode": 1500, "message": "发布失败：响应里没有 tid，多半是被内容审核挡了", "data": null});
    }
    json!({"status": "ok", "retcode": 0, "data": {
        "tid": tid,
        "time": 回.get("t1_time").or(回.get("now")).and_then(|v| v.as_i64()).unwrap_or(0),
    }})
}

/// 删说说 delete_qzone_msg
pub fn 删说说(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let tid = params.get("tid").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if tid.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "tid 不能为空", "data": null});
    }
    let 凭据 = match 取qzone凭据(端) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1404, "message": e, "data": null}),
    };
    let uin = 凭据.get("uin").and_then(|v| v.as_str()).unwrap_or("");
    let bkn = 凭据.get("bkn").and_then(|v| v.as_i64()).unwrap_or(0) as u64;
    let 表单 = format!("hostuin={}&tid={}&t1_source=1&code_version=1&format=fs&qzreferrer={}",
        urlenc(uin), urlenc(&tid), urlenc(&format!("https://user.qzone.qq.com/{}", uin)));
    let (状态, 回) = web_cred::取网页文本(&带令牌(删除口, bkn), Some(&表单), &请求头(&凭据, uin, None), 20);
    if 状态 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("删除被拒：HTTP {}", 状态), "data": null});
    }
    if let Some(码) = 回.get("code").and_then(|v| v.as_i64()) {
        if 码 != 0 {
            return json!({"status": "failed", "retcode": 码,
                "message": format!("删除被拒：code={} {}", 码, 回.get("message").and_then(|v| v.as_str()).unwrap_or("")), "data": null});
        }
    }
    json!({"status": "ok", "retcode": 0, "data": {"tid": tid, "code": 回.get("code").and_then(|v| v.as_i64()).unwrap_or(0)}})
}

/// 赞/取消赞 like_qzone / unlike_qzone
pub fn 赞说说(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 目标 = params.get("user_id").or_else(|| params.get("target_uin")).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    let tid = params.get("tid").or_else(|| params.get("id")).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if 目标.is_empty() || tid.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "赞说说要 user_id（说说主人）和 tid", "data": null});
    }
    let 开 = params.get("_action").and_then(|v| v.as_str()).unwrap_or("like_qzone") != "unlike_qzone";
    let 发布时间 = params.get("abstime").or_else(|| params.get("created_time")).and_then(|v| v.as_i64()).unwrap_or(0);
    let 凭据 = match 取qzone凭据(端) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1404, "message": e, "data": null}),
    };
    let opuin = 凭据.get("uin").and_then(|v| v.as_str()).unwrap_or("");
    let bkn = 凭据.get("bkn").and_then(|v| v.as_i64()).unwrap_or(0) as u64;
    let unikey = format!("http://user.qzone.qq.com/{}/mood/{}", 目标, tid);
    let 动作 = if 开 { "internal_dolike_app" } else { "internal_unlike_app" };
    let 表单 = format!(
        "qzreferrer={}&opuin={}&unikey={}&curkey={}&appid=311&typeid=0&abstime={}&fid={}&from=1&active=0&fupdate=1&format=json",
        urlenc(&format!("https://user.qzone.qq.com/{}", opuin)), urlenc(opuin), urlenc(&unikey), urlenc(&unikey),
        发布时间, urlenc(&tid)
    );
    let 址 = format!("{}/{}?g_tk={}", 点赞口, 动作, bkn);
    let (状态, 回) = web_cred::取网页文本(&址, Some(&表单), &请求头(&凭据, opuin, None), 20);
    if 状态 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("点赞被拒：HTTP {}", 状态), "data": null});
    }
    if let Some(码) = 回.get("code").and_then(|v| v.as_i64()) {
        if 码 != 0 {
            return json!({"status": "failed", "retcode": 码,
                "message": format!("点赞被拒：code={} {}", 码, 回.get("message").and_then(|v| v.as_str()).unwrap_or("")), "data": null});
        }
    }
    if let Some(副) = 回.get("subcode").and_then(|v| v.as_i64()) {
        if 副 != 0 {
            return json!({"status": "failed", "retcode": 副,
                "message": format!("点赞被拒：subcode={} {}", 副, 回.get("message").and_then(|v| v.as_str()).unwrap_or("")), "data": null});
        }
    }
    json!({"status": "ok", "retcode": 0, "data": {"tid": tid, "op": if 开 {"like"} else {"unlike"}, "code": 0}})
}

/// 看说说详情 get_qzone_detail —— 0x97b1_1 GetFeedDetail（h5 http2rpc）
pub fn 看说说详情(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let tid = params.get("tid").or_else(|| params.get("id")).and_then(|v| v.as_str()).unwrap_or("").trim().to_lowercase();
    if tid.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "看详情要 tid", "data": null});
    }
    let ugc = match 编码ugc(&tid) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1400, "message": e, "data": null}),
    };
    let 凭据 = match 取qzone凭据(端) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1404, "message": e, "data": null}),
    };
    let uin = 凭据.get("uin").and_then(|v| v.as_str()).unwrap_or("");
    let bkn = 凭据.get("bkn").and_then(|v| v.as_i64()).unwrap_or(0) as u64;
    let mut 头 = 请求头(&凭据, uin, Some("https://h5.qzone.qq.com/pc-qzone/index.html"));
    头.insert("Content-Type".to_string(), "application/json".to_string());
    头.insert("x-web-qua".to_string(), "V1_HT5_QZ_9.9.32_001_IDC_B".to_string());
    头.insert("x-oidb".to_string(), r#"{"uint32_command":"0x97b1","uint32_service_type":"1"}"#.to_string());
    let 体 = json!({
        "union_id": {"feed_id": tid, "ugc_id": ugc, "adv_id": serde_json::Value::Null},
        "feed_action_domain_type": 1,
        "from_page": 1,
    });
    let 址 = format!("{}?g_tk={}", 详情口, bkn);
    let (状态, 回) = web_cred::取网页文本(&址, Some(&体.to_string()), &头, 20);
    if 状态 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("详情被拒：HTTP {}", 状态), "data": null});
    }
    if let Some(码) = 回.get("retcode").and_then(|v| v.as_i64()) {
        if 码 != 0 {
            return json!({"status": "failed", "retcode": 码,
                "message": format!("详情被拒：retcode={} {}", 码, 回.get("message").and_then(|v| v.as_str()).unwrap_or("")), "data": null});
        }
    }
    let 数据 = 回.get("data").cloned().unwrap_or(json!({}));
    let 动 = 数据.get("feed").and_then(|v| v.get("feed")).cloned().unwrap_or(json!({}));
    let 评论 = 动.get("cell_comment").and_then(|v| v.get("comments")).cloned().unwrap_or(json!([]));
    json!({"status": "ok", "retcode": 0, "data": {"tid": tid, "raw": 数据, "feed": 动, "comments": 评论}})
}

/// 改说说权限 set_qzone_right —— 两步全量重建（msgdetail → update）
pub fn 改说说权限(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let tid = params.get("tid").or_else(|| params.get("id")).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if tid.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "改权限要 tid", "data": null});
    }
    let 权 = params.get("ugc_right").and_then(|v| v.as_i64()).unwrap_or(1);
    if !权限值.contains(&权) {
        return json!({"status": "failed", "retcode": 1400, "message": "ugc_right 只能是 1/4/16/64/128", "data": null});
    }
    let mut 名单 = String::new();
    if 权 == 16 || 权 == 128 {
        let arr = params.get("target_uins").or_else(|| params.get("allow_uins")).and_then(|v| v.as_array()).cloned().unwrap_or_default();
        let 数们: Vec<String> = arr.iter().filter_map(|x| x.as_str().map(|s| s.to_string()))
            .filter(|s| s.chars().all(|c| c.is_ascii_digit())).collect();
        if 数们.is_empty() {
            return json!({"status": "failed", "retcode": 1400, "message": "ugc_right=16/128 时必须给 target_uins", "data": null});
        }
        名单 = 数们.join("|");
    }
    let 凭据 = match 取qzone凭据(端) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1404, "message": e, "data": null}),
    };
    let uin = 凭据.get("uin").and_then(|v| v.as_str()).unwrap_or("");
    let bkn = 凭据.get("bkn").and_then(|v| v.as_i64()).unwrap_or(0) as u64;

    // 第一步：拿详情（taotao.qq.com，不带 qzone）
    let 详情体 = format!("tid={}&uin={}&t1_source=1¬_trunc_con=1&need_right=1¬_adapt_outpic=1&g_tk={}",
        urlenc(&tid), urlenc(uin), bkn);
    let (状态1, 详) = web_cred::取网页文本(&format!("{}?{}", 详情入口, 详情体), None, &请求头(&凭据, uin, Some(&format!("https://user.qzone.qq.com/{}", uin))), 20);
    if 状态1 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("拉详情被拒：HTTP {}", 状态1), "data": null});
    }
    if let Some(码) = 详.get("code").and_then(|v| v.as_i64()) {
        if 码 != 0 {
            return json!({"status": "failed", "retcode": 码,
                "message": format!("拉详情被拒：code={} {}", 码, 详.get("message").and_then(|v| v.as_str()).unwrap_or("")), "data": null});
        }
    }
    let 内容列 = 详.get("conlist").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let 正文: String = 内容列.iter().filter_map(|c| c.get("con").and_then(|v| v.as_str())).collect();
    let 图列 = 详.get("pic").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let 签: Vec<String> = 图列.iter().filter_map(|p| p.get("pic_id").and_then(|v| v.as_str()).map(|s| s.to_string()))
        .filter(|pid| {
            let 段: Vec<&str> = pid.split(',').collect();
            段.len() >= 3 && !段[1].is_empty() && !段[2].is_empty()
        }).collect();
    let 图文 = 签.join("\t");

    // 第二步：全量重建 body
    let mut 体 = HashMap::new();
    for (k, v) in [
        ("syn_tweet_verson", "1".to_string()), ("paramstr", "1".to_string()),
        ("pic_template", 详.get("pic_template").and_then(|v| v.as_str()).unwrap_or("").to_string()),
        ("richtype", 详.get("richtype").map(|v| v.to_string()).unwrap_or_else(|| if !签.is_empty() {"1"} else {""}.to_string())),
        ("richval", 图文), ("special_url", 详.get("special_url").and_then(|v| v.as_str()).unwrap_or("").to_string()),
        ("subrichtype", 详.get("subrichtype").and_then(|v| v.as_str()).unwrap_or("").to_string()),
        ("con", 正文), ("feedversion", "1".to_string()), ("ver", "1".to_string()),
        ("ugc_right", 权.to_string()), ("to_sign", "0".to_string()), ("who", "1".to_string()),
        ("hostuin", uin.to_string()), ("code_version", "1".to_string()), ("format", "json".to_string()),
        ("qzreferrer", format!("https://user.qzone.qq.com/{}", uin)), ("tid", tid.clone()),
    ] {
        体.insert(k.to_string(), v);
    }
    if !名单.is_empty() {
        体.insert("allow_uins".to_string(), 名单);
    }
    let 表单: String = 体.iter().map(|(k, v)| format!("{}={}", urlenc(k), urlenc(v))).collect::<Vec<_>>().join("&");
    let (状态2, 回) = web_cred::取网页文本(&带令牌(改口, bkn), Some(&表单), &请求头(&凭据, uin, Some(&format!("https://user.qzone.qq.com/{}", uin))), 20);
    if 状态2 != 200 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("改权限被拒：HTTP {}", 状态2), "data": null});
    }
    for 键 in ["subcode", "code"] {
        if let Some(码) = 回.get(键).and_then(|v| v.as_i64()) {
            if 码 != 0 {
                return json!({"status": "failed", "retcode": 码,
                    "message": format!("改权限被拒：{}={} {}", 键, 码, 回.get("message").or(回.get("msg")).and_then(|v| v.as_str()).unwrap_or("")),
                    "data": null});
            }
        }
    }
    json!({"status": "ok", "retcode": 0,
        "data": {"tid": tid, "ugc_right": 回.get("ugc_right").and_then(|v| v.as_i64()).unwrap_or(权)}})
}

/// 24 位 hex tid → base64 protobuf ugc_id（appId=311, uin, publishTime, tid）
fn 编码ugc(tid: &str) -> Result<String, String> {
    let raw = hex::decode(tid).map_err(|_| "tid 必须是 24 位十六进制".to_string())?;
    if raw.len() != 12 {
        return Err("tid 必须是 24 位十六进制（12 字节）".to_string());
    }
    let uin = u32::from_le_bytes([raw[0], raw[1], raw[2], raw[3]]) as u64;
    let 时间 = u32::from_le_bytes([raw[4], raw[5], raw[6], raw[7]]) as u64;
    let 变长 = |号: u64, v: u64| -> Vec<u8> {
        let mut o = vec![(号 << 3) as u8];
        let mut v = v;
        while v > 0x7F {
            o.push((v & 0x7F) as u8 | 0x80);
            v >>= 7;
        }
        o.push(v as u8);
        o
    };
    let 字节 = |号: u64, s: &[u8]| -> Vec<u8> {
        let mut o = vec![(号 << 3 | 2) as u8];
        let mut n = s.len() as u64;
        while n > 0x7F {
            o.push((n & 0x7F) as u8 | 0x80);
            n >>= 7;
        }
        o.push(n as u8);
        o.extend_from_slice(s);
        o
    };
    let mut out = Vec::new();
    out.extend(变长(1, 311));
    out.extend(变长(2, uin));
    out.extend(变长(3, 时间));
    out.extend(字节(4, b""));
    out.extend(字节(5, b""));
    out.extend(字节(6, b"0"));
    out.extend(字节(8, tid.as_bytes()));
    Ok(base64_encode(&out))
}

/// 简易 base64 编码
fn base64_encode(数据: &[u8]) -> String {
    const 表: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut 出 = String::new();
    for 块 in 数据.chunks(3) {
        let b = [块[0], *块.get(1).unwrap_or(&0), *块.get(2).unwrap_or(&0)];
        let n = ((b[0] as u32) << 16) | ((b[1] as u32) << 8) | (b[2] as u32);
        出.push(表[(n >> 18 & 63) as usize] as char);
        出.push(表[(n >> 12 & 63) as usize] as char);
        出.push(if 块.len() > 1 { 表[(n >> 6 & 63) as usize] as char } else { '=' });
        出.push(if 块.len() > 2 { 表[(n & 63) as usize] as char } else { '=' });
    }
    出
}

/// URL 编码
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

/// 说说列表 get_qzone_feed / get_qzone_feeds —— **未实现**（如实报 1404，不瞎编）。
///
/// 说说「列表」的真身原本在 `协议/协议端.py` 的内建分支里，续10 清理旧 Python 时一起删了，
/// `接口/` 里从来没有独立实现。现在 Rust/Python 都没有说说列表（只有发/删/赞/详情/权限 5 个）。
/// 网页抓取型（要 cookie + g_tk 的 h5.qzone CGI）攒到最后一批做，做完再把它接上。
pub fn 说说列表(_端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    serde_json::json!({
        "status": "failed",
        "retcode": 1404,
        "message": "说说列表（get_qzone_feed）尚未实现：原实现在已删的 协议端.py 内建分支，网页抓取型攒最后一批补",
        "data": null
    })
}
