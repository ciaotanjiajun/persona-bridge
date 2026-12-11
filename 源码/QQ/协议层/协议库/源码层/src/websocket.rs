//! WebSocket 通信模块
//! 支持正向 WebSocket (ws://) 和反向 WebSocket (ws:// 连接到机器人)

use crate::protocol::协议端;
use std::sync::Arc;
use tokio::net::TcpListener;
use tokio_tungstenite::{accept_async, connect_async};
use futures_util::{SinkExt, StreamExt};
use tokio::sync::broadcast;

/// WebSocket 服务端
pub struct Ws服务 {
    #[allow(dead_code)]
    端: Arc<协议端>,
    主机: String,
    端口: u16,
    路径: String,
    token: String,
    tx: broadcast::Sender<String>,
}

impl Ws服务 {
    pub fn new(端: Arc<协议端>, 主机: &str, 端口: u16, 路径: &str, token: &str) -> Self {
        let (tx, _) = broadcast::channel(1000);
        Self {
            端,
            主机: 主机.to_string(),
            端口,
            路径: 路径.to_string(),
            token: token.to_string(),
            tx,
        }
    }

    /// 启动 WebSocket 服务
    pub async fn 启动(&self) -> anyhow::Result<()> {
        let addr = format!("{}:{}", self.主机, self.端口);
        let listener = TcpListener::bind(&addr).await?;
        log::info!("WebSocket 服务启动: ws://{}{}", addr, self.路径);

        while let Ok((stream, _)) = listener.accept().await {
            let tx = self.tx.clone();
            let 端 = self.端.clone();
            tokio::spawn(async move {
                let _ = 处理连接(stream, tx, 端).await;
            });
        }
        Ok(())
    }

    /// 广播事件
    pub fn 广播(&self, 事件: &serde_json::Value) {
        if let Ok(json) = serde_json::to_string(事件) {
            let _ = self.tx.send(json);
        }
    }
}

async fn 处理连接(
    stream: tokio::net::TcpStream,
    tx: broadcast::Sender<String>,
    端: Arc<协议端>,
) -> anyhow::Result<()> {
    let ws = accept_async(stream).await?;
    let (mut w, mut r) = ws.split();
    let mut rx = tx.subscribe();

    loop {
        tokio::select! {
            msg = r.next() => {
                match msg {
                    Some(Ok(msg)) => {
                        if let tokio_tungstenite::tungstenite::Message::Text(text) = msg {
                            处理消息(&端, &text, &mut w).await?;
                        }
                    }
                    Some(Err(_)) | None => break,
                }
            }
            msg = rx.recv() => {
                if let Ok(text) = msg {
                    use tokio_tungstenite::tungstenite::Message;
                    w.send(Message::Text(text)).await?;
                }
            }
        }
    }
    Ok(())
}

async fn 处理消息<S>(
    端: &协议端,
    text: &str,
    w: &mut futures_util::stream::SplitSink<S, tokio_tungstenite::tungstenite::Message>,
) -> anyhow::Result<()>
where
    S: futures_util::Stream<Item = Result<tokio_tungstenite::tungstenite::Message, tokio_tungstenite::tungstenite::Error>>
        + futures_util::Sink<tokio_tungstenite::tungstenite::Message, Error = tokio_tungstenite::tungstenite::Error>
        + Unpin,
{
    use tokio_tungstenite::tungstenite::Message;

    if let Ok(req) = serde_json::from_str::<serde_json::Value>(text) {
        let action = req.get("action").and_then(|v| v.as_str()).unwrap_or("");
        let params = req.get("params").cloned().unwrap_or(serde_json::json!({}));
        let echo = req.get("echo").cloned();

        let result = crate::service::处理动作(端, action, params);

        let mut response = result;
        if let Some(echo) = echo {
            if let Some(obj) = response.as_object_mut() {
                obj.insert("echo".to_string(), echo);
            }
        }

        if let Ok(json) = serde_json::to_string(&response) {
            w.send(Message::Text(json)).await?;
        }
    }
    Ok(())
}

/// 反向 WebSocket 客户端
pub struct Ws客户端 {
    #[allow(dead_code)]
    端: Arc<协议端>,
    url: String,
    token: String,
}

impl Ws客户端 {
    pub fn new(端: Arc<协议端>, url: &str, token: &str) -> Self {
        Self {
            端,
            url: url.to_string(),
            token: token.to_string(),
        }
    }

    /// 连接到反向 WebSocket 服务
    pub async fn 连接(&self) -> anyhow::Result<()> {
        let (ws, _) = connect_async(&self.url).await?;
        log::info!("反向 WebSocket 已连接: {}", self.url);

        let (mut w, mut r) = ws.split();
        let 端 = self.端.clone();

        // 发送鉴权
        if !self.token.is_empty() {
            let auth = serde_json::json!({
                "action": "get_status",
                "params": {},
                "echo": "auth"
            });
            if let Ok(json) = serde_json::to_string(&auth) {
                use tokio_tungstenite::tungstenite::Message;
                w.send(Message::Text(json)).await?;
            }
        }

        // 接收消息
        while let Some(msg) = r.next().await {
            match msg {
                Ok(msg) => {
                    if let tokio_tungstenite::tungstenite::Message::Text(text) = msg {
                        if let Ok(req) = serde_json::from_str::<serde_json::Value>(&text) {
                            let action = req.get("action").and_then(|v| v.as_str()).unwrap_or("");
                            let params = req.get("params").cloned().unwrap_or(serde_json::json!({}));

                            let result = crate::service::处理动作(&端, action, params);

                            if let Ok(json) = serde_json::to_string(&result) {
                                use tokio_tungstenite::tungstenite::Message;
                                w.send(Message::Text(json)).await?;
                            }
                        }
                    }
                }
                Err(_) => break,
            }
        }
        Ok(())
    }
}
