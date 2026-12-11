//! v12.rs - OneBot 12 协议转换
//!
//! 对应 Python: v12.py (409 行)
//!
//! OneBot 12 那一代的外壳，向下兼容 OneBot 11
//! 这一层只做翻译。没有 QQ 知识，也不碰网络，纯函数，好测

use std::collections::HashMap;
use anyhow::{Result, Context};
use serde::{Deserialize, Serialize};
use serde_json::{Value, Map, json};
use regex::Regex;

/// 平台名
const 平台: &str = "qq";
/// 版本号
const 版本号: &str = "12";

/// 12 的 ID 一律是字符串
fn 串(值: Option<&Value>) -> String {
    match 值 {
        Some(v) => {
            if v.is_null() {
                String::new()
            } else {
                v.to_string().trim_matches('"').to_string()
            }
        }
        None => String::new(),
    }
}

/// 转整数
fn 整数(值: Option<&Value>, 默认: i64) -> i64 {
    match 值 {
        Some(v) => {
            if let Some(n) = v.as_i64() {
                n
            } else if let Some(s) = v.as_str() {
                s.parse().unwrap_or(默认)
            } else {
                默认
            }
        }
        None => 默认,
    }
}

/// 转浮点
fn 浮(值: Option<&Value>) -> f64 {
    match 值 {
        Some(v) => {
            if let Some(n) = v.as_f64() {
                n
            } else if let Some(s) = v.as_str() {
                s.parse().unwrap_or(0.0)
            } else {
                0.0
            }
        }
        None => 0.0,
    }
}

/// CQ 参数里的转义。顺序要紧：& 最后解
fn 反转(文: &str) -> String {
    let mut result = 文.to_string();
    result = result.replace("[", "[");
    result = result.replace("]", "]");
    result = result.replace(",", ",");
    result.replace("&", "&")
}

/// 解析 CQ 参数
fn 参数(串: &str) -> HashMap<String, String> {
    let mut result = HashMap::new();
    let s = 串.trim_start_matches(',');
    
    for 块 in s.split(',') {
        if 块.is_empty() || !块.contains('=') {
            continue;
        }
        if let Some(pos) = 块.find('=') {
            let name = 块[..pos].trim().to_string();
            let value = 反转(块[pos + 1..].trim());
            result.insert(name, value);
        }
    }
    
    result
}

/// CQ 段转换
fn 段(码: &str, 参: &HashMap<String, String>) -> Value {
    match 码 {
        "at" => {
            // 12 叫 mention，字段是 user_id 不是 qq
            json!({
                "type": "mention",
                "data": {"user_id": 参.get("qq").map(|s| s.as_str()).unwrap_or("")}
            })
        }
        "face" => {
            json!({
                "type": "face",
                "data": {"id": 参.get("id").map(|s| s.as_str()).unwrap_or("")}
            })
        }
        "reply" => {
            // 11 拿 seq 指代被引用的消息，12 要 message_id
            let 值 = 参.get("id")
                .filter(|s| !s.is_empty())
                .or_else(|| 参.get("seq"))
                .map(|s| s.as_str()).unwrap_or("");
            json!({
                "type": "reply",
                "data": {"message_id": 值}
            })
        }
        "image" => {
            let mut 数据 = Map::new();
            数据.insert("file_id".to_string(), json!(参.get("file").map(|s| s.as_str()).unwrap_or("")));
            数据.insert("url".to_string(), json!(参.get("url").map(|s| s.as_str()).unwrap_or("")));
            if let Some(sub_type) = 参.get("sub_type") {
                if !sub_type.is_empty() {
                    数据.insert("sub_type".to_string(), json!(sub_type));
                }
            }
            json!({"type": "image", "data": 数据})
        }
        "record" => {
            json!({
                "type": "record",
                "data": {
                    "file_id": 参.get("file").map(|s| s.as_str()).unwrap_or(""),
                    "url": 参.get("url").map(|s| s.as_str()).unwrap_or("")
                }
            })
        }
        "file" => {
            let file_id = 参.get("file_id")
                .filter(|s| !s.is_empty())
                .or_else(|| 参.get("file"))
                .map(|s| s.as_str()).unwrap_or("");
            json!({
                "type": "file",
                "data": {
                    "file_id": file_id,
                    "file_name": 参.get("file").map(|s| s.as_str()).unwrap_or("")
                }
            })
        }
        // 认不出的码不吞字：原样留一段文本
        _ => {
            json!({
                "type": "text",
                "data": {"text": format!("[CQ:{}]", 码)}
            })
        }
    }
}

/// 11 的 CQ 串 → 12 的段数组
pub fn 段们(文本: &str) -> Vec<Value> {
    let re = Regex::new(r"\[CQ:([A-Za-z_]+)((?:,[^\]]*)?)\]").unwrap();
    let mut result = Vec::new();
    let mut 位 = 0;
    
    for 配 in re.find_iter(文本) {
        if 配.start() > 位 {
            result.push(json!({
                "type": "text",
                "data": {"text": &文本[位..配.start()]}
            }));
        }
        
        let caps = re.captures(配.as_str()).unwrap();
        let 码 = caps.get(1).map(|m| m.as_str()).unwrap_or("");
        let 参串 = caps.get(2).map(|m| m.as_str()).unwrap_or("");
        let 参 = 参数(参串);
        result.push(段(码, &参));
        
        位 = 配.end();
    }
    
    if 位 < 文本.len() {
        result.push(json!({
            "type": "text",
            "data": {"text": &文本[位..]}
        }));
    }
    
    // 12 不允许 message 是空数组
    if result.is_empty() {
        result.push(json!({
            "type": "text",
            "data": {"text": ""}
        }));
    }
    
    result
}

/// 转换事件 11 → 12
pub fn 转事件(事件: &Value, 平台名: Option<&str>) -> Value {
    let 台 = 平台名.unwrap_or(平台);
    let 源 = 事件.as_object().cloned().unwrap_or_default();
    
    let 类 = 源.get("post_type")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .to_string();
    
    let 时间戳 = 源.get("time")
        .and_then(|v| v.as_f64())
        .unwrap_or_else(|| chrono::Utc::now().timestamp() as f64);
    
    let id = format!("{}-{}", 台, 
        源.get("message_id").map(|v| v.to_string()).unwrap_or_else(|| 时间戳.to_string()));
    
    let mut 出 = Map::new();
    出.insert("id".to_string(), json!(id));
    出.insert("time".to_string(), json!(时间戳));
    出.insert("type".to_string(), json!(if 类 == "message_sent" { "message" } else { &类 }));
    出.insert("detail_type".to_string(), json!(""));
    
    // 12 没有 message_sent 这个事件类型
    let sub_type = if 类 == "message_sent" {
        "message_sent"
    } else {
        源.get("sub_type").and_then(|v| v.as_str()).unwrap_or("")
    };
    出.insert("sub_type".to_string(), json!(sub_type));
    
    出.insert("self".to_string(), json!({
        "platform": 台,
        "user_id": 源.get("self_id").map(|v| v.to_string()).unwrap_or_default()
    }));
    
    // 11 专属的键摘掉，其余的原样带过去
    for (键, 值) in &源 {
        if 出.contains_key(键) || 
           ["post_type", "message_type", "notice_type", "request_type", 
            "meta_event_type", "self_id", "raw_message", "message"].contains(&键.as_str()) {
            continue;
        }
        出.insert(键.clone(), 值.clone());
    }
    
    if 类 == "message" || 类 == "message_sent" {
        let detail_type = 源.get("message_type")
            .and_then(|v| v.as_str())
            .unwrap_or("private");
        出.insert("detail_type".to_string(), json!(detail_type));
        出.insert("message_id".to_string(), json!(源.get("message_id").map(|v| v.to_string()).unwrap_or_default()));
        
        let 备 = 源.get("raw_message")
            .and_then(|v| v.as_str())
            .or_else(|| 源.get("message").and_then(|v| v.as_str()))
            .unwrap_or("");
        
        出.insert("message".to_string(), json!(段们(备)));
        出.insert("alt_message".to_string(), json!(备));
        出.insert("user_id".to_string(), json!(源.get("user_id").map(|v| v.to_string()).unwrap_or_default()));
        
        if detail_type == "group" {
            出.insert("group_id".to_string(), json!(源.get("group_id").map(|v| v.to_string()).unwrap_or_default()));
        }
        
        return Value::Object(出);
    }
    
    if 类 == "notice" {
        出.insert("detail_type".to_string(), json!(源.get("notice_type").and_then(|v| v.as_str()).unwrap_or("")));
        出.insert("user_id".to_string(), json!(源.get("user_id").map(|v| v.to_string()).unwrap_or_default()));
        出.insert("message_id".to_string(), json!(源.get("message_id").map(|v| v.to_string()).unwrap_or_default()));
        
        for 键 in ["target_id", "operator_id", "group_id"] {
            if let Some(v) = 源.get(键) {
                if !v.is_null() {
                    出.insert(键.to_string(), json!(v.to_string()));
                }
            }
        }
        
        return Value::Object(出);
    }
    
    if 类 == "request" {
        出.insert("detail_type".to_string(), json!(源.get("request_type").and_then(|v| v.as_str()).unwrap_or("")));
        出.insert("user_id".to_string(), json!(源.get("user_id").map(|v| v.to_string()).unwrap_or_default()));
        
        if let Some(v) = 源.get("group_id") {
            if !v.is_null() {
                出.insert("group_id".to_string(), json!(v.to_string()));
            }
        }
        
        出.insert("comment".to_string(), json!(源.get("comment").and_then(|v| v.as_str()).unwrap_or("")));
        出.insert("flag".to_string(), json!(源.get("flag").and_then(|v| v.as_str()).unwrap_or("")));
        
        return Value::Object(出);
    }
    
    if 类 == "meta_event" {
        出.insert("detail_type".to_string(), json!(源.get("meta_event_type").and_then(|v| v.as_str()).unwrap_or("")));
        return Value::Object(出);
    }
    
    Value::Object(出)
}

/// 同名动作
fn 同名动作() -> HashMap<&'static str, &'static str> {
    let mut map = HashMap::new();
    map.insert("get_group_list", "get_group_list");
    map.insert("get_friend_list", "get_friend_list");
    map.insert("get_group_info", "get_group_info");
    map.insert("get_group_member_info", "get_group_member_info");
    map.insert("get_group_member_list", "get_group_member_list");
    map.insert("set_group_name", "set_group_name");
    map.insert("set_group_leave", "set_group_leave");
    map.insert("set_group_ban", "set_group_ban");
    map.insert("get_status", "get_status");
    map.insert("get_version", "get_version");
    map.insert("delete_msg", "delete_msg");
    map
}

/// 改名动作
fn 改名动作() -> HashMap<&'static str, &'static str> {
    let mut map = HashMap::new();
    map.insert("get_self_info", "get_login_info");
    map.insert("get_user_info", "get_stranger_info");
    map.insert("get_message", "get_msg");
    map.insert("delete_message", "delete_msg");
    map.insert("get_file", "get_file");
    map
}

/// 特殊动作
fn 特殊动作() -> Vec<&'static str> {
    vec!["get_supported_actions", "send_message", "upload_file"]
}

/// 支持的动作列表
pub fn 支持动作() -> Vec<String> {
    let mut set: std::collections::HashSet<String> = std::collections::HashSet::new();
    
    for key in 同名动作().keys() {
        set.insert(key.to_string());
    }
    for key in 改名动作().keys() {
        set.insert(key.to_string());
    }
    for item in 特殊动作() {
        set.insert(item.to_string());
    }
    
    let mut vec: Vec<String> = set.into_iter().collect();
    vec.sort();
    vec
}

/// 12 的动作名 → (11 动作名, 11 参数)
pub fn 动作(名: &str, 参数: Option<&Value>) -> (String, Value) {
    let mut 参 = 参数.cloned().unwrap_or_else(|| json!({}));
    
    match 名 {
        "send_message" => {
            // 12 用 detail_type 分私聊群聊；11 是两条不同的动作
            let 细 = 参.get("detail_type").and_then(|v| v.as_str()).unwrap_or("")
                .to_string();
            let 细 = if 细.is_empty() {
                参.get("message_type").and_then(|v| v.as_str()).unwrap_or("").to_string()
            } else {
                细
            };
            
            if 细 == "group" || (参.get("group_id").is_some() && 参.get("user_id").is_none()) {
                ("send_group_msg".to_string(), json!({
                    "group_id": 参.get("group_id"),
                    "message": 参.get("message")
                }))
            } else {
                ("send_private_msg".to_string(), json!({
                    "user_id": 参.get("user_id"),
                    "message": 参.get("message")
                }))
            }
        }
        "upload_file" => {
            let 细 = 参.get("detail_type").and_then(|v| v.as_str()).unwrap_or("").to_string();
            
            if 细 == "group" {
                ("upload_group_file".to_string(), json!({
                    "group_id": 参.get("group_id"),
                    "file": 参.get("file"),
                    "name": 参.get("name").unwrap_or(&json!("")),
                    "folder": 参.get("folder").unwrap_or(&json!(""))
                }))
            } else {
                ("upload_private_file".to_string(), json!({
                    "user_id": 参.get("user_id"),
                    "file": 参.get("file"),
                    "name": 参.get("name").unwrap_or(&json!(""))
                }))
            }
        }
        "get_file" => {
            // 12 的 file_id 就是 11 的 file
            if let Some(obj) = 参.as_object_mut() {
                if let Some(file_id) = obj.get("file_id").cloned() {
                    if !file_id.is_null() && obj.get("file").is_none() {
                        obj.insert("file".to_string(), file_id);
                        obj.remove("file_id");
                    }
                }
            }
            ("get_file".to_string(), 参)
        }
        _ => {
            if let Some(新名) = 改名动作().get(名) {
                (新名.to_string(), 参)
            } else if let Some(新名) = 同名动作().get(名) {
                (新名.to_string(), 参)
            } else {
                (名.to_string(), 参)
            }
        }
    }
}

/// 用户转换
fn 用户(项: &Value) -> Value {
    let 号 = 项.get("user_id").map(|v| v.to_string()).unwrap_or_default();
    let 名 = 项.get("nickname").or_else(|| 项.get("card"))
        .and_then(|v| v.as_str())
        .unwrap_or("");
    
    json!({
        "user_id": 号,
        "user_name": if 名.is_empty() { &号 } else { 名 },
        "user_remark": 项.get("remark").and_then(|v| v.as_str()).unwrap_or(""),
        "user_displayname": if 名.is_empty() { &号 } else { 名 }
    })
}

/// 群转换
fn 群(项: &Value) -> Value {
    json!({
        "group_id": 项.get("group_id").map(|v| v.to_string()).unwrap_or_default(),
        "group_name": 项.get("group_name").and_then(|v| v.as_str()).unwrap_or(""),
        "member_count": 整数(项.get("member_count"), 0),
        "max_member_count": 整数(项.get("max_member_count"), 0)
    })
}

/// 成员转换
fn 成员(项: &Value) -> Value {
    let 号 = 项.get("user_id").map(|v| v.to_string()).unwrap_or_default();
    let 名 = 项.get("nickname").and_then(|v| v.as_str()).unwrap_or("");
    let card = 项.get("card").and_then(|v| v.as_str()).unwrap_or("");
    
    let mut 出 = Map::new();
    出.insert("user_id".to_string(), json!(号));
    出.insert("user_name".to_string(), json!(if 名.is_empty() { &号 } else { 名 }));
    出.insert("user_displayname".to_string(), json!(if !card.is_empty() { card } else if !名.is_empty() { 名 } else { &号 }));
    
    if let Some(role) = 项.get("role").and_then(|v| v.as_str()) {
        if !role.is_empty() {
            出.insert("role".to_string(), json!(role));
        }
    }
    
    Value::Object(出)
}

/// 转换结果 11 → 12
pub fn 转结果(名: &str, 回包: &Value, 平台名: Option<&str>) -> Value {
    if !回包.is_object() {
        return 回包.clone();
    }
    
    let 台 = 平台名.unwrap_or(平台);
    let mut 包 = 回包.as_object().cloned().unwrap_or_default();
    let 数据 = 包.get("data").cloned();
    
    match 名 {
        "get_self_info" => {
            let 登 = 数据.unwrap_or(json!({}));
            包.insert("data".to_string(), json!({
                "user_id": 登.get("user_id").map(|v| v.to_string()).unwrap_or_default(),
                "user_name": 登.get("nickname").and_then(|v| v.as_str()).unwrap_or(""),
                "user_displayname": 登.get("nickname").and_then(|v| v.as_str()).unwrap_or("")
            }));
        }
        "get_version" => {
            let 槽 = 数据.unwrap_or(json!({}));
            包.insert("data".to_string(), json!({
                "impl": 槽.get("app_name").and_then(|v| v.as_str()).unwrap_or("persona-bridge"),
                "version": 槽.get("app_version").and_then(|v| v.as_str()).unwrap_or(""),
                "onebot_version": 版本号
            }));
        }
        "get_status" => {
            let 槽 = 数据.unwrap_or(json!({}));
            let 在线 = 槽.get("online").and_then(|v| v.as_bool()).unwrap_or(true);
            包.insert("data".to_string(), json!({
                "good": 在线,
                "bots": [{
                    "self": {
                        "platform": 台,
                        "user_id": 槽.get("self_id").or_else(|| 槽.get("账号")).map(|v| v.to_string()).unwrap_or_default()
                    },
                    "online": 在线,
                    "message": ""
                }]
            }));
        }
        "get_user_info" => {
            let data = 数据.unwrap_or(json!({}));
            包.insert("data".to_string(), 用户(&data));
        }
        "get_friend_list" => {
            let arr = 数据.and_then(|v| v.as_array().cloned()).unwrap_or_default();
            let list: Vec<Value> = arr.iter().filter(|x| x.is_object()).map(|x| 用户(x)).collect();
            包.insert("data".to_string(), json!(list));
        }
        "get_group_list" => {
            let arr = 数据.and_then(|v| v.as_array().cloned()).unwrap_or_default();
            let list: Vec<Value> = arr.iter().filter(|x| x.is_object()).map(|x| 群(x)).collect();
            包.insert("data".to_string(), json!(list));
        }
        "get_group_info" => {
            let data = 数据.unwrap_or(json!({}));
            包.insert("data".to_string(), 群(&data));
        }
        "get_group_member_list" => {
            let arr = 数据.and_then(|v| v.as_array().cloned()).unwrap_or_default();
            let list: Vec<Value> = arr.iter().filter(|x| x.is_object()).map(|x| 成员(x)).collect();
            包.insert("data".to_string(), json!(list));
        }
        "get_group_member_info" => {
            let data = 数据.unwrap_or(json!({}));
            包.insert("data".to_string(), 成员(&data));
        }
        "send_message" => {
            let 槽 = 数据.filter(|v| v.is_object()).unwrap_or(json!({}));
            包.insert("data".to_string(), json!({
                "message_id": 槽.get("message_id").map(|v| v.to_string()).unwrap_or_default(),
                "time": 槽.get("time").and_then(|v| v.as_f64()).unwrap_or_else(|| chrono::Utc::now().timestamp() as f64)
            }));
        }
        "get_message" => {
            let 槽 = 数据.filter(|v| v.is_object()).unwrap_or(json!({}));
            let raw = 槽.get("raw_message").or_else(|| 槽.get("message"))
                .and_then(|v| v.as_str()).unwrap_or("");
            
            let mut data = Map::new();
            data.insert("message_id".to_string(), json!(槽.get("message_id").map(|v| v.to_string()).unwrap_or_default()));
            data.insert("time".to_string(), json!(浮(槽.get("time"))));
            data.insert("message".to_string(), json!(段们(raw)));
            data.insert("alt_message".to_string(), json!(raw));
            data.insert("user_id".to_string(), json!(槽.get("user_id").map(|v| v.to_string()).unwrap_or_default()));
            data.insert("sender".to_string(), 用户(槽.get("sender").unwrap_or(&json!({}))));
            
            if let Some(gid) = 槽.get("group_id") {
                if !gid.is_null() {
                    data.insert("group_id".to_string(), json!(gid.to_string()));
                }
            }
            
            包.insert("data".to_string(), Value::Object(data));
        }
        "get_supported_actions" => {
            包.insert("data".to_string(), json!(支持动作()));
        }
        _ => {
            return 回包.clone();
        }
    }
    
    Value::Object(包)
}

/// 判断是否 v12 格式
pub fn 是十二(路径: &str, 参数: Option<&Value>, 版本头: &str) -> bool {
    let 路 = 路径.trim_matches('/');
    
    if 路 == "v12" || 路.starts_with("v12/") {
        return true;
    }
    
    if ["12", "v12", "onebot12"].contains(&版本头.trim()) {
        return true;
    }
    
    let 动作名 = 路.split('/').last().unwrap_or("");
    let 参 = 参数.cloned().unwrap_or(json!({}));
    let 动作名 = if 动作名.is_empty() {
        参.get("action").and_then(|v| v.as_str()).unwrap_or("").to_string()
    } else {
        动作名.to_string()
    };
    
    if 特殊动作().contains(&动作名.as_str()) || 改名动作().contains_key(动作名.as_str()) {
        return true;
    }
    
    if let Some(detail_type) = 参.get("detail_type").and_then(|v| v.as_str()) {
        if ["private", "group"].contains(&detail_type) {
            return true;
        }
    }
    
    false
}

/// 提取动作名
pub fn 动作名(路径: &str, 参数: Option<&Value>) -> String {
    let mut 路 = 路径.trim_matches('/').to_string();
    
    if 路.starts_with("v12/") {
        路 = 路[4..].to_string();
    } else if 路 == "v12" {
        路 = String::new();
    }
    
    if !路.is_empty() {
        路
    } else {
        参数.cloned().unwrap_or(json!({}))
            .get("action")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string()
    }
}

#[cfg(test)]
mod 测试 {
    use super::*;

    #[test]
    fn 测试段们() {
        let 段们 = 段们("你好[CQ:at,qq=123] 世界");
        assert_eq!(段们.len(), 3);
        assert_eq!(段们[0]["type"], "text");
        assert_eq!(段们[1]["type"], "mention");
        assert_eq!(段们[2]["type"], "text");
    }

    #[test]
    fn 测试转事件() {
        let 原始 = json!({
            "post_type": "message",
            "message_type": "group",
            "time": 1700000000.0,
            "self_id": 10000,
            "message_id": 88,
            "group_id": 123,
            "user_id": 456,
            "raw_message": "你好"
        });
        
        let 事件 = 转事件(&原始, Some("qq"));
        assert_eq!(事件["type"], "message");
        assert_eq!(事件["detail_type"], "group");
    }

    #[test]
    fn 测试动作() {
        let 参数 = json!({"detail_type": "group", "group_id": 123, "message": "hi"});
        let (名, _) = 动作("send_message", Some(&参数));
        assert_eq!(名, "send_group_msg");
    }

    #[test]
    fn 测试是十二() {
        assert!(是十二("/v12/send_message", None, ""));
        assert!(是十二("/api/send_message", None, "")); // send_message 是 v12 特有动作
    }

    #[test]
    fn 测试动作名() {
        assert_eq!(动作名("/v12/get_self_info", None), "get_self_info");
        assert_eq!(动作名("", Some(&json!({"action": "test"}))), "test");
    }
}
