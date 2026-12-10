// frame.rs - 帧解析
//
// 对应 Python: v12.py 中的段解析和事件转换

use std::collections::HashMap;
use anyhow::{Result, Context};
use serde::{Deserialize, Serialize};
use serde_json::{Value};

/// 消息段
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct 段 {
    pub 类型: String,
    pub 数据: HashMap<String, Value>,
}

impl 段 {
    /// 创建消息段
    pub fn 新建(类型: &str) -> Self {
        Self {
            类型: 类型.to_string(),
            数据: HashMap::new(),
        }
    }

    /// 添加数据
    pub fn 加数据(&mut self, 键: &str, 值: Value) -> &mut Self {
        self.数据.insert(键.to_string(), 值);
        self
    }

    /// 获取数据
    pub fn 取数据(&self, 键: &str) -> Option<&Value> {
        self.数据.get(键)
    }
}

/// 事件
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct 事件 {
    pub 时间: i64,
    pub 类型: String,
    pub 平台: String,
    pub 自己id: String,
    pub 事件id: String,
    pub 数据: Value,
}

impl 事件 {
    /// 创建事件
    pub fn 新建(类型: &str, 平台: &str, 自己id: &str, 数据: Value) -> Self {
        Self {
            时间: chrono::Utc::now().timestamp(),
            类型: 类型.to_string(),
            平台: 平台.to_string(),
            自己id: 自己id.to_string(),
            事件id: uuid::Uuid::new_v4().to_string(),
            数据,
        }
    }
}

/// 动作请求
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct 动作 {
    pub 动作: String,
    pub 参数: Value,
    pub 回音: Option<String>,
}

impl 动作 {
    /// 创建动作
    pub fn 新建(动作: &str, 参数: Value) -> Self {
        Self {
            动作: 动作.to_string(),
            参数,
            回音: None,
        }
    }
}

/// 动作结果
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct 结果 {
    pub 状态: String,
    pub 返回码: i32,
    pub 信息: String,
    pub 数据: Option<Value>,
    pub 回音: Option<String>,
}

impl 结果 {
    /// 创建成功结果
    pub fn 成功(数据: Option<Value>) -> Self {
        Self {
            状态: "ok".to_string(),
            返回码: 0,
            信息: "success".to_string(),
            数据,
            回音: None,
        }
    }

    /// 创建失败结果
    pub fn 失败(返回码: i32, 信息: &str) -> Self {
        Self {
            状态: "failed".to_string(),
            返回码,
            信息: 信息.to_string(),
            数据: None,
            回音: None,
        }
    }

    /// 设置回音
    pub fn 设回音(&mut self, 回音: &str) {
        self.回音 = Some(回音.to_string());
    }
}

/// 解析消息段
pub fn 解析段们(文本: &str) -> Result<Vec<段>> {
    let mut 段们 = Vec::new();
    let mut 当前 = String::new();
    let mut 在cq = false;

    for 字符 in 文本.chars() {
        if 字符 == '[' {
            if !当前.is_empty() {
                段们.push(段 { 类型: "text".to_string(), 数据: { let mut m = std::collections::HashMap::new(); m.insert("text".to_string(), Value::String(当前.clone())); m } });
                当前.clear();
            }
            在cq = true;
            当前.push(字符);
        } else if 字符 == ']' && 在cq {
            当前.push(字符);
            let cq段 = 解析cq段(&当前)?;
            段们.push(cq段.clone());
            当前.clear();
            在cq = false;
        } else {
            当前.push(字符);
        }
    }

    if !当前.is_empty() {
        段们.push(段 { 类型: "text".to_string(), 数据: { let mut m = std::collections::HashMap::new(); m.insert("text".to_string(), Value::String(当前)); m } });
    }

    Ok(段们)
}

/// 解析 CQ 码段
fn 解析cq段(cq码: &str) -> Result<段> {
    // [CQ:type,key=value,key=value]
    let 内容 = cq码.trim_start_matches('[').trim_end_matches(']');
    let 部分: Vec<&str> = 内容.split(',').collect();

    if 部分.is_empty() {
        return Err(anyhow::anyhow!("无效的 CQ 码: {}", cq码));
    }

    let 类型 = 部分[0].trim_start_matches("CQ:").to_string();
    let mut 段 = 段::新建(&类型);

    for part in 部分.iter().skip(1) {
        if let Some(pos) = part.find('=') {
            let key = part[..pos].trim().to_string();
            let value = part[pos + 1..].trim().to_string();
            段.加数据(&key, Value::String(value));
        }
    }

    Ok(段)
}

/// 转换事件
pub fn 转换事件(原始事件: Value, 平台: Option<&str>, 自己id: Option<&str>) -> Result<事件> {
    let 平台名 = 平台.unwrap_or("unknown");
    let 自己 = 自己id.unwrap_or("0");

    let 事件类型 = 原始事件["type"].as_str().unwrap_or("message");
    let 数据 = 原始事件["data"].clone();

    Ok(事件::新建(事件类型, 平台名, 自己, 数据))
}

/// 支持的动作列表
pub fn 支持动作() -> Vec<&'static str> {
    vec![
        "send_private_msg",
        "send_group_msg",
        "send_msg",
        "delete_msg",
        "get_msg",
        "get_forward_msg",
        "send_like",
        "set_group_kick",
        "set_group_ban",
        "set_group_anonymous_ban",
        "set_group_whole_ban",
        "set_group_admin",
        "set_group_anonymous",
        "set_group_card",
        "set_group_name",
        "set_group_leave",
        "set_group_special_title",
        "set_friend_add_request",
        "set_group_add_request",
        "get_login_info",
        "get_stranger_info",
        "get_friend_list",
        "get_group_info",
        "get_group_list",
        "get_group_member_info",
        "get_group_member_list",
        "get_group_honor_info",
        "get_cookies",
        "get_csrf_token",
        "get_credentials",
        "get_record",
        "get_image",
        "can_send_image",
        "can_send_record",
        "get_status",
        "get_version_info",
        "set_restart",
        "clean_cache",
    ]
}

/// 执行动作
pub fn 执行动作(动作名: &str, _参数: Value) -> Result<结果> {
    match 动作名 {
        "get_status" => Ok(结果::成功(Some(serde_json::json!({
            "online": true,
            "good": true
        })))),
        "get_version_info" => Ok(结果::成功(Some(serde_json::json!({
            "app_name": "onebot-rs",
            "app_version": "1.0.0",
            "protocol_version": "v12"
        })))),
        _ => Err(anyhow::anyhow!("不支持的动作: {}", 动作名)),
    }
}

/// 判断是否 v12 格式
pub fn 是v12(路径: &str, 参数: Option<&Value>, 版本头: Option<&str>) -> bool {
    // 检查路径
    if 路径.starts_with("/v12/") {
        return true;
    }

    // 检查版本头
    if let Some(头) = 版本头 {
        if 头.contains("v12") {
            return true;
        }
    }

    // 检查参数
    if let Some(param) = 参数 {
        if param["version"].as_str() == Some("v12") {
            return true;
        }
    }

    false
}

/// 提取动作名
pub fn 提取动作名(路径: &str, 参数: Option<&Value>) -> String {
    // 从路径提取
    if let Some(pos) = 路径.rfind('/') {
        let name = &路径[pos + 1..];
        if !name.is_empty() {
            return name.to_string();
        }
    }

    // 从参数提取
    if let Some(param) = 参数 {
        if let Some(action) = param["action"].as_str() {
            return action.to_string();
        }
    }

    "unknown".to_string()
}

#[cfg(test)]
mod 测试 {
    use super::*;

    #[test]
    fn 测试段创建() {
        let mut 段 = 段::新建("text");
        段.加数据("text", Value::String("hello".to_string()));
        assert_eq!(段.类型, "text");
        assert_eq!(段.取数据("text").unwrap().as_str().unwrap(), "hello");
    }

    #[test]
    fn 测试解析段们() {
        let 段们 = 解析段们("hello [CQ:face,id=1] world").unwrap();
        assert_eq!(段们.len(), 3);
        assert_eq!(段们[0].类型, "text");
        assert_eq!(段们[1].类型, "face");
        assert_eq!(段们[2].类型, "text");
    }

    #[test]
    fn 测试转换事件() {
        let 原始 = serde_json::json!({
            "type": "message",
            "data": {
                "message_id": "123"
            }
        });
        let 事件 = 转换事件(原始, Some("QQ"), Some("123456")).unwrap();
        assert_eq!(事件.类型, "message");
        assert_eq!(事件.平台, "QQ");
    }

    #[test]
    fn 测试支持动作() {
        let 动作们 = 支持动作();
        assert!(动作们.contains(&"send_group_msg"));
    }

    #[test]
    fn 测试是v12() {
        assert!(是v12("/v12/send_group_msg", None, None));
        assert!(!是v12("/api/send_group_msg", None, None));
    }
}
