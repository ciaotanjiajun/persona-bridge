//! 账号动作
//!
//! 对应 Python 接口/账号.py 的基础部分。退出登录走 宿主层/退出.sh。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;

/// 账号清单（基础版：本协议端服务的号）
pub fn 账号清单(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    let 自己 = 端.取自己账号();
    serde_json::json!({
        "status": "ok", "retcode": 0,
        "data": [{
            "标签": 端.昵称,
            "uin": 自己,
            "本协议端": true,
        }]
    })
}

/// 退出登录 —— 调 宿主层/退出.sh（默认退自己，--清登录 清掉记住的登录信息）
pub fn 退出登录(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 目标 = params
        .get("account")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .unwrap_or_else(|| 端.取自己账号());
    if 目标.is_empty() {
        return serde_json::json!({
            "status": "failed", "retcode": 1400,
            "message": "不知道要退哪个号：协议端还没学到自己的账号，请传 account", "data": null
        });
    }
    let 忘掉 = params.get("forget").and_then(|v| v.as_bool()).unwrap_or(true);
    let mut 命令 = vec![
        "sh".to_string(),
        "/home/Rinagi/Downloads/Bot/连接/QQ/宿主层/退出.sh".to_string(),
        目标.clone(),
    ];
    if 忘掉 {
        命令.push("--清登录".to_string());
    }
    let 完成 = std::process::Command::new(&命令[0])
        .args(&命令[1..])
        .output();
    match 完成 {
        Ok(出) => {
            let 码 = 出.status.code().unwrap_or(-1);
            let 输出 = String::from_utf8_lossy(&出.stdout).to_string()
                + &String::from_utf8_lossy(&出.stderr);
            serde_json::json!({
                "status": if 码 == 0 { "ok" } else { "failed" },
                "retcode": if 码 == 0 { 0 } else { 1500 },
                "message": if 码 == 0 { "" } else { "退出没干净，看 data.输出" },
                "data": {"account": 目标, "输出": 输出.trim().split('\n').collect::<Vec<_>>()}
            })
        }
        Err(e) => serde_json::json!({
            "status": "failed", "retcode": 1500,
            "message": format!("退出脚本跑不起来：{}", e), "data": null
        }),
    }
}

/// 在线/健康状态 —— 字段对齐 Python 版 账号.py 的 get_status，控制台概览页全靠它
pub fn 取状态(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    let 钩 = 端.钩子();
    // 「在线」= 载荷健康（socket 还在 / 最近收过包），跟 Python 端.在线 同口径
    let 在线 = 钩.as_ref().map(|g| g.健康()).unwrap_or(false);
    let 现在 = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let 最后收包 = 钩.as_ref().map(|g| g.最后收包()).unwrap_or(0);
    serde_json::json!({
        "status": "ok",
        "retcode": 0,
        "data": {
            "online": 在线,
            "good": 在线,
            "status": if 在线 { "online" } else { "offline" },
            "app_name": "qq-protocol",
            "app_version": env!("CARGO_PKG_VERSION"),
            "账号": 端.取自己账号(),
            "消息源": 端.消息源(),
            "日志级别": "",
            "uptime": 现在.saturating_sub(端.启动时刻()),
            "计数": {
                "收包": 钩.as_ref().map(|g| g.收包数()).unwrap_or(0),
            },
            "最后收包": 最后收包,
            "健康": 在线,
            "载荷pid": 钩.as_ref().map(|g| g.pid()).unwrap_or(0),
        }
    })
}

/// 登录信息
pub fn 取登录信息(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    serde_json::json!({
        "status": "ok", "retcode": 0,
        "data": {"user_id": 端.取自己账号(), "nickname": 端.昵称}
    })
}

/// 版本信息
pub fn 取版本信息(_端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    serde_json::json!({
        "status": "ok", "retcode": 0,
        "data": {
            "app_name": "qq-protocol",
            "app_version": env!("CARGO_PKG_VERSION"),
            "protocol_version": "v11",
            "app_full_name": "qq-protocol (Rust)",
        }
    })
}

/// 解密钥匙（0xcde_2）：拿 NT 数据库的 SQLCipher dbKey
pub fn 解密钥匙(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let salt = params.get("db_salt").and_then(|v| v.as_str()).unwrap_or("");
    if salt.is_empty() {
        return serde_json::json!({
            "status": "failed", "retcode": 1400, "message": "request_decrypt_key 要 db_salt", "data": null
        });
    }
    let mut body = Vec::new();
    let mut info = Vec::new();
    info.extend(造::字节段(1, salt.as_bytes()));
    body.extend(造::字节段(2, &info));
    if let Some(sd) = params.get("session_data").and_then(|v| v.as_str()) {
        if let Ok(bytes) = hex::decode(sd) {
            body.extend(造::字节段(10, &bytes));
        }
    }
    let (cmd, oidb体) = 造::构造Oidb(0xcde, 2, &body, 0);
    oidb::发包解析(端, &cmd, &oidb体, 8.0, false)
}

/// 网页 cookie —— 参数 domain（默认 qun.qq.com）。
///
/// 回 data.cookies（字典）/ data.cookie（拼好的 Cookie 头）；
/// 缺 p_skey 时如实回失败并带调试信息（ptlogin2 状态、Set-Cookie 条数）。
pub fn 取cookie(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 域名 = params
        .get("domain")
        .or_else(|| params.get("域名"))
        .and_then(|v| v.as_str())
        .unwrap_or("qun.qq.com")
        .to_string();
    let (罐, 串, 调试) = crate::services::web_cred::换cookie罐(端, &域名);
    match 罐 {
        Some(罐) => serde_json::json!({
            "status": "ok", "retcode": 0,
            "data": {"domain": 域名, "cookies": 罐, "cookie": 串, "调试": 调试}
        }),
        None => serde_json::json!({
            "status": "failed", "retcode": 1404,
            "message": format!("拿不到 {} 的 cookie（p_skey 都没有）", 域名),
            "data": {"domain": 域名, "调试": 调试}
        }),
    }
}

/// bkn —— 参数 domain（默认 qun.qq.com）。
pub fn 取令牌(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 域名 = params
        .get("domain")
        .or_else(|| params.get("域名"))
        .and_then(|v| v.as_str())
        .unwrap_or("qun.qq.com")
        .to_string();
    let (罐, _, 调试) = crate::services::web_cred::换cookie罐(端, &域名);
    match 罐 {
        Some(罐) => {
            let token = crate::services::web_cred::算令牌(罐.get("skey").map(|s| s.as_str()).unwrap_or(""));
            let bkn_p = crate::services::web_cred::算令牌(罐.get("p_skey").map(|s| s.as_str()).unwrap_or(""));
            serde_json::json!({
                "status": "ok", "retcode": 0,
                "data": {"domain": 域名, "token": token, "bkn_p_skey": bkn_p}
            })
        }
        None => serde_json::json!({
            "status": "failed", "retcode": 1404,
            "message": format!("拿不到 {} 的 cookie，算不出 bkn", 域名),
            "data": {"domain": 域名, "调试": 调试}
        }),
    }
}

/// 一次给全：cookie 串 + bkn + uin（域名见 domain，默认 qun.qq.com）。
pub fn 取凭据(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 域名 = params
        .get("domain")
        .or_else(|| params.get("域名"))
        .and_then(|v| v.as_str())
        .unwrap_or("qun.qq.com")
        .to_string();
    let (罐, 串, 调试) = crate::services::web_cred::换cookie罐(端, &域名);
    match 罐 {
        Some(罐) => {
            let (键号, 密钥) = crate::services::web_cred::客户端密钥(端)
                .map(|(k, i)| (i, k))
                .unwrap_or(("0".to_string(), String::new()));
            let csrf = crate::services::web_cred::算令牌(罐.get("skey").map(|s| s.as_str()).unwrap_or(""));
            let bkn_p = crate::services::web_cred::算令牌(罐.get("p_skey").map(|s| s.as_str()).unwrap_or(""));
            serde_json::json!({
                "status": "ok", "retcode": 0,
                "data": {
                    "domain": 域名,
                    "uin": 罐.get("uin").cloned().unwrap_or_default(),
                    "clientKey": 密钥,
                    "keyIndex": 键号,
                    "cookie": 串,
                    "cookies": 罐,
                    "csrf_token": csrf,
                    "bkn_p_skey": bkn_p,
                    "调试": 调试,
                }
            })
        }
        None => serde_json::json!({
            "status": "failed", "retcode": 1404,
            "message": format!("拿不到 {} 的 cookie", 域名),
            "data": {"domain": 域名, "调试": 调试}
        }),
    }
}
