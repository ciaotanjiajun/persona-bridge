//! 群文件服务 - 群文件管理

use crate::protocol::协议端;
use crate::oidb;
use crate::wire_format::{线消息, 字段, 字段值, 线格式类型};
use std::sync::Arc;

/// 群文件服务
pub struct 群文件服务 {
    端: Arc<协议端>,
}

impl 群文件服务 {
    pub fn new(端: Arc<协议端>) -> Self {
        Self { 端 }
    }

    /// 获取群文件列表
    pub async fn 取文件列表(&self, 群号: i64, 文件夹: Option<&str>) -> Result<serde_json::Value, String> {
        let mut msg = 线消息::new();
        
        // 字段1: group_id
        msg.字段们.push(字段 {
            字段号: 1,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(群号 as u64),
        });
        
        // 字段2: folder_id (可选)
        if let Some(folder) = 文件夹 {
            msg.字段们.push(字段 {
                字段号: 2,
                类型: 线格式类型::LengthDelimited,
                值: 字段值::String(folder.to_string()),
            });
        }
        
        let body = msg.编码();
        let 响应 = oidb::发包解析(&self.端, "GroupFileList", &body, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("获取群文件列表失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(响应.get("data").cloned().unwrap_or(serde_json::json!({})))
    }

    /// 上传群文件
    pub async fn 上传文件(&self, 群号: i64, 路径: &str, 名称: Option<&str>) -> Result<serde_json::Value, String> {
        let 数据 = std::fs::read(路径).map_err(|e| format!("读取文件失败: {}", e))?;
        let 文件名 = 名称.map(|s| s.to_string()).unwrap_or_else(|| {
            std::path::Path::new(路径)
                .file_name()
                .map(|s| s.to_string_lossy().to_string())
                .unwrap_or_else(|| "unknown".to_string())
        });
        
        let mut msg = 线消息::new();
        
        // 字段1: group_id
        msg.字段们.push(字段 {
            字段号: 1,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(群号 as u64),
        });
        
        // 字段2: file_name
        msg.字段们.push(字段 {
            字段号: 2,
            类型: 线格式类型::LengthDelimited,
            值: 字段值::String(文件名.clone()),
        });
        
        // 字段3: file_size
        msg.字段们.push(字段 {
            字段号: 3,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(数据.len() as u64),
        });
        
        let body = msg.编码();
        let 响应 = oidb::发包解析(&self.端, "GroupFileUpload", &body, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("上传群文件失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(serde_json::json!({
            "name": 文件名,
            "size": 数据.len(),
            "url": 响应.get("data").and_then(|d| d.get("url")).unwrap_or(&serde_json::Value::Null)
        }))
    }

    /// 删除群文件
    pub async fn 删除文件(&self, 群号: i64, 文件ID: &str) -> Result<(), String> {
        let mut msg = 线消息::new();
        
        // 字段1: group_id
        msg.字段们.push(字段 {
            字段号: 1,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(群号 as u64),
        });
        
        // 字段2: file_id
        msg.字段们.push(字段 {
            字段号: 2,
            类型: 线格式类型::LengthDelimited,
            值: 字段值::String(文件ID.to_string()),
        });
        
        let body = msg.编码();
        let 响应 = oidb::发包解析(&self.端, "GroupFileDelete", &body, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("删除群文件失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(())
    }

    /// 创建群文件夹
    pub async fn 创建文件夹(&self, 群号: i64, 名称: &str) -> Result<serde_json::Value, String> {
        let mut msg = 线消息::new();
        
        // 字段1: group_id
        msg.字段们.push(字段 {
            字段号: 1,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(群号 as u64),
        });
        
        // 字段2: folder_name
        msg.字段们.push(字段 {
            字段号: 2,
            类型: 线格式类型::LengthDelimited,
            值: 字段值::String(名称.to_string()),
        });
        
        let body = msg.编码();
        let 响应 = oidb::发包解析(&self.端, "GroupFolderCreate", &body, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("创建群文件夹失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(serde_json::json!({
            "name": 名称,
            "id": 响应.get("data").and_then(|d| d.get("folder_id")).unwrap_or(&serde_json::Value::Null)
        }))
    }

    /// 获取群文件信息
    pub async fn 取文件信息(&self, 群号: i64, 文件ID: &str) -> Result<serde_json::Value, String> {
        let mut msg = 线消息::new();
        
        // 字段1: group_id
        msg.字段们.push(字段 {
            字段号: 1,
            类型: 线格式类型::Varint,
            值: 字段值::Varint(群号 as u64),
        });
        
        // 字段2: file_id
        msg.字段们.push(字段 {
            字段号: 2,
            类型: 线格式类型::LengthDelimited,
            值: 字段值::String(文件ID.to_string()),
        });
        
        let body = msg.编码();
        let 响应 = oidb::发包解析(&self.端, "GroupFileInfo", &body, 8.0, true);
        
        if 响应.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return Err(format!("获取群文件信息失败: {}", 响应.get("message").and_then(|v| v.as_str()).unwrap_or("未知错误")));
        }
        
        Ok(响应.get("data").cloned().unwrap_or(serde_json::json!({})))
    }
}
