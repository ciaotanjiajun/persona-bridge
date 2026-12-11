//! 转发域动作 —— 合并转发 / LightApp 卡片 / 图文 Ark / 推荐联系人 Ark
//!
//! 对照 Python 接口/转发.py（396 行）。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format::{线消息, 字段值};

// ============================================================
// 发合并转发（send_forward_msg）
// ============================================================

/// 把一个节点的 content 编成 Elem 列表（目前只支持文本段）
fn _节点元素(内容: &serde_json::Value) -> (Vec<Vec<u8>>, usize, Vec<String>) {
    let mut 段们: Vec<Vec<u8>> = Vec::new();
    let mut 丢 = 0usize;
    let mut 预览: Vec<String> = Vec::new();

    if let Some(s) = 内容.as_str() {
        if !s.is_empty() {
            段们.push(造::文本元素(s));
            预览.push(s.to_string());
        }
        return (段们, 丢, 预览);
    }

    if let Some(arr) = 内容.as_array() {
        for 段 in arr {
            if let Some(s) = 段.as_str() {
                段们.push(造::文本元素(s));
                预览.push(s.to_string());
                continue;
            }
            let 类 = 段.get("type").and_then(|v| v.as_str()).unwrap_or("");
            let 数据 = 段.get("data").cloned().unwrap_or(serde_json::Value::Null);
            match 类 {
                "text" => {
                    let 文 = 数据.get("text").and_then(|v| v.as_str()).unwrap_or("");
                    if !文.is_empty() {
                        段们.push(造::文本元素(文));
                        预览.push(文.to_string());
                    }
                }
                _ => 丢 += 1,
            }
        }
    }
    (段们, 丢, 预览)
}

/// 发合并转发（聊天记录卡片）
/// 两段式：① SsoSendLongMsg 上传节点拿 resId ② 发 richMsg(serviceID=35) XML 卡片
pub fn 发合并转发(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 && 用户号 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 group_id 或 user_id", "data": null});
    }
    let 节点们 = params.get("messages").or(params.get("nodes")).and_then(|v| v.as_array()).cloned().unwrap_or_default();
    if 节点们.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 messages", "data": null});
    }
    let 自己号 = 端.取自己账号().parse().unwrap_or(0);
    let 自己uid = 端.编解码.lock().取uid(自己号).unwrap_or_default();
    let 对方uid = if 用户号 != 0 {
        match 端.编解码.lock().取uid(用户号) {
            Some(u) => u,
            None => return serde_json::json!({"status": "failed", "retcode": 1404, "message": format!("不知道 user_id={} 的 uid", 用户号), "data": null}),
        }
    } else {
        String::new()
    };

    // 拆节点 → PushMsgBody 三层结构
    let mut 体们: Vec<Vec<u8>> = Vec::new();
    let mut 预览们: Vec<String> = Vec::new();
    let mut 丢总数 = 0usize;
    for 条 in &节点们 {
        let 数据 = if 条.get("type").and_then(|v| v.as_str()) == Some("node") {
            条.get("data").cloned().unwrap_or(serde_json::Value::Null)
        } else {
            条.clone()
        };
        let uin = 数据.get("user_id").or(数据.get("uin")).and_then(|v| v.as_i64()).unwrap_or(0);
        let 昵称 = 数据.get("nickname").or(数据.get("name")).and_then(|v| v.as_str()).map(|s| s.to_string()).unwrap_or_else(|| uin.to_string());
        let uid = 数据.get("uid").or(数据.get("user_uid")).and_then(|v| v.as_str()).map(|s| s.to_string()).unwrap_or_default();
        let 内容 = 数据.get("content").or(数据.get("message")).cloned().unwrap_or(serde_json::Value::Null);

        let (元素们, 本丢, 本预览) = _节点元素(&内容);
        丢总数 += 本丢;
        if 元素们.is_empty() {
            continue;
        }

        // PushMsgBody：#1 头 · #2 内容头 · #3 消息体
        let mut 节点体 = _构造节点体(&昵称, uin, &uid, &自己uid, &元素们);
        节点体.shrink_to_fit();
        体们.push(节点体);

        let 预览文本 = 本预览.join("");
        let 短预览: String = 预览文本.chars().take(60).collect();
        预览们.push(format!("{}: {}", 昵称, if 短预览.is_empty() { "[空]".to_string() } else { 短预览 }));
    }
    if 体们.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "节点里一个可用元素都没有", "data": null});
    }

    // ① 上传长消息拿 resId
    let res_id = match _上传长消息(端, &体们, 群号, &对方uid, &自己uid) {
        Ok(r) => r,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": format!("上传聊天记录失败：{}", e), "data": null}),
    };

    // ② 发 richMsg(serviceID=35) 卡片
    let 转发元素 = _构造转发元素(&res_id, 体们.len(), &预览们);
    let 随机: u64 = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().subsec_nanos() as u64;
    let 请求 = 造::构造请求多段(
        &[转发元素],
        if 群号 != 0 { Some(群号) } else { None },
        if 用户号 != 0 { Some(用户号) } else { None },
        &对方uid, 随机, 1, 0,
    );
    let 回执 = _发消息收尾(端, 造::命令名, &请求, 12.0);
    if 回执.get("status").and_then(|v| v.as_str()) != Some("ok") {
        return 回执;
    }
    let data = 回执.get("data").cloned().unwrap_or(serde_json::Value::Null);
    let 序号 = data.get("message_id").or(data.get("message_seq")).and_then(|v| v.as_i64()).unwrap_or(0);
    let 提示 = if 丢总数 > 0 { format!("（跳过 {} 段暂不支持的类型）", 丢总数) } else { String::new() };
    serde_json::json!({
        "status": "ok", "retcode": 0,
        "message": format!("已发合并转发 {} 条{}", 体们.len(), 提示),
        "data": {"res_id": res_id, "message_id": 序号, "message_seq": 序号, "节点数": 体们.len(), "跳过的段": 丢总数}
    })
}

/// 发送消息统一收尾：发包 → 等应答 → 解回执
fn _发消息收尾(端: &协议端, cmd: &str, body: &[u8], 超时: f64) -> serde_json::Value {
    if let Some(钩子) = 端.钩子() {
        let r = oidb::_跑异步(钩子.发包(cmd, body, false));
        if let Ok(v) = &r {
            if let Some(err) = v.get("error").and_then(|x| x.as_i64()) {
                if err != 0 {
                    return serde_json::json!({"status": "failed", "retcode": 1500, "message": format!("发包失败 error={}", err), "data": null});
                }
            }
        }
    } else {
        return serde_json::json!({"status": "failed", "retcode": 1500, "message": "钩子未连接", "data": null});
    }
    let 应答 = 端._等应答(cmd, 超时);
    match 应答 {
        Some((体, _)) => {
            let 回执 = 造::解发送回包(&体);
            if let Some(result) = 回执.get("result").and_then(|v| v.as_i64()) {
                if result != 0 {
                    return serde_json::json!({"status": "failed", "retcode": result, "message": format!("被拒（result={}）", result), "data": null});
                }
            }
            let 序号 = 回执.get("群序号").or(回执.get("私聊序号")).and_then(|v| v.as_i64()).unwrap_or(0);
            serde_json::json!({"status": "ok", "retcode": 0, "data": {"message_id": 序号, "message_seq": 序号}})
        }
        None => serde_json::json!({"status": "failed", "retcode": 1500, "message": "发出去了但没等到回包", "data": null}),
    }
}

/// 节点体 → PushMsgBody（三层：#1 头 · #2 内容头 · #3 消息体）
/// 字段号照 Python 服务/规格/合并转发.py 的 节点体。
fn _构造节点体(昵称: &str, uin: i64, uid: &str, 自己uid: &str, 元素们: &[Vec<u8>]) -> Vec<u8> {
    // #1 头 ResponseHead{ 1 fromUin, 2 fromUid, 6 toUid, 7{6 friendName} }
    let mut 头 = Vec::new();
    头.extend(造::变长(1, uin as u64));
    if !uid.is_empty() {
        头.extend(造::字节段(2, uid.as_bytes()));
    }
    if !自己uid.is_empty() {
        头.extend(造::字节段(6, 自己uid.as_bytes()));
    }
    let mut 名 = Vec::new();
    名.extend(造::字节段(6, 昵称.as_bytes()));
    头.extend(造::字节段(7, &名));

    // #2 内容头 ContentHead{ 1 msgType=9, 2 subType=4, 4 msgId, 5 sequence, 6 timestamp }
    let 时间 = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as u64).unwrap_or(0);
    let mut 内容头 = Vec::new();
    内容头.extend(造::变长(1, 9)); // msgType 9 = 转发节点
    内容头.extend(造::变长(2, 4)); // subType 4
    内容头.extend(造::变长(4, _随机号()));
    内容头.extend(造::变长(5, _随机号() % 9_000_000 + 1_000_000));
    内容头.extend(造::变长(6, 时间));

    // #3 消息体 MessageBody{ 1 richText{ 2 elems[] } } —— 每个 Elem 各自一个 #2（repeated）
    let mut 元素区 = Vec::new();
    for e in 元素们 {
        元素区.extend(造::字节段(2, e));
    }
    let mut 富文本 = Vec::new();
    富文本.extend(造::字节段(1, &元素区));
    let mut 消息体 = Vec::new();
    消息体.extend(造::字节段(1, &富文本));

    let mut 出 = Vec::new();
    出.extend(造::字节段(1, &头));
    出.extend(造::字节段(2, &内容头));
    出.extend(造::字节段(3, &消息体));
    出
}

fn _随机号() -> u64 {
    use std::time::{SystemTime, UNIX_EPOCH};
    let 纳秒 = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.subsec_nanos() as u64).unwrap_or(0);
    (纳秒 ^ (纳秒 << 13)) & 0x7FFF_FFFF
}

/// ① 上传节点拿 resId —— SsoSendLongMsg
/// 载荷 #2{ 1 "MultiMsg", 2{ 每个节点一个 #1 } } → gzip；info{ 1 type, 2{2 uid}, 3 群号, 4 gzip }；#15 settings
fn _上传长消息(端: &协议端, 体们: &[Vec<u8>], 群号: i64, 对方uid: &str, 自己uid: &str) -> Result<String, String> {
    if 体们.is_empty() {
        return Err("一个节点都没有".to_string());
    }
    // 载荷 = #2{ 1 "MultiMsg", 2{ 每个节点一个 #1 } }
    let mut 节点集 = Vec::new();
    for n in 体们 {
        节点集.extend(造::字节段(1, n));
    }
    let mut 载荷内 = Vec::new();
    载荷内.extend(造::字节段(1, b"MultiMsg"));
    载荷内.extend(造::字节段(2, &节点集));
    let mut 载荷 = Vec::new();
    载荷.extend(造::字节段(2, &载荷内));

    // gzip 压缩
    let 压 = _gzip(&载荷)?;

    // info{ 1 type, 2{2 uid}, 3 群号, 4 gzip(载荷) }
    let mut info = Vec::new();
    if 群号 != 0 {
        info.extend(造::变长(1, 3)); // type 3 = 群
        let mut uid段 = Vec::new();
        uid段.extend(造::字节段(2, 自己uid.as_bytes()));
        info.extend(造::字节段(2, &uid段));
        info.extend(造::变长(3, 群号 as u64));
        info.extend(造::字节段(4, &压));
    } else {
        if 对方uid.is_empty() {
            return Err("私聊转发缺对方 uid".to_string());
        }
        info.extend(造::变长(1, 1)); // type 1 = 私聊
        let mut uid段 = Vec::new();
        uid段.extend(造::字节段(2, 对方uid.as_bytes()));
        info.extend(造::字节段(2, &uid段));
        info.extend(造::字节段(4, &压));
    }

    // settings #15{ 1:4, 2:1, 3:7, 4:0 }
    let mut 设置 = Vec::new();
    设置.extend(造::含零变长(1, 4));
    设置.extend(造::含零变长(2, 1));
    设置.extend(造::含零变长(3, 7));
    设置.extend(造::含零变长(4, 0));

    let mut 体 = Vec::new();
    体.extend(造::字节段(2, &info));
    体.extend(造::字节段(15, &设置));

    // 发包 + 等应答
    let 命令 = 造::命令名_发长消息;
    if let Some(钩子) = 端.钩子() {
        let r = oidb::_跑异步(钩子.发包(命令, &体, true));
        if let Err(e) = r {
            return Err(format!("SsoSendLongMsg 发包失败: {}", e));
        }
    } else {
        return Err("钩子未连接".to_string());
    }
    let 应答 = 端._等应答(命令, 15.0);
    let (裸, _) = 应答.ok_or_else(|| "SsoSendLongMsg 无应答".to_string())?;

    // 解回包：#2{ 3 resId }
    let 根 = 线消息::解码(&裸).map_err(|e| format!("SsoSendLongMsg 回包解析失败: {}", e))?;
    if let Some(内字节) = 根.取bytes(2) {
        if let Ok(内) = 线消息::解码(内字节) {
            if let Some(res) = 内.取bytes(3) {
                return Ok(String::from_utf8_lossy(res).to_string());
            }
        }
    }
    Err("SsoSendLongMsg 没给 resId".to_string())
}

fn _gzip(data: &[u8]) -> Result<Vec<u8>, String> {
    use flate2::write::GzEncoder;
    use flate2::Compression;
    use std::io::Write;
    let mut e = GzEncoder::new(Vec::new(), Compression::default());
    e.write_all(data).map_err(|e| format!("gzip 失败: {}", e))?;
    e.finish().map_err(|e| format!("gzip 失败: {}", e))
}

fn _zlib(data: &[u8]) -> Result<Vec<u8>, String> {
    use flate2::write::ZlibEncoder;
    use flate2::Compression;
    use std::io::Write;
    let mut e = ZlibEncoder::new(Vec::new(), Compression::default());
    e.write_all(data).map_err(|e| format!("zlib 失败: {}", e))?;
    e.finish().map_err(|e| format!("zlib 失败: {}", e))
}

fn _xml转义(值: &str) -> String {
    let mut 文 = String::with_capacity(值.len());
    for c in 值.chars() {
        match c {
            '&' => 文.push_str("&amp;"),
            '<' => 文.push_str("&lt;"),
            '>' => 文.push_str("&gt;"),
            '"' => 文.push_str("&quot;"),
            '\'' => 文.push_str("&apos;"),
            '\t' => 文.push_str("&#x9;"),
            '\n' => 文.push_str("&#xA;"),
            '\r' => 文.push_str("&#xD;"),
            _ => 文.push(c),
        }
    }
    文
}

/// ② 外层卡片 —— richMsg serviceID=35（不是 LightApp）。
/// 平铺合并转发用 richMsg(XML)，预览行自己拼，emoji 原样保留（照 Python 2026-11-22 修正）。
fn _构造转发元素(res_id: &str, 段数: usize, 预览们: &[String]) -> Vec<u8> {
    let 命名 = _uuid();
    let 源 = _xml转义("聊天记录");
    let 摘 = _xml转义(&format!("查看{}条转发消息", 段数));
    let 条们: String = 预览们.iter().map(|x| format!(r##"<title color="#777777" size="26">{}</title>"##, _xml转义(x))).collect();
    let 提示 = _xml转义("[聊天记录]");
    let xml = format!(r##"<?xml version="1.0" encoding="UTF-8" standalone="yes"?> <msg serviceID="35" templateID="1" action="viewMultiMsg" brief="{提示}" m_fileName="{命名}" m_resid="{res_id}" tSum="{段数}" flag="3"><item layout="1"><title color="#000000" size="34">{源}</title>{条们}<hr></hr><summary color="#808080">{摘}</summary></item><source name="{源}"></source></msg>"##,
        提示 = 提示, 命名 = 命名, res_id = res_id, 段数 = 段数,
        源 = 源, 条们 = 条们, 摘 = 摘);
    let 压 = _zlib(xml.as_bytes()).unwrap_or_default();
    let mut 数据 = Vec::with_capacity(压.len() + 1);
    数据.push(0x01); // 0x01 + zlib(xml)
    数据.extend_from_slice(&压);
    // Elem{ richMsg{ 1 template1, 2 serviceId=35 } } —— Elem 的 #12
    let mut rich = Vec::new();
    rich.extend(造::字节段(1, &数据));
    rich.extend(造::变长(2, 35));
    造::字节段(12, &rich)
}

fn _uuid() -> String {
    let 纳秒 = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos() as u64).unwrap_or(0);
    format!("{:08x}-{:04x}-{:04x}-{:04x}-{:012x}",
        纳秒 & 0xFFFF_FFFF, (纳秒 >> 32) & 0xFFFF,
        (纳秒 >> 48) & 0xFFFF, (纳秒 >> 60) & 0xFFFF, 纳秒 & 0xFFFF_FFFF_FFFF)
}

// ============================================================
// 发 LightApp 卡片（send_json_card）
// ============================================================

/// 发 LightApp 卡片（小程序/结构化分享卡）
pub fn 发LightApp卡片(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 && 用户号 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 group_id 或 user_id", "data": null});
    }
    let 载荷 = params.get("json").or(params.get("data")).or(params.get("content")).and_then(|v| v.as_str()).unwrap_or("");
    if 载荷.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 json", "data": null});
    }
    let 对方uid = if 用户号 != 0 {
        match 端.编解码.lock().取uid(用户号) {
            Some(u) => u,
            None => return serde_json::json!({"status": "failed", "retcode": 1404, "message": format!("还不知道 user_id={} 的 uid", 用户号), "data": null}),
        }
    } else {
        String::new()
    };

    let 元素 = _构造卡片元素(载荷);
    let 随机: u64 = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().subsec_nanos() as u64;
    let 请求 = 造::构造请求多段(
        &[元素],
        if 群号 != 0 { Some(群号) } else { None },
        if 用户号 != 0 { Some(用户号) } else { None },
        &对方uid, 随机, 1, 0,
    );
    _发消息收尾(端, 造::命令名, &请求, 12.0)
}

fn _构造卡片元素(载荷: &str) -> Vec<u8> {
    let 压缩 = _deflate(载荷.as_bytes());
    let mut data = Vec::with_capacity(压缩.len() + 1);
    data.push(0x01);
    data.extend(压缩);
    let lightapp = 造::字节段(1, &data);
    造::字节段(51, &lightapp)
}

fn _deflate(data: &[u8]) -> Vec<u8> {
    use flate2::write::DeflateEncoder;
    use flate2::Compression;
    use std::io::Write;
    let mut e = DeflateEncoder::new(Vec::new(), Compression::default());
    e.write_all(data).unwrap();
    e.finish().unwrap()
}

// ============================================================
// 发图文 Ark 卡片（send_tuwen_ark）—— 0xdc2_34
// ============================================================

pub fn 发图文ark(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 && 用户号 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 group_id 或 user_id", "data": null});
    }
    let 标题 = params.get("title").and_then(|v| v.as_str()).unwrap_or("");
    if 标题.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 title", "data": null});
    }
    let 跳转 = params.get("jump_url").and_then(|v| v.as_str()).unwrap_or("");
    if 跳转.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 jump_url", "data": null});
    }
    let 描述 = params.get("desc").and_then(|v| v.as_str()).unwrap_or("");
    let 摘要 = params.get("summary").and_then(|v| v.as_str()).unwrap_or("[分享]");
    let 预览 = params.get("preview_url").and_then(|v| v.as_str()).unwrap_or(
        "https://tangram-1251316161.file.myqcloud.com/files/20210721/e50a8e37e08f29bf1ffc7466e1950690.png"
    );

    let 目标 = if 群号 != 0 { 群号 } else { 用户号 };
    let 私聊 = 用户号 != 0;
    let (cmd, 外壳) = _图文ark封包(目标, 私聊, 标题, 描述, 摘要, 跳转, 预览);
    let result = match oidb::发包(端, &cmd, &外壳, 12.0, true) {
        Ok(v) => v,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    };
    let 根 = 线消息::解码(&result.正文).ok();
    let (mut 业务码, mut 正文) = (0u64, Vec::new());
    if let Some(根) = &根 {
        for f in 根.全部字段() {
            match (f.字段号, &f.值) {
                (3, 字段值::Varint(v)) => 业务码 = *v,
                (4, 字段值::Bytes(b)) => 正文 = b.clone(),
                _ => {}
            }
        }
    }
    if 业务码 != 0 {
        return serde_json::json!({"status": "failed", "retcode": 业务码, "message": format!("0xdc2_34 被拒（业务码={}）", 业务码), "data": null});
    }
    let 结果树 = 线消息::解码(&正文).ok();
    let mut 错们 = Vec::new();
    if let Some(结果树) = &结果树 {
        for f in 结果树.全部字段() {
            if f.字段号 == 1 {
                if let 字段值::Bytes(b) = &f.值 {
                    if let Ok(条) = 线消息::解码(b) {
                        let (mut 码, mut 文) = (0u64, String::new());
                        for g in 条.全部字段() {
                            match (g.字段号, &g.值) {
                                (4, 字段值::Varint(v)) => 码 = *v,
                                (5, 字段值::Bytes(b)) => 文 = String::from_utf8_lossy(b).to_string(),
                                _ => {}
                            }
                        }
                        if 码 != 0 {
                            错们.push(serde_json::json!({"errorCode": 码, "errorMessage": 文}));
                        }
                    }
                }
            }
        }
    }
    if !错们.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1500, "message": format!("图文卡片被拒：{:?}", 错们), "data": {"results": 错们}});
    }
    serde_json::json!({"status": "ok", "retcode": 0, "message": "已发图文 ark 卡片", "data": null})
}

fn _图文ark封包(目标: i64, 私聊: bool, 标题: &str, 描述: &str, 摘要: &str, 跳转: &str, 预览: &str) -> (String, Vec<u8>) {
    let mut 内容 = Vec::new();
    内容.extend(造::变长(1, 1));
    内容.extend(造::字节段(10, 标题.as_bytes()));
    内容.extend(造::字节段(11, 描述.as_bytes()));
    内容.extend(造::字节段(12, 摘要.as_bytes()));
    内容.extend(造::字节段(13, 跳转.as_bytes()));
    内容.extend(造::字节段(14, 预览.as_bytes()));

    let mut 卡 = Vec::new();
    卡.extend(造::变长(1, 100446242));
    卡.extend(造::变长(2, 1));
    卡.extend(造::变长(3, 0));
    卡.extend(造::字节段(5, &造::变长(1, 1)));
    卡.extend(造::变长(11, 目标 as u64));
    卡.extend(造::字节段(12, &内容));

    let mut 元 = Vec::new();
    元.extend(造::字节段(1, &卡));
    let mut meta = Vec::new();
    meta.extend(造::变长(1, if 私聊 { 0 } else { 1 }));
    meta.extend(造::变长(2, 目标 as u64));
    元.extend(造::字节段(2, &meta));

    造::构造Oidb(0xdc2, 34, &元, 0)
}

// ============================================================
// 推荐联系人 Ark（send_ark_share）—— 0x8b7_5 / 0x12b6_0
// ============================================================

pub fn 取ark推荐卡(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 && 用户号 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 group_id 或 user_id", "data": null});
    }

    let (cmd, 外壳, 目标字段) = if 群号 != 0 {
        let mut 体 = Vec::new();
        体.extend(造::变长(1, 1));
        体.extend(造::变长(2, 群号 as u64));
        体.extend(造::变长(5, 1));
        let (cmd, 外壳) = 造::构造Oidb(0x8b7, 5, &体, 0);
        (cmd, 外壳, 5u32)
    } else {
        let phone = params.get("phone_number").and_then(|v| v.as_str()).unwrap_or("");
        let jump = params.get("jump_url").and_then(|v| v.as_str()).unwrap_or("");
        let mut 体 = Vec::new();
        体.extend(造::变长(1, 用户号 as u64));
        体.extend(造::字节段(2, phone.as_bytes()));
        体.extend(造::字节段(3, jump.as_bytes()));
        let (cmd, 外壳) = 造::构造Oidb(0x12b6, 0, &体, 0);
        (cmd, 外壳, 1u32)
    };

    let result = match oidb::发包(端, &cmd, &外壳, 12.0, true) {
        Ok(v) => v,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    };
    let 根 = 线消息::解码(&result.正文).ok();
    let (mut 业务码, mut 正文) = (0u64, Vec::new());
    if let Some(根) = &根 {
        for f in 根.全部字段() {
            match (f.字段号, &f.值) {
                (3, 字段值::Varint(v)) => 业务码 = *v,
                (4, 字段值::Bytes(b)) => 正文 = b.clone(),
                _ => {}
            }
        }
    }
    if 业务码 != 0 {
        return serde_json::json!({"status": "failed", "retcode": 业务码, "message": format!("取 ark 被拒（业务码={}）", 业务码), "data": null});
    }
    let 内 = 线消息::解码(&正文).ok();
    let mut json串 = String::new();
    if let Some(内) = &内 {
        for f in 内.全部字段() {
            if f.字段号 == 目标字段 {
                if let 字段值::Bytes(b) = &f.值 {
                    json串 = String::from_utf8_lossy(b).to_string();
                    break;
                }
            }
        }
    }
    serde_json::json!({"status": "ok", "retcode": 0, "message": "已生成 ark payload（不发送）", "data": {"arkMsg": json串}})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试节点体三层结构() {
        let 元 = vec![造::文本元素("你好")];
        let 体 = _构造节点体("喵呜", 10001, "uid_abc", "uid_me", &元);
        // 三层：#1 头 / #2 内容头 / #3 消息体，都非空
        assert!(!体.is_empty());
        let 根 = 线消息::解码(&体).unwrap();
        assert!(根.取bytes(1).is_some(), "缺 #1 头");
        assert!(根.取bytes(2).is_some(), "缺 #2 内容头");
        assert!(根.取bytes(3).is_some(), "缺 #3 消息体");
    }

    #[test]
    fn 测试节点体内容头msgType9() {
        let 元 = vec![造::文本元素("hi")];
        let 体 = _构造节点体("a", 1, "", "", &元);
        let 根 = 线消息::解码(&体).unwrap();
        let 内容头 = 线消息::解码(根.取bytes(2).unwrap()).unwrap();
        assert_eq!(内容头.取varint(1), Some(9), "msgType 必须 9");
        assert_eq!(内容头.取varint(2), Some(4), "subType 必须 4");
    }

    #[test]
    fn 测试gzip回环() {
        let 原 = b"MultiMsg payload".to_vec();
        let 压 = _gzip(&原).unwrap();
        assert!(压.len() > 0);
        // gzip 魔数 1f 8b
        assert_eq!(压[0], 0x1f);
        assert_eq!(压[1], 0x8b);
    }

    #[test]
    fn 测试zlib回环() {
        let 原 = b"<msg>xml</msg>".to_vec();
        let 压 = _zlib(&原).unwrap();
        assert!(压.len() > 0);
    }

    #[test]
    fn 测试xml转义() {
        let 出 = _xml转义("a<b>&c");
        assert!(出.contains("&lt;"), "该转义 <");
        assert!(出.contains("&gt;"), "该转义 >");
        assert!(出.contains("&amp;"), "该转义 &");
        assert!(!出.contains("<"), "不该留裸 <");
    }

    #[test]
    fn 测试转发卡片richMsg35() {
        let 预览 = vec!["u1: hi".to_string()];
        let 元 = _构造转发元素("RES123", 3, &预览);
        // Elem{ richMsg } = #12
        let rich = 线消息::解码(&元).unwrap();
        let rich内 = 线消息::解码(rich.取bytes(12).unwrap()).unwrap();
        assert_eq!(rich内.取varint(2), Some(35), "serviceId 必须 35");
        // #1 = 0x01 + zlib(xml)
        let 数据 = rich内.取bytes(1).unwrap();
        assert_eq!(数据[0], 0x01, "模板前缀 0x01");
    }
}
