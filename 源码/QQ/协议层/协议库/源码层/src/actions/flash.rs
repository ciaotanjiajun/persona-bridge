//! 闪传文件域动作 —— QQ 的「文件中转站」（手机↔电脑互传）。
//!
//! 对照 Python 接口/闪传文件.py。
//! 和群文件是两套东西：群文件走 0x6d6/0x6d7/0x6d8（bus_id=102），
//! 闪传走 0x93d2 / 0x93d3 / 0x93d4 / 0x9407 / 0x9427，标识用 `filesetUuid`（hex 串）而不是 fileId。
//!
//! 坑（从 Python 注释里对过来的）：
//! - 这一族以前全被记成「响应加密」，其实只是空体 —— 按参照物最小字段发，`#3=0` 有正文即算通
//! - **0x93d4 的 inner 那几个字段不能省**：只发 uuid 时服务端回空结构（2026-11-22 实测）
//! - Python 里 `oidb_get_download_url` 注册过两次，后者（带完整 inner 的「文件集下载信息」）生效，
//!   这里直接实现完整版

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format as 线;
use serde_json::json;

/// 闪传列表 —— ListFilesets 0x93d2_1
///
/// 参照物 serialize：`field1 ?? 3`、`field2 ""`、`field3 ?? 10`。
/// ※ 空体也回 0，但正文是 `{#3:1,#6:""}`（等于"没有"）；带上 field1/field3 才是正经查询。
pub fn 闪传列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let field1 = params.get("field1").and_then(|v| v.as_i64()).unwrap_or(3);
    let field2 = params.get("field2").and_then(|v| v.as_str()).unwrap_or("");
    let field3 = params.get("field3").and_then(|v| v.as_i64()).unwrap_or(10);
    let mut 体 = Vec::new();
    体.extend(造::变长(1, field1 as u64));
    体.extend(造::字节段(2, field2.as_bytes()));
    体.extend(造::变长(3, field3 as u64));
    let (cmd, body) = 造::构造Oidb(0x93d2, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let 根 = match 线::线消息::解码(&r.正文) {
                Ok(m) => m,
                Err(e) => {
                    return json!({"status": "failed", "retcode": 1500, "message": e, "data": null})
                }
            };
            let 条目: Vec<serde_json::Value> = 根
                .全部字段()
                .iter()
                .filter(|f| f.字段号 == 1)
                .filter_map(|f| match &f.值 {
                    线::字段值::Bytes(b) => {
                        线::线消息::解码(b).ok().map(|m| oidb::线消息转字典(&m))
                    }
                    _ => None,
                })
                .collect();
            let 原始 = oidb::线消息转字典(&根);
            json!({"status": "ok", "retcode": 0,
                   "data": {"entries": 条目, "原始": 原始}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
                        "message": format!("闪传列表被拒（业务码={}）{}", r.业务码, r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 闪传详情 —— GetFilesetDetail 0x93d3_1，请求 `{#1 filesetUuid, #2 field2}`
pub fn 闪传详情(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uuid = params
        .get("fileset_uuid")
        .or_else(|| params.get("uuid"))
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if uuid.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
                      "message": "缺 fileset_uuid（先用 list_filesets 拿）", "data": null});
    }
    let field2 = params.get("field2").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, uuid.as_bytes()));
    体.extend(造::变长(2, field2 as u64));
    let (cmd, body) = 造::构造Oidb(0x93d3, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let 根 = match 线::线消息::解码(&r.正文) {
                Ok(m) => m,
                Err(e) => {
                    return json!({"status": "failed", "retcode": 1500, "message": e, "data": null})
                }
            };
            json!({"status": "ok", "retcode": 0, "data": oidb::线消息转字典(&根)})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
                        "message": format!("闪传详情被拒（业务码={}）{}", r.业务码, r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 文件集下载信息 —— 0x93d4_1
///
/// 参照物 flash-transfer/get-download-url.ts：
///   req { 1 filesetUuid, 2 inner{1 "", 2:1, 3:18, 4 "", 5{1:0}, 6{1:0,2:0}}, 3:7, 4:1 }
///   rsp 1[]{ 2 序号, 3 fileInfo[]{1 filesetUuid, 2 fileUuid, 5 序号, 11 大小, ...} }
/// **inner 那几个字段不能省**：只发 uuid 时服务端回空结构（2026-11-22 实测）。
pub fn 文件集下载信息(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uuid = params
        .get("fileset_uuid")
        .or_else(|| params.get("uuid"))
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if uuid.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
                      "message": "缺 fileset_uuid（先用 list_filesets 拿）", "data": null});
    }
    // inner { 1 "", 2:1, 3:18, 4 "", 5{1:0}, 6{1:0,2:0} }
    let 内5 = 造::变长(1, 0);
    let mut 内6 = Vec::new();
    内6.extend(造::变长(1, 0));
    内6.extend(造::变长(2, 0));
    let mut 内 = Vec::new();
    内.extend(造::字节段(1, b""));
    内.extend(造::变长(2, 1));
    内.extend(造::变长(3, 18));
    内.extend(造::字节段(4, b""));
    内.extend(造::字节段(5, &内5));
    内.extend(造::字节段(6, &内6));
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, uuid.as_bytes()));
    体.extend(造::字节段(2, &内));
    体.extend(造::变长(3, 7));
    体.extend(造::变长(4, 1));
    let (cmd, body) = 造::构造Oidb(0x93d4, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0, "data": 摊下载信息(&r.正文)}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
                        "message": format!("取下载信息被拒（业务码={}）{}", r.业务码, r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 把 0x93d4 的应答摊成 [{fileset_uuid, file_uuid, index, size, ...}]。
/// 回包 #1[] 组，每组 #3[] 信息 {1 filesetUuid, 2 fileUuid, 5 序号, 11 大小}。
fn 摊下载信息(正文: &[u8]) -> serde_json::Value {
    let 根 = match 线::线消息::解码(正文) {
        Ok(m) => m,
        Err(_) => return json!({"files": [], "条数": 0, "结构": null}),
    };
    let mut 出: Vec<serde_json::Value> = Vec::new();
    for f in 根.全部字段() {
        if f.字段号 != 1 {
            continue;
        }
        let b = match &f.值 {
            线::字段值::Bytes(b) => b.as_slice(),
            _ => continue,
        };
        let 组 = match 线::线消息::解码(b) {
            Ok(m) => m,
            Err(_) => continue,
        };
        for g in 组.全部字段() {
            if g.字段号 != 3 {
                continue;
            }
            let gb = match &g.值 {
                线::字段值::Bytes(b) => b.as_slice(),
                _ => continue,
            };
            let 信息 = match 线::线消息::解码(gb) {
                Ok(m) => m,
                Err(_) => continue,
            };
            let 原始 = oidb::线消息转字典(&信息);
            出.push(json!({
                "fileset_uuid": 信息.取string(1).unwrap_or_default(),
                "file_uuid": 信息.取string(2).unwrap_or_default(),
                "index": 信息.取varint(5).unwrap_or(0),
                "size": 信息.取varint(11).unwrap_or(0),
                "原始": 原始,
            }));
        }
    }
    let 条数 = 出.len();
    let 结构 = oidb::线消息转字典(&根);
    json!({"files": 出, "条数": 条数, "结构": 结构})
}

/// 删闪传文件（0x9407_1）。参数：fileset_uuid。
pub fn 删闪传文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uuid = params
        .get("fileset_uuid")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if uuid.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
                      "message": "delete_flash_file 要 fileset_uuid", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, uuid.as_bytes()));
    体.extend(造::字节段(2, b""));
    体.extend(造::变长(3, 7));
    let (cmd, body) = 造::构造Oidb(0x9407, 1, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            json!({"status": "ok", "retcode": 0, "data": {"fileset_uuid": uuid, "deleted": true}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
                        "message": format!("删闪传文件被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 改闪传文件名（0x9427_0）。参数：fileset_uuid, new_name。
/// 注意子命令是 **0**（不是 1）。
pub fn 改闪传文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let uuid = params
        .get("fileset_uuid")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let 新名 = params
        .get("new_name")
        .or_else(|| params.get("newName"))
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if uuid.is_empty() || 新名.is_empty() {
        return json!({"status": "failed", "retcode": 1400,
                      "message": "rename_flash_file 要 fileset_uuid 和 new_name", "data": null});
    }
    // name = { 1 新名, 2 新名 }
    let mut name = Vec::new();
    name.extend(造::字节段(1, 新名.as_bytes()));
    name.extend(造::字节段(2, 新名.as_bytes()));
    let 内3 = 造::变长(1, 0);
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, uuid.as_bytes()));
    体.extend(造::字节段(2, &name));
    体.extend(造::字节段(3, &内3));
    let (cmd, body) = 造::构造Oidb(0x9427, 0, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            json!({"status": "ok", "retcode": 0, "data": {"fileset_uuid": uuid, "new_name": 新名}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
                        "message": format!("改闪传文件被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试摊下载信息空包() {
        let v = 摊下载信息(&[]);
        assert_eq!(v["条数"], 0);
    }

    #[test]
    fn 测试摊下载信息单条() {
        // 组 { 3: { 1 uuid, 2 fileUuid, 5 序号, 11 大小 } }
        let mut 信息 = Vec::new();
        信息.extend(造::字节段(1, b"set-abc"));
        信息.extend(造::字节段(2, b"file-xyz"));
        信息.extend(造::变长(5, 2));
        信息.extend(造::变长(11, 999));
        let mut 组 = Vec::new();
        组.extend(造::字节段(3, &信息));
        let mut 根 = Vec::new();
        根.extend(造::字节段(1, &组));
        let v = 摊下载信息(&根);
        assert_eq!(v["条数"], 1);
        let files = v["files"].as_array().unwrap();
        assert_eq!(files[0]["fileset_uuid"], "set-abc");
        assert_eq!(files[0]["file_uuid"], "file-xyz");
        assert_eq!(files[0]["index"], 2);
        assert_eq!(files[0]["size"], 999);
    }
}
