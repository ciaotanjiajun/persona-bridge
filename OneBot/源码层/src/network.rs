//! WebSocket 服务

use tokio::net::TcpListener;
use tokio_tungstenite::accept_async;
use futures_util::{SinkExt, StreamExt};
use tokio::sync::broadcast;

pub struct WsServer {
    addr: String,
    tx: broadcast::Sender<String>,
}

impl WsServer {
    pub fn new(addr: &str) -> Self {
        let (tx, _) = broadcast::channel(1000);
        Self { addr: addr.into(), tx }
    }
    
    pub async fn start(&self) -> anyhow::Result<()> {
        let listener = TcpListener::bind(&self.addr).await?;
        println!("WebSocket: ws://{}", self.addr);
        while let Ok((stream, _)) = listener.accept().await {
            let tx = self.tx.clone();
            tokio::spawn(async move {
                let _ = handle(stream, tx).await;
            });
        }
        Ok(())
    }
}

async fn handle(stream: tokio::net::TcpStream, tx: broadcast::Sender<String>) -> anyhow::Result<()> {
    let ws = accept_async(stream).await?;
    let (mut w, mut r) = ws.split();
    let mut rx = tx.subscribe();
    loop {
        tokio::select! {
            msg = r.next() => {
                match msg {
                    Some(Ok(_)) | None => break,
                    _ => {}
                }
            }
            msg = rx.recv() => {
                if let Ok(t) = msg {
                    use tokio_tungstenite::tungstenite::Message;
                    w.send(Message::Text(t)).await?;
                }
            }
        }
    }
    Ok(())
}
