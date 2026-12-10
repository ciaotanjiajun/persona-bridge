//! logging.rs - 日志级别控制
//!
//! 对应 Python: 日志控制.py (156 行)
//!
//! 日志级别 —— 面板点一下，协议端立刻跟着变，不用重启

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use anyhow::{Result, Context};
use serde::{Deserialize, Serialize};
use std::sync::OnceLock;

/// 全部级别
pub const 全部级别: &[&str] = &["静默", "错误", "常规", "详细", "追踪"];

/// 日志级别
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
pub enum 日志级别 {
    静默 = 0,
    错误 = 1,
    常规 = 2,
    详细 = 3,
    追踪 = 4,
//

impl 日志级别 {
    /// 从字符串转换
    pub fn 从字符串(s: &str) -> Option<Self> {
        match s {
            "静默" | "off" | "0" => Some(日志级别::静默),
            "错误" | "error" | "1" => Some(日志级别::错误),
            "常规" | "info" | "2" => Some(日志级别::常规),
            "详细" | "debug" | "3" => Some(日志级别::详细),
            "追踪" | "trace" | "4" => Some(日志级别::追踪),
            _ => None,
        }
    }
    
    /// 到字符串
    pub fn 到字符串(&self) -> &'static str {
        match self {
            日志级别::静默 => "静默",
            日志级别::错误 => "错误",
            日志级别::常规 => "常规",
            日志级别::详细 => "详细",
            日志级别::追踪 => "追踪",
        }
    }
    
    /// 到数值
    pub fn 到数值(&self) -> u8 {
        *self as u8
    }
    
    /// 说明
    pub fn 说明(&self) -> &'static str {
        match self {
            日志级别::静默 => "什么都不写",
            日志级别::错误 => "只写失败",
            日志级别::常规 => "收包、登录态、投递、启停",
            日志级别::详细 => "另加发包、动作、参数",
            日志级别::追踪 => "另加完整包体 hex",
        }
    }
//

/// 缓存项
struct 缓存项 {
    级别: 日志级别,
    到期: Instant,
//

/// 日志管理器
pub struct 日志管理器 {
    缓存: Arc<Mutex<HashMap<String, 缓存项>>>,
    绑定: Arc<Mutex<String>>,
    强制: Arc<Mutex<Option<日志级别>>>,
    配置目录: PathBuf,
//

static 全局管理器: OnceLock<日志管理器> = OnceLock::new();
//

impl 日志管理器 {
    /// 创建日志管理器
    pub fn 新建(配置目录: PathBuf) -> Self {
        Self {
            缓存: Arc::new(Mutex::new(HashMap::new())),
            绑定: Arc::new(Mutex::new(String::new())),
            强制: Arc::new(Mutex::new(None)),
            配置目录,
        }
    }
    
    /// 初始化全局管理器
    pub fn 初始化(配置目录: PathBuf) {
        let mut 全局 = 全局管理器.lock().unwrap();
        *全局 = Some(日志管理器::新建(配置目录));
    }
    
    /// 获取全局管理器
    pub fn 全局() -> Arc<Mutex<Option<日志管理器>>> {
        全局管理器.clone()
    }
    
    /// 规整级别名
    pub fn 规整(名: &str) -> Option<日志级别> {
        let 文 = 名.trim().trim_matches(|c| c == '"' || c == '\'' || c == '「' || c == '」');
        日志级别::从字符串(文)
    }
    
    /// 获取配置路径
    pub fn 路径(&self, uin: &str) -> PathBuf {
        self.配置目录.join(uin).join("日志").join("日志级别.yaml")
    }
    
    /// 绑定 uin
    pub fn 绑定(&self, uin: &str) -> 日志级别 {
        {
            let mut 绑 = self.绑定.lock().unwrap();
            *绑 = uin.to_string();
        }
        {
            let mut 缓 = self.缓存.lock().unwrap();
            缓.remove(uin);
        }
        self.级别(Some(uin))
    }
    
    /// 读取配置文件
    fn 读盘(&self, 号: &str) -> 日志级别 {
        if !号.chars().all(|c| c.is_digit(10)) {
            return 日志级别::常规;
        }
        
        let 路 = self.路径(号);
        let 内容 = match std::fs::read_to_string(&路) {
            Ok(c) => c,
            Err(_) => return 日志级别::常规,
        };
        
        for 行 in 内容.lines() {
            let 行 = 行.trim();
            if 行.starts_with('#') || !行.contains(':') {
                continue;
            }
            if let Some(pos) = 行.find(':') {
                let 键 = 行[..pos].trim();
                let 值 = 行[pos + 1..].trim();
                if 键 == "级别" {
                    return Self::规整(值).unwrap_or(日志级别::常规);
                }
            }
        }
        
        日志级别::常规
    }
    
    /// 获取级别
    pub fn 级别(&self, uin: Option<&str>) -> 日志级别 {
        // 检查强制级别
        {
            let 强 = self.强制.lock().unwrap();
            if let Some(级) = *强 {
                return 级;
            }
        }
        
        let 号 = {
            let 绑 = self.绑定.lock().unwrap();
            uin.map(|s| s.to_string()).unwrap_or_else(|| 绑.clone())
        };
        
        // 检查缓存
        {
            let 缓 = self.缓存.lock().unwrap();
            if let Some(条) = 缓.get(&号) {
                if Instant::now() < 条.到期 {
                    return 条.级别;
                }
            }
        }
        
        // 读取配置
        let 级 = self.读盘(&号);
        
        // 更新缓存
        {
            let mut 缓 = self.缓存.lock().unwrap();
            缓.insert(号, 缓存项 {
                级别: 级,
                到期: Instant::now() + Duration::from_secs(1),
            });
        }
        
        级
    }
    
    /// 强制设置级别
    pub fn 强制(&self, 名: Option<&str>) -> 日志级别 {
        {
            let mut 强 = self.强制.lock().unwrap();
            *强 = 名.and_then(Self::规整);
        }
        self.级别(None)
    }
    
    /// 写入级别
    pub fn 写(&self, uin: &str, 名: &str) -> Result<日志级别> {
        let 号 = uin.to_string();
        if !号.chars().all(|c| c.is_digit(10)) {
            return Err(anyhow::anyhow!("uin 不像个 QQ 号：{}", uin));
        }
        
        let 正 = Self::规整(名)
            .ok_or_else(|| anyhow::anyhow!("没有这个档位：{}（只有 {}）", 名, 全部级别.join(" / ")))?;
        
        let 路 = self.路径(&号);
        let 目录 = 路.parent().context("无法获取父目录")?;
        std::fs::create_dir_all(目录)?;
        
        let 临时 = 路.with_extension("tmp");
        let 内容 = format!(
            "# 日志级别 | 自动维护：否 | 协议端往 journal 里写多少「静默 / 错误 / 常规 / 详细 / 追踪」\n级别: {}\n",
            正.到字符串()
        );
        std::fs::write(&临时, 内容)?;
        std::fs::rename(&临时, &路)?;
        
        // 清除缓存
        {
            let mut 缓 = self.缓存.lock().unwrap();
            缓.remove(&号);
        }
        
        Ok(self.级别(Some(&号)))
    }
    
    /// 判断是否需要记录
    pub fn 要(&self, 级: 日志级别, uin: Option<&str>) -> bool {
        级.到数值() <= self.级别(uin).到数值()
    }
    
    /// 打印日志
    pub fn 打(&self, 级: 日志级别, 文本: &str, uin: Option<&str>) -> bool {
        if !self.要(级, uin) {
            return false;
        }
        eprintln!("[协议端] {}", 文本);
        true
    }
    
    /// 概览
    pub fn 概览(&self) -> HashMap<String, 日志级别> {
        let mut 出 = HashMap::new();
        // 这里简化实现，实际需要列出所有账号
        出
    }
//

/// 全局函数

/// 初始化
pub fn 初始化(配置目录: PathBuf) {
    日志管理器::初始化(配置目录);
//

/// 绑定
pub fn 绑定(uin: &str) -> 日志级别 {
    let 全局 = 日志管理器::全局();
    let 锁 = 全局.lock().unwrap();
    if let Some(管理器) = 锁.as_ref() {
        管理器.绑定(uin)
    } else {
        日志级别::常规
    }
//

/// 获取级别
pub fn 级别(uin: Option<&str>) -> 日志级别 {
    let 全局 = 日志管理器::全局();
    let 锁 = 全局.lock().unwrap();
    if let Some(管理器) = 锁.as_ref() {
        管理器.级别(uin)
    } else {
        日志级别::常规
    }
//

/// 强制级别
pub fn 强制(名: Option<&str>) -> 日志级别 {
    let 全局 = 日志管理器::全局();
    let 锁 = 全局.lock().unwrap();
    if let Some(管理器) = 锁.as_ref() {
        管理器.强制(名)
    } else {
        日志级别::常规
    }
//

/// 写入级别
pub fn 写(uin: &str, 名: &str) -> Result<日志级别> {
    let 全局 = 日志管理器::全局();
    let 锁 = 全局.lock().unwrap();
    if let Some(管理器) = 锁.as_ref() {
        管理器.写(uin, 名)
    } else {
        Err(anyhow::anyhow!("日志管理器未初始化"))
    }
//

/// 判断是否需要记录
pub fn 要(级: 日志级别, uin: Option<&str>) -> bool {
    let 全局 = 日志管理器::全局();
    let 锁 = 全局.lock().unwrap();
    if let Some(管理器) = 锁.as_ref() {
        管理器.要(级, uin)
    } else {
        级.到数值() <= 日志级别::常规.到数值()
    }
//

/// 打印日志
pub fn 打(级: 日志级别, 文本: &str, uin: Option<&str>) -> bool {
    if !要(级, uin) {
        return false;
    }
    eprintln!("[协议端] {}", 文本);
    true
//

/// 概览
pub fn 概览() -> HashMap<String, 日志级别> {
    let 全局 = 日志管理器::全局();
    let 锁 = 全局.lock().unwrap();
    if let Some(管理器) = 锁.as_ref() {
        管理器.概览()
    } else {
        HashMap::new()
    }
//

#[cfg(test)]
mod 测试 {
    use super::*;

    #[test]
    fn 测试日志级别转换() {
        assert_eq!(日志级别::从字符串("静默"), Some(日志级别::静默));
        assert_eq!(日志级别::从字符串("error"), Some(日志级别::错误));
        assert_eq!(日志级别::从_string("2"), Some(日志级别::常规));
    }

    #[test]
    fn 测试规整() {
        assert_eq!(日志管理器::规整("静默"), Some(日志级别::静默));
        assert_eq!(日志管理器::规整("\"详细\""), Some(日志级别::详细));
    }

    #[test]
    fn 测试默认级别() {
        let 管理器 = 日志管理器::新建(PathBuf::from("/tmp"));
        assert_eq!(管理器.级别(None), 日志级别::常规);
    }
//
