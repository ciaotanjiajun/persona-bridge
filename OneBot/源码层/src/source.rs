// source.rs - 层路径/账号管理
//
// 对应 Python: 层路径.py + 来源.py

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use anyhow::{Result, Context};
use serde::{Deserialize, Serialize};

/// 平台类型
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub enum 平台 {
    QQ,
    微信,
    抖音,
    哔哩哔哩,
    钉钉,
}

impl 平台 {
    pub fn 从字符串(s: &str) -> Result<Self> {
        match s {
            "QQ" | "qq" => Ok(平台::QQ),
            "微信" | "wechat" => Ok(平台::微信),
            "抖音" | "douyin" => Ok(平台::抖音),
            "哔哩哔哩" | "bilibili" => Ok(平台::哔哩哔哩),
            "钉钉" | "dingtalk" => Ok(平台::钉钉),
            _ => Err(anyhow::anyhow!("未知平台: {}", s)),
        }
    }

    pub fn 到字符串(&self) -> &str {
        match self {
            平台::QQ => "QQ",
            平台::微信 => "微信",
            平台::抖音 => "抖音",
            平台::哔哩哔哩 => "哔哩哔哩",
            平台::钉钉 => "钉钉",
        }
    }
}

/// 账号配置
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct 账号配置 {
    pub uin: String,
    pub 平台: 平台,
    pub 昵称: Option<String>,
    pub 头像: Option<String>,
    pub token: Option<String>,
    pub cookie: Option<String>,
    pub 端口: Option<u16>,
    pub 启用: bool,
}

/// 账号管理器
pub struct 账号管理器 {
    配置目录: PathBuf,
    账号缓存: HashMap<String, 账号配置>,
}

impl 账号管理器 {
    /// 创建账号管理器
    pub fn 新建(配置目录: impl AsRef<Path>) -> Self {
        Self {
            配置目录: 配置目录.as_ref().to_path_buf(),
            账号缓存: HashMap::new(),
        }
    }

    /// 加载连接配置
    pub fn 连接(&mut self, 平台名: &str) -> Result<Vec<账号配置>> {
        let 平台 = 平台::从字符串(平台名)?;
        let 平台目录 = self.配置目录.join(平台.到字符串());

        if !平台目录.exists() {
            return Ok(vec![]);
        }

        let mut 账号们 = Vec::new();
        for entry in std::fs::read_dir(&平台目录)? {
            let entry = entry?;
            let path = entry.path();
            if path.is_dir() {
                let uin = path.file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or_default()
                    .to_string();

                if let Ok(配置) = self.加载账号配置(&平台, &uin) {
                    账号们.push(配置);
                }
            }
        }

        Ok(账号们)
    }

    /// 列出所有账号
    pub fn 账号们(&mut self) -> Result<Vec<账号配置>> {
        let mut 所有账号 = Vec::new();
        for 平台名 in ["QQ", "微信", "抖音", "哔哩哔哩", "钉钉"] {
            let 账号们 = self.连接(平台名)?;
            所有账号.extend(账号们);
        }
        Ok(所有账号)
    }

    /// 获取协议端单元配置
    pub fn 协议端单元(&self, 平台名: &str, uin: &str) -> Result<账号配置> {
        let 平台 = 平台::从字符串(平台名)?;
        let 键 = format!("{}:{}", 平台.到字符串(), uin);

        if let Some(配置) = self.账号缓存.get(&键) {
            return Ok(配置.clone());
        }

        self.加载账号配置(&平台, uin)
    }

    /// 分配端口
    pub fn 起端口(&self, 平台名: &str) -> Result<u16> {
        let 平台 = 平台::从字符串(平台名)?;
        let 端口文件 = self.配置目录.join("端口分配.json");

        let mut 分配: HashMap<String, u16> = if 端口文件.exists() {
            let 内容 = std::fs::read_to_string(&端口文件)?;
            serde_json::from_str(&内容)?
        } else {
            HashMap::new()
        };

        let 平台键 = 平台.到字符串();
        let 基础端口 = match 平台 {
            平台::QQ => 3000,
            平台::微信 => 3100,
            平台::抖音 => 3200,
            平台::哔哩哔哩 => 3300,
            平台::钉钉 => 3400,
        };

        let 已用 = 分配.get(平台键).copied().unwrap_or(基础端口);
        let 新端口 = if 已用 < 基础端口 + 100 { 已用 + 1 } else { 基础端口 };
        分配.insert(平台键.to_string(), 新端口);

        let 内容 = serde_json::to_string_pretty(&分配)?;
        std::fs::write(&端口文件, 内容)?;

        Ok(新端口)
    }

    /// 获取账号键列表
    pub fn 账号键们(&self, 平台名: &str) -> Result<Vec<String>> {
        let 平台 = 平台::从字符串(平台名)?;
        let 平台目录 = self.配置目录.join(平台.到字符串());

        if !平台目录.exists() {
            return Ok(vec![]);
        }

        let mut 键们 = Vec::new();
        for entry in std::fs::read_dir(&平台目录)? {
            let entry = entry?;
            if entry.path().is_dir() {
                let uin = entry.file_name()
                    .to_string_lossy()
                    .to_string();
                键们.push(uin);
            }
        }

        Ok(键们)
    }

    /// 获取键段
    pub fn 键段(&self, _平台名: &str, 键: &str) -> Result<String> {
        // 从键中提取段（例如："QQ:123456" -> "123456"）
        if let Some(pos) = 键.find(':') {
            Ok(键[pos + 1..].to_string())
        } else {
            Ok(键.to_string())
        }
    }

    /// 获取段键
    pub fn 段键们(&mut self, 平台名: &str) -> Result<Vec<String>> {
        let 账号们 = self.连接(平台名)?;
        Ok(账号们.into_iter().map(|a| a.uin).collect())
    }

    /// 获取账号模板档路径
    pub fn 账号模板档(&self, 平台名: &str) -> Result<PathBuf> {
        let 平台 = 平台::从字符串(平台名)?;
        Ok(self.配置目录.join(format!("{}模板.yaml", 平台.到字符串())))
    }

    /// 获取账号目录
    pub fn 账号目录(&self, uin: &str) -> Result<PathBuf> {
        // 在所有平台中搜索
        for 平台名 in ["QQ", "微信", "抖音", "哔哩哔哩", "钉钉"] {
            let 平台 = 平台::从字符串(平台名)?;
            let 目录 = self.配置目录.join(平台.到字符串()).join(uin);
            if 目录.exists() {
                return Ok(目录);
            }
        }
        Err(anyhow::anyhow!("账号不存在: {}", uin))
    }

    /// 加载账号配置
    fn 加载账号配置(&self, 平台: &平台, uin: &str) -> Result<账号配置> {
        let 配置文件 = self.配置目录
            .join(平台.到字符串())
            .join(uin)
            .join("账号信息.yaml");

        if !配置文件.exists() {
            return Err(anyhow::anyhow!("账号配置不存在: {}", 配置文件.display()));
        }

        let 内容 = std::fs::read_to_string(&配置文件)?;
        let 配置: 账号配置 = serde_yaml::from_str(&内容)
            .context("解析账号配置失败")?;

        Ok(配置)
    }

    /// 说明
    pub fn 说明() -> &'static str {
        "账号管理器 - 管理各平台账号配置和端口分配"
    }
}

/// 脚本环境管理
pub struct 脚本环境 {
    平台目录: PathBuf,
}

impl 脚本环境 {
    /// 创建脚本环境
    pub fn 新建(平台目录: impl AsRef<Path>) -> Self {
        Self {
            平台目录: 平台目录.as_ref().to_path_buf(),
        }
    }

    /// 获取环境变量
    pub fn 环境(&self) -> HashMap<String, String> {
        let mut env = HashMap::new();
        env.insert("PLATFORM_DIR".to_string(), self.平台目录.to_string_lossy().to_string());
        env.insert("PYTHONPATH".to_string(), self.平台目录.to_string_lossy().to_string());
        env
    }

    /// 运行脚本
    pub fn 运行脚本(&self, 脚本: &str, 参数: &[String]) -> Result<String> {
        let 脚本路径 = self.平台目录.join(脚本);
        if !脚本路径.exists() {
            return Err(anyhow::anyhow!("脚本不存在: {}", 脚本路径.display()));
        }

        let output = std::process::Command::new("python3")
            .arg(&脚本路径)
            .args(参数)
            .envs(self.环境())
            .output()?;

        if output.status.success() {
            Ok(String::from_utf8(output.stdout)?)
        } else {
            Err(anyhow::anyhow!(
                "脚本执行失败: {}",
                String::from_utf8_lossy(&output.stderr)
            ))
        }
    }
}

#[cfg(test)]
mod 测试 {
    use super::*;

    #[test]
    fn 测试平台转换() {
        let 平台 = 平台::从字符串("QQ").unwrap();
        assert_eq!(平台, 平台::QQ);
        assert_eq!(平台.到字符串(), "QQ");
    }

    #[test]
    fn 测试账号管理器创建() {
        let 管理器 = 账号管理器::新建("/tmp/test");
        assert!(管理器.配置目录.to_string_lossy().contains("test"));
    }

    #[test]
    fn 测试说明() {
        let 说明 = 账号管理器::说明();
        assert!(!说明.is_empty());
    }
}
