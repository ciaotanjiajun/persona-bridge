//! 保活机制 - 心跳、看护连接、登录态轮询、自动重连
//!
//! 对应 Python 协议端.py 的 _心跳 / _看护连接 / _登录态轮询 / 等载荷
//!
//! **这三个机制缺一个就会掉线**：
//! - 心跳：每 30 秒向机器人报 meta_event/heartbeat，不报机器人判我们死了
//! - 看护：每 8 秒检测载荷连接，断了自动重连
//! - 登录态轮询：每 0.5 秒上报登录态，登录后预热名单

use crate::protocol::协议端;
use std::sync::Arc;
use std::time::Duration;

/// 启动所有保活任务
pub fn 启动保活(端: Arc<协议端>) {
    // 心跳
    {
        let 端 = 端.clone();
        tokio::spawn(async move {
            心跳循环(端).await;
        });
    }
    // 看护连接
    {
        let 端 = 端.clone();
        tokio::spawn(async move {
            看护连接(端).await;
        });
    }
    // 登录态轮询
    {
        let 端 = 端.clone();
        tokio::spawn(async move {
            登录态轮询(端).await;
        });
    }
}

/// 每 30 秒给机器人一条 meta_event/heartbeat
///
/// 没有它，机器人会判我们死了。
/// 心跳里多带一个 `载荷`（= 钩子.健康()）——
/// 载荷可能在 QQ 进程里静默死掉，协议端自己活得好好的、心跳照跳，
/// 但 QQ 其实发不出话。载荷健康单独一个字段，谁需要谁看。
async fn 心跳循环(端: Arc<协议端>) {
    loop {
        tokio::time::sleep(Duration::from_secs(30)).await;

        let (在线, 载荷健康) = {
            let 登录态 = match 端.钩子() {
                Some(h) => h.登录态().await,
                None => serde_json::json!({"loggedIn": false}),
            };
            let 在线 = 登录态.get("loggedIn")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let 载荷健康 = 端.钩子().map(|h| h.健康()).unwrap_or(false);
            (在线, 载荷健康)
        };

        let 事件 = serde_json::json!({
            "post_type": "meta_event",
            "meta_event_type": "heartbeat",
            "time": chrono::Utc::now().timestamp(),
            "self_id": 端.账号.parse::<i64>().unwrap_or(0),
            "status": {
                "online": 在线,
                "good": true,
                "载荷": 载荷健康
            },
            "interval": 30000
        });

        端.投递(事件);
    }
}

/// 每 8 秒检测载荷连接，断了自动重连
///
/// QQ 会重启（换 pid 就换一套 socket）。断了就重新找主进程再连，别等人来救。
async fn 看护连接(端: Arc<协议端>) {
    loop {
        tokio::time::sleep(Duration::from_secs(8)).await;

        if let Some(钩子) = 端.钩子() {
            if !钩子.健康() {
                log::error!("载荷连接断了，重连中…");
                钩子.关闭().await;
                match 钩子.重连(20).await {
                    Ok(_) => {
                        log::info!("已重连");
                        上报登录态(&端).await;
                    }
                    Err(e) => {
                        log::error!("重连失败: {}", e);
                    }
                }
            }
        }
    }
}

/// 每 0.5 秒上报登录态；登录后预热名单
async fn 登录态轮询(端: Arc<协议端>) {
    let mut 预热过了 = false;

    loop {
        上报登录态(&端).await;

        // 登录后预热一次名单
        if !预热过了 {
            if let Some(钩子) = 端.钩子() {
                let 登录态 = 钩子.登录态().await;
                if 登录态.get("loggedIn").and_then(|v| v.as_bool()).unwrap_or(false) {
                    预热过了 = true;
                    let 端2 = 端.clone();
                    tokio::spawn(async move {
                        预热名单(端2).await;
                    });
                }
            }
        }

        tokio::time::sleep(Duration::from_millis(500)).await;
    }
}

/// 上报登录态
async fn 上报登录态(端: &协议端) {
    if let Some(钩子) = 端.钩子() {
        let 登录态 = 钩子.登录态().await;
        log::debug!("登录态: {}", 登录态);
    }
}

/// 登录后建全量 uid 表：好友 + 每个群的成员
///
/// 不预热的话，本地表里只有好友的 uid，
/// 给谁点赞、设谁的名片/头衔、设输入状态对群里的人一律报「还不知道 uid」。
async fn 预热名单(端: Arc<协议端>) {
    use crate::actions::接口表;
    let 开始 = std::time::Instant::now();

    log::info!("预热名单开始…");

    // 拉群列表
    let 群们结果 = 端.处理动作("get_group_list", &serde_json::json!({}));
    let 群们 = 群们结果.get("data")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();

    let mut 加 = 0i64;

    for g in &群们 {
        let gid = g.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
        if gid == 0 {
            continue;
        }

        let 成员结果 = 端.处理动作("get_group_member_list", &serde_json::json!({"group_id": gid}));
        if let Some(成员们) = 成员结果.get("data").and_then(|v| v.as_array()) {
            for m in 成员们 {
                let uin = m.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
                let uid = m.get("uid").and_then(|v| v.as_str()).unwrap_or("");
                if uin != 0 && !uid.is_empty() {
                    端.编解码.lock().记uid(uin, uid);
                    加 += 1;
                }
            }
        }
    }

    log::info!(
        "预热名单：{} 个群，补了 {} 条 uid，耗时 {:.1}s",
        群们.len(), 加, 开始.elapsed().as_secs_f64()
    );
}

/// 等 QQ 起来并被注入 —— 等到为止，不因此退出
///
/// 协议端启动时载荷可能还没挂上，这时不能退出（systemd 会永久 failed），
/// 要一直等到载荷连上。
pub async fn 等载荷(端: &协议端, 间隔秒: u64, 提醒秒: u64) {
    let 开始 = std::time::Instant::now();
    let mut 上次提醒 = std::time::Instant::now();
    let mut 原因 = "还没开始找".to_string();

    loop {
        // 尝试连接
        let ok = if let Some(钩子) = 端.钩子() {
            match 钩子.连接().await {
                Ok(_) => true,
                Err(e) => {
                    原因 = format!("管道连不上：{}", e);
                    false
                }
            }
        } else {
            原因 = "没有钩子对象".to_string();
            false
        };

        if ok {
            log::info!("载荷管道已连上「等了 {} 秒」", 开始.elapsed().as_secs());
            return;
        }

        // 定期提醒（用「距上次提醒」比较 —— 别拿两个 elapsed 相减，那样永远不触发，
        // 连接失败的真因就被静默吞了，看着像"卡死没反应"）
        if 上次提醒.elapsed() >= Duration::from_secs(提醒秒) {
            上次提醒 = std::time::Instant::now();
            log::info!(
                "等 QQ「{}」已等 {} 秒",
                原因, 开始.elapsed().as_secs()
            );
        }

        tokio::time::sleep(Duration::from_secs(间隔秒)).await;
    }
}
