//! 消息解析 - MsgPush 包体 → OneBot 事件
//!
//! 对应 Python 编解码/消息解析.py 的核心路径：解消息包 / 解一个元素 / 包成事件。
//! 保留字段号注释（实测对出来的），别乱动。

use crate::wire_format::{字段值, 线消息};
use serde_json::json;

fn _取无符(m: &线消息, 号: u32) -> u64 {
    m.取varint(号).unwrap_or(0)
}

fn _取字节<'a>(m: &'a 线消息, 号: u32) -> Option<&'a [u8]> {
    m.全部字段().iter().find_map(|f| {
        if f.字段号 == 号 {
            match &f.值 {
                字段值::Bytes(b) => Some(b.as_slice()),
                字段值::String(s) => Some(s.as_bytes()),
                _ => None,
            }
        } else {
            None
        }
    })
}

fn _取串(m: &线消息, 号: u32) -> Option<String> {
    _取字节(m, 号).map(|b| String::from_utf8_lossy(b).to_string())
}

fn _子消息(m: &线消息, 号: u32) -> Option<线消息> {
    for f in m.全部字段() {
        if f.字段号 == 号 {
            if let 字段值::Bytes(b) = &f.值 {
                if let Ok(内) = 线消息::解码(b) {
                    return Some(内);
                }
            }
        }
    }
    None
}

/// 按字段号一路走 LengthDelimited 子消息
fn _走(m: &线消息, 号列: &[u32]) -> Option<线消息> {
    let mut cur = m.clone();
    for &号 in 号列 {
        cur = _子消息(&cur, 号)?;
    }
    Some(cur)
}

fn _路串(m: &线消息, 号列: &[u32]) -> Option<String> {
    let (末, 前) = 号列.split_last()?;
    _走(m, 前).and_then(|父| _取串(&父, *末))
}

fn _路数(m: &线消息, 号列: &[u32]) -> u64 {
    let (末, 前) = match 号列.split_last() {
        Some(x) => x,
        None => return 0,
    };
    _走(m, 前).map(|父| _取无符(&父, *末)).unwrap_or(0)
}

// ---------------- rkey 缓存（图片 CDN 直链要 &rkey=） ----------------

use std::collections::HashMap;
use std::sync::Mutex;
use once_cell::sync::Lazy;

static _RKEY表: Lazy<Mutex<HashMap<u32, String>>> = Lazy::new(|| Mutex::new(HashMap::new()));

/// 协议端调：{10: 私聊图rkey, 20: 群图rkey}
pub fn 设下载rkey(表: &serde_json::Value) {
    let mut 缓存 = _RKEY表.lock().unwrap();
    缓存.clear();
    if let Some(obj) = 表.as_object() {
        for (k, v) in obj {
            if let (Ok(n), Some(s)) = (k.parse::<u32>(), v.as_str()) {
                缓存.insert(n, s.to_string());
            }
        }
    }
}

fn _取rkey() -> String {
    let 缓存 = _RKEY表.lock().unwrap();
    for 键 in [20u32, 10, 2] {
        if let Some(v) = 缓存.get(&键) {
            if !v.is_empty() {
                return v.clone();
            }
        }
    }
    String::new()
}

// ---------------- 图片元素 ----------------

/// 图片元素 → {类型:图片, url, ...}。域名/路径都解不出就 None，不硬拼打不开的链接。
pub fn 解图片(体: &[u8]) -> Option<serde_json::Value> {
    let m = 线消息::解码(体).ok()?;
    let 域名 = _路串(&m, &[2, 1, 2, 3])?;
    let 路径 = _路串(&m, &[2, 1, 2, 1])?;
    if !路径.starts_with("/download") {
        return None;
    }
    let rkey = _路串(&m, &[2, 2, 1, 11, 30]).unwrap_or_else(_取rkey);
    let 子类 = _路数(&m, &[2, 2, 1, 1]);
    let 摘要 = _路串(&m, &[2, 2, 1, 2]).unwrap_or_else(|| {
        if 子类 == 1 {
            "[动画表情]".to_string()
        } else {
            "[图片]".to_string()
        }
    });
    Some(serde_json::json!({
        "类型": "图片",
        "url": if rkey.is_empty() { "".to_string() } else {
            format!("https://{}{}&spec=0{}", 域名, 路径, rkey)
        },
        "文件名": _路串(&m, &[2, 1, 1, 1, 4]).unwrap_or_default(),
        "宽": _路数(&m, &[2, 1, 1, 1, 6]),
        "高": _路数(&m, &[2, 1, 1, 1, 7]),
        "大小": _路数(&m, &[2, 1, 1, 1, 1]),
        "子类": 子类,
        "摘要": 摘要,
    }))
}

// ---------------- 文件元素 ----------------

/// 文件元素 → {类型:文件, 文件名, 大小, md5, fileUuid, hash, 过期}
pub fn 解文件(数据: &[u8]) -> Option<serde_json::Value> {
    let m = 线消息::解码(数据).ok()?;
    let 名 = _取串(&m, 5)?;
    let mut md5 = String::new();
    for f in m.全部字段() {
        if f.字段号 == 4 {
            if let 字段值::Bytes(b) = &f.值 {
                if b.len() == 16 {
                    md5 = b.iter().map(|x| format!("{:02x}", x)).collect();
                    break;
                }
            }
        }
    }
    if 名.is_empty() || md5.is_empty() {
        return None;
    }
    let uuid = _取串(&m, 3)?;
    if uuid.is_empty() {
        return None;
    }
    Some(serde_json::json!({
        "类型": "文件",
        "文件名": 名,
        "大小": _取无符(&m, 6),
        "md5": md5,
        "fileUuid": uuid,
        "hash": _取串(&m, 57).unwrap_or_default(),
        "过期": _取无符(&m, 55),
    }))
}

// ---------------- 语音元素（RichText.ptt #4）----------------

/// Ptt → 语音段 {类型:record, ...}。对应 Python 解Ptt消息。
///
/// Ptt 字段号（从 NRM message.ts 读）：
///   1 fileType · 2 fileId · 3 fileUuid(bytes) · 4 fileMd5(bytes) · 5 fileName
///   6 fileSize · 10 groupFileKey · 19 time(秒) · 29 format
/// md5 是 16 字节二进制 → hex；fileUuid 当 utf8 解。
pub fn 解ptt(体: &线消息) -> Option<serde_json::Value> {
    let mut out = serde_json::json!({"类型": "record"});
    let obj = out.as_object_mut()?;
    for f in 体.全部字段() {
        match f.字段号 {
            1 => {
                if let 字段值::Varint(v) = &f.值 {
                    obj.insert("fileType".into(), json!(*v));
                }
            }
            2 => {
                if let 字段值::Varint(v) = &f.值 {
                    obj.insert("fileId".into(), json!(*v));
                }
            }
            3 => {
                if let Some(s) = _取串(体, 3) {
                    obj.insert("fileUuid".into(), json!(s));
                }
            }
            4 => {
                if let 字段值::Bytes(b) = &f.值 {
                    obj.insert(
                        "md5".into(),
                        json!(b.iter().map(|x| format!("{:02x}", x)).collect::<String>()),
                    );
                }
            }
            5 => {
                if let Some(s) = _取串(体, 5) {
                    obj.insert("fileName".into(), json!(s));
                }
            }
            6 => {
                if let 字段值::Varint(v) = &f.值 {
                    obj.insert("fileSize".into(), json!(*v));
                }
            }
            10 => {
                if let Some(s) = _取串(体, 10) {
                    obj.insert("groupFileKey".into(), json!(s));
                }
            }
            19 => {
                if let 字段值::Varint(v) = &f.值 {
                    obj.insert("duration".into(), json!(*v));
                }
            }
            29 => {
                if let 字段值::Varint(v) = &f.值 {
                    obj.insert("voiceFormat".into(), json!(*v));
                }
            }
            _ => {}
        }
    }
    let md5 = obj.get("md5").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let uuid = obj.get("fileUuid").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if md5.is_empty() && uuid.is_empty() {
        return None;
    }
    Some(out)
}

// ---------------- 单个元素 ----------------

/// RichText.elems 里的一项（一个 Elem）→ 片段（serde_json 对象）或 None（该丢的）
pub fn 解一个元素(数据: &[u8]) -> Option<serde_json::Value> {
    let m = 线消息::解码(数据).ok()?;
    for f in m.全部字段() {
        let b = match &f.值 {
            字段值::Bytes(b) => b.as_slice(),
            字段值::String(s) => s.as_bytes(),
            _ => continue,
        };
        match f.字段号 {
            1 => {
                // Text{ 1: str, 12: { 3: atType, 4: uin, 9: uid } }
                let inner = 线消息::解码(b).ok();
                let 文 = inner
                    .as_ref()
                    .and_then(|i| _取串(i, 1))
                    .or_else(|| String::from_utf8(b.to_vec()).ok());
                let 文 = match 文 {
                    Some(w) => w,
                    None => continue,
                };
                if let Some(ref i) = inner {
                    for g in i.全部字段() {
                        if g.字段号 == 12 {
                            if let 字段值::Bytes(gb) = &g.值 {
                                if let Ok(m12) = 线消息::解码(gb) {
                                    if _取无符(&m12, 3) == 2 && _取无符(&m12, 4) != 0 {
                                        return Some(serde_json::json!({
                                            "类型": "at",
                                            "qq": _取无符(&m12, 4),
                                            "uid": _取串(&m12, 9).unwrap_or_default(),
                                            "名字": 文,
                                        }));
                                    }
                                }
                            }
                        }
                    }
                }
                return Some(serde_json::json!({"类型": "文本", "文本": 文}));
            }
            53 => {
                // commonElem：图片走这里（f1=48=图片）。
                // 尝试按 图片元素 结构解出完整 url（域名+路径+rkey 拼 CDN 直链）；
                // 解不出（结构不匹配）就退化占位，不硬拼打不开的链接。
                let 内 = 线消息::解码(b).ok()?;
                if _取无符(&内, 1) == 48 {
                    // 图片明细可能在 内 层，也可能在 内.f2 子层，两处都试
                    if let Some(图) = 解图片(b) {
                        return Some(图);
                    }
                    if let Some(f2) = _取字节(&内, 2) {
                        if let Some(图) = 解图片(f2) {
                            return Some(图);
                        }
                    }
                    return Some(serde_json::json!({"类型": "图片", "url": ""}));
                }
            }
            2 => {
                // 表情
                let 内 = 线消息::解码(b).ok()?;
                return Some(serde_json::json!({"类型": "表情", "id": _取无符(&内, 1)}));
            }
            8 => {
                // customFace（收藏表情）
                let 内 = 线消息::解码(b).ok()?;
                let md5 = _取字节(&内, 13)
                    .map(|x| x.iter().map(|c| format!("{:02x}", c)).collect::<String>())
                    .unwrap_or_default();
                return Some(serde_json::json!({
                    "类型": "自定义表情",
                    "md5": md5,
                    "url": _取串(&内, 15).or_else(|| _取串(&内, 14)).unwrap_or_default(),
                    "width": _取无符(&内, 22),
                    "height": _取无符(&内, 23),
                    "size": _取无符(&内, 25),
                }));
            }
            16 => {
                // 发送者卡片块（每条消息都带，不是 @）→ 丢
                return None;
            }
            45 => {
                // 引用回复
                let 内 = 线消息::解码(b).ok()?;
                let 摘要 = _走(&内, &[5, 1])
                    .and_then(|摘| _取串(&摘, 1))
                    .unwrap_or_default();
                return Some(serde_json::json!({
                    "类型": "引用",
                    "seq": _取无符(&内, 1),
                    "摘要": 摘要,
                }));
            }
            13 => {
                // 群文件气泡（GroupFileElem）
                let 卡 = 线消息::解码(b).ok()?;
                let 名 = _取串(&卡, 1).unwrap_or_default();
                let 号 = _取串(&卡, 3).unwrap_or_default();
                if !名.is_empty() || !号.is_empty() {
                    return Some(serde_json::json!({
                        "类型": "文件",
                        "文件名": if 名.is_empty() { "file" } else { &名 },
                        "大小": _取无符(&卡, 2),
                        "md5": "",
                        "fileUuid": 号,
                        "batch": _取串(&卡, 4).unwrap_or_default(),
                        "hash": "",
                    }));
                }
            }
            _ => {}
        }
    }
    // 认不出 → 兜底按元素桶解
    let 元素们 = 解元素串(数据);
    if 元素们.is_empty() {
        None
    } else {
        Some(serde_json::json!(元素们))
    }
}

/// 元素桶拆分（老格式兜底）
pub fn 解元素串(数据: &[u8]) -> Vec<serde_json::Value> {
    let mut 结果 = Vec::new();
    let mut 位置 = 0;
    while 位置 < 数据.len() {
        let 类型 = 数据[位置];
        位置 += 1;
        // 读 varint 长度
        let mut 长 = 0u64;
        let mut 移位 = 0;
        let mut ok = false;
        while 位置 < 数据.len() {
            let b = 数据[位置];
            位置 += 1;
            长 |= ((b & 0x7F) as u64) << 移位;
            if b & 0x80 == 0 {
                ok = true;
                break;
            }
            移位 += 7;
        }
        if !ok || 位置 + 长 as usize > 数据.len() {
            break;
        }
        let 体 = &数据[位置..位置 + 长 as usize];
        位置 += 长 as usize;
        if 类型 == 1 {
            if let Ok(s) = std::str::from_utf8(体) {
                结果.push(serde_json::json!({"类型": "文本", "文本": s}));
                continue;
            }
        }
        结果.push(serde_json::json!({"类型": 类型, "字节": 体}));
    }
    结果
}

// ---------------- 整条消息包 ----------------

/// 是不是聊天消息（推送类型表）
fn 是聊天消息(类: u64) -> bool {
    matches!(类, 82 | 166 | 141 | 208 | 529 | 9)
}

/// 解析单个「消息包」（PushMsgBody）→ 中间 dict；结构不对返回 None
pub fn 解消息包(消息: &线消息) -> Option<serde_json::Value> {
    let 头 = _子消息(消息, 1)?;
    let 元 = _子消息(消息, 2);
    let 内容 = _子消息(消息, 3);

    let 发送者 = _取无符(&头, 1);
    let 发送者uid = _取串(&头, 2).unwrap_or_default();
    let peer = _取无符(&头, 5);
    let 聊天类型 = _取无符(&头, 3);
    let 群信息 = _子消息(&头, 8);
    let 群号 = 群信息.as_ref().map(|g| _取无符(g, 1));
    // 真机实测 头.8 结构（PushMsgBody 群信息）：
    //   f1=群号, f2=1, f3=群人数(875), f4=发送者群名片, f5, f6,
    //   **f7=群名（如 "78物业"）—— 只在实时消息推送里有，历史/漫游消息不带**,
    //   f9=聊天类型(实时群=8, 历史=16)
    // 群名字段号 7 是对的（Python 解析注释 #8#7 群名，真机 f7="78物业" 验证）。
    // 之前测历史消息 f7 空，误以为字段号错 —— 实为「实时有 / 历史无」的差异。
    let 群名 = 群信息.as_ref().and_then(|g| _取串(g, 7));
    let 群人数 = 群信息.as_ref().map(|g| _取无符(g, 3)).unwrap_or(0);

    let (类型号, 子类型号, 时间, msg_id, seq, chat_type) = match &元 {
        Some(m) => (
            _取无符(m, 1),
            _取无符(m, 2),
            _取无符(m, 6),
            _取无符(m, 4),
            _取无符(m, 5),
            _取无符(m, 9),
        ),
        None => (0, 0, 0, 0, 0, 0),
    };

    let mut 片段: Vec<serde_json::Value> = Vec::new();
    if let Some(ref 内容) = 内容 {
        if let Some(内) = _子消息(内容, 1) {
            // RichText{ 1 样式, 2 elems(重复), 3 notOnlineFile, 4 ptt }
            let 元素们: Vec<&crate::wire_format::字段> = 内
                .全部字段()
                .iter()
                .filter(|f| f.字段号 == 2)
                .collect();
            if !元素们.is_empty() {
                for f in 元素们 {
                    if let 字段值::Bytes(b) = &f.值 {
                        if let Some(x) = 解一个元素(b) {
                            片段.push(x);
                        }
                    }
                }
            }
            // 语音段走 RichText.ptt（#4），跟 elems 并列 —— 不在 elems 里
            if let Some(ptt体) = _子消息(&内, 4) {
                if let Some(x) = 解ptt(&ptt体) {
                    片段.push(x);
                }
            }
        }
    }

    // 没片段且不是聊天消息 → 丢（输入状态/系统消息/同步等）
    if 片段.is_empty() && !是聊天消息(类型号) {
        return None;
    }

    Some(serde_json::json!({
        "群号": 群号,
        "群名": 群名,
        "群人数": 群人数,
        "发送者": 发送者,
        "发送者uid": 发送者uid,
        "peer": peer,
        "聊天类型": 聊天类型,
        "chatType": chat_type,
        "类型号": 类型号,
        "子类型号": 子类型号,
        "时间": 时间,
        "msgId": msg_id,
        "seq": seq,
        "片段": 片段,
    }))
}

/// 一条解好的消息 → OneBot 事件（MsgPush 和拉历史共用）
pub fn 包成事件(d: &serde_json::Value, 自号: i64) -> Option<serde_json::Value> {
    let 类 = d.get("类型号").and_then(|v| v.as_i64()).unwrap_or(0);
    let _子 = d.get("子类型号").and_then(|v| v.as_i64()).unwrap_or(0);
    if !是聊天消息(类 as u64) {
        return None;
    }

    let 段们 = d.get("片段").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let mut 文本 = String::new();
    for p in &段们 {
        文本.push_str(&片段转文本(p));
    }
    let 是群 = 类 == 82 || d.get("群号").and_then(|v| v.as_i64()).is_some();
    let 发送者 = d.get("发送者").and_then(|v| v.as_i64()).unwrap_or(0);
    let peer = d.get("peer").and_then(|v| v.as_i64()).unwrap_or(0);

    let mut ev = serde_json::json!({
        "post_type": "message",
        "message_type": if 是群 { "group" } else { "private" },
        "time": d.get("时间").and_then(|v| v.as_i64()).unwrap_or(0),
        "self_id": 自号,
        "message_id": d.get("msgId").and_then(|v| v.as_i64()).unwrap_or(0),
        "message_seq": d.get("seq").and_then(|v| v.as_i64()).unwrap_or(0),
        "raw_message": 文本,
        "message": 文本,
        "user_id": if 发送者 != 0 { 发送者 } else { peer },
        "sender": {"user_id": 发送者, "uid": d.get("发送者uid").and_then(|v| v.as_str()).unwrap_or("")},
    });
    if 是群 {
        if let Some(obj) = ev.as_object_mut() {
            obj.insert("group_id".to_string(), serde_json::json!(
                d.get("群号").and_then(|v| v.as_i64()).unwrap_or(0)));
            // 群名（消息推送 PushMsgBody.头.8.7 带的）—— 之前只带 group_id 丢掉了，
            // 导致群名查不到（群列表应答本身不带群名）。2026-12-11 真机联调补。
            if let Some(名) = d.get("群名").and_then(|v| v.as_str()) {
                if !名.is_empty() {
                    obj.insert("group_name".to_string(), serde_json::json!(名));
                }
            }
            // 群人数（头.8.f3，真机验证）—— 群列表应答不带人数，这里从消息头补。
            if let Some(人数) = d.get("群人数").and_then(|v| v.as_i64()) {
                if 人数 > 0 {
                    obj.insert("group_member_count".to_string(), serde_json::json!(人数));
                }
            }
        }
    }
    // 只挂 record 段元数据（md5/uuid/duration…），_记消息 会存进 SQLite 消息历史，
    // fetch_ptt_text 等就能按 message_id 取出来。图片段带原始字节，别挂（会炸 JSON 序列化）。
    let 语音们: Vec<serde_json::Value> = 段们
        .iter()
        .filter(|p| p.get("类型").and_then(|v| v.as_str()) == Some("record"))
        .cloned()
        .collect();
    if !语音们.is_empty() {
        if let Some(obj) = ev.as_object_mut() {
            obj.insert("_段".to_string(), serde_json::json!(语音们));
        }
    }
    Some(ev)
}

/// 片段 → CQ 文本
fn 片段转文本(p: &serde_json::Value) -> String {
    let 类 = p.get("类型").and_then(|v| v.as_str()).unwrap_or("");
    match 类 {
        "文本" => p.get("文本").and_then(|v| v.as_str()).unwrap_or("").to_string(),
        "at" => format!("[CQ:at,qq={}]", p.get("qq").and_then(|v| v.as_i64()).unwrap_or(0)),
        "表情" => format!("[CQ:face,id={}]", p.get("id").and_then(|v| v.as_i64()).unwrap_or(0)),
        "引用" => format!("[CQ:reply,seq={}]", p.get("seq").and_then(|v| v.as_i64()).unwrap_or(0)),
        "图片" => {
            let 子类 = p.get("子类").and_then(|v| v.as_i64()).unwrap_or(0);
            let mut 前缀 = format!(
                "[CQ:image,file={}",
                p.get("文件名").and_then(|v| v.as_str()).unwrap_or("image.jpg")
            );
            if 子类 != 0 {
                前缀.push_str(&format!(",sub_type={}", 子类));
            }
            format!(
                "{},url={}]",
                前缀,
                p.get("url").and_then(|v| v.as_str()).unwrap_or("")
            )
        }
        "文件" => {
            let mut 尾 = String::new();
            if let Some(v) = p.get("fileUuid").and_then(|v| v.as_str()) {
                尾.push_str(&format!(",file_id={}", v));
            }
            if let Some(v) = p.get("hash").and_then(|v| v.as_str()) {
                尾.push_str(&format!(",file_hash={}", v));
            }
            format!(
                "[CQ:file,file={},size={},md5={}{}]",
                p.get("文件名").and_then(|v| v.as_str()).unwrap_or("file"),
                p.get("大小").and_then(|v| v.as_i64()).unwrap_or(0),
                p.get("md5").and_then(|v| v.as_str()).unwrap_or(""),
                尾
            )
        }
        "转发" => format!(
            "[CQ:forward,id={}]",
            p.get("resid").and_then(|v| v.as_str()).unwrap_or("")
        ),
        "record" => {
            let mut 尾 = String::new();
            for (键, cq) in [
                ("md5", "md5"),
                ("fileUuid", "file_id"),
                ("duration", "duration"),
                ("fileSize", "size"),
            ] {
                if let Some(v) = p.get(键) {
                    if !v.is_null() {
                        尾.push_str(&format!(",{}={}", cq, v));
                    }
                }
            }
            format!(
                "[CQ:record,file={}{}]",
                p.get("fileName").and_then(|v| v.as_str()).unwrap_or("voice.silk"),
                尾
            )
        }
        _ => String::new(),
    }
}

/// MsgPush 包体 → OneBot 事件列表
pub fn 包转事件(数据: &[u8], 自号: i64) -> Vec<serde_json::Value> {
    let 根 = match 线消息::解码(数据) {
        Ok(x) => x,
        Err(_) => return vec![],
    };
    let mut 事件 = Vec::new();
    for f in 根.全部字段() {
        if f.字段号 != 1 {
            continue;
        }
        if let 字段值::Bytes(b) = &f.值 {
            if let Ok(包) = 线消息::解码(b) {
                if let Some(d) = 解消息包(&包) {
                    if let Some(ev) = 包成事件(&d, 自号) {
                        事件.push(ev);
                    }
                }
            }
        }
    }
    事件
}

/// SsoGetGroupMsg 应答 → OneBot 事件列表
/// 应答：外层 #3 { 3: 群号, 4: startSeq, 5: endSeq, 6: 消息(重复) }
pub fn 历史转事件(数据: &[u8], 自号: i64) -> Vec<serde_json::Value> {
    let 根 = match 线消息::解码(数据) {
        Ok(x) => x,
        Err(_) => return vec![],
    };
    let 内 = if 根.全部字段().iter().any(|f| f.字段号 == 1) {
        根.clone()
    } else {
        根.全部字段()
            .iter()
            .find(|f| f.字段号 == 3)
            .and_then(|f| match &f.值 {
                字段值::Bytes(b) => 线消息::解码(b).ok(),
                _ => None,
            })
            .unwrap_or(根.clone())
    };
    let mut 事件 = Vec::new();
    for f in 内.全部字段() {
        if f.字段号 != 6 {
            continue;
        }
        if let 字段值::Bytes(b) = &f.值 {
            if let Ok(包) = 线消息::解码(b) {
                if let Some(d) = 解消息包(&包) {
                    if let Some(ev) = 包成事件(&d, 自号) {
                        事件.push(ev);
                    }
                }
            }
        }
    }
    事件.sort_by_key(|e| e.get("message_seq").and_then(|v| v.as_i64()).unwrap_or(0));
    事件
}

/// SsoGetRoamMsg 应答 → (事件列表, 游标)
pub fn 私聊历史转事件(数据: &[u8], 自号: i64) -> (Vec<serde_json::Value>, serde_json::Value) {
    let 根 = match 线消息::解码(数据) {
        Ok(x) => x,
        Err(_) => return (vec![], serde_json::json!({})),
    };
    let mut 结果 = 0u64;
    let mut 说明 = String::new();
    let mut 完了 = false;
    let mut 游标时 = 0u64;
    let mut 游标随 = 0u64;
    for f in 根.全部字段() {
        match (&f.值, f.字段号) {
            (字段值::Varint(v), 1) => 结果 = *v,
            (字段值::Varint(v), 4) => 完了 = *v != 0,
            (字段值::Varint(v), 5) => 游标时 = *v,
            (字段值::Varint(v), 6) => 游标随 = *v,
            (字段值::Bytes(b), 2) => 说明 = String::from_utf8_lossy(b).to_string(),
            _ => {}
        }
    }
    let mut 事件 = Vec::new();
    for f in 根.全部字段() {
        if f.字段号 != 7 {
            continue;
        }
        if let 字段值::Bytes(b) = &f.值 {
            if let Ok(包) = 线消息::解码(b) {
                if let Some(d) = 解消息包(&包) {
                    if let Some(ev) = 包成事件(&d, 自号) {
                        事件.push(ev);
                    }
                }
            }
        }
    }
    事件.sort_by_key(|e| e.get("time").and_then(|v| v.as_i64()).unwrap_or(0));
    (
        事件,
        serde_json::json!({
            "result": 结果,
            "说明": 说明,
            "is_complete": 完了,
            "下一页": {"time": 游标时, "random": 游标随},
        }),
    )
}

/// FetchGroupMembersResponse → [成员 dict]
/// member { 1: {2: uid, 4: uin}, 10: 昵称, 11: {2: 群名片}, 12: {2: 等级},
///          17: 专属头衔, 100: 入群时间, 101: 最后发言, 102: 禁言到期, 107: 权限 }
pub fn 解群成员列表(体: &[u8], _自号: i64) -> Vec<serde_json::Value> {
    let 根 = match 线消息::解码(体) {
        Ok(x) => x,
        Err(_) => return vec![],
    };
    let 表 = if 根.全部字段().iter().any(|f| f.字段号 == 2) {
        根.clone()
    } else {
        _子消息(&根, 4).unwrap_or(根.clone())
    };
    let mut 出 = Vec::new();
    for f in 表.全部字段() {
        if f.字段号 != 2 {
            continue;
        }
        if let 字段值::Bytes(b) = &f.值 {
            if let Ok(m) = 线消息::解码(b) {
                let 标 = _子消息(&m, 1).unwrap_or_else(线消息::new);
                let uin = _取无符(&标, 4);
                let uid = _取串(&标, 2).unwrap_or_default();
                let 卡 = _子消息(&m, 11);
                let 级 = _子消息(&m, 12);
                let 权 = _取无符(&m, 107);
                出.push(serde_json::json!({
                    "user_id": uin,
                    "uid": uid,
                    "nickname": _取串(&m, 10).unwrap_or_default(),
                    "card": 卡.as_ref().and_then(|c| _取串(c, 2)).unwrap_or_default(),
                    "level": 级.as_ref().map(|c| _取无符(c, 2)).unwrap_or(0).to_string(),
                    "title": _取串(&m, 17).unwrap_or_default(),
                    "join_time": _取无符(&m, 100),
                    "last_sent_time": _取无符(&m, 101),
                    "shut_up_timestamp": _取无符(&m, 102),
                    "role": match 权 { 1 => "owner", 2 => "admin", _ => "member" },
                    "sex": "unknown",
                    "age": 0,
                }));
            }
        }
    }
    出
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::message_builder::{变长, 字节段};

    #[test]
    fn 测试文本元素解析() {
        // Elem{ 1: Text{ 1: "hi" } }
        let elem = 字节段(1, &字节段(1, b"hi"));
        let p = 解一个元素(&elem).unwrap();
        assert_eq!(p["类型"], "文本");
        assert_eq!(p["文本"], "hi");
    }

    #[test]
    fn 测试commonElem图片解url() {
        // 图片明细：域名在 [2,1,2,3]、路径在 [2,1,2,1]（须 /download 开头），rkey 在 [2,2,1,11,30]
        let mut 明细 = Vec::new();
        // f2.f1 = { f2: { f3: 域名, f1: 路径 } }
        let mut f212 = Vec::new();
        f212.extend(字节段(3, b"multimedia.nt.qq.com.cn"));
        f212.extend(字节段(1, b"/download?appid=1407&fileid=x"));
        let mut f21 = Vec::new();
        f21.extend(字节段(2, &f212));
        let mut f2 = Vec::new();
        f2.extend(字节段(1, &f21));
        // f2.f2 = { f1: { f11: { f30: rkey } } }
        let mut f22111 = Vec::new();
        f22111.extend(字节段(30, b"&rkey=abc"));
        let mut f2211 = Vec::new();
        f2211.extend(字节段(11, &f22111));
        let mut f221 = Vec::new();
        f221.extend(字节段(1, &f2211));
        let mut f22 = Vec::new();
        f22.extend(字节段(1, &f221));
        明细.extend(字节段(1, &f21));
        明细.extend(字节段(2, &f22));
        // commonElem{ 1: 48, 2: 明细 }
        let mut 内 = Vec::new();
        内.extend(变长(1, 48));
        内.extend(字节段(2, &明细));
        // Elem{ 53: commonElem }
        let elem = 字节段(53, &内);
        let p = 解一个元素(&elem).unwrap();
        assert_eq!(p["类型"], "图片");
        // url 应含域名+路径+rkey（走 解图片 拼 CDN 直链）
        let url = p["url"].as_str().unwrap_or("");
        assert!(url.contains("multimedia.nt.qq.com.cn"), "url={}", url);
        assert!(url.contains("/download"), "url={}", url);
    }

    #[test]
    fn 测试commonElem图片无明细安全退占位() {
        // commonElem{ 1: 48 } 无图片明细 → 走不到 解图片 → 安全退占位（url 空，不 panic）
        let mut 内 = Vec::new();
        内.extend(变长(1, 48));
        let elem = 字节段(53, &内);
        let p = 解一个元素(&elem).unwrap();
        assert_eq!(p["类型"], "图片");
        assert_eq!(p["url"], "");
    }

    #[test]
    fn 测试消息包解析() {
        // PushMsgBody{ 1: 头{ 1: 发送者 }, 2: 元{ 1: 82, 4: msgId, 5: seq }, 3: 内容 }
        let mut 头 = Vec::new();
        头.extend(变长(1, 10001));
        let mut 元 = Vec::new();
        元.extend(变长(1, 82));
        元.extend(变长(4, 555));
        元.extend(变长(5, 666));
        let 元素 = 字节段(1, &字节段(1, b"hello"));
        let 富 = 字节段(2, &元素);
        let 体 = 字节段(1, &富);
        let mut 内容 = Vec::new();
        内容.extend(字节段(1, &体));
        let mut 包 = Vec::new();
        包.extend(字节段(1, &头));
        包.extend(字节段(2, &元));
        包.extend(字节段(3, &内容));
        let m = 线消息::解码(&包).unwrap();
        let d = 解消息包(&m).unwrap();
        let ev = 包成事件(&d, 12345).unwrap();
        assert_eq!(ev["message_type"], "group");
        assert_eq!(ev["message_id"], 555);
    }

    #[test]
    fn 测试ptt解析() {
        // Ptt{ 2: fileId, 3: uuid, 4: md5(16字节), 5: fileName, 6: fileSize, 19: duration, 29: format }
        let mut ptt = Vec::new();
        ptt.extend(变长(2, 123456789));
        ptt.extend(字节段(3, b"uuid-abc"));
        ptt.extend(字节段(4, &[0xAB, 0xCD, 0xEF, 0x01, 0x23, 0x45, 0x67, 0x89,
                                 0x0A, 0x1B, 0x2C, 0x3D, 0x4E, 0x5F, 0x60, 0x71]));
        ptt.extend(字节段(5, b"voice.silk"));
        ptt.extend(变长(6, 4096));
        ptt.extend(变长(19, 3));
        ptt.extend(变长(29, 1));
        let m = 线消息::解码(&ptt).unwrap();
        let p = 解ptt(&m).unwrap();
        assert_eq!(p["类型"], "record");
        assert_eq!(p["fileId"], 123456789);
        assert_eq!(p["fileUuid"], "uuid-abc");
        assert_eq!(p["md5"], "abcdef01234567890a1b2c3d4e5f6071");
        assert_eq!(p["fileName"], "voice.silk");
        assert_eq!(p["fileSize"], 4096);
        assert_eq!(p["duration"], 3);
        assert_eq!(p["voiceFormat"], 1);
    }

    #[test]
    fn 测试消息包含语音段() {
        // PushMsgBody{ 1: 头, 2: 元, 3: MessageBody{ 1: RichText{ 4: ptt } } }
        let mut 头 = Vec::new();
        头.extend(变长(1, 10001));
        let mut 元 = Vec::new();
        元.extend(变长(1, 82));
        元.extend(变长(4, 777));
        let mut ptt = Vec::new();
        ptt.extend(变长(2, 42));
        ptt.extend(字节段(3, b"u-1"));
        ptt.extend(字节段(4, &[0u8; 16]));
        let 富 = 字节段(4, &ptt); // RichText{ 4: ptt }
        let 体 = 字节段(1, &富); // MessageBody{ 1: RichText }
        let mut 包 = Vec::new();
        包.extend(字节段(1, &头));
        包.extend(字节段(2, &元));
        包.extend(字节段(3, &体)); // PushMsgBody{ 3: MessageBody }
        let m = 线消息::解码(&包).unwrap();
        let d = 解消息包(&m).unwrap();
        let 片段 = d.get("片段").and_then(|v| v.as_array()).cloned().unwrap_or_default();
        assert!(!片段.is_empty(), "片段是空的：{:?}", d);
        let ev = 包成事件(&d, 12345).unwrap();
        // 语音段要挂在 _段 里，供 _记消息 存进 SQLite
        let 段 = ev.get("_段").and_then(|v| v.as_array());
        assert!(段.is_some(), "ev 没有 _段，片段：{:?}", 片段);
        let 段 = 段.unwrap();
        assert_eq!(段.len(), 1, "段内容：{:?}", 段);
        assert_eq!(段[0]["类型"], "record");
        assert_eq!(段[0]["fileId"], 42);
        assert_eq!(段[0]["fileUuid"], "u-1");
        // CQ 文本里也要有语音
        let raw = ev["raw_message"].as_str().unwrap();
        assert!(raw.contains("[CQ:record,file="), "raw_message：{}", raw);
    }
}
