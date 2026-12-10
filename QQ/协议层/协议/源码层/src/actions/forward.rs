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
    let 自己uid = 端.编解码.lock().取uid(端.取自己账号().parse().unwrap_or(0)).unwrap_or_default();
    let 对方uid = if 用户号 != 0 {
        match 端.编解码.lock().取uid(用户号) {
            Some(u) => u,
            None => return serde_json::json!({"status": "failed", "retcode": 1404, "message": format!("不知道 user_id={} 的 uid", 用户号), "data": null}),
        }
    } else {
        String::new()
    };

    // 拆节点 → 元素化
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
        let 内容 = 数据.get("content").or(数据.get("message")).cloned().unwrap_or(serde_json::Value::Null);

        let (元素们, 本丢, 本预览) = _节点元素(&内容);
        丢总数 += 本丢;

        // 节点体
        let mut 节点体 = Vec::new();
        节点体.extend(造::字节段(1, 昵称.as_bytes()));
        节点体.extend(造::变长(2, uin as u64));
        节点体.extend(造::变长(3, 1));
        节点体.extend(造::字节段(4, 自己uid.as_bytes()));
        for e in &元素们 {
            节点体.extend(造::字节段(5, e));
        }
        体们.push(节点体);
        let 预览文本 = 本预览.join("");
        let 短预览: String = 预览文本.chars().take(60).collect();
        预览们.push(format!("{}: {}", 昵称, if 短预览.is_empty() { "[空]".to_string() } else { 短预览 }));
    }

    // 上传长消息拿 resId（待 highway/long-msg 链路联调补全）
    let res_id = match _上传长消息(端, &体们, 群号, &对方uid) {
        Ok(r) => r,
        Err(e) => return serde_json::json!({"status": "failed", "retcode": 1500, "message": format!("上传聊天记录失败：{}", e), "data": null}),
    };

    // 发卡片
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

fn _上传长消息(端: &协议端, 体们: &[Vec<u8>], 群号: i64, 对方uid: &str) -> Result<String, String> {
    // TODO: 真实实现需 highway/long-msg 上传链路，联调时补全
    let _ = (端, 体们, 群号, 对方uid);
    Err("长消息上传暂未完整实现（需 highway/long-msg 链路）".to_string())
}

fn _构造转发元素(res_id: &str, 段数: usize, 预览们: &[String]) -> Vec<u8> {
    let mut 元 = Vec::new();
    元.extend(造::字节段(1, res_id.as_bytes()));
    元.extend(造::变长(2, 段数 as u64));
    let 标题 = format!("聊天记录（{}条）", 段数);
    元.extend(造::字节段(3, 标题.as_bytes()));
    let 摘要 = 预览们.join("\n");
    元.extend(造::字节段(4, 摘要.as_bytes()));
    元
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
