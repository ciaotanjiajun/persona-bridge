//! 协议端 - OneBot 11 协议端主实现
//! 整合所有模块：持久化、编解码器、钩子、HTTP服务、WebSocket

use crate::codec::编解码器;
use crate::persistence::持久化;
use crate::hook::钩子;
use std::collections::HashMap;
use std::sync::Arc;
use parking_lot::Mutex;

/// OneBot 11 协议端
pub struct 协议端 {
    /// 账号 (QQ号)
    pub 账号: String,
    /// 昵称
    pub 昵称: String,
    /// 协议版本
    pub 协议版本: String,
    /// 投递地址 (机器人)
    pub 投递地址: String,
    /// 持久化存储
    pub 持久: Option<持久化>,
    /// 编解码器
    pub 编解码: Mutex<编解码器>,
    /// 钩子 (连接QQ载荷层)，一次性初始化
    pub _钩子存储: std::sync::OnceLock<Arc<钩子>>,
    /// 上行回调
    pub 上行回调: Option<Box<dyn Fn(String, Vec<u8>) + Send + Sync>>,
    /// 事件队列
    事件队列: Mutex<Vec<serde_json::Value>>,
    /// 应答缓存
    应答缓存: Mutex<HashMap<String, (Vec<u8>, i64)>>,
    /// 在线设备快照（QQ 只**推送**，Event 0x210/349），最近一次推到的那份
    在线设备: Mutex<Option<serde_json::Value>>,
    /// 启动时刻（unix 秒，get_status 的 uptime 用）
    启动时刻: std::sync::atomic::AtomicI64,
    /// 消息源（get_status 报给控制台：这批消息从哪来，如 "载荷推送"）
    消息源: std::sync::Arc<parking_lot::Mutex<String>>,
}

impl 协议端 {
    /// 创建协议端实例
    pub fn new(
        账号: &str,
        昵称: &str,
        协议版本: &str,
        投递地址: &str,
        持久化: Option<持久化>,
    ) -> Arc<Self> {
        Arc::new(Self {
            账号: 账号.to_string(),
            昵称: 昵称.to_string(),
            协议版本: 协议版本.to_string(),
            投递地址: 投递地址.to_string(),
            持久: 持久化,
            编解码: Mutex::new(编解码器::new()),
            _钩子存储: std::sync::OnceLock::new(),
            上行回调: None,
            事件队列: Mutex::new(Vec::new()),
            应答缓存: Mutex::new(HashMap::new()),
            在线设备: Mutex::new(None),
            启动时刻: std::sync::atomic::AtomicI64::new(
                std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_secs() as i64)
                    .unwrap_or(0),
            ),
            消息源: std::sync::Arc::new(parking_lot::Mutex::new("载荷推送".to_string())),
        })
    }

    /// 启动时刻（unix 秒）
    pub fn 启动时刻(&self) -> i64 {
        self.启动时刻.load(std::sync::atomic::Ordering::SeqCst)
    }

    /// 消息源
    pub fn 消息源(&self) -> String {
        self.消息源.lock().clone()
    }

    /// 设置钩子（连接 QQ 载荷层）
    pub fn 设钩子(self: &std::sync::Arc<Self>, 钩: Arc<钩子>) {
        // 设上行回调：收到上行包时转事件投递
        {
            let 端 = self.clone();
            钩.设上行回调(Box::new(move |cmd, seq, uin, body, error| {
                端.上行(&cmd, seq, &uin, &body, error);
            }));
        }
        // 一次性写入钩子（OnceLock 语义，&self 安全写入）
        let _ = self._钩子存储.set(钩);
    }

    /// 取钩子引用（未设置时返回 None）
    pub fn 钩子(&self) -> Option<&Arc<钩子>> {
        self._钩子存储.get()
    }

    /// 投递事件给机器人
    pub fn 投递(&self, 事件: serde_json::Value) {
        // 本地化处理
        let 事件 = self._本地化at(事件);
        let 事件 = self._本地化引用(事件);

        // 记消息
        self._记消息(&事件);

        // 加入队列
        self.事件队列.lock().push(事件);
    }

    /// 取出队列里所有待发事件（发送循环调）。
    pub fn 取待发(&self) -> Vec<serde_json::Value> {
        let mut 队 = self.事件队列.lock();
        std::mem::take(&mut *队)
    }

    /// 把一批事件 POST 到机器人（投递地址）。本机免 token（机器人对 127.0.0.1 放行）。
    pub fn 发事件到机器人(&self, 事件们: Vec<serde_json::Value>) {
        if 事件们.is_empty() {
            return;
        }
        let 客户端 = match reqwest::blocking::Client::builder()
            .timeout(std::time::Duration::from_secs(8))
            .build()
        {
            Ok(c) => c,
            Err(e) => {
                log::error!("建 HTTP 客户端失败：{}", e);
                return;
            }
        };
        for 事件 in 事件们 {
            match 客户端
                .post(&self.投递地址)
                .header("Content-Type", "application/json")
                .body(事件.to_string())
                .send()
            {
                Ok(回) if 回.status().is_success() => {}
                Ok(回) => log::warn!("投递事件被拒：{}", 回.status()),
                Err(e) => log::warn!("投递事件失败：{}", e),
            }
        }
    }

    /// 本地化 at: `[CQ:at,qq=u_xxx]` → `[CQ:at,qq=<QQ号>]`
    fn _本地化at(&self, mut 事件: serde_json::Value) -> serde_json::Value {
        if let Some(raw) = 事件.get("raw_message").and_then(|v| v.as_str()) {
            if raw.contains("[CQ:at,qq=u_") {
                // 简化版本，完整实现需要 regex
                let 新 = raw.replace("[CQ:at,qq=u_", "[CQ:at,qq=");
                if let Some(obj) = 事件.as_object_mut() {
                    obj.insert("raw_message".to_string(), serde_json::json!(新));
                    obj.insert("message".to_string(), serde_json::json!(新));
                }
            }
        }
        事件
    }

    /// 本地化引用: `[CQ:reply,seq=N]` → `[CQ:reply,id=<message_id>]`
    fn _本地化引用(&self, 事件: serde_json::Value) -> serde_json::Value {
        // TODO: 完整实现
        事件
    }

    /// 记消息到持久化
    fn _记消息(&self, 事件: &serde_json::Value) {
        if let Some(持) = &self.持久 {
            if let Some(mid) = 事件.get("message_id").and_then(|v| v.as_i64()) {
                let 群号 = 事件.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
                let 发送者 = 事件.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
                let 时间 = 事件.get("time").and_then(|v| v.as_i64()).unwrap_or(0);
                let 原文 = 事件.get("raw_message").and_then(|v| v.as_str()).unwrap_or("");
                let 私聊 = 群号 == 0;
                let 消息类型 = 事件.get("post_type").and_then(|v| v.as_str()).unwrap_or("message");

                // 有 record 段时把结构化元数据一起存进去（fetch_ptt_text 按 message_id 取）。
                // CQ 文本里已经有 md5/file_id 等元数据，这里再挂一份 dict，方便直接当 dict 用。
                let 内容 = match 事件.get("_段") {
                    Some(段) if 段.as_array().map(|a| !a.is_empty()).unwrap_or(false) => {
                        serde_json::json!({"cq": 原文, "段": 段}).to_string()
                    }
                    _ => 原文.to_string(),
                };

                持.存消息(mid, 群号, 发送者, 时间, &内容, 私聊, 消息类型);
                持.存索引(mid, 群号, 0, 发送者, 时间, 私聊);
                // 学群名（实时消息 头.8.f7 带的）—— 群列表应答不带群名，只能从消息学。
                if 群号 != 0 {
                    if let Some(名) = 事件.get("group_name").and_then(|v| v.as_str()) {
                        if !名.is_empty() {
                            持.存群名(群号, 名);
                        }
                    }
                }
            }
        }
    }

    /// 记应答
    pub fn _记应答(&self, cmd: &str, body: Vec<u8>, error: i64) {
        self.应答缓存.lock().insert(cmd.to_string(), (body, error));
    }

    /// 等应答（真等待：后台收包循环会把应答 _记应答 进缓存，这里轮询直到拿到或超时）
    pub fn _等应答(&self, cmd: &str, 超时: f64) -> Option<(Vec<u8>, i64)> {
        let 起 = std::time::Instant::now();
        loop {
            if let Some(应答) = self.应答缓存.lock().remove(cmd) {
                return Some(应答);
            }
            if 起.elapsed().as_secs_f64() > 超时 {
                return None;
            }
            std::thread::sleep(std::time::Duration::from_millis(20));
        }
    }

    /// 处理 OneBot 动作
    pub fn 处理动作(&self, action: &str, params: &serde_json::Value) -> serde_json::Value {
        // 使用接口注册表
        let 表 = crate::actions::接口表.read();
        
        if let Some(处理者) = 表.拿(action) {
            处理者(self, params)
        } else {
            serde_json::json!({
                "status": "failed",
                "retcode": 1404,
                "message": format!("未知动作：{}", action),
                "data": null
            })
        }
    }

    /// 处理上行包（收包→转事件→投递机器人）
    ///
    /// 对应 Python 的 _上行：学到账号、记应答、包转事件、本地化、投递。
    pub fn 上行(self: &std::sync::Arc<Self>, cmd: &str, seq: i64, uin: &str, body: &[u8], error: i64) {
        // 1. 学到账号（QQ 在包头自己填，先到的几个包可能没有）
        let 干净 = uin.trim().to_string();
        if 干净.chars().all(|c| c.is_ascii_digit()) && 干净.len() >= 5 {
            if 干净 != self.账号 {
                log::info!("学到账号 {}（来自包 {}）", 干净, cmd);
                // TODO: 更新账号字段（需要 Mutex 或 Atomic）
            }
        }

        // 2. 记应答
        self._记应答(cmd, body.to_vec(), error);

        // 3. 包转事件
        let 事件们 = self._包转事件(cmd, seq, &干净, body);
        for 事件 in 事件们 {
            // 4. 记消息
            self._记消息(&事件);
            // 5. 投递
            self.投递(事件);
        }
    }

    /// 包转事件：MsgPush → OneBot 事件列表
    fn _包转事件(&self, cmd: &str, _seq: i64, uin: &str, body: &[u8]) -> Vec<serde_json::Value> {
        if !cmd.contains("MsgPush") {
            return vec![];
        }
        // 走真正的 protobuf 解析（msgparse::包转事件：f1 消息包 → 解消息包 → 包成事件）。
        // 之前这里是个骨架 TODO（把 protobuf body 当 JSON 解析，必然失败返回空），
        // 导致实时消息事件根本没产生、群名也拿不到。2026-12-11 真机联调接通。
        let 自号 = uin.parse::<i64>().unwrap_or_else(|_| self.取自己账号().parse::<i64>().unwrap_or(0));
        crate::msgparse::包转事件(body, 自号)
    }

    /// 启动协议端
    pub fn 跑(self: &std::sync::Arc<Self>) {
        log::info!("协议端启动：账号 {}", self.账号);

        // 设置钩子上行回调 → 上行处理
        if let Some(钩子) = self.钩子() {
            let 端 = self.clone();
            钩子.设上行回调(Box::new(move |cmd, seq, uin, body, error| {
                端.上行(&cmd, seq, &uin, &body, error);
            }));
            // 启动收包循环
            钩子.启动收包循环();
            log::info!("收包循环已启动");
        }

        // 启动事件发送循环：把 事件队列 里的事件 POST 到机器人（投递地址）。
        // **必须有这一环** —— 投递() 只是入队，没人发的话事件（含心跳）全堆在队列里，
        // 机器人收不到心跳 → 看门狗误报"掉线"。这是心跳链路的最后一环。
        {
            let 端 = self.clone();
            std::thread::spawn(move || loop {
                let 待发 = 端.取待发();
                端.发事件到机器人(待发);
                std::thread::sleep(std::time::Duration::from_secs(1));
            });
            log::info!("事件发送循环已启动 → {}", self.投递地址);
        }
    }

    /// 取自己账号
    pub fn 取自己账号(&self) -> String {
        self.账号.clone()
    }

    /// 取在线设备快照（QQ 只**推送**，Event 0x210/349）。没收到过推送就 None。
    pub fn 在线设备快照(&self) -> Option<serde_json::Value> {
        self.在线设备.lock().clone()
    }

    /// 存一份在线设备快照（协议端收到 0x210/349 推送时调）
    pub fn 设在线设备快照(&self, 快照: serde_json::Value) {
        *self.在线设备.lock() = Some(快照);
    }
}
