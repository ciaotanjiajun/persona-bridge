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

// ================================ 群文件延伸：分享链接 / 标签 / 待办 / 发布 / 转存 ================================

/// 群分享链接 —— 0x9060_3。回 {结构, 字节数}。
pub fn 群分享链接(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let (cmd, body) = 造::构造群分享链接(群号);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return json!({"status": "failed", "retcode": r.业务码, "message": format!("群分享链接被拒：{}", r.文案), "data": null});
            }
            let 结构 = crate::actions::query::转字典(&r.正文, 0);
            json!({"status": "ok", "retcode": 0, "data": {"结构": 结构, "字节数": r.正文.len()}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 群标签 —— 0x967c_0 { 1: group_class }。回 {结构, 字节数}。
pub fn 群标签(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群类型 = params.get("group_class").and_then(|v| v.as_u64()).unwrap_or(0);
    let (cmd, body) = 造::构造群标签(群类型);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return json!({"status": "failed", "retcode": r.业务码, "message": format!("群标签被拒：{}", r.文案), "data": null});
            }
            let 结构 = crate::actions::query::转字典(&r.正文, 0);
            json!({"status": "ok", "retcode": 0, "data": {"结构": 结构, "字节数": r.正文.len()}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 群待办 —— 0x9474_0。回 {结构, 字节数}。
pub fn 群待办(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let (cmd, body) = 造::构造群待办(群号);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return json!({"status": "failed", "retcode": r.业务码, "message": format!("群待办被拒：{}", r.文案), "data": null});
            }
            let 结构 = crate::actions::query::转字典(&r.正文, 0);
            json!({"status": "ok", "retcode": 0, "data": {"结构": 结构, "字节数": r.正文.len()}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 发布群文件（把已上传文件发成群里文件气泡）—— 0x6d9_4。参数：group_id · file_id · bus_id（默认 102）。
pub fn 发布群文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 文件id = params.get("file_id").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 文件id.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file_id", "data": null});
    }
    let bus_id = params.get("bus_id").or_else(|| params.get("busi_type")).and_then(|v| v.as_u64()).unwrap_or(102);
    let (cmd, body) = 造::构造发布群文件(群号, 文件id, bus_id);
    match oidb::发包(端, &cmd, &body, 10.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return json!({"status": "failed", "retcode": r.业务码, "message": format!("发布群文件被拒：{}", r.文案), "data": {"group_id": 群号, "file_id": 文件id}});
            }
            json!({"status": "ok", "retcode": 0, "data": {"group_id": 群号, "file_id": 文件id}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 转存群文件（临时→永久）—— 0x6d9_0。参数：group_id · file_id · app_id（默认 7）· bus_id（默认 102）。
/// 机器人非管理员时服务端回 `only admin can upload`（权限，非协议错）。
pub fn 转存群文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 文件id = params.get("file_id").and_then(|v| v.as_str()).unwrap_or("");
    if 群号 == 0 || 文件id.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file_id", "data": null});
    }
    let app_id = params.get("app_id").and_then(|v| v.as_u64()).unwrap_or(7);
    let bus_id = params.get("bus_id").and_then(|v| v.as_u64()).unwrap_or(102);
    let (cmd, body) = 造::构造转存群文件(群号, 文件id, app_id, bus_id);
    match oidb::发包(端, &cmd, &body, 10.0, false) {
        Ok(r) => {
            // 转存回包 #4 子块 { 1 retCode, 2 retMsg }，OidbBase 业务码可能为 0 但里面拒了
            if r.业务码 != 0 {
                return json!({"status": "failed", "retcode": r.业务码, "message": format!("转存被拒：{}", r.文案), "data": {"group_id": 群号, "file_id": 文件id}});
            }
            if let Ok(根) = 线::线消息::解码(&r.正文) {
                if let Some(进) = 根.取bytes(4).and_then(|b| 线::线消息::解码(b).ok()) {
                    let 码 = 进.取varint(1).unwrap_or(0);
                    let 说明 = 进.取string(2).unwrap_or("").to_string();
                    if 码 != 0 {
                        return json!({"status": "failed", "retcode": 码, "message": format!("转存被拒：{}", 说明), "data": {"group_id": 群号, "file_id": 文件id}});
                    }
                }
            }
            json!({"status": "ok", "retcode": 0, "data": {"group_id": 群号, "file_id": 文件id}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

// ================================ 上传群文件三步编排：0x6d6_0 申请 → highway 71 传字节 → 0x6d9_4 收尾 ================================

/// 传群文件 —— upload_group_file。参数：group_id · file(file:// 也认) · name（可选改名）· folder（可选）。
/// 回 {"file_id": ...}（OneBot 侧 upload_group_file 就只回这个）。
/// 三步照 Python 发群文件：0x6d6_0 申请 → highway commandId=71 分块传字节 → 0x6d9_4 收尾。
pub fn 上传群文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 路 = params.get("file").or_else(|| params.get("path")).and_then(|v| v.as_str()).unwrap_or("").to_string();
    if 群号 == 0 || 路.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id / file", "data": null});
    }
    if 路.starts_with("file://") { 路 = 路[7..].to_string(); }
    let 路 = std::fs::canonicalize(&路).map(|p| p.to_string_lossy().to_string()).unwrap_or(路);
    if !std::path::Path::new(&路).is_file() {
        return json!({"status": "failed", "retcode": 1404, "message": format!("本地找不到这个文件：{}", 路), "data": null});
    }
    let 数据 = match std::fs::read(&路) { Ok(d) => d, Err(e) => return json!({"status": "failed", "retcode": 1500, "message": format!("读文件失败：{}", e), "data": null}) };
    if 数据.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "文件是空的", "data": null});
    }
    let mut 信息 = match crate::actions::media::看图(&路) { Ok(x) => x, Err(e) => return json!({"status": "failed", "retcode": 1500, "message": e, "data": null}) };
    if let Some(n) = params.get("name").and_then(|v| v.as_str()) { 信息["name"] = json!(n); }
    let 文件夹 = params.get("folder").or_else(|| params.get("folder_id")).and_then(|v| v.as_str()).unwrap_or("/");
    let 名字 = 信息["name"].as_str().unwrap_or("").to_string();
    let 大小 = 信息["size"].as_u64().unwrap_or(数据.len() as u64);
    let md5: Vec<u8> = 信息["md5"].as_array().map(|a| a.iter().filter_map(|v| v.as_u64()).map(|v| v as u8).collect()).unwrap_or_default();
    let sha1: Vec<u8> = 信息["sha1"].as_array().map(|a| a.iter().filter_map(|v| v.as_u64()).map(|v| v as u8).collect()).unwrap_or_default();

    // ---- 第 1 步：0x6d6_0 申请 ----
    let (cmd, body) = 造::构造群文件上传申请(群号, 文件夹, &名字, &路, 大小, &sha1, &md5, 4, 102, 6);
    let 申请 = match oidb::发包(端, &cmd, &body, 15.0, false) {
        Ok(r) => r,
        Err(e) => return json!({"status": "failed", "retcode": 1500, "message": format!("群文件申请失败：{}", e), "data": null}),
    };
    // 回包 { 1: upload { 1 retCode, 2 retMsg, 3 说明, 4 uploadIp, 5 serverDns, 6 busId, 7 fileId, 8 checkKey, 9 fileKey, 10 已存在, 14 uploadPort } }
    let 上 = 申请.正文.clone();
    let 上 = match 线::线消息::解码(&上).ok().and_then(|m| m.取bytes(1).map(|b| b.to_vec())) {
        Some(b) => match 线::线消息::解码(&b) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "群文件申请回包解不开", "data": null}) },
        None => return json!({"status": "failed", "retcode": 1500, "message": "群文件申请回包没有 upload 块", "data": null}),
    };
    let 申请码 = 上.取varint(1).unwrap_or(0);
    if 申请码 != 0 {
        return json!({"status": "failed", "retcode": 申请码, "message": format!("群文件申请被拒：{} {}", 上.取string(2).unwrap_or(""), 上.取string(3).unwrap_or("")), "data": null});
    }
    let 文件id = 上.取string(7).unwrap_or("").to_string();
    if 文件id.is_empty() {
        return json!({"status": "failed", "retcode": 1500, "message": "群文件申请回包没有 fileId", "data": null});
    }
    let check_key = 上.取bytes(8).unwrap_or(&[]).to_vec();
    let file_key = 上.取bytes(9).unwrap_or(&[]).to_vec();
    let 已存在 = 上.取varint(10).unwrap_or(0) != 0;
    let 申主机 = 上.取string(4).or_else(|| 上.取string(5)).unwrap_or("").to_string();
    let 申端口 = 上.取varint(14).unwrap_or(0);
    let bus_id = 上.取varint(6).unwrap_or(0).max(102);
    let 自己uin = 端.取自己账号().parse::<i64>().unwrap_or(0);

    // ---- 第 2 步：highway commandId=71 传字节（未命中已有才传）----
    if !已存在 {
        let 会话 = crate::actions::media::高速会话(端, &serde_json::Value::Null);
        if 会话.get("status").and_then(|v| v.as_str()) != Some("ok") {
            return json!({"status": "failed", "retcode": 1500, "message": "取 highway 会话失败", "data": null});
        }
        let d = &会话["data"];
        let sig: Vec<u8> = d["sigSession"].as_array().map(|a| a.iter().filter_map(|v| v.as_u64()).map(|v| v as u8).collect()).unwrap_or_default();
        let 服务器 = match d["servers"].as_array() { Some(s) if !s.is_empty() => s.clone(), _ => return json!({"status": "failed", "retcode": 1500, "message": "highway 没服务器", "data": null}) };
        let 扩展 = 造::组群文件扩展(&名字, 大小, &md5, &check_key, &file_key, &文件id, bus_id, 自己uin, 群号, &申主机, 申端口);
        let 总长 = 数据.len() as u64;
        const 块大小: usize = 1024 * 1024; // 1MB/块
        let mut 最后错 = None;
        'outer: for s in &服务器 {
            let ip = s["ip"].as_str().unwrap_or("");
            let 口 = s["port"].as_u64().unwrap_or(0);
            let mut 起点 = 0usize;
            while 起点 < 数据.len() {
                let 块 = &数据[起点..std::cmp::min(起点 + 块大小, 数据.len())];
                let 块md5 = crate::actions::media::算md5(块);
                let 头 = crate::actions::media::组头(自己uin, 71, 总长, 起点 as u64, 块.len() as u64, &块md5, &md5, &sig, &扩展, 0);
                let 帧 = crate::actions::media::打包帧(&头, 块);
                match crate::actions::media::发一帧(ip, 口, 自己uin, &帧, 40) {
                    Ok(体段) => {
                        let 回头 = crate::actions::media::解帧(&体段).map(|(h, _)| h);
                        let 回头 = match 回头 { Some(h) => h, None => { 最后错 = Some(format!("{}:{} 回包不是帧", ip, 口)); continue 'outer; } };
                        let 根 = match 线::线消息::解码(&回头) { Ok(m) => m, Err(_) => { 最后错 = Some(format!("{}:{} highway 回头解不开", ip, 口)); continue 'outer; } };
                        let 错 = 根.取varint(3).unwrap_or(0);
                        let 段错 = 根.取bytes(2).and_then(|b| 线::线消息::解码(b).ok()).map(|m| m.取varint(5).unwrap_or(0)).unwrap_or(0);
                        if 错 != 0 || 段错 != 0 {
                            最后错 = Some(format!("{}:{} offset={}/{} errorCode={} seg={}", ip, 口, 起点, 总长, 错, 段错));
                            continue 'outer;
                        }
                        起点 += 块.len();
                    }
                    Err(e) => { 最后错 = Some(format!("{}:{} {}", ip, 口, e)); continue 'outer; }
                }
            }
            最后错 = None;
            break; // 这台传完了
        }
        if let Some(e) = 最后错 {
            return json!({"status": "failed", "retcode": 1500, "message": format!("传群文件字节失败：{}", e), "data": null});
        }

        // ---- 第 3 步：0x6d9_4 收尾（缺了群文件列表里看不到）----
        let (cmd, body) = 造::构造群文件上传完成(群号, &文件id, 4, bus_id);
        match oidb::发包(端, &cmd, &body, 15.0, false) {
            Ok(r) => {
                if r.业务码 != 0 {
                    return json!({"status": "failed", "retcode": r.业务码, "message": format!("群文件收尾被拒：{}", r.文案), "data": null});
                }
            }
            Err(e) => return json!({"status": "failed", "retcode": 1500, "message": format!("群文件收尾失败：{}", e), "data": null}),
        }
    }

    json!({"status": "ok", "retcode": 0, "data": {"file_id": 文件id}})
}
