//! 消息构造器 - 构建 QQ 消息元素
//! 替代 消息构造.py

use serde_json::{json, Value};

/// 消息构造器
pub struct 消息构造器;

impl 消息构造器 {
    /// 构造文本元素
    pub fn 文本元素(text: &str) -> Value {
        json!({
            "type": "text",
            "data": { "text": text }
        })
    }

    /// 构造图片元素
    pub fn 图片元素(url: &str, md5: &str) -> Value {
        json!({
            "type": "image",
            "data": {
                "file": url,
                "md5": md5
            }
        })
    }

    /// 构造表情元素
    pub fn 表情元素(id: i64) -> Value {
        json!({
            "type": "face",
            "data": { "id": id }
        })
    }

    /// 构造 @ 元素
    pub fn at元素(qq: &str) -> Value {
        json!({
            "type": "at",
            "data": { "qq": qq }
        })
    }

    /// 构造回复元素
    pub fn 回复元素(id: &str) -> Value {
        json!({
            "type": "reply",
            "data": { "id": id }
        })
    }

    /// 构造语音元素
    pub fn 语音元素(url: &str) -> Value {
        json!({
            "type": "record",
            "data": { "file": url }
        })
    }

    /// 构造文件元素
    pub fn 文件元素(name: &str, url: &str, size: i64) -> Value {
        json!({
            "type": "file",
            "data": {
                "name": name,
                "url": url,
                "size": size
            }
        })
    }

    /// 构造群消息请求
    pub fn 构造群消息(group_id: i64, message: Value) -> Value {
        json!({
            "group_id": group_id,
            "message": message
        })
    }

    /// 构造私聊消息请求
    pub fn 构造私聊消息(user_id: i64, message: Value) -> Value {
        json!({
            "user_id": user_id,
            "message": message
        })
    }

    /// 解析 CQ 码到消息段
    pub fn 解析cq码(text: &str) -> Vec<Value> {
        let mut segments = Vec::new();
        let mut current = String::new();
        let mut in_cq = false;
        let mut cq_content = String::new();

        for ch in text.chars() {
            match ch {
                '[' if !in_cq => {
                    if !current.is_empty() {
                        segments.push(Self::文本元素(&current));
                        current.clear();
                    }
                    in_cq = true;
                    cq_content.clear();
                }
                ']' if in_cq => {
                    in_cq = false;
                    if let Some(seg) = Self::解析cq段(&cq_content) {
                        segments.push(seg);
                    }
                }
                _ => {
                    if in_cq {
                        cq_content.push(ch);
                    } else {
                        current.push(ch);
                    }
                }
            }
        }

        if !current.is_empty() {
            segments.push(Self::文本元素(&current));
        }

        segments
    }

    fn 解析cq段(content: &str) -> Option<Value> {
        let parts: Vec<&str> = content.split(',').collect();
        if parts.is_empty() {
            return None;
        }

        let seg_type = parts[0];
        let mut data = serde_json::Map::new();

        for part in &parts[1..] {
            if let Some((key, value)) = part.split_once('=') {
                data.insert(key.to_string(), Value::String(value.to_string()));
            }
        }

        Some(json!({
            "type": seg_type,
            "data": Value::Object(data)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试文本元素() {
        let e = 消息构造器::文本元素("hello");
        assert_eq!(e["type"], "text");
        assert_eq!(e["data"]["text"], "hello");
    }

    #[test]
    fn 测试at元素() {
        let e = 消息构造器::at元素("12345");
        assert_eq!(e["type"], "at");
        assert_eq!(e["data"]["qq"], "12345");
    }

    #[test]
    fn 测试回复元素() {
        let e = 消息构造器::回复元素("999");
        assert_eq!(e["type"], "reply");
        assert_eq!(e["data"]["id"], "999");
    }

    #[test]
    fn 测试cq码解析() {
        let segs = 消息构造器::解析cq码("hello [CQ:at,qq=123] world");
        assert_eq!(segs.len(), 3);
        assert_eq!(segs[0]["data"]["text"], "hello ");
        assert_eq!(segs[1]["type"], "CQ:at");
    }

    #[test]
    fn 测试群消息构造() {
        let msg = 消息构造器::构造群消息(12345, 消息构造器::文本元素("hi"));
        assert_eq!(msg["group_id"], 12345);
    }

    #[test]
    fn 测试私聊消息构造() {
        let msg = 消息构造器::构造私聊消息(67890, 消息构造器::文本元素("hi"));
        assert_eq!(msg["user_id"], 67890);
    }
}
