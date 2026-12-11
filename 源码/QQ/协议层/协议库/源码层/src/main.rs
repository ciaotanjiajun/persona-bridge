//! QQ 协议端 - 主入口
//! 替代 协议端.py
//!
//! 启动流程：
//!   1. 读环境变量（账号/昵称/投递地址/运行时目录）
//!   2. 建持久化 + 协议端 + 钩子
//!   3. 等载荷挂上（不因此退出，防 systemd 永久 failed）
//!   4. 启动保活（心跳/看护/登录态轮询）
//!   5. 启动 HTTP 动作服务
//!   6. 跑协议端事件循环

use qq_protocol::{协议端, 持久化, service::动作服务, hook::钩子, keepalive};
use std::sync::Arc;

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    env_logger::init();

    let 账号 = std::env::var("QQ_ACCOUNT").unwrap_or_default();
    let 昵称 = std::env::var("QQ_NICKNAME").unwrap_or_else(|_| "伊蕾娜".to_string());
    let 投递地址 = std::env::var("BOT_URL").unwrap_or_else(|_| "http://127.0.0.1:8080/onebot".to_string());
    let 运行时目录 = std::env::var("QQ_RUNTIME_DIR")
        .unwrap_or_else(|_| format!("连接/账号/QQ/{}/运行时", 账号));
    let 动作端口: u16 = std::env::var("QQ_ACTION_PORT")
        .ok()
        .and_then(|v| v.parse().ok())
        .unwrap_or(3000);
    let token = std::env::var("QQ_ACTION_TOKEN").unwrap_or_default();

    log::info!("QQ 协议端启动");
    log::info!("账号: {}  昵称: {}", 账号, 昵称);

    // 1. 创建持久化
    let 持久 = 持久化::new(&运行时目录);

    // 2. 创建协议端 + 钩子
    let 端 = 协议端::new(&账号, &昵称, "12", &投递地址, Some(持久));
    let 钩 = Arc::new(钩子::new(&运行时目录));
    端.设钩子(钩.clone());

    // 3. 先启动 HTTP 动作服务（tokio::spawn，不阻塞主循环）。
    //    必须在「等载荷」之前：载荷没挂上时机器人也要能 get_status / 发动作，
    //    否则动作服务永远不起，机器人侧就一直报「无心跳」。
    //    （对齐 B 站/抖音协议端的顺序：HTTP 先起，轮询/心跳后起。）
    {
        let 服务 = 动作服务::new(端.clone(), "127.0.0.1", 动作端口, &token);
        tokio::spawn(async move {
            if let Err(e) = 服务.启动().await {
                log::error!("动作服务异常退出: {}", e);
            }
        });
    }

    // 4. 等载荷挂上（不因此退出，防 systemd 永久 failed）
    log::info!("等载荷连接…");
    keepalive::等载荷(&端, 2, 15).await;

    // 5. 启动保活（心跳 30s / 看护 8s / 登录态 0.5s）
    keepalive::启动保活(端.clone());
    log::info!("保活已启动（心跳/看护/登录态轮询）");

    // 6. 跑协议端事件循环（启动收包 + 事件发送循环，都在后台线程）
    端.跑();

    // 跑() 不阻塞（后台线程接管了收发），主线程必须**永久停在这**，
    // 否则 main 返回 → 进程退出 → 心跳/发送全断 → 机器人误报"掉线"。
    // 等 SIGTERM/SIGINT（systemd stop / Ctrl-C）再退。
    log::info!("主循环挂起（心跳/收发在后台线程跑）");
    tokio::signal::ctrl_c().await.ok();
    log::warn!("收到退出信号，协议端退出");
    Ok(())
}
