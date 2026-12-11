//! 钩子层 - control/recv 双通道
//! 替代 协议端.py 的钩子部分

use crate::frame_session::{帧会话, 帧};
use std::collections::HashMap;
use tokio::sync::Mutex;
use tokio::time::{timeout, Duration};

/// 钩子 - 连接 QQ 载荷层
pub struct 钩子 {
    帧会话: Mutex<帧会话>,
    pub 上行回调: std::sync::Arc<parking_lot::Mutex<Option<Box<dyn Fn(String, i64, String, Vec<u8>, i64) + Send + Sync>>>>,
    #[allow(dead_code)]
    登录态: Mutex<serde_json::Value>,
    应答缓存: Mutex<HashMap<String, (Vec<u8>, i64)>>,
    /// 最后一次收到上行包的 unix 秒（控制台「距上次收包 / 健康」要看它）
    最后收包: std::sync::atomic::AtomicI64,
    /// 累计收包数（get_status 的 计数 用）
    收包数: std::sync::atomic::AtomicI64,
    /// 载荷运行时目录（健康检查要拿它去 glob socket）
    运行时目录: std::sync::Arc<parking_lot::Mutex<String>>,
    /// 载荷进程 pid（从 mojo.<pid>.control.sock 推出来；0 = 不知道）
    载荷pid: std::sync::atomic::AtomicI64,
}

impl 钩子 {
    pub fn new(运行时目录: &str) -> Self {
        Self {
            帧会话: Mutex::new(帧会话::new(运行时目录)),
            上行回调: std::sync::Arc::new(parking_lot::Mutex::new(None)),
            登录态: Mutex::new(serde_json::json!({"loggedIn": false, "uin": ""})),
            应答缓存: Mutex::new(HashMap::new()),
            最后收包: std::sync::atomic::AtomicI64::new(0),
            收包数: std::sync::atomic::AtomicI64::new(0),
            运行时目录: std::sync::Arc::new(parking_lot::Mutex::new(运行时目录.to_string())),
            载荷pid: std::sync::atomic::AtomicI64::new(0),
        }
    }

    /// 最后一次收到上行包的 unix 秒（0 = 还没收过）
    pub fn 最后收包(&self) -> i64 {
        self.最后收包.load(std::sync::atomic::Ordering::SeqCst)
    }

    /// 累计收包数
    pub fn 收包数(&self) -> i64 {
        self.收包数.load(std::sync::atomic::Ordering::SeqCst)
    }

    /// 记一笔收包（收包循环里调）
    fn 记收包(&self) {
        self.最后收包.store(
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs() as i64)
                .unwrap_or(0),
            std::sync::atomic::Ordering::SeqCst,
        );
        self.收包数.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
    }

    /// 连接到载荷层（control=发包流 + recv=收包流，两条都要接）
    pub async fn 连接(&self) -> Result<(), String> {
        let mut 会话 = self.帧会话.lock().await;
        会话.连接().await?;
        // 收包通道（recv.sock）单独接 —— 上行/应答全走它
        会话.连接recv().await
    }

    /// 发送包
    pub async fn 发包(&self, service_cmd: &str, body: &[u8], 想要回包: bool) -> Result<serde_json::Value, String> {
        let mut 会话 = self.帧会话.lock().await;
        
        if !会话.已连接() {
            return Err("未连接到载荷层".to_string());
        }

        // op=2 = 发请求（逆向 libqqhook.so client_main 确认：op==2 才入 job 队列 →
        // worker_main → qh_kernel_send → SendSSORequestInternal 真发）。
        // pipe.rs 地图写 op=1 有误，实际 C 载荷用 op=2 触发发包。
        let mut 帧 = 帧::new(2, 0);
        帧.cmd = service_cmd.as_bytes().to_vec();
        帧.body = body.to_vec();
        帧.头.cmd_len = 帧.cmd.len() as u32;
        帧.头.body_len = 帧.body.len() as u32;

        会话.发送(&帧).await?;

        if 想要回包 {
            let 应答 = self._等应答(service_cmd, 8.0).await?;
            Ok(serde_json::json!({
                "body": 应答.0,
                "error": 应答.1
            }))
        } else {
            Ok(serde_json::json!({"error": 0}))
        }
    }

    /// 等待应答：在 **control 流**（发包同一条）上边读帧边等，直到命令名匹配或超时。
    /// 发包/应答都在这一条流，读（这里）与写（发包）不冲突；之前收包循环持锁读、
    /// 发包持锁写 → 互等死锁，应答帧永远读不到。
    /// 等应答（纯轮询 hook 缓存）—— 收包循环读 control 流、_分发帧 按原 cmd 填缓存。
    /// **不在这里读流** —— 否则与收包循环抢同一 control 流，帧被抢走 → 应答永远等不到。
    pub async fn _等应答(&self, cmd: &str, 超时: f64) -> Result<(Vec<u8>, i64), String> {
        let 截止 = tokio::time::Instant::now() + Duration::from_secs_f64(超时);
        loop {
            {
                let mut 缓存 = self.应答缓存.lock().await;
                if let Some(应答) = 缓存.remove(cmd) {
                    return Ok(应答);
                }
            }
            if tokio::time::Instant::now() >= 截止 {
                return Err(format!("{} 等待应答超时", cmd));
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    }

    /// 处理接收到的帧
    async fn _处理帧(&self, 帧: 帧) {
        let cmd = 帧.命令名();

        // 不管应答还是上行，收到帧就记一笔收包（健康/距上次收包要用）
        self.记收包();


        // 检查是否是应答
        if cmd.starts_with("response.") {
            let 原命令 = cmd.trim_start_matches("response.");
            let mut 缓存 = self.应答缓存.lock().await;
            缓存.insert(原命令.to_string(), (帧.body.clone(), 帧.头.status as i64));
        } else {
            // 上行包
            let uin = String::from_utf8_lossy(&帧.msg).to_string();
            if let Some(回调) = self.上行回调.lock().as_ref() {
                回调(cmd, 帧.头.request_id as i64, uin, 帧.body.clone(), 帧.头.status as i64);
            }
        }
    }

    /// 获取登录态
    pub async fn 登录态(&self) -> serde_json::Value {
        self.登录态.lock().await.clone()
    }

    /// 获取载荷 PID（从 mojo.<pid>.control.sock 推出来；0 = 不知道）
    pub fn pid(&self) -> i64 {
        let 已知 = self.载荷pid.load(std::sync::atomic::Ordering::SeqCst);
        if 已知 > 0 {
            return 已知;
        }
        // 扫运行时目录下的 mojo.<pid>.control.sock，把 pid 记下来
        let 目录 = self.运行时目录.lock().clone();
        if let Ok(entries) = std::fs::read_dir(&目录) {
            for entry in entries.flatten() {
                let 名 = entry.file_name().to_string_lossy().to_string();
                if 名.starts_with("mojo.") && 名.ends_with(".control.sock") {
                    if let Some(pid) = 名.split('.').nth(1).and_then(|s| s.parse::<i64>().ok()) {
                        self.载荷pid.store(pid, std::sync::atomic::Ordering::SeqCst);
                        return pid;
                    }
                }
            }
        }
        0
    }

    /// 检查健康状态 —— socket 还在＝载荷真在跑（跟 Python 版同判据）。
    /// 镜像映射着但 socket 没了，说明是卸载过或服务停了。
    pub fn 健康(&self) -> bool {
        // 1) 帧会话还连着 → 健康
        //    （帧会话的 已连接 是 async，这里用「最近收过包」代替，避免阻塞）
        let 最后 = self.最后收包();
        let 现在 = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs() as i64)
            .unwrap_or(0);
        // 2 分钟内收过包就算健康（心跳 30s 一轮，4 个心跳没来就不健康）
        if 最后 > 0 && 现在 - 最后 < 120 {
            return true;
        }
        // 2) 还没收过包 → 看载荷 socket 在不在
        self.pid() > 0 && self._socket在()
    }

    /// 运行时目录里还有没有 mojo.*.sock（健康判据的兜底）
    fn _socket在(&self) -> bool {
        let 目录 = self.运行时目录.lock().clone();
        if let Ok(entries) = std::fs::read_dir(&目录) {
            for entry in entries.flatten() {
                let 名 = entry.file_name().to_string_lossy().to_string();
                if 名.starts_with("mojo.") && 名.contains(".sock") {
                    return true;
                }
            }
        }
        false
    }

    /// 设置上行回调（收到上行包时调用）
    pub fn 设上行回调(&self, f: Box<dyn Fn(String, i64, String, Vec<u8>, i64) + Send + Sync>) {
        *self.上行回调.lock() = Some(f);
    }

    /// 启动收包循环（后台任务，从 recv.sock 收帧并分发）。
    /// **只读 recv.sock** —— 发包走 control.sock，收包（上行/应答）走 recv.sock。
    /// 之前误读 control 流，导致「收包:0、所有发包等应答全超时」。
    pub fn 启动收包循环(self: &std::sync::Arc<Self>) {
        let 钩子 = self.clone();
        tokio::spawn(async move {
            loop {
                let 帧 = {
                    let mut 会话 = 钩子.帧会话.lock().await;
                    // 收包读 **recv 流**（QQ 收到推送/应答 → recv.sock）。
                    // 发包写 control 流，应答/推送回 recv 流，两条分工。
                    会话.接收recv().await
                };
                match 帧 {
                    Ok(帧) => {
                        钩子._分发帧(帧).await;
                    }
                    Err(e) => {
                        log::warn!("[诊断] 收包recv出错: {}（500ms 后重试）", e);
                        tokio::time::sleep(std::time::Duration::from_millis(500)).await;
                    }
                }
            }
        });
    }

    /// 分发帧：应答进缓存，上行走回调
    /// 分发一帧：记收包 →（应答）填 hook 缓存 → 每帧都走回调（协议端._记应答）。
    /// **每个帧都要走回调** —— oidb.rs 的 端._等应答(cmd) 等的是协议端应答缓存，
    /// 由 协议端.上行→_记应答(cmd) 填（按原 cmd 无前缀匹配）。
    /// 之前只把 "response." 前缀的填 hook 缓存、其余当上行，导致 OIDB 应答无前缀却没被
    /// _记应答 命中 → 所有发包等应答全超时。
    async fn _分发帧(&self, 帧: crate::frame_session::帧) {
        let cmd = 帧.命令名();
        let seq = 帧.头.request_id as i64;
        let error = 帧.头.status as i64;

        // 不管应答还是上行，收到帧就记一笔收包（健康/距上次收包要用）
        self.记收包();


        // 应答帧：cmd 带 "response." 前缀就剥前缀，否则用原 cmd。
        // 每帧都按命令名填 hook 缓存（发包等应答按原 cmd 匹配）——
        // 之前只填 "response." 前缀的，而 QQ 的 OIDB 应答帧 cmd 就是原服务名
        // （如 "OidbSvcTrpcTcp.0xfe5_2"），无前缀 → 永远不匹配 → 全超时。
        {
            let 键 = if cmd.starts_with("response.") {
                cmd.trim_start_matches("response.").to_string()
            } else {
                cmd.clone()
            };
            let mut 缓存 = self.应答缓存.lock().await;
            缓存.insert(键, (帧.body.clone(), error));
        }

        // 每一帧都走回调 → 协议端._记应答(cmd) + 包转事件（应答与上行都靠它）
        let uin = String::from_utf8_lossy(&帧.msg).to_string();
        if let Some(回调) = self.上行回调.lock().as_ref() {
            回调(cmd, seq, uin, 帧.body.clone(), error);
        }
    }

    /// 关闭连接
    pub async fn 关闭(&self) {
        let mut 会话 = self.帧会话.lock().await;
        会话.断开();
    }

    /// 重连（QQ 重启后换 pid 就换一套 socket，要重新找主进程再连）
    pub async fn 重连(&self, 重试: u32) -> Result<(), String> {
        for i in 0..重试 {
            let mut 会话 = self.帧会话.lock().await;
            会话.断开();
            match 会话.连接().await {
                Ok(_) => {
                    log::info!("重连成功（第 {} 次）", i + 1);
                    return Ok(());
                }
                Err(e) => {
                    log::warn!("重连失败（第 {} 次）：{}", i + 1, e);
                }
            }
            drop(会话);
            tokio::time::sleep(std::time::Duration::from_secs(1)).await;
        }
        Err(format!("重连 {} 次都失败", 重试))
    }

    /// 查找主进程
    pub async fn _找主进程(运行时目录: &str) -> Option<i64> {
        // 查找 mojo.<pid>.control.sock
        let pattern = format!("{}/mojo.*.control.sock", 运行时目录);
        if let Ok(paths) = glob::glob(&pattern) {
            for path in paths.flatten() {
                if let Some(name) = path.file_name().and_then(|n| n.to_str()) {
                    // mojo.<pid>.control.sock
                    let parts: Vec<&str> = name.split('.').collect();
                    if parts.len() >= 3 {
                        if let Ok(pid) = parts[1].parse::<i64>() {
                            return Some(pid);
                        }
                    }
                }
            }
        }
        None
    }
}

/// 假钩子 - 用于测试
pub struct 假钩子 {
    登录态: serde_json::Value,
    调用记录: Vec<String>,
}

impl 假钩子 {
    pub fn new() -> Self {
        Self {
            登录态: serde_json::json!({"loggedIn": true, "uin": "10000"}),
            调用记录: Vec::new(),
        }
    }

    pub async fn 发包(&mut self, service_cmd: &str, _body: &[u8], _想要回包: bool) -> Result<serde_json::Value, String> {
        self.调用记录.push(service_cmd.to_string());
        Ok(serde_json::json!({"error": 0}))
    }

    pub fn pid(&self) -> i64 {
        0
    }

    pub fn 健康(&self) -> bool {
        true
    }

    pub async fn 关闭(&mut self) {}
}
