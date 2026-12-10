//! QQ 消息解析 - Rust 实现
//! 替代 消息解析.py

use anyhow::Result;
use serde_json::json;

mod parser;
use parser::MessageParser;

fn main() -> Result<()> {
    println!("QQ 消息解析 (Rust)");
    
    let data = b"\x0a\x0btest";
    let parser = MessageParser::new();
    let result = parser.parse(data)?;
    
    println!("解析结果: {}", serde_json::to_string_pretty(&result)?);
    
    Ok(())
}
