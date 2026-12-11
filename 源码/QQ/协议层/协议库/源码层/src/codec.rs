//! 编解码器 - NT 包 ↔ OneBot 消息

use std::collections::HashMap;
use std::sync::Arc;

/// 编解码器：负责 uin ↔ uid 映射和消息段处理
pub struct 编解码器 {
    /// 协议端引用（发图/发语音/发文件要用到它）
    端: Option<Arc<协议端>>,
    /// 内存 uid 表（快照 + SQLite 缓存）
    _uid表: HashMap<i64, String>,
    /// 是否补过好友
    _补过好友: bool,
}

impl 编解码器 {
    pub fn new() -> Self {
        Self {
            端: None,
            _uid表: HashMap::new(),
            _补过好友: false,
        }
    }

    /// 把协议端挂上来：发图/发语音/发文件要借它的钩子、账号和等应答
    pub fn 挂端(&mut self, 端: Arc<协议端>) {
        self.端 = Some(端);
    }

    /// uin → uid。值从收包与名单快照里攒。
    /// 优先 SQLite（持久化），回落内存字典。
    pub fn 取uid(&mut self, uin: i64) -> Option<String> {
        // 1. 查 SQLite
        if let Some(端) = &self.端 {
            if let Some(持) = &端.持久 {
                if let Some(hit) = 持.查uid(uin) {
                    return Some(hit);
                }
            }
        }

        // 2. 内存字典
        if !self._uid表.is_empty() {
            if let Some(uid) = self._uid表.get(&uin) {
                return Some(uid.clone());
            }
        }

        // 3. 尝试从快照加载
        self._加载快照();

        self._uid表.get(&uin).cloned()
    }

    /// uid → uin 反查。桥接给的 at 元素里只有 uid。
    pub fn 取uin(&mut self, uid: &str) -> Option<i64> {
        let 键 = uid.trim().to_string();
        if 键.is_empty() {
            return None;
        }

        // 1. 查 SQLite
        if let Some(端) = &self.端 {
            if let Some(持) = &端.持久 {
                if let Some(hit) = 持.查uin(&键) {
                    return Some(hit);
                }
            }
        }

        // 2. 确保表建好
        self._加载快照();

        // 3. 遍历查找
        for (uin, u) in &self._uid表 {
            if u == &键 {
                return Some(*uin);
            }
        }
        None
    }

    /// 收包时把 uin→uid 记下来
    pub fn 记uid(&mut self, uin: i64, uid: &str) {
        if uin == 0 || uid.trim().is_empty() {
            return;
        }
        self._uid表.insert(uin, uid.to_string());

        // 持久化到 SQLite
        if let Some(端) = &self.端 {
            if let Some(持) = &端.持久 {
                持.存uid(uin, uid);
            }
        }
    }

    fn _加载快照(&mut self) {
        if !self._uid表.is_empty() {
            return;
        }

        // 从 SQLite 批量加载
        if let Some(端) = &self.端 {
            if let Some(持) = &端.持久 {
                for (uin, uid) in 持.全部uid() {
                    self._uid表.insert(uin, uid);
                }
            }
        }
    }

    /// 把一个 OneBot 消息段收进来。不认识的段如实报，别静默丢。
    pub fn 收段(&self, 段们: &mut Vec<(String, serde_json::Value)>, 段: &serde_json::Value) -> Result<(), String> {
        let 类 = 段.get("type").and_then(|v| v.as_str()).unwrap_or("");
        let 数据 = 段.get("data").cloned().unwrap_or(serde_json::Value::Null);

        match 类 {
            "text" => {
                let text = 数据.get("text")
                    .and_then(|v| v.as_str())
                    .or_else(|| 段.get("text").and_then(|v| v.as_str()))
                    .unwrap_or("");
                段们.push(("text".to_string(), serde_json::json!(text)));
            }
            "image" | "record" | "file" => {
                段们.push((类.to_string(), 数据));
            }
            "face" => {
                return Err("表情段还没接（需要 0xfe1 那套 face 元素）".to_string());
            }
            _ => {
                return Err(format!("还不支持 {} 段", 类));
            }
        }
        Ok(())
    }

    /// 从图片段里找出本地文件路径
    /// 支持 file / path / url 三个键，file:// 前缀，以及 base64://
    pub fn 图片段本地路径(数据: &serde_json::Value) -> Option<String> {
        for 键 in ["file", "path", "url"] {
            let 值 = 数据.get(键).and_then(|v| v.as_str()).unwrap_or("");
            if 值.is_empty() {
                continue;
            }
            if 值.starts_with("base64://") {
                // TODO: 调用 消息构造._落盘base64
                return None;
            }
            let 路 = if 值.starts_with("file://") {
                &值[7..]
            } else {
                值
            };
            if std::path::Path::new(路).is_file() {
                return Some(路.to_string());
            }
        }
        None
    }
}

use crate::protocol::协议端;
