//! OneBot 服务端 - Rust 实现
//! 替代 服务端.py

use anyhow::Result;
use tokio::net::{TcpListener, TcpStream};
use tokio::io::{AsyncReadExt, AsyncWriteExt};

use onebot::frame::Frame;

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
        if let Ok(frame) = Frame::decode(&buf[..n]) {
            println!("收到帧: op={}", frame.header.op);
        }
        stream.write_all(b"OK").await?;
    }
    Ok(())
}
