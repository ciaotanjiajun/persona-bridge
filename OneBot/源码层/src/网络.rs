//! WebSocket 网络 - Rust 实现
//! 替代 网络.rs

use anyhow::Result;

use onebot::network::WsServer;

#[tokio::main]
async fn main() -> Result<()> {
    println!("WebSocket 网络 (Rust)");
    let server = WsServer::new("0.0.0.0:8080");
    server.start().await?;
    Ok(())
}
