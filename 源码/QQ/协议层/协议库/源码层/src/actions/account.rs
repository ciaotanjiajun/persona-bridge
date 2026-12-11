//! 账号动作
//!
//! 对应 Python 接口/账号.py 的基础部分。退出登录走 宿主层/退出.sh。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format::线消息;
use serde_json::json;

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

// ============ 第 1 批缺口动作 Rust 化：资料/账号设置 ============
// 对应 Python 接口/账号.py + 接口/好友.py。协议字段号抄自 消息构造.py（实测对出来的）。

/// 发一个改资料类 OIDB 包（0x112a_2 族），回 OneBot 标准回包。
fn _改资料(端: &协议端, cmd: &str, body: &[u8]) -> serde_json::Value {
    match oidb::发包(端, cmd, body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => serde_json::json!({
            "status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(
                &crate::wire_format::线消息::解码(&r.正文)
                    .unwrap_or_else(|_| crate::wire_format::线消息::new()))
        }),
        Ok(r) => serde_json::json!({
            "status": "failed", "retcode": r.业务码,
            "message": format!("改资料被拒：{}", r.文案), "data": null
        }),
        Err(e) => serde_json::json!({
            "status": "failed", "retcode": 1500,
            "message": format!("{}", e), "data": null
        }),
    }
}

/// 改自己个性签名 set_self_longnick（0x112a_2 tag=102）
pub fn 设个性签名(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 内容 = params.get("long_nick").or(params.get("longnick")).or(params.get("content"));
    let 内容 = match 内容.and_then(|v| v.as_str()) {
        Some(s) => s,
        None => return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": "set_self_longnick 缺 long_nick", "data": null}),
    };
    let 自己 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    if 自己 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1500,
            "message": "还不知道自己的账号", "data": null});
    }
    let (cmd, body) = 造::构造改昵称(自己, 内容);
    _改资料(端, &cmd, &body)
}

/// 改自己资料 set_qq_profile（0x112a_2）：昵称 / 个人说明 / 性别。
/// 结构照 Python 接口/账号.py 的 设QQ资料：
///   body = 变长(1,user_id) + 串表 + 整表
///   串表：字符串项 = 字节(2, 变长(1,tag) + 字节(2,值))，tag 20002=nickname / 102=personal_note
///   整表：整数项 = 字节(3, 变长(1,tag) + 变长(2,值))，tag 31000=sex
pub fn 设资料(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 自己 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    if 自己 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1500,
            "message": "还不知道自己的账号", "data": null});
    }
    let mut 串表 = Vec::new();
    for (号, 名) in [(20002u64, "nickname"), (102, "personal_note")] {
        if let Some(v) = params.get(名) {
            let 值 = v.as_str().map(|s| s.to_string()).unwrap_or_else(|| v.to_string());
            let mut 条 = Vec::new();
            条.extend(造::变长(1, 号));
            条.extend(造::字节段(2, 值.as_bytes()));
            串表.extend(造::字节段(2, &条));
        }
    }
    let mut 整表 = Vec::new();
    if let Some(v) = params.get("sex").and_then(|v| v.as_i64()) {
        let mut 条 = Vec::new();
        条.extend(造::变长(1, 31000));
        条.extend(造::变长(2, v as u64));
        整表.extend(造::字节段(3, &条));
    }
    if 串表.is_empty() && 整表.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": "set_qq_profile 没给任何可改的字段", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 自己 as u64));
    体.extend(串表);
    体.extend(整表);
    let (cmd, body) = 造::构造Oidb(0x112a, 2, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => serde_json::json!({"status": "ok", "retcode": 0,
            "data": {"user_id": params.get("user_id"),
                     "nickname": params.get("nickname"),
                     "personal_note": params.get("personal_note")}}),
        Ok(r) => serde_json::json!({"status": "failed", "retcode": r.业务码,
            "message": format!("设资料被拒：{}", r.文案), "data": null}),
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500,
            "message": format!("{}", e), "data": null}),
    }
}

/// 改头像 set_qq_avatar —— 头像走 0x112a 的 tag，值是头像 URL/描述。
/// 注：真上图要先传图拿 url（媒体域），这里按参照物把 url/tag 写进去。
pub fn 设头像(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 文件 = params.get("file").or(params.get("path")).and_then(|v| v.as_str()).unwrap_or("");
    let 文件 = 文件.trim();
    if 文件.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": "set_qq_avatar 缺 file", "data": null});
    }
    // 设头像走 highway 上传（cmdId=90），不走 OIDB。照 Python 服务/账号/设头像.py。
    let mut p = params.clone();
    if let Some(obj) = p.as_object_mut() {
        obj.insert("file".to_string(), serde_json::Value::String(文件.to_string()));
        obj.insert("cmdId".to_string(), serde_json::Value::from(90));
    }
    crate::actions::media::试传一帧(端, &p)
}

/// 输入状态 set_input_status（0xcd4_1）—— 必须先有目标 uid。
pub fn 设输入状态(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 目标 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let uid = 端.编解码.lock().取uid(目标);
    let uid = match uid {
        Some(u) if !u.is_empty() => u,
        _ => return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": format!("不知道 user_id={} 的 uid（先让 TA 发条消息）", 目标),
            "data": null}),
    };
    let 聊天类型: u64 = if params.get("group_id").is_some() { 2 } else { 1 };
    let 事件 = params.get("event_type").and_then(|v| v.as_u64()).unwrap_or(1);
    let (cmd, body) = 造::构造输入状态(&uid, 聊天类型, 事件);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => serde_json::json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&crate::wire_format::线消息::解码(&r.正文)
                .unwrap_or_else(|_| crate::wire_format::线消息::new()))}),
        Ok(r) => serde_json::json!({"status": "failed", "retcode": r.业务码,
            "message": format!("输入状态被拒：{}", r.文案), "data": null}),
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500,
            "message": format!("{}", e), "data": null}),
    }
}

/// 属性码 → 字段名（照 Python 接口/好友.py 的 属性码）
fn 属性名(码: u64) -> Option<&'static str> {
    Some(match 码 {
        103 => "remark", 102 => "sign", 20002 => "nickname", 27394 => "qid",
        101 => "avatar", 20009 => "sex", 20037 => "age", 105 => "level",
        20031 => "birthday", 40410 => "qidianCrewFlag", 42031 => "qidianMasterFlag",
        _ => return None,
    })
}

/// 资料键（照 Python 的 资料键）
pub(crate) const 资料键: [u64; 19] = [20002, 27394, 20009, 20031, 101, 103, 102, 20020, 20003,
    20026, 105, 27372, 27406, 20037, 41756, 41757, 42241, 40410, 42031];

/// 把 properties 拆成 (数字属性, 字节属性)（照 Python _取属性）
fn _取属性(根: &线消息) -> (std::collections::HashMap<u64, u64>, std::collections::HashMap<u64, Vec<u8>>) {
    use crate::wire_format::字段值;
    let mut 数字 = std::collections::HashMap::new();
    let mut 字节 = std::collections::HashMap::new();
    for f in 根.全部字段() {
        let b = match &f.值 { 字段值::Bytes(b) => b.as_slice(), _ => continue };
        let 内 = match 线消息::解码(b) { Ok(m) => m, Err(_) => continue };
        if f.字段号 == 1 {
            let mut 码 = 0u64; let mut 值 = 0u64;
            for g in 内.全部字段() {
                match &g.值 {
                    字段值::Varint(v) if g.字段号 == 1 => 码 = *v,
                    字段值::Varint(v) => 值 = *v,
                    字段值::Fixed32(v) if g.字段号 == 1 => 码 = *v as u64,
                    字段值::Fixed32(v) => 值 = *v as u64,
                    _ => {}
                }
            }
            数字.insert(码, 值);
        } else if f.字段号 == 2 {
            let mut 码 = 0u64; let mut 值: Vec<u8> = Vec::new();
            for g in 内.全部字段() {
                match &g.值 {
                    字段值::Varint(v) if g.字段号 == 1 => 码 = *v,
                    字段值::Fixed32(v) if g.字段号 == 1 => 码 = *v as u64,
                    字段值::Bytes(b) if g.字段号 == 2 => 值 = b.clone(),
                    字段值::String(s) if g.字段号 == 2 => 值 = s.clone().into_bytes(),
                    _ => {}
                }
            }
            字节.insert(码, 值);
        }
    }
    (数字, 字节)
}

/// 101 号属性是 AvatarInfo，头像 url 在 #5（照 Python _头像，后面拼 "640"）
fn _头像(字节: &[u8]) -> String {
    use crate::wire_format::字段值;
    if 字节.is_empty() { return String::new(); }
    if let Ok(内) = 线消息::解码(字节) {
        for f in 内.全部字段() {
            if f.字段号 == 5 {
                if let 字段值::Bytes(b) = &f.值 {
                    return format!("{}640", String::from_utf8_lossy(b));
                }
            }
        }
    }
    String::new()
}

/// 资料条目 → dict（照 Python _资料转字典）
pub(crate) fn _资料转字典(结果: &线消息) -> serde_json::Value {
    use crate::wire_format::字段值;
    let mut 项 = serde_json::json!({"user_id": 0, "uid": "", "nickname": "", "remark": "",
        "qid": "", "sex": "unknown", "age": 0, "sign": "", "avatar": "", "level": 0});
    for f in 结果.全部字段() {
        match (f.字段号, &f.值) {
            (1, 字段值::Bytes(b)) => 项["uid"] = json!(String::from_utf8_lossy(b)),
            (3, 字段值::Varint(v)) => 项["user_id"] = json!(v),
            (3, 字段值::Fixed32(v)) => 项["user_id"] = json!(v),
            (2, 字段值::Bytes(b)) => {
                if let Ok(内) = 线消息::解码(b) {
                    let (数字, 字节) = _取属性(&内);
                    for (码, 名) in [(103u64,"remark"),(102,"sign"),(20002,"nickname"),(27394,"qid")] {
                        if let Some(v) = 字节.get(&码) {
                            项[名] = json!(String::from_utf8_lossy(v));
                        }
                    }
                    项["avatar"] = json!(_头像(字节.get(&101).map(|b| b.as_slice()).unwrap_or(&[])));
                    if let Some(v) = 数字.get(&20009) {
                        项["sex"] = json!(match v { 1 => "male", 2 => "female", _ => "unknown" });
                    }
                    项["age"] = json!(数字.get(&20037).copied().unwrap_or(0));
                    项["level"] = json!(数字.get(&105).copied().unwrap_or(0));
                    if let Some(生) = 字节.get(&20031) {
                        if 生.len() == 4 {
                            let 年 = ((生[0] as u64) << 8) | 生[1] as u64;
                            项["birthday"] = json!({"year": 年, "month": 生[2], "day": 生[3]});
                        }
                    }
                }
            }
            _ => {}
        }
    }
    项
}

/// uid 兜底：uid 表查不到就拉一次好友列表（0xfd4_1）灌表（照 Python 补齐uid）
fn _补齐uid(端: &协议端) {
    // 好友列表动作已 Rust 化（好友域），这里只灌 uid 表一次。
    // 简化：直接查 uid 表，查不到就调 好友列表 动作拿 uid。
    let 回 = crate::actions::query::取好友列表(端, &serde_json::json!({"count": 300}));
    if let Some(清单) = 回.get("data").and_then(|v| v.as_array()) {
        for 项 in 清单 {
            if let (Some(uin), Some(uid)) = (项.get("user_id").and_then(|v| v.as_i64()),
                项.get("uid").and_then(|v| v.as_str())) {
                端.编解码.lock().记uid(uin, uid);
            }
        }
    }
}

/// 查资料 0xfe1_2（uid 形态）→ 资料 dict。返回 (资料, 错)。
pub(crate) fn _查资料(端: &协议端, uid: &str) -> (Option<serde_json::Value>, String) {
    use crate::wire_format::字段值;
    let mut 体 = 造::字节段(1, uid.as_bytes());
    for 码 in 资料键 {
        体.extend(造::字节段(3, &造::变长(1, 码)));
    }
    // 保留位（OidbBase #12）不能带：uid 形态不设 uinForm。
    let (cmd, 外壳) = 造::构造Oidb(4065, 2, &体, 0);
    match oidb::发包(端, &cmd, &外壳, 8.0, true) {
        Ok(r) if r.业务码 == 0 => {
            let 根 = match 线消息::解码(&r.正文) { Ok(m) => m, Err(_) => return (None, "回包解不开".into()) };
            for f in 根.全部字段() {
                if f.字段号 == 1 {
                    if let 字段值::Bytes(b) = &f.值 {
                        if let Ok(条) = 线消息::解码(b) {
                            return (Some(_资料转字典(&条)), String::new());
                        }
                    }
                }
            }
            (None, "回包里没有资料条目".into())
        }
        Ok(r) => (None, format!("服务端业务码={}", r.业务码)),
        Err(_) => (None, "无应答".into()),
    }
}

/// 陌生人资料 get_stranger_info / oidb_fetch_user_profile（共享，照 Python 陌生人资料）
pub fn 取陌生人资料(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uin = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if uin == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": "缺 user_id", "data": null});
    }
    let uid = 端.编解码.lock().取uid(uin).unwrap_or_default();
    let uid = if uid.is_empty() {
        _补齐uid(端);
        端.编解码.lock().取uid(uin).unwrap_or_default()
    } else { uid };
    if uid.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1404,
            "message": format!("还不知道 user_id={} 的 uid（先让 TA 说句话）", uin), "data": null});
    }
    let (资料, 错) = _查资料(端, &uid);
    match 资料 {
        Some(mut 项) => {
            if 项["user_id"] == json!(0) { 项["user_id"] = json!(uin); }
            serde_json::json!({"status": "ok", "retcode": 0, "data": 项})
        }
        None => serde_json::json!({"status": "failed", "retcode": 1500,
            "message": format!("0xfe1_2 取资料失败：{}", 错), "data": null}),
    }
}

// ============ 第 3 批：点赞域 ============
// 对应 Python 接口/账号.py + 查询.py 的赞相关（都用 构造取获赞 / 构造点赞）。

/// 名片获赞 get_profile_like（GetLike 0x7ed，自己 sub=13 / 别人 sub=12）
pub fn 取获赞(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 自己 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    let 目标 = if 号 == 0 { 自己 } else { 号 };
    let uid = 端.编解码.lock().取uid(目标).unwrap_or_default();
    if uid.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
            "message": "不知道这个人的 uid", "data": null});
    }
    let 查自己 = 号 == 0 || 号 == 自己;
    let start = params.get("start").and_then(|v| v.as_i64()).unwrap_or(0);
    let count = params.get("count").and_then(|v| v.as_i64()).unwrap_or(10);
    let (cmd, body) = 造::构造取获赞(&uid, start, count, 查自己);
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&线消息::解码(&r.正文).unwrap_or_else(|_| 线消息::new()))}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("获赞查询被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("{}", e), "data": null}),
    }
}

/// 获赞列表 get_like_list（0xfd5_13/0xfd5_12，同 构造取获赞，但摊平成 [{user_id,uid,times,time}]）
pub fn 获赞列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 自己 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    let 目标 = if 号 == 0 { 自己 } else { 号 };
    let uid = 端.编解码.lock().取uid(目标).unwrap_or_default();
    if uid.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
            "message": "不知道这个人的 uid", "data": null});
    }
    let 查自己 = 号 == 0 || 号 == 自己;
    let start = params.get("start").and_then(|v| v.as_i64()).unwrap_or(0);
    let count = params.get("count").and_then(|v| v.as_i64()).unwrap_or(100);
    let (cmd, body) = 造::构造取获赞(&uid, start, count, 查自己);
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => {
            // 摊平：#4 正文 → #1[] 按天分桶 → #4[] 明细 {#1 uid,#2 次数,#3 时间}
            let 根 = 线消息::解码(&r.正文).unwrap_or_else(|_| 线消息::new());
            let mut 名单 = Vec::new();
            if let Some(正文) = 根.取bytes(4) {
                if let Ok(桶们) = 线消息::解码(正文) {
                    for f in 桶们.全部字段() {
                        if f.字段号 != 1 { continue; }
                        if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                            if let Ok(桶) = 线消息::解码(b) {
                                for g in 桶.全部字段() {
                                    if g.字段号 != 4 { continue; }
                                    if let crate::wire_format::字段值::Bytes(bb) = &g.值 {
                                        if let Ok(条) = 线消息::解码(bb) {
                                            名单.push(json!({
                                                "uid": 条.取string(1).unwrap_or("").to_string(),
                                                "times": 条.取varint(2).unwrap_or(0),
                                                "time": 条.取varint(3).unwrap_or(0),
                                            }));
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            json!({"status": "ok", "retcode": 0, "data": 名单,
                "message": format!("共 {} 人点赞", 名单.len())})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("获赞列表被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("{}", e), "data": null}),
    }
}

/// 点赞或戳一戳 send_like / friend_poke / group_poke（共用入口，按 _action 分流）
pub fn 点赞或戳一戳(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 动作名 = params.get("_action").and_then(|v| v.as_str()).unwrap_or("send_like");
    let 目标 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 目标 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "要 user_id", "data": null});
    }
    let (cmd, body) = if 动作名 == "friend_poke" || 动作名 == "group_poke" {
        if 动作名 == "group_poke" && params.get("group_id").is_none() {
            return json!({"status": "failed", "retcode": 1400, "message": "group_poke 缺 group_id", "data": null});
        }
        // 戳一戳按 uin 走，群戳带 群号
        造::构造戳一戳(目标, params.get("group_id").and_then(|v| v.as_i64()))
    } else {
        let uid = 端.编解码.lock().取uid(目标).unwrap_or_default();
        if uid.is_empty() {
            return json!({"status": "failed", "retcode": 1400,
                "message": format!("不知道 user_id={} 的 uid（先让 TA 发条消息）", 目标), "data": null});
        }
        let 次数 = params.get("count").or(params.get("times")).and_then(|v| v.as_u64()).unwrap_or(1);
        造::构造点赞(&uid, 次数)
    };
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&线消息::解码(&r.正文).unwrap_or_else(|_| 线消息::new()))}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("{} 被拒：{}", 动作名, r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("{}", e), "data": null}),
    }
}
