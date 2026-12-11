//! QQ 协议端 - Rust 实现
//! 替代 协议端.py
//!
//! 链路：QQ 进程里的 libqqhook.so ──unix socket（40 字节帧）──▶ 本进程 ──HTTP──▶ 机器人

pub mod persistence;
pub mod protocol;
pub mod codec;
pub mod actions;
pub mod service;
pub mod websocket;
pub mod message;
pub mod msgparse;
pub mod silk;
pub mod services;
pub mod wire_format;
pub mod oidb;
pub mod message_builder;
pub mod group_action_builder;
pub mod keepalive;
pub mod frame_session;
pub mod hook;

pub use persistence::持久化;
pub use protocol::协议端;
