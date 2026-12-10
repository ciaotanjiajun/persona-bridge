//! source_detect.rs - 来源识别
//!
//! 对应 Python: 来源.py (127 行)
//!
//! 这个 OneBot 端点是**谁**在伺候

use std::collections::HashMap;
use std::time::{Duration, Instant};
use anyhow::Result;
use serde::{Deserialize, Serialize};
use serde_json::json;

/// 来源类型
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub enum 来源类型 {
    原生自研,
    AstrBot,
    SnowLuma,
    通用OneBot,
    没有在听,
    未知,
}

impl 来源类型 {
    pub fn 到字符串(&self) -> &str {
        match self {
            来源类型::原生自研 => "原生自研",
            来源类型::AstrBot => "AstrBot",
            来源类型::SnowLuma => "SnowLuma",
            来源类型::通用OneBot => "通用 OneBot",
            来源类型::没有在听 => "没有在听",
            来源类型::未知 => "未知",
        }
    }
    
    pub fn 一句话(&self) -> &str {
        match self {
            来源类型::原生自研 => "这一套自己的协议端",
            来源类型::AstrBot => "AstrBot 的 OneBot 适配",
            来源类型::SnowLuma => "SnowLuma 那个实现",
            来源类型::通用OneBot => "别的讲 OneBot 11 的东西",
            来源类型::没有在听 => "这个端口现在没人听",
            来源类型::未知 => "认不出是谁",
        }
    }
}

/// 认牌子
pub fn 认牌子(命令行: &str) -> 来源类型 {
    // 按出现顺序判，先认自己人
    let 记号: Vec<(来源类型, Vec<&str>)> = vec![
        (来源类型::原生自研, vec!["协议端.py", "连接/QQ/协议层", "连接\\QQ\\协议层"]),
        (来源类型::AstrBot, vec!["astrbot", "AstrBot", "aiocqhttp"]),
        (来源类型::SnowLuma, vec!["snowluma", "SnowLuma"]),
    ];
    
    for (名, 词们) in 记号 {
        for 词 in 词们 {
            if 命令行.contains(词) {
                return 名;
            }
        }
    }
    
    if 命令行.is_empty() {
        来源类型::未知
    } else {
        来源类型::通用OneBot
    }
}

/// 来源信息
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct 来源信息 {
    pub 键: String,
    pub 名: String,
    pub 一句话: String,
    pub 在听: bool,
    pub pid: u32,
    pub 声明: String,
    pub 实测: String,
    pub 对不上: bool,
}

/// 听者缓存
struct 听者缓存 {
    时间: Instant,
    pid: u32,
    命令行: String,
}

lazy_static::lazy_static! {
    static ref 缓存: std::sync::Mutex<HashMap<String, 听者缓存>> = std::sync::Mutex::new(HashMap::new());
}

/// 获取端口听者
fn 听者(端口: &str) -> (u32, String) {
    let 口 = 端口.trim().to_string();
    if !口.chars().all(|c| c.is_digit(10)) {
        return (0, String::new());
    }
    
    let now = Instant::now();
    
    // 检查缓存
    {
        let 缓存锁 = 缓存.lock().unwrap();
        if let Some(旧) = 缓存锁.get(&口) {
            if now.duration_since(旧.时间) < Duration::from_secs(1) {
                return (旧.pid, 旧.命令行.clone());
            }
        }
    }
    
    let mut pid = 0;
    let mut 令 = String::new();
    
    // 使用 ss 命令获取监听进程
    if let Ok(output) = std::process::Command::new("ss")
        .args(&["-ltnpH", "sport", "= :&口"])
        .output()
    {
        let stdout = String::from_utf8_lossy(&output.stdout);
        for 行 in stdout.lines() {
            if let Some(pos) = 行.find("pid=") {
                let 段 = &行[pos + 4..];
                if let Some(end) = 段.find(',').or_else(|| 段.find(')')) {
                    if let Ok(p) = 段[..end].parse() {
                        pid = p;
                        break;
                    }
                }
            }
        }
    }
    
    // 获取命令行
    if pid > 0 {
        if let Ok(cmd) = std::fs::read(format!("/proc/{}/cmdline", pid)) {
            令 = cmd.iter()
                .map(|&b| if b == 0 { b' ' } else { b })
                .map(|b| b as char)
                .collect::<String>()
                .trim()
                .to_string();
        }
    }
    
    // 更新缓存
    {
        let mut 缓存锁 = 缓存.lock().unwrap();
        缓存锁.insert(口, 听者缓存 {
            时间: now,
            pid,
            命令行: 令.clone(),
        });
    }
    
    (pid, 令)
}

/// 认来源
pub fn 认(端口: &str, 声明: &str) -> 来源信息 {
    let 人 = 声明.trim().to_string();
    let (pid, 令) = 听者(端口);
    let 在听 = pid > 0;
    let 实 = if 在听 { 认牌子(&令).到字符串().to_string() } else { "没有在听".to_string() };
    
    let 键_owned = if ["原生自研", "AstrBot", "SnowLuma", "通用 OneBot"].contains(&人.as_str()) {
        人.clone()
    } else if 在听 {
        实.clone()
    } else if !人.is_empty() {
        人.clone()
    } else {
        "没有在听".to_string()
    };
    
    let _键2 = if ["原生自研", "AstrBot", "SnowLuma", "通用 OneBot", "没有在听", "未知"].contains(&键_owned.as_str()) {
        键_owned.clone()
    } else {
        "未知".to_string()
    };
    
    let 一句话 = match 键_owned.as_str() {
        "原生自研" => "这一套自己的协议端",
        "AstrBot" => "AstrBot 的 OneBot 适配",
        "SnowLuma" => "SnowLuma 那个实现",
        "通用 OneBot" => "别的讲 OneBot 11 的东西",
        "没有在听" => "这个端口现在没人听",
        _ => "认不出是谁",
    }.to_string();
    
    来源信息 {
        键: 键_owned.clone(),
        名: 键_owned.clone(),
        一句话,
        在听,
        pid,
        声明: 人.clone(),
        实测: 实.to_string(),
        对不上: !人.is_empty() && 在听 && 人 != 实,
    }
}

/// 说明
pub fn 说明(端口: &str, 声明: &str) -> String {
    let 结 = 认(端口, 声明);
    
    if 结.对不上 {
        format!("{} | 实际探到的是{}，跟配置里说的不一样", 结.名, 结.实测)
    } else if 结.在听 {
        format!("{} | pid {}", 结.名, 结.pid)
    } else if !结.声明.is_empty() {
        format!("{} | 配置里写的是{}", 结.名, 结.声明)
    } else {
        结.名
    }
}

#[cfg(test)]
mod 测试 {
    use super::*;

    #[test]
    fn 测试认牌子() {
        assert_eq!(认牌子("python3 协议端.py"), 来源类型::原生自研);
        assert_eq!(认牌子("astrbot serve"), 来源类型::AstrBot);
        assert_eq!(认牌子("snowluma.exe"), 来源类型::SnowLuma);
        assert_eq!(认牌子("other-bot"), 来源类型::通用OneBot);
    }

    #[test]
    fn 测试认() {
        let 结 = 认("3000", "");
        assert!(!结.在听); // 测试环境端口应该没人在听
    }

    #[test]
    fn 测试说明() {
        let 说明 = 说明("3000", "");
        assert!(!说明.is_empty());
    }
}
