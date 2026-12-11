//! WebSocket 网络 - Rust 实现
//! 替代 网络.rs

use anyhow::Result;

use onebot::network;

#[tokio::main]
async fn main() -> Result<()> {
    println!("WebSocket 网络 (Rust)");
    
    let addr = "http://0.0.0.0:8080";
    let 连接 = network::服务器连接::新建(addr);
    
    println!("启动: {}", addr);
    
    // 简单的测试请求
    match 连接.发送("GET", "/status", None).await {
        Ok(响应) => println!("响应: {}", 响应),
        Err(e) => println!("请求失败: {}", e),
    }
    
    Ok(())
}
