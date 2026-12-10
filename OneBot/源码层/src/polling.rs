//! polling.rs - 轮询骨架
//!
//! 对应 Python: 轮询骨架.py (99 行)
//!
//! B 站 / 抖音协议端共用的「心跳 + 扫一轮 + 三档退避」循环

use std::sync::{Arc, atomic::{AtomicBool, AtomicI64, Ordering}};
use std::time::{Duration, Instant};
use anyhow::Result;
use tokio::time::{sleep, timeout};
use serde_json::json;

/// 日志级别
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum 日志级别 {
    静默,
    错误,
    常规,
    详细,
    追踪,
}

/// 轮询骨架
pub struct 轮询骨架 {
    pub 平台名: String,
    pub 轮询秒: u64,
    pub 停止: Arc<AtomicBool>,
    
    // 状态
    种子: AtomicBool,
    退避: AtomicI64,
    统计轮: AtomicI64,
    统计投递: AtomicI64,
    统计失败: AtomicI64,
    最后成功: AtomicI64,
}

impl 轮询骨架 {
    /// 创建轮询骨架
    pub fn 新建(平台名: &str, 轮询秒: u64) -> Self {
        Self {
            平台名: 平台名.to_string(),
            轮询秒,
            停止: Arc::new(AtomicBool::new(false)),
            种子: AtomicBool::new(false),
            退避: AtomicI64::new(轮询秒 as i64),
            统计轮: AtomicI64::new(0),
            统计投递: AtomicI64::new(0),
            统计失败: AtomicI64::new(0),
            最后成功: AtomicI64::new(0),
        }
    }
    
    /// 轮询准备（默认不做事）
    pub async fn 轮询准备(&self) -> Result<()> {
        Ok(())
    }
    
    /// 心跳 self_id
    pub fn 心跳id(&self) -> i64 {
        0 // 子类实现
    }
    
    /// 扫一轮（子类必须实现）
    pub async fn 扫一轮(&self) -> Result<i64> {
        Err(anyhow::anyhow!("平台自己实现"))
    }
    
    /// 过期话
    pub fn 过期话(&self, e: &str) -> String {
        format!("{} —— 登录态过期了，把 账号信息.yaml 的 cookie 换一份。", e)
    }
    
    /// 风控话
    pub fn 风控话(&self, e: &str, 退避: f64) -> String {
        format!("{} —— 退避到 {:.0} 秒（别硬刷）", e, 退避)
    }
    
    /// 失败话
    pub fn 失败话(&self, e: &str, 秒: f64) -> String {
        format!("{} —— {:.0} 秒后重试", e, 秒)
    }
    
    /// 出错话
    pub fn 出错话(&self, e: &str, 退避: f64) -> String {
        format!("轮询出错：{} —— {:.0} 秒后重试", e, 退避)
    }
    
    /// 投递（子类实现）
    pub async fn 投递(&self, 事件: serde_json::Value) -> Result<()> {
        let _ = 事件;
        Ok(())
    }
    
    /// 心跳循环
    pub async fn 心跳(&self) {
        while !self.停止.load(Ordering::SeqCst) {
            let 事件 = json!({
                "time": chrono::Utc::now().timestamp(),
                "self_id": self.心跳id(),
                "post_type": "meta_event",
                "meta_event_type": "heartbeat",
                "status": {"online": true, "good": true},
                "interval": 30000,
                "平台": self.平台名,
            });
            
            let _ = self.投递(事件).await;
            
            tokio::select! {
                _ = sleep(Duration::from_secs(30)) => {}
                _ = self.等待停止() => break,
            }
        }
    }
    
    /// 轮询循环
    pub async fn 轮询(&self) {
        let mut 日志轮 = 0;
        
        while !self.停止.load(Ordering::SeqCst) {
            // 轮询准备
            if let Err(e) = self.轮询准备().await {
                self.种子.store(true, Ordering::SeqCst);
                self.统计失败.fetch_add(1, Ordering::SeqCst);
                let 退避 = self.加退避(1.5, 60, 600);
                log::error!("{}", self.出错话(&e.to_string(), 退避 as f64));
                self.等待秒(退避 as u64).await;
                continue;
            }
            
            // 扫一轮
            match self.扫一轮().await {
                Ok(n) => {
                    self.种子.store(true, Ordering::SeqCst);
                    // 成功也别把退避打回原形，缓慢回落
                    let 当前 = self.退避.load(Ordering::SeqCst);
                    let 新退避 = std::cmp::max(self.轮询秒 as i64, (当前 as f64 / 1.2) as i64);
                    self.退避.store(新退避, Ordering::SeqCst);
                    
                    self.统计轮.fetch_add(1, Ordering::SeqCst);
                    self.统计投递.fetch_add(n, Ordering::SeqCst);
                    self.最后成功.store(chrono::Utc::now().timestamp(), Ordering::SeqCst);
                    
                    // 节流日志：每 30 轮打一条
                    日志轮 += 1;
                    if 日志轮 % 30 == 0 {
                        let 轮 = self.统计轮.load(Ordering::SeqCst);
                        let 投 = self.统计投递.load(Ordering::SeqCst);
                        let 退避 = self.退避.load(Ordering::SeqCst);
                        log::info!("轮询心跳：累计 {} 轮，投递 {} 条，退避 {} 秒", 轮, 投, 退避);
                    }
                    
                    // 有新消息就快点看下一轮
                    let 等待 = if n > 0 { 1 } else { self.轮询秒 };
                    self.等待秒(等待).await;
                }
                Err(e) => {
                    self.种子.store(true, Ordering::SeqCst);
                    self.统计失败.fetch_add(1, Ordering::SeqCst);
                    
                    let e_str = e.to_string();
                    if e_str.contains("过期") {
                        log::error!("{}", self.过期话(&e_str));
                        self.等待秒(300).await;
                    } else if e_str.contains("风控") {
                        let 退避 = self.加退避(1.6, 120, 600);
                        log::error!("{}", self.风控话(&e_str, 退避 as f64));
                        self.等待秒(退避 as u64).await;
                    } else {
                        log::error!("{}", self.失败话(&e_str, self.轮询秒 as f64));
                        self.等待秒(self.轮询秒).await;
                    }
                }
            }
        }
    }
    
    /// 增加退避
    fn 加退避(&self, 倍数: f64, 起步: i64, 顶: i64) -> i64 {
        let 当前 = self.退避.load(Ordering::SeqCst);
        let 新 = std::cmp::min(std::cmp::max((当前 as f64 * 倍数) as i64, 起步), 顶);
        self.退避.store(新, Ordering::SeqCst);
        新
    }
    
    /// 等待指定秒数
    async fn 等待秒(&self, 秒: u64) {
        tokio::select! {
            _ = sleep(Duration::from_secs(秒)) => {}
            _ = self.等待停止() => {}
        }
    }
    
    /// 等待停止信号
    async fn 等待停止(&self) {
        while !self.停止.load(Ordering::SeqCst) {
            sleep(Duration::from_millis(100)).await;
        }
    }
    
    /// 停止
    pub fn 停止(&self) {
        self.停止.store(true, Ordering::SeqCst);
    }
    
    /// 获取统计
    pub fn 统计(&self) -> serde_json::Value {
        json!({
            "轮": self.统计轮.load(Ordering::SeqCst),
            "投递消息": self.统计投递.load(Ordering::SeqCst),
            "失败": self.统计失败.load(Ordering::SeqCst),
            "最后成功": self.最后成功.load(Ordering::SeqCst),
            "退避": self.退避.load(Ordering::SeqCst),
        })
    }
}

#[cfg(test)]
mod 测试 {
    use super::*;

    #[tokio::test]
    async fn 测试轮询骨架创建() {
        let 骨架 = 轮询骨架::新建("test", 5);
        assert_eq!(骨架.平台名, "test");
        assert_eq!(骨架.轮询秒, 5);
    }

    #[tokio::test]
    async fn 测试统计() {
        let 骨架 = 轮询骨架::新建("test", 5);
        let 统计 = 骨架.统计();
        assert_eq!(统计["轮"], 0);
        assert_eq!(统计["投递消息"], 0);
    }
}
