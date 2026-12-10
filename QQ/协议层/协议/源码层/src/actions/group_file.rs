//! 群文件域动作 —— 列表/数量/空间/下载链接/删除/改名/移动/目录管理。
//!
//! 对照 Python 接口/群文件.py + 服务/群文件/*。
//!
//! 坑（从 Python 注释里对过来的）：
//! - **删除文件 fileId 在 #5**（不是 #4，改名/移动才是 #4），且**没有 appId**
//! - 文件列表根目录必须传 "/"，不传或空串只回总数、entries 空
//! - 文件列表翻页用回包 #13，别自己 += 本页
//! - 下载链接 #6 urlType 别给 1（回 32 字节废令牌），0/2 才是 64 字节有效令牌
//! - 文件列表条目：外层 #1 类型（1=文件，2=目录），文件字段在 #3，目录字段在 #2
//! - 新建目录回包 folderInfo 在 **#4**（不是 #3）

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format as 线;
use serde_json::json;

/// 解文件列表单条（外层 #1 类型，文件 #3，目录 #2）
fn 解文件条(字节: &[u8]) -> serde_json::Value {
    let 外 = match 线::线消息::解码(字节) { Ok(m) => m, Err(_) => return json!({}) };
    let 类 = 外.取varint(1).unwrap_or(0);
    let mut 内 = 外.取bytes(3).and_then(|b| 线::线消息::解码(b).ok());
    if 内.is_none() {
        内 = 外.取bytes(2).and_then(|b| 线::线消息::解码(b).ok());
    }
    let 内 = match 内 { Some(m) => m, None => return json!({}) };
    if 类 != 1 {
        // 目录条目：字段号与文件不同
        let 名 = 内.取string(3).unwrap_or_else(|| 内.取string(2).unwrap_or_default());
        let 路径 = 内.取string(2).unwrap_or_default();
        let 人 = 内.取string(10).or_else(|| 内.取string(7)).unwrap_or_default();
        return json!({
            "type": 类, "file_id": 内.取string(1).unwrap_or_default(),
            "name": 名, "size": 0, "bus_id": 0,
            "upload_time": 内.取varint(4).unwrap_or(0),
            "expire_time": 0,
            "modify_time": 内.取varint(5).unwrap_or(0),
            "download_times": 0, "sha1": "", "md5": "",
            "uploader_name": 人, "uploader": 内.取varint(6).unwrap_or(0),
            "parent": 路径,
        });
    }
    // 文件条目
    let sha1 = 内.取bytes(10).map(|b| hex::encode(b)).unwrap_or_default();
    let md5 = 内.取bytes(12).map(|b| hex::encode(b)).unwrap_or_default();
    json!({
        "type": 类, "file_id": 内.取string(1).unwrap_or_default(),
        "name": 内.取string(2).unwrap_or_default(),
        "size": 内.取varint(3).unwrap_or(0),
        "bus_id": 内.取varint(4).unwrap_or(0),
        "upload_time": 内.取varint(6).unwrap_or(0),
        "expire_time": 内.取varint(7).unwrap_or(0),
        "modify_time": 内.取varint(8).unwrap_or(0),
        "download_times": 内.取varint(9).unwrap_or(0),
        "sha1": sha1, "md5": md5,
        "uploader_name": 内.取string(14).unwrap_or_default(),
        "uploader": 内.取varint(15).unwrap_or(0),
        "parent": 内.取string(16).unwrap_or_default(),
    })
}

/// 群文件数量 —— 0x6d8_2。请求 { 3: { 1 群号, 2 appId=7, 3 busId } }
pub fn 群文件数(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let bus_id = params.get("bus_id").and_then(|v| v.as_i64()).unwrap_or(102);
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::变长(2, 7));
        v.extend(造::变长(3, bus_id as u64));
        v
    };
    let 体 = 造::字节段(3, &内);
    let (cmd, body) = 造::构造Oidb(1752, 2, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let 根 = 线::线消息::解码(&r.正文).ok();
            let 子 = 根.and_then(|g| g.取bytes(3).map(|b| b.to_vec())).and_then(|b| 线::线消息::解码(&b).ok());
            match 子 {
                Some(s) => json!({"status": "ok", "retcode": 0, "data": {
                    "count": s.取varint(4).unwrap_or(0),
                    "limit": s.取varint(6).unwrap_or(0),
                }}),
                None => json!({"status": "failed", "retcode": 1500, "message": "回包解析失败", "data": null}),
            }
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码, "message": r.文案, "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 群文件空间 —— 0x6d8_3。请求 { 4: { 1 群号, 2 appId=7 } }
pub fn 群文件空间(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::变长(2, 7));
        v
    };
    let 体 = 造::字节段(4, &内);
    let (cmd, body) = 造::构造Oidb(1752, 3, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let 根 = 线::线消息::解码(&r.正文).ok();
            let 子 = 根.and_then(|g| g.取bytes(4).map(|b| b.to_vec())).and_then(|b| 线::线消息::解码(&b).ok());
            match 子 {
                Some(s) => json!({"status": "ok", "retcode": 0, "data": {
                    "total": s.取varint(4).unwrap_or(0),
                    "used": s.取varint(5).unwrap_or(0),
                }}),
                None => json!({"status": "failed", "retcode": 1500, "message": "回包解析失败", "data": null}),
            }
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码, "message": r.文案, "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 列群文件 —— 0x6d8_1。请求 { 2: { 1 群号, 2 appId=7, 3 folder, 5 count, 9 sortBy=1, 13 start, 17=2 } }
/// 根目录必须传 "/"。翻页用回包 #13。
pub fn 群文件列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 目录 = params.get("folder").and_then(|v| v.as_str()).unwrap_or("/");
    let 每页 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(20) as u64;
    let 起点 = params.get("start").and_then(|v| v.as_i64()).unwrap_or(0) as u64;
    let mut 文件们 = Vec::new();
    let mut 总数: u64 = 0;
    let mut 当前: u64 = 起点 as u64;
    loop {
        let 内 = {
            let mut v = Vec::new();
            v.extend(造::变长(1, 群号 as u64));
            v.extend(造::变长(2, 7));
            v.extend(造::字节段(3, 目录.as_bytes()));
            v.extend(造::变长(5, 每页 as u64));
            v.extend(造::变长(9, 1));
            v.extend(造::变长(13, 当前 as u64));
            v.extend(造::变长(17, 2));
            v
        };
        let 体 = 造::字节段(2, &内);
        let (cmd, body) = 造::构造Oidb(1752, 1, &体, 1);
        let r = match oidb::发包(端, &cmd, &body, 8.0, false) {
            Ok(r) => r,
            Err(e) => {
                if !文件们.is_empty() {
                    return json!({"status": "ok", "retcode": 0, "data": 文件们, "message": e.to_string()});
                }
                return json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null});
            }
        };
        if r.业务码 != 0 {
            if !文件们.is_empty() {
                return json!({"status": "ok", "retcode": 0, "data": 文件们, "message": r.文案});
            }
            return json!({"status": "failed", "retcode": r.业务码, "message": r.文案, "data": null});
        }
        let 根 = 线::线消息::解码(&r.正文).ok();
        let 列表 = 根.and_then(|g| g.取bytes(2).map(|b| b.to_vec())).and_then(|b| 线::线消息::解码(&b).ok());
        let 列表 = match 列表 {
            Some(l) => l,
            None => break,
        };
        // retCode
        if let Some(码) = 列表.取varint(1) {
            if 码 != 0 {
                let 文 = 列表.取string(2).unwrap_or_default();
                return json!({"status": "failed", "retcode": 码, "message": format!("retCode={} {}", 码, 文), "data": null});
            }
        }
        总数 = 列表.取varint(7).unwrap_or(总数);
        // items[] #5
        for f in &列表.字段们 {
            if f.字段号 == 5 {
                if let 线::字段值::Bytes(b) = &f.值 {
                    文件们.push(解文件条(b));
                }
            }
        }
        let is_end = 列表.取varint(4).unwrap_or(0) != 0;
        if is_end { break; }
        let 下一 = 列表.取varint(13).unwrap_or(0);
        当前 = if 下一 > 当前 { 下一 } else { 当前 + 每页 };
        // 安全阀：防止无限翻页
        if 文件们.len() > 10000 { break; }
    }
    json!({"status": "ok", "retcode": 0, "data": 文件们,
        "message": if 总数 > 0 { format!("共 {} 条", 总数) } else { String::new() }})
}

/// 群文件下载链接 —— 0x6d6_2。
/// 回包只给 dns + path_hex，拼 URL：https://{dns}/ftn_handler/{path_hex}/?fname={file_id}
/// #6 urlType 别给 1（废令牌），0/2 才是有效。
pub fn 群文件链接(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 文件id = params.get("file_id").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 文件id.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file_id", "data": null});
    }
    let bus_id = params.get("bus_id").and_then(|v| v.as_i64()).unwrap_or(102);
    let url_type = params.get("url_type").and_then(|v| v.as_i64()).unwrap_or(0);
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::变长(2, 7));
        v.extend(造::变长(3, bus_id as u64));
        v.extend(造::字节段(4, 文件id.as_bytes()));
        v.extend(造::变长(6, url_type as u64));
        v
    };
    let 体 = 造::字节段(3, &内);
    let (cmd, body) = 造::构造Oidb(1750, 2, &体, 1);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let 根 = 线::线消息::解码(&r.正文).ok();
            let 子 = 根.and_then(|g| g.取bytes(3).map(|b| b.to_vec())).and_then(|b| 线::线消息::解码(&b).ok());
            match 子 {
                Some(s) => {
                    let dns = s.取string(5).or_else(|| s.取string(4)).unwrap_or_default();
                    let path = s.取bytes(6).map(|b| hex::encode_upper(b)).unwrap_or_default();
                    if dns.is_empty() || path.is_empty() {
                        return json!({"status": "failed", "retcode": 1500, "message": "缺域名或路径", "data": null});
                    }
                    json!({"status": "ok", "retcode": 0, "data": {
                        "file_id": 文件id,
                        "url": format!("https://{}/ftn_handler/{}/?fname={}", dns, path, 文件id),
                        "dns": dns,
                    }})
                }
                None => json!({"status": "failed", "retcode": 1500, "message": "回包里没有下载信息", "data": null}),
            }
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码, "message": r.文案, "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 删群文件 —— 0x6d6_3。**fileId 在 #5**（不是 #4），**没有 appId**。
pub fn 删群文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 文件id = params.get("file_id").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 文件id.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file_id", "data": null});
    }
    let bus_id = params.get("bus_id").and_then(|v| v.as_i64()).unwrap_or(102);
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::变长(3, bus_id as u64));
        v.extend(造::字节段(5, 文件id.as_bytes())); // #5 不是 #4！
        v
    };
    let 体 = 造::字节段(4, &内);
    let (cmd, body) = 造::构造Oidb(1750, 3, &体, 1);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 群文件改名 —— 0x6d6_4。{ 5: { 1 群号, 3 busId, 4 fileId, 5 parent, 6 newName } }
pub fn 改名群文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 文件id = params.get("file_id").and_then(|v| v.as_str()).unwrap_or("");
    let 新名 = params.get("new_name").or_else(|| params.get("name")).and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 文件id.is_empty() || 新名.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file_id / new_name", "data": null});
    }
    let bus_id = params.get("bus_id").and_then(|v| v.as_i64()).unwrap_or(102);
    let 父 = params.get("parent").and_then(|v| v.as_str()).unwrap_or("/");
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::变长(3, bus_id as u64));
        v.extend(造::字节段(4, 文件id.as_bytes()));
        v.extend(造::字节段(5, 父.as_bytes()));
        v.extend(造::字节段(6, 新名.as_bytes()));
        v
    };
    let 体 = 造::字节段(5, &内);
    let (cmd, body) = 造::构造Oidb(1750, 4, &体, 1);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 移动群文件 —— 0x6d6_5。**唯一带 appId 的写操作**。
/// { 6: { 1 群号, 2 appId=7, 3 busId, 4 fileId, 5 parent, 6 target } }
pub fn 移动群文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 文件id = params.get("file_id").and_then(|v| v.as_str()).unwrap_or("");
    let 目标 = params.get("target").or_else(|| params.get("folder")).and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 文件id.is_empty() || 目标.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file_id / target", "data": null});
    }
    let bus_id = params.get("bus_id").and_then(|v| v.as_i64()).unwrap_or(102);
    let 父 = params.get("parent").and_then(|v| v.as_str()).unwrap_or("/");
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::变长(2, 7));
        v.extend(造::变长(3, bus_id as u64));
        v.extend(造::字节段(4, 文件id.as_bytes()));
        v.extend(造::字节段(5, 父.as_bytes()));
        v.extend(造::字节段(6, 目标.as_bytes()));
        v
    };
    let 体 = 造::字节段(6, &内);
    let (cmd, body) = 造::构造Oidb(1750, 5, &体, 1);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 新建群文件目录 —— 0x6d7_0。{ 1: { 1 群号, 3 parent, 4 name } }（无 appId）
pub fn 建群目录(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 名字 = params.get("name").or_else(|| params.get("folder_name")).and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 名字.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / name", "data": null});
    }
    let 父 = params.get("parent").and_then(|v| v.as_str()).unwrap_or("/");
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(3, 父.as_bytes()));
        v.extend(造::字节段(4, 名字.as_bytes()));
        v
    };
    let 体 = 造::字节段(1, &内);
    let (cmd, body) = 造::构造Oidb(1751, 0, &体, 1);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 删除群文件目录 —— 0x6d7_1。{ 2: { 1 群号, 3 folderId } }
pub fn 删群目录(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 目录id = params.get("folder_id").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 目录id.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / folder_id", "data": null});
    }
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(3, 目录id.as_bytes()));
        v
    };
    let 体 = 造::字节段(2, &内);
    let (cmd, body) = 造::构造Oidb(1751, 1, &体, 1);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}

/// 群文件目录改名 —— 0x6d7_2。{ 3: { 1 群号, 3 folderId, 4 newFolderName } }
pub fn 目录改名(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 目录id = params.get("folder_id").and_then(|v| v.as_str()).unwrap_or("");
    let 新名 = params.get("new_name").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 目录id.is_empty() || 新名.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / folder_id / new_name", "data": null});
    }
    let 内 = {
        let mut v = Vec::new();
        v.extend(造::变长(1, 群号 as u64));
        v.extend(造::字节段(3, 目录id.as_bytes()));
        v.extend(造::字节段(4, 新名.as_bytes()));
        v
    };
    let 体 = 造::字节段(3, &内);
    let (cmd, body) = 造::构造Oidb(1751, 2, &体, 1);
    oidb::发包解析(端, &cmd, &body, 8.0, false)
}
