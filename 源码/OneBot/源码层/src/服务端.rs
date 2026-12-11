//! OneBot 服务端 - Rust 实现
//! 替代 服务端.py

use anyhow::Result;
use tokio::net::{TcpListener, TcpStream};
use tokio::io::{AsyncReadExt, AsyncWriteExt};

use onebot::frame;

#[tokio::main]
async fn main() -> Result<()> {
    println!("OneBot 服务端 (Rust)");
    
    let addr = "127.0.0.1:3000";
    let listener = TcpListener::bind(addr).await?;
    println!("启动: http://{}", addr);
    
    loop {
        let (stream, _) = listener.accept().await?;
        tokio::spawn(async move {
            let _ = handle(stream).await;
        });
    }
}

async fn handle(mut stream: TcpStream) -> Result<()> {
    let mut buf = vec![0u8; 1024];
    loop {
        let n = stream.read(&mut buf).await?;
        if n == 0 { break; }
        
        // 简单的文本协议处理
        let text = String::from_utf8_lossy(&buf[..n]);
        println!("收到: {}", text);
        
        // 解析消息段
        if let Ok(段们) = frame::解析段们(&text) {
            println!("解析到 {} 个段", 段们.len());
        }
        
        stream.write_all(b"OK").await?;
    }
    Ok(())
}
