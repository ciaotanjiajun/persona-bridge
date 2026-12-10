//! OneBot Rust 实现
//! 
//! 将 Python 版本的 OneBot 协议层转换为 Rust

pub mod source;
pub mod network;
pub mod frame;
pub mod v12;
pub mod polling;
pub mod source_detect;
pub mod logging;

// 重新导出常用类型
pub use source::{平台, 账号配置, 账号管理器};
pub use network::{网络客户端, WebSocket客户端, 服务器连接};
pub use frame::{段, 事件, 动作, 结果};
pub use v12::{段们, 转事件, 转结果, 支持动作, 动作 as 转动作};
pub use polling::{轮询骨架, 日志级别 as 轮询日志级别};
pub use source_detect::{认, 认牌子, 说明 as 来源说明};
pub use logging::{日志级别, 日志管理器};
