//! 网页凭据 —— QQ 空间、群网页那些 CGI 要的 p_skey 与 bkn。
//!
//! 对照 Python 服务/账号/网页凭据.py。
//!
//! 为什么单独一个模块：QQ 有一整片功能不在 oidb 里，而在 **h5/qun 的 HTTP CGI** 上
//! （发说说、删说说、说说列表、评论、点赞、群精华、群相册……）。这些接口只认两样东西：
//!
//! ```text
//!     Cookie: p_skey=xxx
//!     URL:    ...?g_tk=<bkn>        # bkn = djb2(p_skey) & 0x7fffffff
//! ```
//!
//! p_skey 拿法（两步，都是 oidb，实测通）：
//!
//! ```text
//!     0x102a_1   空体（**保留位=1**）→ clientKey(60 位十六进制) + keyIndex
//!     0x102a_0   domainList（repeated #1 逐元素带 tag，**不是 packed**）→ 每个域一条 p_skey
//! ```
//!
//! 坑：
//! - 0x102a 两个请求的 **保留位都是 1**（构造Oidb 第四参），给 0 就拿不到
//! - ptlogin2 的 u1 必须是 `https%3A%2F...`（少了 `3` 就 403）
//! - web.qun.qq.com 认的是 **uin=o<uin> + skey + p_skey** 三件套，只给 p_skey 回 `no login`
//! - skey 缺了拿 p_skey 顶上（两个 bkn 都用它兜底）

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format as 线;
use std::collections::HashMap;

const 取密钥号: u64 = 0x102a;

/// 0x102a_1 → (clientKey, keyIndex)。空体请求，保留位=1。
///
/// 这两个是「去 ptlogin2 换 cookie 罐」的门票，也是 get_credentials 那类接口的原料。
pub fn 客户端密钥(端: &协议端) -> Option<(String, String)> {
    let (cmd, body) = 造::构造Oidb(取密钥号, 1, b"", 1);
    let r = oidb::发包(端, &cmd, &body, 8.0, false).ok()?;
    if r.正文.is_empty() {
        return None;
    }
    let 树 = 线::线消息::解码(&r.正文).ok()?;
    let mut 密钥 = String::new();
    let mut 键号 = String::new();
    for f in 树.全部字段() {
        match &f.值 {
            线::字段值::Bytes(b) if f.字段号 == 3 => {
                密钥 = String::from_utf8_lossy(b).to_string();
            }
            线::字段值::Varint(v) if f.字段号 == 2 => {
                键号 = v.to_string();
            }
            _ => {}
        }
    }
    if 密钥.is_empty() {
        return None;
    }
    if 键号.is_empty() {
        键号 = "19".to_string();
    }
    Some((密钥, 键号))
}

/// 0x102a_0 → {域名: p_skey}。
///
/// 请求体是 repeated #1 字符串，**逐元素带 tag，不是 packed**；响应每条是
/// PskeyItem{1 domain, 2 pskey, 3 expire}，同一个域名可能回多条，取第一条。
pub fn 域密钥(端: &协议端, 域名: &str) -> HashMap<String, String> {
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, 域名.as_bytes()));
    let (cmd, body) = 造::构造Oidb(取密钥号, 0, &体, 1);
    let mut 表 = HashMap::new();
    let r = match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => r,
        Err(_) => return 表,
    };
    if r.正文.is_empty() {
        return 表;
    }
    let 树 = match 线::线消息::解码(&r.正文) {
        Ok(m) => m,
        Err(_) => return 表,
    };
    for f in 树.全部字段() {
        if f.字段号 != 1 {
            continue;
        }
        let b = match &f.值 {
            线::字段值::Bytes(b) => b.as_slice(),
            _ => continue,
        };
        let 项 = match 线::线消息::解码(b) {
            Ok(m) => m,
            Err(_) => continue,
        };
        let 域 = 项.取string(1).unwrap_or_default().to_string();
        let 钥 = 项.取string(2).unwrap_or_default().to_string();
        if !域.is_empty() && !钥.is_empty() {
            表.entry(域).or_insert(钥);
        }
    }
    表
}

/// 标准 QQ bkn：djb2 哈希截到 31 位。头部的 @ 不用去掉，参照物也没去。
pub fn 算令牌(skey: &str) -> u64 {
    if skey.is_empty() {
        return 0;
    }
    let mut 哈希: u64 = 5381;
    for c in skey.chars() {
        哈希 = 哈希.wrapping_add(哈希.wrapping_shl(5)).wrapping_add(c as u64);
    }
    哈希 & 0x7FFF_FFFF
}

/// 一次拿全：p_skey + bkn + 本号 uin。
///
/// p_skey 的域要和 CGI 的父域一致：taotao.qzone.qq.com 用 qzone.qq.com 的那条。
pub fn 取凭据(端: &协议端, 域名: &str) -> Option<serde_json::Value> {
    let 表 = 域密钥(端, 域名);
    let mut p_skey = 表.get(域名).cloned();
    if p_skey.is_none() {
        // 回的是子域时按后缀兜一下
        for (域, 值) in &表 {
            if 域.ends_with(域名) || 域名.ends_with(域.as_str()) {
                p_skey = Some(值.clone());
                break;
            }
        }
    }
    let p_skey = p_skey?;
    let uin = 端.取自己账号();
    Some(serde_json::json!({
        "p_skey": p_skey, "bkn": 算令牌(&p_skey), "uin": uin, "域": 域名,
    }))
}

/// 把 cookie 字典拼成请求头里那一串。
///
/// web.qun.qq.com 这类 CGI 认的是 **uin=o<uin> + skey + p_skey** 三件套；
/// 只有 p_skey 时它照样回 `no login`。p_uin 必须带：加上它才从 `no login`
/// 变成 `bkn error` —— 说明登录态认到了，只差真 skey 算 bkn。
pub fn 拼cookie(罐: &HashMap<String, String>) -> String {
    let mut 条: Vec<String> = Vec::new();
    let 号 = 罐.get("uin").cloned().unwrap_or_default();
    if !号.is_empty() {
        条.push(format!("uin=o{}", 号));
        条.push(format!("p_uin=o{}", 号));
    }
    for 键 in ["skey", "p_skey", "p_uin", "puin", "rv2", "pt2gguin", "ldw", "uid"] {
        if let Some(值) = 罐.get(键) {
            if !值.is_empty() {
                条.push(format!("{}={}", 键, 值));
            }
        }
    }
    条.join("; ")
}

/// 跳转模板。u1 必须 `https%3A%2F...`——少了 `3` ptlogin2 直接 403。
fn 跳转址(号: &str, 密钥: &str, 域名: &str, 键号: &str) -> String {
    format!(
        "https://ssl.ptlogin2.qq.com/jump?ptlang=1033&clientuin={}&clientkey={}&u1=https%3A%2F{}%2F{}infocenter&keyindex={}",
        号, 密钥, 域名, 号, 键号
    )
}

/// clientKey → ssl.ptlogin2.qq.com/jump → Set-Cookie，拿整套网页 cookie。
///
/// 返回 (罐, Cookie串, 调试)；罐里没有 p_skey 时返回 (None, "", 调试)。
/// p_skey 缺了就退回 OIDB 0x102a_0（那条一直稳），skey 缺了就拿 p_skey 顶上。
pub fn 换cookie罐(端: &协议端, 域名: &str) -> (Option<HashMap<String, String>>, String, serde_json::Value) {
    let mut 调试 = serde_json::Map::new();
    let mut 罐: HashMap<String, String> = HashMap::new();

    let ck = 客户端密钥(端);
    if let Some((密钥, 键号)) = ck {
        let 号 = 端.取自己账号();
        if 号.chars().all(|c| c.is_ascii_digit()) && !号.is_empty() {
            let url = 跳转址(&号, &密钥, 域名, &键号);
            let 回 = oidb::_跑异步(async {
                reqwest::Client::builder()
                    .redirect(reqwest::redirect::Policy::none())
                    .build()
                    .ok()?
                    .get(&url)
                    .header("User-Agent", "Mozilla/5.0")
                    .send()
                    .await
                    .ok()
            });
            match 回 {
                Some(r) => {
                    let 状态 = r.status().as_u16();
                    let 位置 = r
                        .headers()
                        .get("location")
                        .and_then(|v| v.to_str().ok())
                        .unwrap_or("")
                        .to_string();
                    let setcookie: Vec<String> = r
                        .headers()
                        .get_all("set-cookie")
                        .iter()
                        .filter_map(|v| v.to_str().ok().map(|s| s.to_string()))
                        .collect();
                    调试.insert("状态".into(), serde_json::json!(状态));
                    调试.insert("位置".into(), serde_json::json!(位置.chars().take(120).collect::<String>()));
                    调试.insert("SetCookie数".into(), serde_json::json!(setcookie.len()));
                    for 项 in &setcookie {
                        // 只要 name=value 那一段
                        let 前 = 项.split(';').next().unwrap_or("");
                        if let Some((k, v)) = 前.split_once('=') {
                            罐.insert(k.trim().to_string(), v.trim().to_string());
                        }
                    }
                }
                None => {
                    调试.insert("跳转错".into(), serde_json::json!("请求发不出去"));
                }
            }
        } else {
            调试.insert("uin".into(), serde_json::json!(format!("不是纯数字：{:?}", 号)));
        }
    } else {
        调试.insert("clientKey错".into(), serde_json::json!("0x102a_1 没拿到"));
    }

    if !罐.contains_key("p_skey") {
        let 表 = 域密钥(端, 域名);
        let mut 值 = 表.get(域名).cloned();
        if 值.is_none() {
            for (域, v) in &表 {
                if 域.ends_with(域名) || 域名.ends_with(域.as_str()) {
                    值 = Some(v.clone());
                    break;
                }
            }
        }
        if let Some(v) = 值 {
            罐.insert("p_skey".into(), v);
            调试.insert("p_skey来源".into(), serde_json::json!("oidb"));
        }
    }
    if 罐.contains_key("p_skey") && !罐.contains_key("skey") {
        let v = 罐["p_skey"].clone();
        罐.insert("skey".into(), v);
        调试.insert("skey来源".into(), serde_json::json!("p_skey顶替"));
    }
    罐.insert("uin".into(), 端.取自己账号());
    if !罐.contains_key("p_skey") {
        return (None, String::new(), serde_json::Value::Object(调试));
    }
    let 串 = 拼cookie(&罐);
    (Some(罐), 串, serde_json::Value::Object(调试))
}

/// POST 一个表单（体为 None 时 GET），把 qzone 那层 JSON 外套剥掉再返回解析好的值。
///
/// qzone 的响应有两种外套：裸 JSON，或者 `_Callback({...});`。
pub fn 取网页文本(址: &str, 体: Option<&str>, 头: &HashMap<String, String>, 超时秒: u64) -> (u16, serde_json::Value) {
    let 址 = 址.to_string();
    let 体 = 体.map(|s| s.to_string());
    let 头 = 头.clone();
    oidb::_跑异步(async move {
        let client = match reqwest::Client::builder()
            .timeout(std::time::Duration::from_secs(超时秒))
            .build()
        {
            Ok(c) => c,
            Err(e) => return (0, serde_json::json!({"_原文": format!("建客户端失败：{}", e)})),
        };
        let mut req = if let Some(b) = &体 {
            client.post(&址).body(b.clone())
        } else {
            client.get(&址)
        };
        for (k, v) in &头 {
            req = req.header(k.as_str(), v.as_str());
        }
        let 回 = match req.send().await {
            Ok(r) => r,
            Err(e) => return (0, serde_json::json!({"_原文": format!("请求失败：{}", e)})),
        };
        let 状态 = 回.status().as_u16();
        let 文本 = 回.text().await.unwrap_or_default();
        let mut 文本 = 文本.trim().to_string();
        for 前缀 in ["_Callback(", "callback(", "frameElement.callback("] {
            if 文本.starts_with(前缀) {
                文本 = 文本[前缀.len()..].to_string();
                while 文本.ends_with(')') || 文本.ends_with(';') {
                    文本.pop();
                }
                文本 = 文本.trim().to_string();
                break;
            }
        }
        match serde_json::from_str::<serde_json::Value>(&文本) {
            Ok(v) => (状态, v),
            Err(_) => (状态, serde_json::json!({"_原文": 文本.chars().take(300).collect::<String>()})),
        }
    })
}

/// 取网页原文（不截断、不剥 _Callback 套子）—— 给要正则掏 HTML 的场合用（如群荣誉 __INITIAL_STATE__）。
/// 返回 None = 请求失败。超时秒自己给。
pub fn _取网页原文(址: &str, 头: &std::collections::HashMap<String, String>, 超时秒: u64) -> Option<String> {
    let 址 = 址.to_string();
    let 头 = 头.clone();
    oidb::_跑异步(async move {
        let client = reqwest::Client::builder()
            .timeout(std::time::Duration::from_secs(超时秒))
            .build().ok()?;
        let mut req = client.get(&址);
        for (k, v) in &头 {
            req = req.header(k.as_str(), v.as_str());
        }
        let 回 = req.send().await.ok()?;
        if 回.status().as_u16() != 200 {
            return None;
        }
        Some(回.text().await.unwrap_or_default())
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试算令牌空串() {
        assert_eq!(算令牌(""), 0);
    }

    #[test]
    fn 测试算令牌已知值() {
        // djb2("abc")：5381 → …… 独立按公式手算核对
        let mut 哈希: u64 = 5381;
        for c in "abc".chars() {
            哈希 = 哈希.wrapping_add(哈希.wrapping_shl(5)).wrapping_add(c as u64);
        }
        assert_eq!(算令牌("abc"), 哈希 & 0x7FFF_FFFF);
    }

    #[test]
    fn 测试拼cookie三件套() {
        let mut 罐 = HashMap::new();
        罐.insert("uin".into(), "12345".into());
        罐.insert("p_skey".into(), "PKEY".into());
        罐.insert("skey".into(), "SKEY".into());
        let 串 = 拼cookie(&罐);
        assert!(串.contains("uin=o12345"));
        assert!(串.contains("p_uin=o12345"));
        assert!(串.contains("skey=SKEY"));
        assert!(串.contains("p_skey=PKEY"));
    }

    #[test]
    fn 测试跳转址含编码u1() {
        let u = 跳转址("12345", "KEY", "qun.qq.com", "19");
        assert!(u.contains("u1=https%3A%2Fqun.qq.com%2F12345infocenter"));
        assert!(u.contains("clientkey=KEY"));
        assert!(u.contains("keyindex=19"));
    }
}
