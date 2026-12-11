// network.rs - 网络层
//
// 对应 Python: 层路径.py + 来源.py 中的网络相关功能

use std::collections::HashMap;
use std::time::Duration;
use anyhow::{Result, Context};
use serde_json::Value;
use tokio::time::timeout;

/// HTTP 客户端
pub struct 网络客户端 {
    客户端: reqwest::Client,
    基础地址: String,
    超时: Duration,
}

impl 网络客户端 {
    /// 创建网络客户端
    pub fn 新建(基础地址: &str) -> Self {
        let 客户端 = reqwest::Client::builder()
            .timeout(Duration::from_secs(30))
            .build()
            .unwrap();

        Self {
            客户端,
            基础地址: 基础地址.to_string(),
            超时: Duration::from_secs(30),
        }
    }

    /// 发送 GET 请求
    pub async fn 获取(&self, 路径: &str) -> Result<Value> {
        let url = format!("{}{}", self.基础地址, 路径);
        let 响应 = timeout(self.超时, self.客户端.get(&url).send())
            .await
            .context("请求超时")?
            .context("请求失败")?;

        let 状态 = 响应.status();
        if !状态.is_success() {
            return Err(anyhow::anyhow!("HTTP 错误: {}", 状态));
        }

        let json = 响应.json::<Value>().await.context("解析响应失败")?;
        Ok(json)
    }

    /// 发送 POST 请求
    pub async fn 提交(&self, 路径: &str, 数据: &Value) -> Result<Value> {
        let url = format!("{}{}", self.基础地址, 路径);
        let 响应 = timeout(self.超时, self.客户端.post(&url).json(数据).send())
            .await
            .context("请求超时")?
            .context("请求失败")?;

        let 状态 = 响应.status();
        if !状态.is_success() {
            return Err(anyhow::anyhow!("HTTP 错误: {}", 状态));
        }

        let json = 响应.json::<Value>().await.context("解析响应失败")?;
        Ok(json)
    }

    /// 发送 POST 请求（表单）
    pub async fn 提交表单(&self, 路径: &str, 表单: &HashMap<String, String>) -> Result<Value> {
        let url = format!("{}{}", self.基础地址, 路径);
        let 响应 = timeout(self.超时, self.客户端.post(&url).form(表单).send())
            .await
            .context("请求超时")?
            .context("请求失败")?;

        let 状态 = 响应.status();
        if !状态.is_success() {
            return Err(anyhow::anyhow!("HTTP 错误: {}", 状态));
        }

        let json = 响应.json::<Value>().await.context("解析响应失败")?;
        Ok(json)
    }

    /// 设置超时
    pub fn 设超时(&mut self, 超时: Duration) {
        self.超时 = 超时;
    }
}

/// WebSocket 客户端
pub struct WebSocket客户端 {
    url: String,
}

impl WebSocket客户端 {
    /// 创建 WebSocket 客户端
    pub fn 新建(url: &str) -> Self {
        Self {
            url: url.to_string(),
        }
    }

    /// 连接
    pub async fn 连接(&self) -> Result<tokio_tungstenite::WebSocketStream<tokio_tungstenite::MaybeTlsStream<tokio::net::TcpStream>>> {
        let (ws, _) = tokio_tungstenite::connect_async(&self.url)
            .await
            .context("WebSocket 连接失败")?;
        Ok(ws)
    }
}

/// 服务器连接
pub struct 服务器连接 {
    客户端: 网络客户端,
    ws: Option<WebSocket客户端>,
}

impl 服务器连接 {
    /// 创建服务器连接
    pub fn 新建(地址: &str) -> Self {
        Self {
            客户端: 网络客户端::新建(地址),
            ws: None,
        }
    }

    /// 连接
    pub async fn 连接(&mut self) -> Result<()> {
        // 尝试 WebSocket 连接
        let ws_url = self.客户端.基础地址.replace("http://", "ws://").replace("https://", "wss://");
        let ws = WebSocket客户端::新建(&ws_url);
        self.ws = Some(ws);
        Ok(())
    }

    /// 发送请求
    pub async fn 发送(&self, 方法: &str, 路径: &str, 数据: Option<&Value>) -> Result<Value> {
        match 方法 {
            "GET" => self.客户端.获取(路径).await,
            "POST" => {
                if let Some(data) = 数据 {
                    self.客户端.提交(路径, data).await
                } else {
                    Err(anyhow::anyhow!("POST 请求需要数据"))
                }
            }
            _ => Err(anyhow::anyhow!("不支持的 HTTP 方法: {}", 方法)),
        }
    }
}

#[cfg(test)]
mod 测试 {
    use super::*;

    #[tokio::test]
    async fn 测试网络客户端创建() {
        let 客户端 = 网络客户端::新建("http://localhost:3000");
        assert_eq!(客户端.基础地址, "http://localhost:3000");
    }

    #[tokio::test]
    async fn 测试服务器连接() {
        let 连接 = 服务器连接::新建("http://localhost:3000");
        assert!(连接.ws.is_none());
    }
}
