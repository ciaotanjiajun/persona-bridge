//! 媒体域 —— 图片申请上传 / 私聊文件直链 / 图片 OCR
//!
//! 对照 Python 接口/媒体.py。这里只搬**纯 OIDB** 那几个（不用 highway 传字节）：
//! - 图片申请上传：群 0x11c4_100 / 私聊 0x11c5_100（tryFastUploadCompleted=1 问秒传）
//! - 私聊文件直链：0xe37_1200（拿 fileUuid+hash 换下载 URL）
//! - 图片 OCR：0xe07_0（服务端自己去拉图做识别）
//!
//! highway 传字节（试传一帧/传字节/q_highway_*）依赖 TCP 帧协议 + 上传主机选路，
//! 量大且要真机验证，暂留骨架待联调补全。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format::线消息;
use serde_json::json;

/// 图片格式号：1000 png / 1001 jpg / 1002 gif / 1003 bmp
fn _pic_format(后缀: &str) -> u64 {
    match 后缀.to_lowercase().as_str() {
        "png" => 1000,
        "jpg" | "jpeg" => 1001,
        "gif" => 1002,
        "bmp" => 1003,
        _ => 1000,
    }
}

/// 量图片宽高（png/gif 头部直读，其余交 external；认不出回 0）
fn _量尺寸(数据: &[u8]) -> (u64, u64) {
    if 数据.len() > 24 && 数据[..8] == [0x89, b'P', b'N', b'G', b'\r', b'\n', 0x1a, b'\n'] {
        let 宽 = u32::from_be_bytes([数据[16], 数据[17], 数据[18], 数据[19]]) as u64;
        let 高 = u32::from_be_bytes([数据[20], 数据[21], 数据[22], 数据[23]]) as u64;
        return (宽, 高);
    }
    if 数据.len() > 10 && (数据[..6] == *b"GIF87a" || 数据[..6] == *b"GIF89a") {
        let 宽 = u16::from_le_bytes([数据[6], 数据[7]]) as u64;
        let 高 = u16::from_le_bytes([数据[8], 数据[9]]) as u64;
        return (宽, 高);
    }
    (0, 0)
}

/// 看图：读文件算 md5/sha1/宽高/格式
pub(crate) fn 看图(路径: &str) -> Result<serde_json::Value, String> {
    use md5::Digest as _;
    let 数据 = std::fs::read(路径).map_err(|e| e.to_string())?;
    let (宽, 高) = _量尺寸(&数据);
    let md5 = {
        let mut h = md5::Md5::new();
        h.update(&数据);
        h.finalize().to_vec()
    };
    let sha1 = {
        let mut h = sha1::Sha1::new();
        h.update(&数据);
        h.finalize().to_vec()
    };
    let 后缀 = std::path::Path::new(路径)
        .extension()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();
    Ok(json!({
        "path": std::fs::canonicalize(路径).map(|p| p.to_string_lossy().to_string()).unwrap_or_else(|_| 路径.to_string()),
        "size": 数据.len(),
        "md5": md5,
        "sha1": sha1,
        "name": std::path::Path::new(路径).file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default(),
        "width": 宽,
        "height": 高,
        "pic_format": _pic_format(&后缀),
    }))
}

/// NTV2ExtBizInfo：1 pic · 2 video · 3 ptt（申请上传用）
fn _附加业务信息(群号: i64, 语音: bool) -> Vec<u8> {
    if 语音 {
        let mut 语音块 = 造::字节段(11, &[0x08, 0x00, 0x38, 0x00]);
        if 群号 != 0 {
            语音块.extend(造::字节段(13, &[0x9a, 0x01, 0x07, 0xaa, 0x03, 0x04, 0x08, 0x08, 0x12, 0x00]));
        }
        let mut 图 = Vec::new();
        图.extend(造::字节段(2, "语音".as_bytes()));
        let mut 视频 = Vec::new();
        视频.extend(造::字节段(1, b""));
        let mut 出 = Vec::new();
        出.extend(造::字节段(1, &图));
        出.extend(造::字节段(2, &视频));
        出.extend(造::字节段(3, &语音块));
        return 出;
    }
    let 摘要 = "图片".as_bytes();
    let mut 图 = Vec::new();
    图.extend(造::变长(1, 0));
    图.extend(造::字节段(2, 摘要));
    let mut 扩展 = Vec::new();
    扩展.extend(造::变长(1, 0));
    扩展.extend(造::字节段(9, 摘要));
    if 群号 != 0 {
        图.extend(造::字节段(12, &扩展));
    } else {
        图.extend(造::字节段(11, b""));
    }
    let mut 视频 = Vec::new();
    视频.extend(造::字节段(1, b""));
    let mut 语音 = Vec::new();
    语音.extend(造::字节段(1, b""));
    语音.extend(造::字节段(2, b""));
    语音.extend(造::字节段(3, b""));
    let mut 出 = Vec::new();
    出.extend(造::字节段(1, &图));
    出.extend(造::字节段(2, &视频));
    出.extend(造::字节段(3, &语音));
    出
}

/// NTV2UploadRichMediaReq 正文
fn 构造请求(
    信息: &serde_json::Value,
    群号: i64,
    对方uid: &str,
    秒传: bool,
    语音: bool,
) -> Vec<u8> {
    let size = 信息.get("size").and_then(|v| v.as_i64()).unwrap_or(0);
    let md5: Vec<u8> = 信息.get("md5").and_then(|v| v.as_array()).map(|a| {
        a.iter().filter_map(|x| x.as_u64()).map(|x| x as u8).collect()
    }).unwrap_or_default();
    let sha1: Vec<u8> = 信息.get("sha1").and_then(|v| v.as_array()).map(|a| {
        a.iter().filter_map(|x| x.as_u64()).map(|x| x as u8).collect()
    }).unwrap_or_default();
    let name = 信息.get("name").and_then(|v| v.as_str()).unwrap_or("");
    let pic_format = 信息.get("pic_format").and_then(|v| v.as_i64()).unwrap_or(0);
    let width = 信息.get("width").and_then(|v| v.as_i64()).unwrap_or(0);
    let height = 信息.get("height").and_then(|v| v.as_i64()).unwrap_or(0);
    let 时长 = 信息.get("时长").and_then(|v| v.as_i64()).unwrap_or(0);

    let mut 文件类型 = Vec::new();
    文件类型.extend(造::变长(1, if 语音 { 3 } else { 1 }));
    文件类型.extend(造::变长(2, if 语音 { 0 } else { pic_format as u64 }));
    文件类型.extend(造::变长(3, 0));
    文件类型.extend(造::变长(4, if 语音 { 1 } else { 0 }));

    // md5/sha1 必须是**小写 hex 字符串**（UTF-8 校验），传原始字节会被顶回
    let mut 文件信息 = Vec::new();
    文件信息.extend(造::变长(1, size as u64));
    文件信息.extend(造::字节段(2, hex::encode(&md5).as_bytes()));
    文件信息.extend(造::字节段(3, hex::encode(&sha1).as_bytes()));
    文件信息.extend(造::字节段(4, name.as_bytes()));
    文件信息.extend(造::字节段(5, &文件类型));
    文件信息.extend(造::变长(6, if 语音 { 0 } else { width as u64 }));
    文件信息.extend(造::变长(7, if 语音 { 0 } else { height as u64 }));
    文件信息.extend(造::变长(8, if 语音 { 时长 as u64 } else { 0 }));
    文件信息.extend(造::变长(9, if 语音 { 0 } else { 1 }));

    let mut 上传项 = Vec::new();
    上传项.extend(造::字节段(1, &文件信息));
    上传项.extend(造::变长(2, 0));

    let mut 场景 = Vec::new();
    场景.extend(造::变长(101, 2));
    场景.extend(造::变长(102, if 语音 { 3 } else { 1 }));
    场景.extend(造::变长(200, if 群号 != 0 { 2 } else { 1 }));
    if 群号 != 0 {
        let mut g = Vec::new();
        g.extend(造::变长(1, 群号 as u64));
        场景.extend(造::字节段(202, &g));
    } else {
        let mut c = Vec::new();
        c.extend(造::变长(1, 2));
        c.extend(造::字节段(2, 对方uid.as_bytes()));
        场景.extend(造::字节段(201, &c));
    }

    let mut common = Vec::new();
    common.extend(造::变长(1, 1));
    common.extend(造::变长(2, 100)); // common.command = 100（写成 1 服务端回 170019002）
    let mut 头 = Vec::new();
    头.extend(造::字节段(1, &common));
    头.extend(造::字节段(2, &场景));
    let mut agent = Vec::new();
    agent.extend(造::变长(1, 2));
    头.extend(造::字节段(3, &agent));

    // clientRandomId 是**一个 varint 数字**（不是 16 字节串）
    let 客户端随机: u64 = {
        use std::time::{SystemTime, UNIX_EPOCH};
        let n = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.subsec_nanos() as u64).unwrap_or(1);
        (n.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407)) & 0x7FFF_FFFF_FFFF_FFFF
    };

    let mut 上传 = Vec::new();
    上传.extend(造::字节段(1, &上传项));
    上传.extend(造::变长(2, if 秒传 { 1 } else { 0 })); // tryFastUploadCompleted
    上传.extend(造::变长(3, 0));
    上传.extend(造::变长(4, 客户端随机));
    上传.extend(造::变长(5, if 群号 != 0 { 2 } else { 1 }));
    上传.extend(造::字节段(6, &_附加业务信息(群号, 语音)));
    上传.extend(造::变长(7, 0));
    上传.extend(造::变长(8, 0));

    let mut 出 = Vec::new();
    出.extend(造::字节段(1, &头));
    出.extend(造::字节段(2, &上传));
    出
}

/// 解析上传回包：秒传命中没有、uKey、上传主机、图片元素
fn 解析上传回包(正文: &[u8]) -> serde_json::Value {
    let 树 = 线消息::解码(正文).ok();
    let 取数 = |号: u32| -> u64 {
        树.as_ref().and_then(|t| t.取varint(号)).unwrap_or(0)
    };
    let mut 秒传命中 = false;
    if let Some(t) = &树 {
        // upload#2 tryFastUploadCompleted 回执、#8 图片元素
        if t.取varint(2).unwrap_or(0) != 0 || t.取bytes(8).is_some() {
            秒传命中 = t.取bytes(8).is_some();
        }
    }
    let mut 上传主机 = Vec::new();
    if let Some(t) = &树 {
        for f in t.全部字段() {
            if f.字段号 == 3 {
                if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                    if let Ok(h) = 线消息::解码(b) {
                        let 址 = h.取bytes(1).map(|x| x.to_vec()).unwrap_or_default();
                        let 口 = h.取varint(2).unwrap_or(0);
                        上传主机.push(json!({"原始": hex::encode(&址), "port": 口}));
                    }
                }
            }
        }
    }
    json!({
        "秒传命中": 秒传命中,
        "uKey": 树.as_ref().and_then(|t| t.取bytes(6)).map(|x| hex::encode(x)).unwrap_or_default(),
        "上传主机": 上传主机,
        "回包字节": 正文.len(),
        "字段2": 取数(2),
    })
}

/// 图片申请上传 q_raw_image_apply —— 群 0x11c4_100 / 私聊 0x11c5_100
pub fn 图片申请上传(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 路 = params.get("path").and_then(|v| v.as_str()).unwrap_or("");
    if 路.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 path", "data": null});
    }
    let 信息 = match 看图(路) {
        Ok(x) => x,
        Err(e) => return json!({"status": "failed", "retcode": 1404, "message": format!("读图失败：{}", e), "data": null}),
    };
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 对方 = params.get("user_uid").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 && 对方.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id 或 user_uid", "data": null});
    }
    let 秒传 = params.get("秒传").and_then(|v| v.as_bool()).unwrap_or(true);
    let body = 构造请求(&信息, 群号, 对方, 秒传, false);
    let 命令号: u64 = if 群号 != 0 { 0x11c4 } else { 0x11c5 };
    let (cmd, 外壳) = 造::构造Oidb(命令号, 100, &body, 1); // 保留位=1（uinForm）
    match oidb::发包(端, &cmd, &外壳, 10.0, false) {
        Ok(r) => {
            let 解析 = 解析上传回包(&r.正文);
            json!({"status": if r.业务码 == 0 { "ok" } else { "failed" },
                "retcode": r.业务码,
                "data": {"业务码": r.业务码, "解析": 解析, "回包字节": r.正文.len()}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("没等到应答：{}", e), "data": null}),
    }
}

/// 私聊文件直链 get_private_file_url / oidb_get_private_file_url —— 0xe37_1200
pub fn 私聊文件直链(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 文件id = params.get("file_id").or_else(|| params.get("file")).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    let 哈希 = params.get("file_hash").or_else(|| params.get("hash")).and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if 文件id.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 file_id（私聊文件消息里的 fileUuid）", "data": null});
    }
    let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    let 自己 = 端.编解码.lock().取uid(自号).unwrap_or_default();
    if 自己.is_empty() {
        return json!({"status": "failed", "retcode": 1404, "message": "还不知道自己的 uid", "data": null});
    }
    let mut 内 = Vec::new();
    内.extend(造::字节段(10, 自己.as_bytes()));
    内.extend(造::字节段(20, 文件id.as_bytes()));
    内.extend(造::变长(30, 2));
    if !哈希.is_empty() {
        内.extend(造::字节段(60, 哈希.as_bytes()));
    }
    内.extend(造::变长(601, 0));
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 1200));
    体.extend(造::变长(2, 1));
    体.extend(造::字节段(14, &内));
    体.extend(造::变长(101, 3));
    体.extend(造::变长(102, 103));
    体.extend(造::变长(200, 1));
    体.extend(造::字节段(99999, &[0x00, 0x00, 0x00, 0x00])); // 魔数
    let (cmd, body) = 造::构造Oidb(3639, 1200, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            // 回包 #14 → #30 → {20 server, 40 port, 50 path}
            let mut 服务端 = String::new();
            let mut 端口 = 0u64;
            let mut 路径 = String::new();
            if let Ok(外层) = 线消息::解码(&r.正文) {
                for f in 外层.全部字段() {
                    if f.字段号 == 14 {
                        if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                            if let Ok(里) = 线消息::解码(b) {
                                for g in 里.全部字段() {
                                    if g.字段号 == 30 {
                                        if let crate::wire_format::字段值::Bytes(bb) = &g.值 {
                                            if let Ok(结果) = 线消息::解码(bb) {
                                                服务端 = 结果.取string(20).unwrap_or("").to_string();
                                                端口 = 结果.取varint(40).unwrap_or(0);
                                                路径 = 结果.取string(50).unwrap_or("").to_string();
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            if 服务端.is_empty() || 端口 == 0 || 路径.is_empty() {
                return json!({"status": "failed", "retcode": 1500,
                    "message": "回包缺 server/port/url", "data": null});
            }
            json!({"status": "ok", "retcode": 0,
                "data": {"url": format!("http://{}:{}{}&isthumb=0", 服务端, 端口, 路径)}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("私聊直链被拒（业务码={}）", r.业务码), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500,
            "message": format!("0xe37_1200 无应答：{}", e), "data": null}),
    }
}

/// 图片 OCR oidb_image_ocr —— 0xe07_0（服务端自己拉图识别）
pub fn 图片OCR(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 址 = params.get("url").or_else(|| params.get("image_url")).or_else(|| params.get("file"))
        .and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if !址.starts_with("http") {
        return json!({"status": "failed", "retcode": 1400,
            "message": "缺 url（要服务端能下载的图片直链，http(s):// 开头）", "data": null});
    }
    let mut 内 = Vec::new();
    内.extend(造::字节段(1, 址.as_bytes()));
    内.extend(造::字节段(10, b""));
    内.extend(造::字节段(11, b""));
    内.extend(造::字节段(12, b""));
    内.extend(造::字节段(13, b""));
    内.extend(造::字节段(14, b""));
    内.extend(造::变长(15, 0));
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 1));
    体.extend(造::变长(2, 0));
    体.extend(造::变长(3, 1));
    体.extend(造::字节段(10, &内));
    let (cmd, body) = 造::构造Oidb(3591, 0, &体, 0);
    match oidb::发包(端, &cmd, &body, 20.0, false) {
        Ok(r) if r.业务码 == 0 => {
            // 正文 #1 retCode / #2 errMsg / #10 ocrRspBody{1 texts[]{...}, 2 语言}
            let mut 业务码 = 0u64;
            let mut 说明 = String::new();
            let mut 正文2 = Vec::new();
            if let Ok(外层) = 线消息::解码(&r.正文) {
                for f in 外层.全部字段() {
                    match (&f.值, f.字段号) {
                        (crate::wire_format::字段值::Varint(v), 1) => 业务码 = *v,
                        (crate::wire_format::字段值::Bytes(b), 2) => 说明 = String::from_utf8_lossy(b).to_string(),
                        (crate::wire_format::字段值::Bytes(b), 10) => 正文2 = b.clone(),
                        _ => {}
                    }
                }
            }
            if 业务码 != 0 {
                return json!({"status": "failed", "retcode": 业务码,
                    "message": format!("OCR 被拒：{}", 说明), "data": null});
            }
            let mut 条们 = Vec::new();
            let mut 语言 = String::new();
            if let Ok(结果) = 线消息::解码(&正文2) {
                for f in 结果.全部字段() {
                    if f.字段号 == 2 {
                        if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                            语言 = String::from_utf8_lossy(b).to_string();
                        }
                    }
                    if f.字段号 == 1 {
                        if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                            if let Ok(条) = 线消息::解码(b) {
                                let 文本 = 条.取string(1).unwrap_or("").to_string();
                                let 置信 = 条.取varint(2).unwrap_or(0);
                                let mut 点们 = Vec::new();
                                for g in 条.全部字段() {
                                    if g.字段号 == 3 {
                                        if let crate::wire_format::字段值::Bytes(bb) = &g.值 {
                                            if let Ok(多) = 线消息::解码(bb) {
                                                for h in 多.全部字段() {
                                                    if h.字段号 == 1 {
                                                        if let crate::wire_format::字段值::Bytes(bbb) = &h.值 {
                                                            if let Ok(点) = 线消息::解码(bbb) {
                                                                点们.push(json!({
                                                                    "x": 点.取varint(1).unwrap_or(0),
                                                                    "y": 点.取varint(2).unwrap_or(0),
                                                                }));
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                条们.push(json!({"text": 文本, "confidence": 置信, "coordinates": 点们}));
                            }
                        }
                    }
                }
            }
            let 全文 = 条们.iter().filter_map(|x| x.get("text").and_then(|v| v.as_str()))
                .filter(|s| !s.is_empty()).collect::<Vec<_>>().join("\n");
            json!({"status": "ok", "retcode": 0,
                "data": {"texts": 条们, "language": 语言, "全文": 全文}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("OCR 被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500,
            "message": format!("0xe07_0 无应答（OCR 是大请求）：{}", e), "data": null}),
    }
}

// ================================ highway 真实现 ================================
// 照 Python 服务/规格/媒体上传.py 逐字段搬（协议是实测对出来的，字段号别乱动）。
// highway = HTTP POST 0x6FF0087 一帧（帧 = b"(" + u32头长 + u32体长 + 头 + 体 + b")"）。

const 高速命令名: &str = "HttpConn.0x6ff_501";
const 高速App号: u64 = 1600001604;

/// 上传主机 ip 是**小端** uint32（大端点出来是不通的地址）。
fn 小端点分(值: u64) -> String {
    let v = 值 as u32;
    format!("{}.{}.{}.{}", v & 255, (v >> 8) & 255, (v >> 16) & 255, (v >> 24) & 255)
}

/// HttpConn.0x6ff_501 的请求体（外层 #1281）。
fn 组会话请求() -> Vec<u8> {
    let mut 连 = Vec::new();
    连.extend(造::变长(3, 16));
    连.extend(造::变长(4, 1));
    连.extend(造::变长(6, 3));
    for x in [1u64, 5, 10, 21] {
        连.extend(造::变长(7, x));
    }
    连.extend(造::变长(9, 2));
    连.extend(造::变长(10, 9));
    连.extend(造::变长(11, 8));
    连.extend(造::字节段(15, b"1.0.1"));
    造::字节段(1281, &连)
}

/// 高速会话 q_highway_session —— 问一次 HttpConn.0x6ff_501，拿 sigSession + 上传服务器。
pub fn 高速会话(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    let 外壳 = 组会话请求();
    match oidb::发包(端, 高速命令名, &外壳, 10.0, true) {
        Ok(r) => {
            let 内 = match 线消息::解码(&r.正文).ok().and_then(|m| m.取bytes(1281).map(|b| b.to_vec())) {
                Some(b) => match 线消息::解码(&b) { Ok(m) => m, Err(_) => {
                    return json!({"status": "failed", "retcode": 1500, "message": "高速会话回包解不开", "data": null}) } },
                None => return json!({"status": "failed", "retcode": 1500, "message": "高速会话没给 #1281", "data": null}),
            };
            let sig = 内.取bytes(1).map(|b| b.to_vec()).unwrap_or_default();
            if sig.is_empty() {
                return json!({"status": "failed", "retcode": 1500, "message": "高速会话没给 sigSession", "data": null});
            }
            let mut 服务器 = Vec::new();
            for f in 内.全部字段() {
                if f.字段号 != 3 { continue; }
                let 种 = match &f.值 { crate::wire_format::字段值::Bytes(b) => match 线消息::解码(b) { Ok(m) => m, Err(_) => continue }, _ => continue };
                if 种.取varint(1).unwrap_or(0) != 1 { continue; }  // 只认 PicUp（serviceType=1）
                for g in 种.全部字段() {
                    if g.字段号 != 2 { continue; }
                    let 址 = match &g.值 { crate::wire_format::字段值::Bytes(b) => match 线消息::解码(b) { Ok(m) => m, Err(_) => continue }, _ => continue };
                    // ServerAddr：ip 在 #2（fixed32），#1 是开关。拿 #1 当 ip 会得 1.0.0.0。
                    let ip = match 址.取字段(2).map(|f| f.值.clone()) {
                        Some(crate::wire_format::字段值::Fixed32(v)) => 小端点分(v as u64),
                        Some(crate::wire_format::字段值::Varint(v)) => 小端点分(v),
                        _ => continue,
                    };
                    let 口 = 址.取varint(3).unwrap_or(0);
                    if 口 > 0 && 口 <= 65535 {
                        服务器.push(json!({"ip": ip, "port": 口}));
                    }
                }
            }
            if 服务器.is_empty() {
                return json!({"status": "failed", "retcode": 1500, "message": "高速会话没给服务器", "data": null});
            }
            json!({"status": "ok", "retcode": 0, "data": {
                "sigSession": sig, "sessionKey": 内.取bytes(2).map(|b| b.to_vec()).unwrap_or_default(),
                "servers": 服务器}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("{}", e), "data": null}),
    }
}

/// ReqDataHighwayHead（嵌套）—— 头像/群头像共用，cmdId 90=头像 / 3000=群头像。
/// #1 msgBaseHead · #2 msgSegHead · #3 bytesReqExtendInfo · #5 msgLoginSigHead
pub(crate) fn 组头(uin: i64, 命令号: u64, 总长: u64, 偏移: u64, 块长: u64, 块md5: &[u8], 文件md5: &[u8], sig: &[u8], 扩展: &[u8], 序号: u64) -> Vec<u8> {
    let mut 基 = Vec::new();
    基.extend(造::变长(1, 1));                       // version
    基.extend(造::字节段(2, uin.to_string().as_bytes())); // uin（字符串）
    基.extend(造::字节段(3, b"PicUp.DataUp"));       // command
    if 序号 != 0 { 基.extend(造::变长(4, 序号)); }    // seq
    基.extend(造::变长(5, 0));                       // retryTimes
    基.extend(造::变长(6, 高速App号));               // appId
    基.extend(造::变长(7, 16));                      // dataFlag
    基.extend(造::变长(8, 命令号));                  // commandId
    let mut 段 = Vec::new();
    段.extend(造::变长(1, 0));                       // serviceId
    段.extend(造::含零变长(2, 总长));                // filesize
    段.extend(造::含零变长(3, 偏移));                // dataOffset
    段.extend(造::变长(4, 块长));
    段.extend(造::变长(5, 0));                       // retCode
    段.extend(造::字节段(6, sig));                   // serviceTicket = sigSession
    段.extend(造::变长(7, 0));                       // flag
    段.extend(造::字节段(8, 块md5));                 // 这块的 md5
    段.extend(造::字节段(9, 文件md5));               // 整个文件 md5
    段.extend(造::变长(10, 0));                      // cacheAddr
    段.extend(造::变长(13, 0));                      // cachePort
    let 登录 = { let mut l = Vec::new(); l.extend(造::变长(1, 8)); l.extend(造::变长(3, 高速App号)); l };
    let mut 出 = Vec::new();
    出.extend(造::字节段(1, &基));
    出.extend(造::字节段(2, &段));
    出.extend(造::字节段(3, 扩展));
    出.extend(造::字节段(5, &登录));
    出
}

/// 帧 = b"(" + u32头长 + u32体长 + 头 + 体 + b")"
pub(crate) fn 打包帧(头: &[u8], 体: &[u8]) -> Vec<u8> {
    let mut 出 = Vec::new();
    出.push(b'(');
    出.extend_from_slice(&(头.len() as u32).to_be_bytes());
    出.extend_from_slice(&(体.len() as u32).to_be_bytes());
    出.extend_from_slice(头);
    出.extend_from_slice(体);
    出.push(b')');
    出
}

/// HTTP POST 一帧到上传主机，回响应体段（含帧）。一次一连接。
pub(crate) fn 发一帧(ip: &str, 口: u64, uin: i64, 帧: &[u8], 超时秒: u64) -> Result<Vec<u8>, String> {
    use std::io::{Read, Write};
    let 址 = format!("{}:{}", ip, 口);
    let mut 套 = std::net::TcpStream::connect(&址).map_err(|e| format!("连上传主机失败 {}: {}", 址, e))?;
    let _ = 套.set_read_timeout(Some(std::time::Duration::from_secs(超时秒)));
    let _ = 套.set_write_timeout(Some(std::time::Duration::from_secs(超时秒)));
    let 头文 = format!("POST /cgi-bin/httpconn?htcmd=0x6FF0087&uin={} HTTP/1.1\r\nHost: {}\r\nConnection: keep-alive\r\nAccept-Encoding: identity\r\nUser-Agent: Mozilla/5.0 (compatible; MSIE 10.0; Windows NT 6.2)\r\nContent-Type: application/octet-stream\r\nContent-Length: {}\r\n\r\n", uin, ip, 帧.len());
    套.write_all(头文.as_bytes()).map_err(|e| format!("写头失败: {}", e))?;
    套.write_all(帧).map_err(|e| format!("写帧失败: {}", e))?;
    // 读到 \r\n\r\n 再按 content-length 读满 body
    let mut 收 = Vec::new();
    let mut 临时 = [0u8; 65536];
    loop {
        let n = 套.read(&mut 临时).map_err(|e| format!("读失败: {}", e))?;
        if n == 0 { break; }
        收.extend_from_slice(&临时[..n]);
        if let Some(pos) = 收.windows(4).position(|w| w == b"\r\n\r\n") { if 收.len() > pos + 4 { break; } }
    }
    let pos = 收.windows(4).position(|w| w == b"\r\n\r\n").ok_or("highway 回包没有 \\r\\n\\r\\n")?;
    let 头段 = &收[..pos];
    let mut 体段 = 收[pos + 4..].to_vec();
    let 头文 = String::from_utf8_lossy(头段);
    let mut 长短 = 0usize;
    for 行 in 头文.lines() {
        if let Some(rest) = 行.to_lowercase().strip_prefix("content-length:") {
            长短 = rest.trim().parse().unwrap_or(0);
        }
    }
    while 体段.len() < 长短 {
        let n = 套.read(&mut 临时).map_err(|e| format!("读体失败: {}", e))?;
        if n == 0 { break; }
        体段.extend_from_slice(&临时[..n]);
    }
    Ok(体段)
}

/// b"(" + u32头长 + u32体长 + 头 + 体 + b")" → (头, 体)
pub(crate) fn 解帧(数据: &[u8]) -> Option<(Vec<u8>, Vec<u8>)> {
    if 数据.len() < 10 || 数据[0] != b'(' { return None; }
    let 头长 = u32::from_be_bytes([数据[1], 数据[2], 数据[3], 数据[4]]) as usize;
    let 体长 = u32::from_be_bytes([数据[5], 数据[6], 数据[7], 数据[8]]) as usize;
    if 数据.len() < 9 + 头长 + 体长 { return None; }
    Some((数据[9..9 + 头长].to_vec(), 数据[9 + 头长..9 + 头长 + 体长].to_vec()))
}

/// 试传一帧 q_highway_try —— params: file（图片路径）。cmdId=90（头像）。
pub fn 试传一帧(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 路 = params.get("file").and_then(|v| v.as_str()).unwrap_or("");
    let 数据 = match std::fs::read(路) { Ok(d) => d, Err(e) => return json!({"status": "failed", "retcode": 1400, "message": format!("读图失败: {}", e), "data": null}) };
    let cmd_id = params.get("cmdId").and_then(|v| v.as_u64()).unwrap_or(90);
    // 1. 取会话
    let 会话 = 高速会话(端, params);
    if 会话.get("status").and_then(|v| v.as_str()) != Some("ok") { return 会话; }
    let d = &会话["data"];
    let sig = d["sigSession"].as_array().map(|a| a.iter().filter_map(|v| v.as_u64()).map(|v| v as u8).collect::<Vec<_>>()).unwrap_or_default();
    let 服务器 = match d["servers"].as_array() { Some(s) if !s.is_empty() => s.clone(), _ => return json!({"status": "failed", "retcode": 1500, "message": "没服务器", "data": null}) };
    let uin = 端.取自己账号().parse::<i64>().unwrap_or(0);
    // 2. 组头 + 打包帧
    let 文件md5 = 算md5(&数据);
    let 头 = 组头(uin, cmd_id, 数据.len() as u64, 0, 数据.len() as u64, &文件md5, &文件md5, &sig, b"", 0);
    let 帧 = 打包帧(&头, &数据);
    // 3. 发一帧
    let ip = 服务器[0]["ip"].as_str().unwrap_or("");
    let 口 = 服务器[0]["port"].as_u64().unwrap_or(0);
    let 体段 = match 发一帧(ip, 口, uin, &帧, 15) { Ok(b) => b, Err(e) => return json!({"status": "failed", "retcode": 1500, "message": e, "data": null}) };
    let (回head, _) = match 解帧(&体段) { Some(x) => x, None => return json!({"status": "failed", "retcode": 1500, "message": "highway 回包不是帧", "data": null}) };
    let 根 = match 线消息::解码(&回head) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "highway 回头解不开", "data": null}) };
    let 错误码 = 根.取varint(3).unwrap_or(0);   // RespDataHighwayHead.errorCode
    let 段码 = 根.取bytes(2).and_then(|b| 线消息::解码(b).ok()).map(|m| m.取varint(5).unwrap_or(0)).unwrap_or(0);
    if 错误码 != 0 || 段码 != 0 {
        return json!({"status": "failed", "retcode": 1500, "message": format!("highway 拒了 errorCode={} segRetCode={}", 错误码, 段码), "data": null});
    }
    json!({"status": "ok", "retcode": 0, "data": {"ok": true, "cmdId": cmd_id}})
}

/// md5（16 字节原始）—— highway 要的是 digest 不是 hex。用 md-5 crate。
pub(crate) fn 算md5(数据: &[u8]) -> Vec<u8> {
    use md5::{Digest, Md5};
    let mut h = Md5::new();
    h.update(数据);
    h.finalize().to_vec()
}
