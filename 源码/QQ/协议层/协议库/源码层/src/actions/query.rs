//! 查询动作
//!
//! 对应 Python 接口/查询.py 的只读查询：本地缓存 / uid 映射 / 群历史 / 群成员。
//! 还有 群管.py 的群列表（0xfe5_2）和 好友.py 的好友列表（0xfd4_1）。

use crate::message_builder as 造;
use crate::msgparse;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format::线消息;
use serde_json::json;

/// 取好友列表（OIDB 0xfd4_1 FetchFriendListPage，翻页到底）
///
/// 只吐 uid/uin 骨架 + 属性码原始值；昵称之类调用方可从本地名单快照补。
/// 翻页：回包 #2 是 cookie，回填请求 #5；没有 cookie 或这页没人就是到底了。
pub fn 取好友列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 每页 = params.get("count").and_then(|v| v.as_u64()).unwrap_or(300);
    let mut 好友们: Vec<serde_json::Value> = Vec::new();
    let mut 见过: std::collections::HashSet<i64> = std::collections::HashSet::new();
    let mut cookie: Vec<u8> = Vec::new();

    loop {
        let (cmd, body) = 造::构造好友列表(每页, &cookie);
        let r = match oidb::发包(端, &cmd, &body, 8.0, false) {
            Ok(r) => r,
            Err(e) => {
                return serde_json::json!({
                    "status": "failed", "retcode": 1500,
                    "message": format!("0xfd4_1 无应答：{}", e), "data": null
                });
            }
        };
        if r.业务码 != 0 {
            return serde_json::json!({
                "status": "failed", "retcode": r.业务码,
                "message": format!("好友列表被拒（业务码={}）", r.业务码),
                "data": {"已取": 好友们.len()}
            });
        }
        let 根 = match 线消息::解码(&r.正文) {
            Ok(m) => m,
            Err(_) => break,
        };
        let mut 新cookie: Vec<u8> = Vec::new();
        let mut 本页 = 0usize;
        for f in 根.全部字段() {
            if f.字段号 == 2 && f.类型 == crate::wire_format::线格式类型::LengthDelimited {
                if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                    新cookie = b.clone();
                }
            } else if f.字段号 == 101 && f.类型 == crate::wire_format::线格式类型::LengthDelimited {
                let 内字节 = match &f.值 {
                    crate::wire_format::字段值::Bytes(b) => b.as_slice(),
                    _ => continue,
                };
                let 内 = match 线消息::解码(内字节) {
                    Ok(m) => m,
                    Err(_) => continue,
                };
                let mut 项 = serde_json::json!({"user_id": 0, "uid": "", "属性": {}});
                for g in 内.全部字段() {
                    if g.字段号 == 3 {
                        // user_id (varint)
                        if let crate::wire_format::字段值::Varint(v) = &g.值 {
                            项["user_id"] = serde_json::json!(*v as i64);
                        }
                    } else if g.字段号 == 1 {
                        // uid (string)
                        if let crate::wire_format::字段值::Bytes(b) = &g.值 {
                            项["uid"] =
                                serde_json::json!(String::from_utf8_lossy(b).to_string());
                        }
                    } else if g.字段号 == 10001 {
                        // 属性 { #1 code, #2 value }
                        if let crate::wire_format::字段值::Bytes(pb) = &g.值 {
                            if let Ok(属性) = 线消息::解码(pb) {
                                let mut 码 = 0u64;
                                let mut 值: serde_json::Value = serde_json::Value::Null;
                                for h in 属性.全部字段() {
                                    if h.字段号 == 1 {
                                        if let crate::wire_format::字段值::Varint(v) = &h.值 {
                                            码 = *v;
                                        }
                                    } else if h.字段号 == 2 {
                                        值 = match &h.值 {
                                            crate::wire_format::字段值::Varint(v) => {
                                                serde_json::json!(*v as i64)
                                            }
                                            crate::wire_format::字段值::Bytes(b) => {
                                                serde_json::json!(hex::encode(b))
                                            }
                                            _ => serde_json::Value::Null,
                                        };
                                    }
                                }
                                if 码 != 0 {
                                    项["属性"][码.to_string()] = 值;
                                }
                            }
                        }
                    }
                }
                let uid_num = 项["user_id"].as_i64().unwrap_or(0);
                if uid_num != 0 && 见过.insert(uid_num) {
                    好友们.push(项);
                    本页 += 1;
                }
            }
        }
        if 新cookie.is_empty() || 新cookie == cookie || 本页 == 0 {
            break;
        }
        cookie = 新cookie;
    }

    serde_json::json!({"status": "ok", "retcode": 0, "data": 好友们})
}

/// 取群列表（OIDB 0xfe5_2，开关表全置 1）
///
/// 回包 #2 repeated 群条目：#3 群号、#4 群信息。
/// 群信息：#2 创建时间、#3 人数上限、#4 当前人数、#5 群名、#1{2} 群主 uid、
///         #10 全员禁言（0xFFFFFFFF=开）、#19 入群问题。
pub fn 取群列表(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    let (cmd, body) = 造::构造群列表();
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return serde_json::json!({
                    "status": "failed", "retcode": r.业务码,
                    "message": format!("群列表被拒：{}", r.文案), "data": []
                });
            }
            let 根 = match 线消息::解码(&r.正文) {
                Ok(m) => m,
                Err(e) => {
                    return serde_json::json!({
                        "status": "failed", "retcode": 1500,
                        "message": format!("群列表解包失败：{}", e), "data": []
                    });
                }
            };
            let mut 出: Vec<serde_json::Value> = Vec::new();
            for f in 根.全部字段() {
                if f.字段号 != 2 || f.类型 != crate::wire_format::线格式类型::LengthDelimited {
                    continue;
                }
                let 条字节 = match &f.值 {
                    crate::wire_format::字段值::Bytes(b) => b.as_slice(),
                    _ => continue,
                };
                let 条 = match 线消息::解码(条字节) {
                    Ok(m) => m,
                    Err(_) => continue,
                };
                let 群号 = 条.取varint(3).unwrap_or(0) as i64;
                if 群号 == 0 {
                    continue;
                }
                let 信息 = 条
                    .取bytes(4)
                    .and_then(|b| 线消息::解码(b).ok())
                    .unwrap_or_else(线消息::new);
                let 群主uid = 信息
                    .取bytes(1)
                    .and_then(|b| 线消息::解码(b).ok())
                    .and_then(|m| m.取bytes(2).map(|s| String::from_utf8_lossy(s).to_string()))
                    .unwrap_or_default();
                // 群列表应答(0xfe5_2)不带群名/人数（实测群信息只有 f1 群主uid/f8/f34/f4000）。
                // 群名从持久层学（实时消息 头.8.f7 学来的），人数同理。
                let 学名 = 端.持久.as_ref().and_then(|p| p.查群名(群号)).unwrap_or_default();
                let 项 = serde_json::json!({
                    "group_id": 群号,
                    "group_name": if 学名.is_empty() { 信息.取string(5).unwrap_or("").to_string() } else { 学名 },
                    "member_count": 信息.取varint(4).unwrap_or(0),
                    "member_max": 信息.取varint(3).unwrap_or(0),
                    "create_time": 信息.取varint(2).unwrap_or(0),
                    "question": 信息.取string(19).unwrap_or(""),
                    "owner_uid": 群主uid,
                    "remark": 条.取string(5).unwrap_or(""),
                    "mute_all": 信息.取varint(10) == Some(4294967295),
                });
                出.push(项);
            }
            serde_json::json!({"status": "ok", "retcode": 0, "data": 出})
        }
        Err(e) => serde_json::json!({
            "status": "failed", "retcode": 1500, "message": e.to_string(), "data": []
        }),
    }
}

/// 取群信息（群详情 0x88d_0 OidbGroupDetail）—— **主动拉群名/人数/群主的正路**。
///
/// 群列表应答(0xfe5_2)不带群名/人数；群名虽在实时消息 头.8.f7，但要等有人发言。
/// 群详情应答（契约 OidbGroupDetailFlags）直接给全：
///   {1 ownerUid, 2 createTime, 5 maxMemberCount, 6 memberCount,
///    15 name(群名), 16 noticePreview, 24 question, …}
/// 顺手把群名存进持久层（群名表），get_group_list 补群名用。2026-12-11 真机联调接通。
pub fn 取群信息(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    let (cmd, body) = 造::构造群详情(群号, 自号);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return serde_json::json!({"status": "failed", "retcode": r.业务码,
                    "message": format!("群详情被拒：{}", r.文案), "data": null});
            }
            let 根 = match 线消息::解码(&r.正文) { Ok(x) => x, Err(e) => {
                return serde_json::json!({"status": "failed", "retcode": 1500,
                    "message": format!("群详情解包失败：{}", e), "data": null}) } };
            // 真机实测应答结构（cap-000178 逆出 + 真机验证）：
            //   根 = {1: {1:群号, 2:0, 3: 群资料{...}}}
            //   群资料字段（已验证）：f1 群主uid, f2 createTime, f5 人数上限,
            //     f6 当前人数, f15 群名, f16 群简介, f21 群号, f24 入群问题
            // 应答嵌套在 根.f1.f3，不是直接的 flags。2026-12-11 真机联调校正。
            let 内 = 根.取bytes(1).and_then(|b| 线消息::解码(b).ok()).unwrap_or(根.clone());
            let 详 = 内.取bytes(3).and_then(|b| 线消息::解码(b).ok()).unwrap_or(内.clone());
            let 群名 = 详.取string(15).unwrap_or("").to_string();
            let 群主uid = 详.取bytes(1).map(|s| String::from_utf8_lossy(s).to_string()).unwrap_or_default();
            let 出 = serde_json::json!({
                "group_id": 群号,
                "group_name": 群名,
                "member_count": 详.取varint(6).unwrap_or(0),
                "member_max": 详.取varint(5).unwrap_or(0),
                "create_time": 详.取varint(2).unwrap_or(0),
                "level": 详.取varint(10).unwrap_or(0),
                "owner_uid": 群主uid,
                "question": 详.取string(24).unwrap_or(""),
                "notice_preview": 详.取string(16).unwrap_or(""),
                "group_desc": 详.取string(16).unwrap_or(""),
            });
            if !群名.is_empty() {
                if let Some(持) = &端.持久 {
                    持.存群名(群号, &群名);
                }
            }
            serde_json::json!({"status": "ok", "retcode": 0, "data": 出})
        }
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 取群成员列表（0xfe7_3 FetchGroupMemberListPage）
pub fn 取群成员列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 1400, "message": "取群成员列表缺 group_id", "data": null
        });
    }
    let (cmd, body) = 造::构造群成员列表(群号, b"");
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => {
            if r.业务码 != 0 {
                return serde_json::json!({
                    "status": "failed", "retcode": r.业务码,
                    "message": format!("群成员被拒：{}", r.文案), "data": null
                });
            }
            let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
            let 成员们 = msgparse::解群成员列表(&r.正文, 自号);
            serde_json::json!({"status": "ok", "retcode": 0, "data": 成员们})
        }
        Err(e) => serde_json::json!({
            "status": "failed", "retcode": 1500, "message": e.to_string(), "data": null
        }),
    }
}

/// 取群成员信息（先在本地成员快照里查，没有就 1404）
pub fn 取群成员信息(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let user_id = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 || user_id == 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 1400,
            "message": "取群成员信息缺 group_id 或 user_id", "data": null
        });
    }
    let (cmd, body) = 造::构造群成员列表(群号, b"");
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) => {
            let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
            let 成员们 = msgparse::解群成员列表(&r.正文, 自号);
            for m in &成员们 {
                if m.get("user_id").and_then(|v| v.as_i64()) == Some(user_id) {
                    return serde_json::json!({"status": "ok", "retcode": 0, "data": m});
                }
            }
            serde_json::json!({
                "status": "failed", "retcode": 1404,
                "message": "群里没这个人", "data": null
            })
        }
        Err(e) => serde_json::json!({
            "status": "failed", "retcode": 1500, "message": e.to_string(), "data": null
        }),
    }
}

/// 本地消息缓存（SQLite，秒回）
pub fn 取本地消息缓存(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 持 = match &端.持久 {
        Some(p) => p,
        None => {
            return serde_json::json!({
                "status": "failed", "retcode": 1500, "message": "持久化模块未初始化", "data": null
            })
        }
    };
    if let Some(mid) = params.get("message_id").and_then(|v| v.as_i64()) {
        return match 持.查消息(mid) {
            Some(hit) => serde_json::json!({"status": "ok", "retcode": 0, "data": hit}),
            None => serde_json::json!({
                "status": "failed", "retcode": 1404,
                "message": format!("本地缓存里没有 message_id={}", mid), "data": null
            }),
        };
    }
    let 群号 = params.get("group_id").and_then(|v| v.as_i64());
    let 发送者 = params.get("user_id").and_then(|v| v.as_i64());
    let 条数 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(20);
    let 私聊 = params.get("private").and_then(|v| v.as_bool()).unwrap_or(false);
    let rows = 持.拉历史(群号, 私聊, 发送者, 条数, true);
    serde_json::json!({
        "status": "ok", "retcode": 0,
        "data": {"消息": rows, "条数": rows.len(), "统计": 持.统计()}
    })
}

/// uid 映射查询
pub fn 取uid映射(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 持 = match &端.持久 {
        Some(p) => p,
        None => {
            return serde_json::json!({
                "status": "failed", "retcode": 1500, "message": "持久化模块未初始化", "data": null
            })
        }
    };
    if let Some(uin) = params.get("uin").and_then(|v| v.as_i64()) {
        let uid = 持.查uid(uin);
        return serde_json::json!({
            "status": "ok", "retcode": 0, "data": {"uin": uin, "uid": uid}
        });
    }
    let 全 = 持.全部uid();
    serde_json::json!({
        "status": "ok", "retcode": 0,
        "data": {"映射": 全, "条数": 全.len()}
    })
}

/// 拉群历史 0x10c0（SsoGetGroupMsg）：要 message_seq（末位），不给就查本地最新序号
pub fn 取群历史(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 1400, "message": "拉历史缺 group_id", "data": null
        });
    }
    let mut 末 = params.get("message_seq").and_then(|v| v.as_i64()).unwrap_or(0);
    if 末 == 0 {
        末 = 端.持久.as_ref().map(|p| p.最新序号(群号)).unwrap_or(0);
    }
    if 末 == 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 1404,
            "message": "不知道这个群的消息序号（先让群里有人说句话，或直接带 message_seq）", "data": null
        });
    }
    let 条数 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(20);
    let body = 造::构造拉群历史(群号, (末 - 条数).max(1), 末);
    match oidb::发包(端, 造::命令名_群历史, &body, 10.0, true) {
        Ok(r) => {
            let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
            let 消息们 = msgparse::历史转事件(&r.正文, 自号);
            serde_json::json!({
                "status": "ok", "retcode": 0,
                "data": {"messages": 消息们, "字节数": r.正文.len()}
            })
        }
        Err(e) => serde_json::json!({
            "status": "failed", "retcode": 1500, "message": e.to_string(), "data": null
        }),
    }
}

/// 取单条消息：本地索引定位 (群号/对方, 序号) → 拉一小段回来
pub fn 取单条消息(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mid = match params.get("message_id").and_then(|v| v.as_i64()) {
        Some(x) => x,
        None => {
            return serde_json::json!({
                "status": "failed", "retcode": 1400, "message": "缺 message_id", "data": null
            })
        }
    };
    let 记 = match 端.持久.as_ref().and_then(|p| p.查索引(mid)) {
        Some(x) => x,
        None => {
            return serde_json::json!({
                "status": "failed", "retcode": 1404,
                "message": format!("本地索引里没有 message_id={}（重启会清索引）", mid),
                "data": null
            })
        }
    };
    let 群号 = 记.get("群号").and_then(|v| v.as_i64()).unwrap_or(0);
    let 序号 = 记.get("序号").and_then(|v| v.as_i64()).unwrap_or(0);
    let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    if 群号 != 0 && 序号 != 0 {
        let body = 造::构造拉群历史(群号, (序号 - 2).max(1), 序号);
        return match oidb::发包(端, 造::命令名_群历史, &body, 10.0, true) {
            Ok(r) => {
                let 事件 = msgparse::历史转事件(&r.正文, 自号);
                for ev in &事件 {
                    if ev.get("message_id").and_then(|v| v.as_i64()) == Some(mid)
                        || ev.get("message_seq").and_then(|v| v.as_i64()) == Some(序号)
                    {
                        return serde_json::json!({"status": "ok", "retcode": 0, "data": ev});
                    }
                }
                serde_json::json!({
                    "status": "failed", "retcode": 1404,
                    "message": format!("服务端这一段里没有这条，附近有 {} 条", 事件.len()),
                    "data": {"附近": 事件}
                })
            }
            Err(e) => serde_json::json!({
                "status": "failed", "retcode": 1500, "message": e.to_string(), "data": null
            }),
        };
    }
    serde_json::json!({
        "status": "failed", "retcode": 1404,
        "message": "索引里这条消息没有序号，取不了", "data": null
    })
}

/// 标记已读（SsoReadedReport，两步：先探 latestSeq，再用它确认）
///
/// 参数：group_id 或 user_id（也可以给 message_id，从索引里反查）。
/// 会话已读回执在 QQ 群里对别人可见（「已读」提示），所以只在真的落后时才补发。
pub fn 标记已读(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mut 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 用户号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    // 从 message_id 反查会话
    if params.get("message_id").is_some() && 群号 == 0 && 用户号 == 0 {
        if let Some(mid) = params.get("message_id").and_then(|v| v.as_i64()) {
            if let Some(记) = 端.持久.as_ref().and_then(|p| p.查索引(mid)) {
                群号 = 记.get("群号").and_then(|v| v.as_i64()).unwrap_or(0);
                用户号 = 记.get("用户号").and_then(|v| v.as_i64()).unwrap_or(0);
            }
        }
    }
    if 群号 == 0 && 用户号 == 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 1400,
            "message": "缺 group_id / user_id（或给一条本地索引里的 message_id）", "data": null
        });
    }
    // 取 uid
    let mut uid = String::new();
    if 用户号 != 0 {
        uid = 端
            .持久
            .as_ref()
            .and_then(|p| p.查uid(用户号))
            .unwrap_or_default();
        if uid.is_empty() {
            return serde_json::json!({
                "status": "failed", "retcode": 1404,
                "message": format!("不知道 user_id={} 的 uid", 用户号), "data": null
            });
        }
    }

    // 发送函数：构造已读上报 → 发包（裸模式）→ 解回执
    let 发送 = |群们: &[(i64, i64)], 私聊们: &[(String, i64, i64)]| -> Option<serde_json::Value> {
        let body = 造::构造已读上报(群们, 私聊们);
        let r = oidb::发包(端, 造::命令名_已读上报, &body, 8.0, true).ok()?;
        Some(_解已读回执(&r.正文))
    };

    // 第一步：探（lastReadSeq=0 不会把已读位置往回推）
    let 探群: Vec<(i64, i64)> = if 群号 != 0 { vec![(群号, 0)] } else { vec![] };
    let 探私: Vec<(String, i64, i64)> = if !uid.is_empty() {
        vec![(uid.clone(), 0, 0)]
    } else {
        vec![]
    };
    let 探 = match 发送(&探群, &探私) {
        Some(v) => v,
        None => {
            return serde_json::json!({
                "status": "failed", "retcode": 1500,
                "message": "已读上报没应答（可能被限流，隔几秒再试）", "data": null
            });
        }
    };
    if 探.get("码").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 探["码"],
            "message": format!("已读上报被拒：{}", 探.get("说明").unwrap_or(&探["码"])), "data": null
        });
    }

    // 检查是否落后
    let mut 群待补: Vec<(i64, i64)> = Vec::new();
    let mut 私聊待补: Vec<(String, i64, i64)> = Vec::new();
    if 群号 != 0 {
        if let Some(条) = 探.get("群").and_then(|v| v.get(群号.to_string())) {
            let 读 = 条.get(0).and_then(|v| v.as_i64()).unwrap_or(0);
            let 最新 = 条.get(1).and_then(|v| v.as_i64()).unwrap_or(0);
            if 最新 > 读 {
                群待补.push((群号, 最新));
            }
        }
    }
    if !uid.is_empty() {
        let 条 = 探
            .get("私聊")
            .and_then(|v| v.get(&uid))
            .or_else(|| 探.get("私聊").and_then(|v| v.get(用户号.to_string())));
        if let Some(条) = 条 {
            let 读 = 条.get(0).and_then(|v| v.as_i64()).unwrap_or(0);
            let 最新 = 条.get(1).and_then(|v| v.as_i64()).unwrap_or(0);
            let 时间 = 条.get(2).and_then(|v| v.as_i64()).unwrap_or(0);
            if 最新 > 读 {
                私聊待补.push((uid.clone(), 时间, 最新));
            }
        }
    }

    if 群待补.is_empty() && 私聊待补.is_empty() {
        return serde_json::json!({
            "status": "ok", "retcode": 0,
            "data": {"already_read": true, "group_id": if 群号 != 0 { Some(群号) } else { None },
                     "user_id": if 用户号 != 0 { Some(用户号) } else { None }, "探测": 探}
        });
    }

    // 第二步：用 latestSeq 确认
    let 确 = match 发送(&群待补, &私聊待补) {
        Some(v) => v,
        None => {
            return serde_json::json!({
                "status": "failed", "retcode": 1500,
                "message": "已读确认没应答", "data": {"探测": 探}
            });
        }
    };
    let mut 结果 = serde_json::json!({
        "群_log": 探.get("群").unwrap_or(&serde_json::json!({})),
        "群_确认": 确.get("群").unwrap_or(&serde_json::json!({})),
        "群号": if 群号 != 0 { Some(群号) } else { None },
        "用户号": if 用户号 != 0 { Some(用户号) } else { None },
    });
    if 群号 != 0 {
        if let Some(条) = 确.get("群").and_then(|v| v.get(群号.to_string())) {
            let 读 = 条.get(0).and_then(|v| v.as_i64()).unwrap_or(0);
            let 最新 = 条.get(1).and_then(|v| v.as_i64()).unwrap_or(0);
            结果["read_seq"] = serde_json::json!(读);
            结果["latest_seq"] = serde_json::json!(最新);
            结果["已读到位"] = serde_json::json!(读 >= 最新);
        }
    }
    if 用户号 != 0 {
        结果["私聊_确认"] = 确
            .get("私聊")
            .cloned()
            .unwrap_or(serde_json::json!({}));
    }
    if 确.get("码").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
        return serde_json::json!({
            "status": "failed", "retcode": 确["码"],
            "message": format!("已读确认被拒：{}", 确.get("说明").unwrap_or(&确["码"])), "data": 结果
        });
    }
    serde_json::json!({"status": "ok", "retcode": 0, "data": 结果})
}

/// 解 SsoReadedReportResp → {"码", "说明", "群": {群号: [readSeq, latestSeq]}, "私聊": {...}}
fn _解已读回执(裸: &[u8]) -> serde_json::Value {
    let 根 = match 线消息::解码(裸) {
        Ok(m) => m,
        Err(_) => {
            return serde_json::json!({"码": 0, "说明": "", "群": {}, "私聊": {}});
        }
    };
    let mut 码 = 0i64;
    let mut 说明 = String::new();
    for f in 根.全部字段() {
        if f.字段号 == 1 {
            if let crate::wire_format::字段值::Varint(v) = &f.值 {
                码 = *v as i64;
            }
        } else if f.字段号 == 2 {
            if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                说明 = String::from_utf8_lossy(b).to_string();
            }
        }
    }
    let mut 群 = serde_json::Map::new();
    let mut 私聊 = serde_json::Map::new();
    for f in 根.全部字段() {
        if f.字段号 != 3 && f.字段号 != 4 {
            continue;
        }
        let 条字节 = match &f.值 {
            crate::wire_format::字段值::Bytes(b) => b.as_slice(),
            _ => continue,
        };
        let 条 = match 线消息::解码(条字节) {
            Ok(m) => m,
            Err(_) => continue,
        };
        if f.字段号 == 3 {
            // 群回执：#3 群号、#4 readSeq、#5 latestSeq
            let 群号 = 条.取varint(3).unwrap_or(0);
            let 读 = 条.取varint(4).unwrap_or(0);
            let 最新 = 条.取varint(5).unwrap_or(0);
            群.insert(群号.to_string(), serde_json::json!([读, 最新]));
        } else {
            // 私聊回执：#3 targetUin（常是 0）、#4 uid、#5 readSeq、#6 latestSeq、#7 time
            let 读 = 条.取varint(5).unwrap_or(0);
            let 最新 = 条.取varint(6).unwrap_or(0);
            let 时间 = 条.取varint(7).unwrap_or(0);
            let 值 = serde_json::json!([读, 最新, 时间]);
            let uid键 = 条
                .取bytes(4)
                .map(|s| String::from_utf8_lossy(s).to_string())
                .unwrap_or_default();
            let uin键 = 条.取varint(3).unwrap_or(0);
            if !uid键.is_empty() {
                私聊.insert(uid键, 值.clone());
            }
            if uin键 != 0 {
                私聊.insert(uin键.to_string(), 值);
            }
        }
    }
    serde_json::json!({"码": 码, "说明": 说明, "群": 群, "私聊": 私聊})
}

/// 还能量几次 @全体 —— GetAtAllRemain 0x8a7_0
///
/// 请求：{#1:1, #2:2, #3:1, #4:自己uin, #5:群号, #6:0}（参照物 basic1/2/3 + uin/groupId/type）
/// 回包：#2 groupRemain、#3 uinRemain、#6 canAtAll（#4 是提示文案，不用）
///
/// 坑：以前把**正文**直接丢给发包解析 —— 那个接口要的是整包（含 #1/#2/#4 外壳），
/// 少一层外壳服务端就不认，于是恒回 {} 还判成 ok。整包构造后再发才对。
pub fn 艾特全体剩余(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let 自己 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    if 群号 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    if 自己 == 0 {
        return serde_json::json!({"status": "failed", "retcode": 1400, "message": "还不知道自己的账号", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 1));
    体.extend(造::变长(2, 2));
    体.extend(造::变长(3, 1));
    体.extend(造::变长(4, 自己 as u64));
    体.extend(造::变长(5, 群号 as u64));
    体.extend(造::变长(6, 0));
    let (cmd, body) = 造::构造Oidb(0x8a7, 0, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            let 内 = match 线消息::解码(&r.正文) {
                Ok(m) => m,
                Err(e) => {
                    return serde_json::json!({"status": "failed", "retcode": 1500, "message": e, "data": null})
                }
            };
            // #2 groupRemain、#3 uinRemain、#6 canAtAll
            let 群剩 = 内.取varint(2).unwrap_or(0);
            let 号剩 = 内.取varint(3).unwrap_or(0);
            let 可艾特 = 内.取varint(6).unwrap_or(0) != 0;
            serde_json::json!({"status": "ok", "retcode": 0, "data": {
                "can_at_all": 可艾特,
                "remain_at_all_count_for_group": 群剩,
                "remain_at_all_count_for_uin": 号剩,
            }})
        }
        Ok(r) => serde_json::json!({"status": "failed", "retcode": r.业务码,
            "message": format!("@全体剩余查询被拒（业务码={}）{}", r.业务码, r.文案), "data": null}),
        Err(e) => serde_json::json!({"status": "failed", "retcode": 1500,
            "message": format!("0x8a7_0 无应答：{}", e), "data": null}),
    }
}

/// 把一条 Oidb 请求的**原始应答**整棵摊开 —— 分清「服务端拒绝」和「响应被包了一层」。
///
/// 参数：{ cmd: "0xcde", sub: 2, body: "<hex，可空>", 超时: 8, 名字: "<完整 serviceCmd>" }
/// 返回：MSF 错误码、头三字段、#4 明文体（hex + 解到字典）、#11 附件、整包 hex。
/// 裸=true 语义：这里显式剥壳拿 #3/#4/#11，不走发包解析的自动路径。
pub fn 原始转储(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    use crate::wire_format as 线;
    let 名字 = params.get("名字").and_then(|v| v.as_str()).unwrap_or("");
    let 主 = params.get("cmd").and_then(|v| v.as_str()).unwrap_or("");
    if 主.is_empty() && 名字.is_empty() {
        return serde_json::json!({"status": "failed", "retcode": 1400,
            "message": "缺 cmd（形如 0xcde）或 名字（完整 serviceCmd）", "data": null});
    }
    let 子号 = params.get("sub").and_then(|v| v.as_i64()).unwrap_or(0);
    let 载荷 = match params.get("body").and_then(|v| v.as_str()).unwrap_or("") {
        "" => Vec::new(),
        s => match hex::decode(s) {
            Ok(b) => b,
            Err(_) => {
                return serde_json::json!({"status": "failed", "retcode": 1400,
                    "message": "body 不是合法 hex", "data": null})
            }
        },
    };
    let (命令, 体) = if !名字.is_empty() {
        (名字.to_string(), 载荷)
    } else {
        let 主号 = if 主.to_lowercase().starts_with("0x") {
            u64::from_str_radix(&主[2..], 16).unwrap_or(0)
        } else {
            主.parse::<u64>().unwrap_or(0)
        };
        造::构造Oidb(主号, 子号 as u64, &载荷, 0)
    };
    let 超时 = params.get("超时").and_then(|v| v.as_f64()).unwrap_or(8.0);
    // 裸发包：不剥 OidbBase，自己解头三字段
    let 裸 = match oidb::发包(端, &命令, &体, 超时, true) {
        Ok(r) => r.正文,
        Err(e) => {
            return serde_json::json!({"status": "failed", "retcode": 1500,
                "message": format!("{} 无应答：{}", 命令, e), "data": null})
        }
    };
    let 根 = 线::线消息::解码(&裸).ok();
    let mut 头 = serde_json::Map::new();
    let mut 明文: Option<&[u8]> = None;
    let mut 附件: Vec<serde_json::Value> = Vec::new();
    if let Some(根) = &根 {
        for f in 根.全部字段() {
            match f.字段号 {
                1 | 2 | 3 => {
                    if let 线::字段值::Varint(v) = &f.值 {
                        头.insert(f.字段号.to_string(), serde_json::json!(v));
                    }
                }
                4 => {
                    if let 线::字段值::Bytes(b) = &f.值 {
                        明文 = Some(b.as_slice());
                    }
                }
                11 => {
                    if let 线::字段值::Bytes(b) = &f.值 {
                        let mut 项 = serde_json::Map::new();
                        项.insert("长".into(), serde_json::json!(b.len()));
                        if let Ok(内) = 线::线消息::解码(b) {
                            for g in 内.全部字段() {
                                match &g.值 {
                                    线::字段值::Bytes(bb) if bb.len() <= 64 => {
                                        let v = std::str::from_utf8(bb)
                                            .map(|s| serde_json::json!(s))
                                            .unwrap_or_else(|_| serde_json::json!(hex::encode(bb)));
                                        项.insert(g.字段号.to_string(), v);
                                    }
                                    线::字段值::Varint(v) => {
                                        项.insert(format!("{}号", g.字段号), serde_json::json!(v));
                                    }
                                    _ => {}
                                }
                            }
                        }
                        附件.push(serde_json::Value::Object(项));
                    }
                }
                _ => {}
            }
        }
    }
    let 明文值 = 明文.map(|b| match 线::线消息::解码(b) {
        Ok(m) => oidb::线消息转字典(&m),
        Err(_) => serde_json::Value::Null,
    });
    serde_json::json!({"status": "ok", "retcode": 0, "data": {
        "字节数": 裸.len(),
        "头": 头,
        "明文体字节数": 明文.map(|b| b.len()).unwrap_or(0),
        "明文体": 明文值,
        "附件": 附件,
        "hex": hex::encode(&裸),
    }})
}

// ================================ 查询剩余域 ================================
// 对照 Python 接口/查询.py 后半段：私聊历史、库密钥、英翻中、在线设备、下载 rkey、
// 合并转发、语音转文字。语音转码（decode_voice）依赖 SILK 解码库，暂留骨架。

/// 任意 protobuf → 嵌套 dict（字段号 → 值列表）。对应 Python 消息解析.转字典。
pub fn 转字典(体: &[u8], 深度: u32) -> serde_json::Value {
    if 体.is_empty() || 深度 > 8 {
        return serde_json::Value::Null;
    }
    let m = match crate::wire_format::线消息::解码(体) {
        Ok(x) => x,
        Err(_) => return serde_json::Value::Null,
    };
    let mut 出 = serde_json::Map::new();
    for f in m.全部字段() {
        let 值 = match &f.值 {
            crate::wire_format::字段值::Varint(v) => json!(v),
            crate::wire_format::字段值::Fixed64(v) => json!(v),
            crate::wire_format::字段值::Fixed32(v) => json!(v),
            crate::wire_format::字段值::String(s) => json!(s),
            crate::wire_format::字段值::Bytes(b) => {
                // 先试 UTF-8（短字符串优先），能当字符串就别递归
                if let Ok(s) = std::str::from_utf8(b) {
                    let 可打印 = s.is_empty()
                        || s.chars().all(|c| {
                            let u = c as u32;
                            (32..127).contains(&u) || u >= 160
                        });
                    if 可打印 {
                        json!(s)
                    } else {
                        match 转字典(b, 深度 + 1) {
                            serde_json::Value::Null => json!(s),
                            子 => 子,
                        }
                    }
                } else {
                    match 转字典(b, 深度 + 1) {
                        serde_json::Value::Null => json!(hex::encode(&b[..b.len().min(60)])),
                        子 => 子,
                    }
                }
            }
        };
        let 键 = f.字段号.to_string();
        let arr = 出.entry(键).or_insert_with(|| json!([]));
        if let Some(a) = arr.as_array_mut() {
            a.push(值);
        }
    }
    serde_json::Value::Object(出)
}

/// 从 nt_db 任意 .db 文件里抠 KDF salt（偏移 47 读 128 字符 hex，已小写）
fn 取库盐(路径: &str) -> Result<String, String> {
    use std::io::Read;
    let mut f = std::fs::File::open(路径).map_err(|e| e.to_string())?;
    let mut 头 = Vec::new();
    f.take(47 + 128).read_to_end(&mut 头).map_err(|e| e.to_string())?;
    if 头.len() < 47 + 128 {
        return Ok(String::new());
    }
    let 盐 = &头[47..47 + 128];
    let 文字 = String::from_utf8_lossy(盐).to_lowercase();
    if 文字.len() != 128 || !文字.chars().all(|c| "0123456789abcdef".contains(c)) {
        return Ok(String::new());
    }
    Ok(文字)
}

/// 取库密钥 get_db_key / q_raw_dbkey —— 0xcde_2 RequestDbKey
pub fn 取库密钥(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 路 = params.get("db_path").and_then(|v| v.as_str()).unwrap_or("");
    if 路.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 db_path", "data": null});
    }
    let salt = match 取库盐(路) {
        Ok(s) => s,
        Err(e) => {
            return json!({"status": "failed", "retcode": 1404,
                "message": format!("读不到库文件 {}：{}", 路, e), "data": null})
        }
    };
    if salt.is_empty() {
        return json!({"status": "failed", "retcode": 1404,
            "message": format!("{} 头部偏移 47 处不是 128 字符 hex 盐", 路), "data": null});
    }
    // 构造取库密钥：OidbBase{ 1: 3294, 2: 2, 4: { 2: { 1: db_salt } } }
    let mut 内层 = Vec::new();
    内层.extend(造::字节段(1, salt.as_bytes()));
    let 体 = 造::字节段(2, &内层);
    let (cmd, body) = 造::构造Oidb(3294, 2, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => {
            // 应答 #4 是 { 2: { 1: dbKey } }
            let mut 密钥 = String::new();
            if let Ok(内) = crate::wire_format::线消息::解码(&r.正文) {
                for f in 内.全部字段() {
                    if f.字段号 == 2 {
                        if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                            if let Ok(层) = crate::wire_format::线消息::解码(b) {
                                for g in 层.全部字段() {
                                    if g.字段号 == 1 {
                                        if let crate::wire_format::字段值::Bytes(bb) = &g.值 {
                                            密钥 = String::from_utf8_lossy(bb).to_string();
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            json!({"status": "ok", "retcode": 0, "data": {"db_key": 密钥, "salt": salt}})
        }
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("0xcde_2 应答说不行：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 英翻中 translate_en2zh / en2zh —— 0x990_2
pub fn 英翻中(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mut 词们: Vec<String> = Vec::new();
    if let Some(arr) = params.get("words").and_then(|v| v.as_array()) {
        for w in arr {
            if let Some(s) = w.as_str() {
                if !s.is_empty() {
                    词们.push(s.to_string());
                }
            }
        }
    }
    if 词们.is_empty() {
        if let Some(t) = params.get("text").and_then(|v| v.as_str()) {
            if !t.is_empty() {
                词们.push(t.to_string());
            }
        }
    }
    if 词们.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 words/text", "data": null});
    }
    let mut 翻译体 = Vec::new();
    翻译体.extend(造::字节段(1, b"en"));
    翻译体.extend(造::字节段(2, b"zh"));
    for 词 in &词们 {
        翻译体.extend(造::字节段(3, 词.as_bytes()));
    }
    let mut 体 = Vec::new();
    体.extend(造::字节段(2, &翻译体));
    体.extend(造::变长(10, 1));
    体.extend(造::变长(12, 1));
    let (cmd, body) = 造::构造Oidb(0x990, 2, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, false) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0, "data": 转字典(&r.正文, 0)}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("翻译被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 在线设备 get_online_clients —— QQ 只**推送**快照（Event 0x210/349），无查询接口。
/// 返回最近一次推送到的快照（协议端存的），没收到过就空表 + 说明。
pub fn 在线设备(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    match 端.在线设备快照() {
        Some(快照) => {
            let 台数 = 快照.as_array().map(|a| a.len()).unwrap_or(0);
            json!({"status": "ok", "retcode": 0,
                "data": {"clients": 快照, "收到过推送": true, "台数": 台数}})
        }
        None => json!({"status": "ok", "retcode": 0,
            "data": {"clients": [], "收到过推送": false},
            "message": "还没收到过在线设备推送（QQ 只在设备变化时推）"}),
    }
}

/// 私聊（漫游）历史 get_friend_msg_history / get_private_msg_history —— SsoGetRoamMsg
/// time 不能给 0（服务端回 `msg_time is illegal`），第一页给「现在」。
pub fn 取私聊历史(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 号 = params.get("user_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id", "data": null});
    }
    let uid = 端.编解码.lock().取uid(号).unwrap_or_default();
    if uid.is_empty() {
        return json!({"status": "failed", "retcode": 1404,
            "message": format!("不知道 user_id={} 的 uid（先让 TA 发条消息）", 号), "data": null});
    }
    let 条数 = params.get("count").and_then(|v| v.as_i64()).unwrap_or(20);
    let 时间 = params.get("time").and_then(|v| v.as_i64()).unwrap_or(0)
        .max(0)
        .max(
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs() as i64)
                .unwrap_or(0),
        );
    let 随机 = params.get("random").and_then(|v| v.as_i64()).unwrap_or(0);
    let 方向 = params.get("direction").and_then(|v| v.as_bool()).unwrap_or(true);
    let body = 造::构造拉私聊历史(&uid, 时间, 随机, 条数, 方向);
    match oidb::发包(端, 造::命令名_私聊历史, &body, 10.0, true) {
        Ok(r) => {
            let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
            let (事件, 游标) = crate::msgparse::私聊历史转事件(&r.正文, 自号);
            if 游标.get("result").and_then(|v| v.as_i64()).unwrap_or(0) != 0 {
                return json!({"status": "failed",
                    "retcode": 游标.get("result").and_then(|v| v.as_i64()).unwrap_or(1),
                    "message": format!("私聊历史被拒：{}",
                        游标.get("说明").and_then(|v| v.as_str()).unwrap_or("无说明")),
                    "data": {"事件": 事件, "分页": 游标}});
            }
            let 下一页 = 游标.get("下一页").cloned().unwrap_or(json!({}));
            let 完 = 游标.get("is_complete").and_then(|v| v.as_bool()).unwrap_or(false);
            json!({"status": "ok", "retcode": 0, "data": 事件,
                "message": format!("共 {} 条 · 下一页游标 time={} random={} · 到底={}",
                    事件.len(),
                    下一页.get("time").and_then(|v| v.as_i64()).unwrap_or(0),
                    下一页.get("random").and_then(|v| v.as_i64()).unwrap_or(0),
                    完)})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500,
            "message": format!("SsoGetRoamMsg 无应答：{}", e), "data": null}),
    }
}

/// 下载 rkey（0x9067_202）—— 图片/语音 CDN 直链不带 rkey，要单独换。
/// 返回 {类型: (rkey, 过期秒)}。
pub fn 取下载rkey(端: &协议端) -> std::collections::HashMap<u32, (String, i64)> {
    let mut 头 = Vec::new();
    let mut common = Vec::new();
    common.extend(造::变长(1, 1));
    common.extend(造::变长(2, 202));
    头.extend(造::字节段(1, &common));
    let mut scene = Vec::new();
    scene.extend(造::变长(101, 2));
    scene.extend(造::变长(102, 1));
    scene.extend(造::变长(200, 0));
    头.extend(造::字节段(2, &scene));
    let mut client = Vec::new();
    client.extend(造::变长(1, 2));
    头.extend(造::字节段(3, &client));
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, &头));
    let mut 类型们 = Vec::new();
    for t in [10u64, 20, 2] {
        类型们.extend(造::变长(1, t));
    }
    体.extend(造::字节段(4, &类型们));
    let (cmd, body) = 造::构造Oidb(36967, 202, &体, 1);
    let mut 表 = std::collections::HashMap::new();
    if let Ok(r) = oidb::发包(端, &cmd, &body, 10.0, false) {
        if let Ok(外层) = crate::wire_format::线消息::解码(&r.正文) {
            for f in 外层.全部字段() {
                if f.字段号 != 4 {
                    continue;
                }
                if let crate::wire_format::字段值::Bytes(b) = &f.值 {
                    if let Ok(组) = crate::wire_format::线消息::解码(b) {
                        for g in 组.全部字段() {
                            if g.字段号 != 1 {
                                continue;
                            }
                            if let crate::wire_format::字段值::Bytes(bb) = &g.值 {
                                if let Ok(项) = crate::wire_format::线消息::解码(bb) {
                                    let mut 值 = String::new();
                                    let mut 期 = 0i64;
                                    let mut 类 = 0u32;
                                    for k in 项.全部字段() {
                                        match (&k.值, k.字段号) {
                                            (crate::wire_format::字段值::Bytes(v), 1) => {
                                                值 = String::from_utf8_lossy(v).to_string();
                                            }
                                            (crate::wire_format::字段值::Varint(v), 2) => 期 = *v as i64,
                                            (crate::wire_format::字段值::Varint(v), 5) => 类 = *v as u32,
                                            _ => {}
                                        }
                                    }
                                    if !值.is_empty() {
                                        表.insert(类, (值, 期));
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    表
}

/// 换下载 rkey 动作 oidb_fetch_download_rkeys
pub fn 下载rkey(端: &协议端, _params: &serde_json::Value) -> serde_json::Value {
    let 表 = 取下载rkey(端);
    if 表.is_empty() {
        return json!({"status": "failed", "retcode": 1500,
            "message": "0x9067_202 没给 rkey（可能被限流，隔几秒再试）", "data": null});
    }
    // 顺手把 rkey 塞进 msgparse 的缓存（图片解码缺 rkey 时兜底）
    let mut rkey表 = serde_json::Map::new();
    for (k, (v, _)) in &表 {
        rkey表.insert(k.to_string(), json!(v));
    }
    crate::msgparse::设下载rkey(&serde_json::Value::Object(rkey表));
    let 取 = |k: u32| -> String {
        表.get(&k)
            .map(|(v, _)| v.chars().take(12).collect::<String>())
            .unwrap_or_default()
    };
    let mut rkeys = serde_json::Map::new();
    for (k, (v, t)) in &表 {
        rkeys.insert(k.to_string(), json!({"rkey": v, "ttl": t}));
    }
    json!({"status": "ok", "retcode": 0, "data": {
        "rkeys": serde_json::Value::Object(rkeys),
        "私聊图": 取(10), "群图": 取(20), "兜底": 取(2),
    }})
}

/// 取合并转发 get_forward_msg / q_raw_forward —— SsoRecvLongMsg
pub fn 取合并转发(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let res = params.get("id").or_else(|| params.get("res_id")).and_then(|v| v.as_str()).unwrap_or("");
    if res.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "合并转发缺 res_id", "data": null});
    }
    let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);
    let 自己uid = 端.编解码.lock().取uid(自号).unwrap_or_default();
    if 自己uid.is_empty() {
        return json!({"status": "failed", "retcode": 1404, "message": "还不知道自己的 uid", "data": null});
    }
    let body = 造::构造取合并转发(res, &自己uid);
    match oidb::发包(端, 造::命令名_取合并转发, &body, 8.0, true) {
        Ok(r) => {
            // 解转发节点（每条 PushMsgBody → {user_id, nickname, time, raw_message}）
            let 节点们 = 解转发节点们(&r.正文, 自号);
            json!({"status": "ok", "retcode": 0,
                "data": {"messages": 节点们, "字节数": r.正文.len()}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": e.to_string(), "data": null}),
    }
}

/// 合并转发正文里的节点们（RecvLongMsgReq 的 #7 messages 重复字段）
fn 解转发节点们(体: &[u8], 自号: i64) -> Vec<serde_json::Value> {
    let 根 = match crate::wire_format::线消息::解码(体) {
        Ok(x) => x,
        Err(_) => return vec![],
    };
    let mut 出 = Vec::new();
    for f in 根.全部字段() {
        if f.字段号 != 7 {
            continue;
        }
        if let crate::wire_format::字段值::Bytes(b) = &f.值 {
            if let Ok(包) = crate::wire_format::线消息::解码(b) {
                // PushMsgBody{ 1 头{1 uin, 7{6 名}}, 2 内容头{6 时间}, 3 体{1 富文本{2 元素们}} }
                let 头 = 包.全部字段().iter().find(|x| x.字段号 == 1).and_then(|x| match &x.值 {
                    crate::wire_format::字段值::Bytes(bb) => crate::wire_format::线消息::解码(bb).ok(),
                    _ => None,
                });
                let uin = 头.as_ref().and_then(|h| h.取varint(1)).unwrap_or(0);
                let 名 = 头.as_ref().and_then(|h| {
                    h.全部字段().iter().find(|x| x.字段号 == 7).and_then(|x| match &x.值 {
                        crate::wire_format::字段值::Bytes(bb) => crate::wire_format::线消息::解码(bb).ok(),
                        _ => None,
                    })
                }).and_then(|转| 转.取string(6).map(|s| s.to_string())).unwrap_or_default();
                let 内容头 = 包.全部字段().iter().find(|x| x.字段号 == 2).and_then(|x| match &x.值 {
                    crate::wire_format::字段值::Bytes(bb) => crate::wire_format::线消息::解码(bb).ok(),
                    _ => None,
                });
                let 时间 = 内容头.as_ref().and_then(|h| h.取varint(6)).unwrap_or(0);
                // 文本：从 体#1#2 里解元素
                let mut 文本 = String::new();
                if let Some(体) = 包.全部字段().iter().find(|x| x.字段号 == 3).and_then(|x| match &x.值 {
                    crate::wire_format::字段值::Bytes(bb) => crate::wire_format::线消息::解码(bb).ok(),
                    _ => None,
                }) {
                    if let Some(富) = 体.全部字段().iter().find(|x| x.字段号 == 1).and_then(|x| match &x.值 {
                        crate::wire_format::字段值::Bytes(bb) => crate::wire_format::线消息::解码(bb).ok(),
                        _ => None,
                    }) {
                        for e in 富.全部字段() {
                            if e.字段号 != 2 {
                                continue;
                            }
                            if let crate::wire_format::字段值::Bytes(bb) = &e.值 {
                                if let Some(p) = crate::msgparse::解一个元素(bb) {
                                    if let Some(t) = p.get("文本").and_then(|v| v.as_str()) {
                                        文本.push_str(t);
                                    }
                                }
                            }
                        }
                    }
                }
                出.push(json!({
                    "user_id": if uin != 0 { uin as i64 } else { 自号 },
                    "nickname": if 名.is_empty() { uin.to_string() } else { 名 },
                    "time": 时间,
                    "message_id": 0,
                    "raw_message": 文本,
                }));
            }
        }
    }
    出
}

/// 语音转文字 fetch_ptt_text / get_ptt_text / get_record_text
/// 走 pttTrans.TransGroupPttReq / pttTrans.TransC2CPttReq，字段号抄自
/// onebot/proto-defs/ptt-trans.ts，和服务/翻译/语音转写.py 一致。
///
/// 流程：
///   1. 从 SQLite 消息历史按 message_id 取 record 段元数据（_记消息 存进去的）
///   2. 构造 PttTransReq{ 1 type, 2 groupItem, 3 c2cItem }，发元数据
///   3. 解 PttTransResp{ 1 type, 2 groupResult, 3 c2cResult }拿 errCode/text
///
/// md5 是 **hex 字符串**（32 位小写），不是二进制（否则 errCode=-1079）。
/// 异步 push（Event 0x210 subType=61）那条还没做，先跑同步响应。
pub fn 语音转文字(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mid = params.get("message_id").or_else(|| params.get("msg_id")).and_then(|v| v.as_i64());
    let mid = match mid {
        Some(v) => v,
        None => return json!({"status": "failed", "retcode": 1400, "message": "fetch_ptt_text 要 message_id", "data": null}),
    };

    // 1. 从消息历史取 record 段元数据
    let 消息 = match 端.持久.as_ref().and_then(|p| p.查消息(mid)) {
        Some(v) => v,
        None => return json!({"status": "failed", "retcode": 1404,
            "message": format!("消息不存在或还没到（缓存里没 mid={}）", mid), "data": null}),
    };
    let 内容 = 消息.get("内容").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let 段: Vec<serde_json::Value> = if 内容.starts_with('{') {
        serde_json::from_str::<serde_json::Value>(&内容)
            .ok()
            .and_then(|v| v.get("段").and_then(|s| s.as_array()).cloned())
            .unwrap_or_default()
    } else {
        Vec::new()
    };
    let 语音 = 段.iter().find(|s| s.get("类型").and_then(|v| v.as_str()) == Some("record"));
    let r = match 语音 {
        Some(v) => v.clone(),
        None => return json!({"status": "failed", "retcode": 1404,
            "message": "这条消息里没语音段（可能是文本消息）", "data": null}),
    };

    let 是群 = !消息.get("私聊").and_then(|v| v.as_bool()).unwrap_or(false);
    let 发送者 = 消息.get("发送者").and_then(|v| v.as_i64()).unwrap_or(0);
    let 群号 = 消息.get("群号").and_then(|v| v.as_i64()).unwrap_or(0);
    let 自号 = 端.取自己账号().parse::<i64>().unwrap_or(0);

    let 取串 = |k: &str| -> String {
        r.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string()
    };
    let 取数 = |k: &str| -> u64 {
        r.get(k).and_then(|v| v.as_u64()).or_else(|| r.get(k).and_then(|v| v.as_i64()).map(|x| x as u64)).unwrap_or(0)
    };

    // 2. 构造 PttTransReq
    let md5_hex = 取串("md5");
    let uuid = 取串("fileUuid");
    let 体 = if 是群 {
        let item = {
            let mut 出 = Vec::new();
            出.extend(造::含零变长(1, mid as u64));
            出.extend(造::含零变长(2, 发送者 as u64));
            出.extend(造::含零变长(3, 群号 as u64));
            出.extend(造::含零变长(4, 取数("fileId")));
            出.extend(造::字节段(5, md5_hex.as_bytes()));
            出.extend(造::含零变长(6, 取数("duration")));
            出.extend(造::含零变长(7, 取数("fileSize")));
            出.extend(造::含零变长(8, 取数("voiceFormat")));
            出.extend(造::字节段(9, uuid.as_bytes()));
            出.extend(造::含零变长(10, 0)); // eventType
            出
        };
        let mut 出 = Vec::new();
        出.extend(造::含零变长(1, 1)); // type=1 群
        出.extend(造::字节段(2, &item));
        出
    } else {
        let item = {
            let mut 出 = Vec::new();
            出.extend(造::含零变长(1, mid as u64));
            出.extend(造::含零变长(2, 发送者 as u64));
            出.extend(造::含零变长(3, 自号 as u64));
            出.extend(造::字节段(4, uuid.as_bytes()));
            出.extend(造::含零变长(5, 取数("duration")));
            出.extend(造::含零变长(6, 取数("fileSize")));
            出.extend(造::含零变长(7, 取数("voiceFormat")));
            出.extend(造::含零变长(8, 0)); // eventType
            出.extend(造::字节段(9, md5_hex.as_bytes()));
            出
        };
        let mut 出 = Vec::new();
        出.extend(造::含零变长(1, 2)); // type=2 c2c
        出.extend(造::字节段(3, &item));
        出
    };

    let cmd = if 是群 { "pttTrans.TransGroupPttReq" } else { "pttTrans.TransC2CPttReq" };

    // 3. 发包 + 等应答（非 OIDB 协议，裸=true 不剥 OidbBase）
    let r = match oidb::发包(端, cmd, &体, 10.0, true) {
        Ok(v) => v,
        Err(e) => return json!({"status": "failed", "retcode": 1500,
            "message": format!("{} 无应答：{}", cmd, e), "data": null}),
    };

    // 4. 解 PttTransResp{ 1 type, 2 groupResult, 3 c2cResult }
    let 根 = match 线消息::解码(&r.正文) {
        Ok(v) => v,
        Err(_) => return json!({"status": "failed", "retcode": 1500,
            "message": format!("{} 回包解不开", cmd), "data": null}),
    };
    let 类型 = 根.取varint(1).unwrap_or(0);
    let 容号 = if 类型 == 1 { 2 } else { 3 };
    let 容 = 根.取bytes(容号);
    let 容 = match 容 {
        Some(v) => v,
        None => return json!({"status": "failed", "retcode": 1500,
            "message": format!("{} 回包缺 groupResult/c2cResult", cmd), "data": null}),
    };
    let 内 = match 线消息::解码(容) {
        Ok(v) => v,
        Err(_) => return json!({"status": "failed", "retcode": 1500,
            "message": format!("{} 回包内层解不开", cmd), "data": null}),
    };
    let err = 内.取varint(2).unwrap_or(0) as i64;
    let 文号 = if 类型 == 1 { 9 } else { 8 };
    let text = 内.取string(文号).unwrap_or("").to_string();

    if err != 0 {
        return json!({"status": "failed", "retcode": err,
            "message": format!("{} 被拒 errCode={}", cmd, err), "data": null});
    }
    json!({"status": "ok", "retcode": 0,
        "data": {"text": text, "errCode": 0, "mid": mid, "是群": 是群}})
}

// ============ 第 2 批：群管查询域 ============
// 对应 Python 接口/群管.py。先做纯 OIDB 的，网页抓取型（荣誉/签到）单独拎。

/// 群成员列表原始 get_group_member_list_raw（0xfe7_3 原始结构，调试用）
/// 对应 Python 群管.py 的 群成员列表原始。Rust 构造群成员列表 已有。
pub fn 取群成员列表原始(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    let (cmd, body) = 造::构造群成员列表(群号, &[]);
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&线消息::解码(&r.正文)
                .unwrap_or_else(|_| 线消息::new()))}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("群成员列表被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500,
            "message": format!("{}", e), "data": null}),
    }
}

/// 管理权限 oidb_get_admin_permissions / get_group_admin_permissions（0x9164_2，要管理员）
/// 对应 Python 群管.py 的 管理权限（单人）/ 群管权限查询（多人）。
/// 两者都是 0x9164_2；区别是后者支持 user_ids 多人。回原始结构（字段号没映射成人名，如实给整树）。
pub fn 取管理权限(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    if 群号 == 0 {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id", "data": null});
    }
    // 单人 user_id 或多人 user_ids
    let mut uins: Vec<i64> = Vec::new();
    if let Some(u) = params.get("user_id").and_then(|v| v.as_i64()) {
        if u != 0 { uins.push(u); }
    }
    if let Some(list) = params.get("user_ids").and_then(|v| v.as_array()) {
        for x in list {
            if let Some(u) = x.as_i64() { if u != 0 { uins.push(u); } }
        }
    }
    if uins.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 user_id 或 user_ids", "data": null});
    }
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    for u in &uins {
        体.extend(造::字节段(2, u.to_string().as_bytes()));
    }
    let (cmd, body) = 造::构造Oidb(0x9164, 2, &体, 0);
    match oidb::发包(端, &cmd, &body, 8.0, true) {
        Ok(r) if r.业务码 == 0 => json!({"status": "ok", "retcode": 0,
            "data": oidb::线消息转字典(&线消息::解码(&r.正文)
                .unwrap_or_else(|_| 线消息::new()))}),
        Ok(r) => json!({"status": "failed", "retcode": r.业务码,
            "message": format!("管理权限被拒：{}", r.文案), "data": null}),
        Err(e) => json!({"status": "failed", "retcode": 1500,
            "message": format!("{}", e), "data": null}),
    }
}

// ================================ 查询域延伸（2026-12-10 搬）：表情回应/机器人号段/反应汇总/AI 语音 ================================

/// 机器人 uin 段位配置 oidb_fetch_robot_uin_ranges —— FetchRobotUinRanges 0x496_0。
/// 请求 {#5 justFetchMsgConfig=1, #6 type=1, #7 version, #8 aioKeywordVersion}。
/// 回包 #4 段位配置、#5 关键字表（原样给）。
pub fn 机器人号段(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    use crate::wire_format::字段值;
    let mut 体 = Vec::new();
    体.extend(造::变长(5, 1));
    体.extend(造::变长(6, params.get("type").and_then(|v| v.as_u64()).unwrap_or(1)));
    体.extend(造::变长(7, params.get("version").and_then(|v| v.as_u64()).unwrap_or(0)));
    体.extend(造::变长(8, params.get("aio_keyword_version").and_then(|v| v.as_u64()).unwrap_or(0)));
    let (cmd, 外壳) = 造::构造Oidb(1174, 0, &体, 0);
    match oidb::发包(端, &cmd, &外壳, 8.0, true) {
        Ok(r) => {
            let 根 = match 线消息::解码(&r.正文) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "0x496_0 回包解不开", "data": null}) };
            let mut 码 = 0u64;
            let mut 正文 = Vec::new();
            for f in 根.全部字段() {
                match (f.字段号, &f.值) {
                    (3, 字段值::Varint(v)) => 码 = *v,
                    (4, 字段值::Bytes(b)) => 正文 = b.clone(),
                    _ => {}
                }
            }
            if 码 != 0 {
                return json!({"status": "failed", "retcode": 码, "message": format!("机器人号段被拒（业务码={}）", 码), "data": null});
            }
            json!({"status": "ok", "retcode": 0, "data": 转字典(&正文, 0)})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("0x496_0 无应答：{}", e), "data": null}),
    }
}

/// 群里的 AI 语音包列表 oidb_fetch_ai_voice_list —— 0x929d_0（带保留位）。
/// 体只要 {2: 1}，回 {1: 分类[]{2: 声音[]{1 voiceId, 3 试听 wav 直链}}}。
pub fn AI语音列表(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    use crate::wire_format::字段值;
    let 体 = 造::变长(2, params.get("chat_type").and_then(|v| v.as_u64()).unwrap_or(1));
    let (cmd, 外壳) = 造::构造Oidb(37533, 0, &体, 1);
    match oidb::发包(端, &cmd, &外壳, 10.0, true) {
        Ok(r) => {
            let 根 = match 线消息::解码(&r.正文) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "0x929d_0 回包解不开", "data": null}) };
            let mut 码 = 0u64;
            let mut 正文 = Vec::new();
            for f in 根.全部字段() {
                match (f.字段号, &f.值) {
                    (3, 字段值::Varint(v)) => 码 = *v,
                    (4, 字段值::Bytes(b)) => 正文 = b.clone(),
                    _ => {}
                }
            }
            if 码 != 0 {
                return json!({"status": "failed", "retcode": 码, "message": format!("AI 语音列表被拒（业务码={}）", 码), "data": null});
            }
            let 树 = 转字典(&正文, 0);
            let mut 出 = Vec::new();
            if let Some(分类们) = 树.get("1").and_then(|v| v.as_array()) {
                for 分类 in 分类们 {
                    if let Some(声音们) = 分类.get("2").and_then(|v| v.as_array()) {
                        for 声音 in 声音们 {
                            let 号 = 声音.get("1").and_then(|v| v.as_array()).and_then(|a| a.first()).and_then(|v| v.as_str()).unwrap_or("");
                            if 号.is_empty() { continue; }
                            let 试听 = 声音.get("3").and_then(|v| v.as_array()).and_then(|a| a.first()).and_then(|v| v.as_str()).unwrap_or("");
                            出.push(json!({"voice_id": 号, "sample_url": 试听}));
                        }
                    }
                }
            }
            let 条数 = 出.len();
            json!({"status": "ok", "retcode": 0, "data": {"voices": 出, "条数": 条数, "结构": if 条数 == 0 { 树 } else { serde_json::Value::Null }}})
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("0x929d_0 无应答：{}", e), "data": null}),
    }
}

/// AI 语音合成 oidb_fetch_ai_voice —— 0x929b_0（带保留位）。
/// req {1 群号, 2 voiceId, 3 文本, 4 chatType, 5 {1 sessionId}}。
/// 回包里是服务器 amr 媒体索引（4#1#1#1#1 文件信息、4#1#1#2 fileUuid）。要真取回 amr 还得走 0x12a9_200 下载。
pub fn AI语音合成(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    use crate::wire_format::字段值;
    let 文 = params.get("text").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    let 声音 = params.get("voice_id").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
    if 文.is_empty() || 声音.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 text / voice_id（voice_id 用 oidb_fetch_ai_voice_list 拿）", "data": null});
    }
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 群号 as u64));
    体.extend(造::字节段(2, 声音.as_bytes()));
    体.extend(造::字节段(3, 文.as_bytes()));
    体.extend(造::变长(4, params.get("chat_type").and_then(|v| v.as_u64()).unwrap_or(1)));
    体.extend(造::字节段(5, &造::字节段(1, params.get("session_id").and_then(|v| v.as_str()).unwrap_or("0").as_bytes())));
    let (cmd, 外壳) = 造::构造Oidb(37531, 0, &体, 1);
    match oidb::发包(端, &cmd, &外壳, 20.0, true) {
        Ok(r) => {
            let 根 = match 线消息::解码(&r.正文) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "0x929b_0 回包解不开", "data": null}) };
            let mut 码 = 0u64;
            let mut 正文 = Vec::new();
            for f in 根.全部字段() {
                match (f.字段号, &f.值) {
                    (3, 字段值::Varint(v)) => 码 = *v,
                    (4, 字段值::Bytes(b)) => 正文 = b.clone(),
                    _ => {}
                }
            }
            if 码 != 0 {
                return json!({"status": "failed", "retcode": 码, "message": format!("AI 语音合成被拒（业务码={}）", 码), "data": null});
            }
            let 结构 = 转字典(&正文, 0);
            // 实测层级：4[0]#1[0]#1[0]#1[0] = {1 文件信息{1 字节,2 md5,3 sha1,4 文件名,5 类型}, 2 fileUuid, 4 时间, 5 ttl, 7 appId}
            let 节 = 结构.get("4").and_then(|v| v.as_array()).and_then(|a| a.first())
                .and_then(|v| v.get("1")).and_then(|v| v.as_array()).and_then(|a| a.first())
                .and_then(|v| v.get("1")).and_then(|v| v.as_array()).and_then(|a| a.first());
            let 取链 = |节: &serde_json::Value, 键: &str| -> serde_json::Value {
                节.get(键).and_then(|v| v.as_array()).and_then(|a| a.first()).cloned().unwrap_or(serde_json::Value::Null)
            };
            match 节 {
                Some(节) => {
                    let 文件 = 节.get("1").and_then(|v| v.as_array()).and_then(|a| a.first()).cloned().unwrap_or(json!({}));
                    let mut 信息 = json!({
                        "size": 取链(&文件, "1"), "md5": 取链(&文件, "2"), "sha1": 取链(&文件, "3"),
                        "name": 取链(&文件, "4"), "file_uuid": 取链(节, "2"),
                        "time": 取链(节, "4"), "ttl": 取链(节, "5"), "app_id": 取链(节, "7"), "node": 节
                    });
                    信息["voice_id"] = json!(声音);
                    信息["备注"] = json!("只拿到媒体索引；要真把 amr 取回来还得走 0x12a9_200 下载（node 已附在返回里）");
                    json!({"status": "ok", "retcode": 0, "data": 信息})
                }
                None => json!({"status": "failed", "retcode": 1500, "message": "合成回包结构没认出来", "data": {"结构": 结构}}),
            }
        }
        Err(e) => json!({"status": "failed", "retcode": 1500, "message": format!("0x929b_0 无应答（合成可能要等十几秒）：{}", e), "data": null}),
    }
}

#[cfg(test)]
mod 测试查询延伸 {
    use super::*;

    #[test]
    fn 测试机器人号段构造() {
        let mut 体 = Vec::new();
        体.extend(造::变长(5, 1));
        体.extend(造::变长(6, 1));
        体.extend(造::变长(7, 0));
        体.extend(造::变长(8, 0));
        let (cmd, 外壳) = 造::构造Oidb(1174, 0, &体, 0);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x496_0");
        let m = 线消息::解码(&外壳).unwrap();
        assert_eq!(m.取varint(1), Some(1174));
        let body = 线消息::解码(m.取bytes(4).unwrap()).unwrap();
        assert_eq!(body.取varint(5), Some(1)); // justFetchMsgConfig 在 body 内
    }

    #[test]
    fn 测试AI语音列表保留位() {
        let 体 = 造::变长(2, 1);
        let (cmd, 外壳) = 造::构造Oidb(37533, 0, &体, 1);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x929d_0");
        let m = 线消息::解码(&外壳).unwrap();
        assert_eq!(m.取varint(12), Some(1)); // AI 语音要带保留位
    }

    #[test]
    fn 测试AI语音合成构造() {
        let mut 体 = Vec::new();
        体.extend(造::变长(1, 123));
        体.extend(造::字节段(2, "voiceX".as_bytes()));
        体.extend(造::字节段(3, "你好".as_bytes()));
        体.extend(造::变长(4, 1));
        体.extend(造::字节段(5, &造::字节段(1, b"0")));
        let (cmd, 外壳) = 造::构造Oidb(37531, 0, &体, 1);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x929b_0");
        let m = 线消息::解码(&外壳).unwrap();
        assert_eq!(m.取varint(12), Some(1));
        let body = 线消息::解码(m.取bytes(4).unwrap()).unwrap();
        assert_eq!(body.取string(2), Some("voiceX"));
        assert_eq!(body.取varint(1), Some(123));
    }
}

// ================================ 语音转码（decode_voice / voice_to_wav）：SILK_V3 → WAV ================================

/// 本地语音缓存查找（照 Python _本地音频路径）：按 md5 命中 nt_data/Ptt/**/Ori。
/// 只认原始语音后缀（.amr/.silk/.slk），转码出的 .wav 不反过来当源。
fn _本地音频路径(名: &str) -> String {
    let md5 = std::path::Path::new(名).file_stem().map(|s| s.to_string_lossy().to_lowercase()).unwrap_or_default();
    let mut 候选: Vec<String> = Vec::new();
    let 家 = std::env::var("HOME").unwrap_or_default();
    let 模式们 = [
        format!("{}/.config/QQ/nt_qq_*/nt_data/Ptt/**/Ori", 家),
        format!("{}/.config-*/QQ/nt_qq_*/nt_data/Ptt/**/Ori", 家),
    ];
    for 模式 in 模式们 {
        let 匹配 = match glob::glob(&format!("{}/{}*", 模式, md5)) { Ok(g) => g, Err(_) => continue };
        for 路 in 匹配.flatten() {
            let 扩 = 路.extension().map(|s| s.to_string_lossy().to_lowercase()).unwrap_or_default();
            if 扩 != "amr" && 扩 != "silk" && 扩 != "slk" { continue; }
            if 路.metadata().map(|m| m.len() > 0).unwrap_or(false) {
                候选.push(路.to_string_lossy().to_string());
            }
        }
    }
    候选.into_iter().next().unwrap_or_default()
}

/// 语音转码 decode_voice / voice_to_wav —— SILK_V3 → WAV。
/// 参数：file / md5 / path 任一个（file 形如 <md5>.amr，path 给绝对路径）；out 可选输出路径。
/// 返回 {path, url, size, seconds}。
pub fn 语音转码(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let mut 路 = params.get("path").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if 路.is_empty() {
        let 名 = params.get("file").or_else(|| params.get("md5")).and_then(|v| v.as_str()).unwrap_or("");
        if 名.is_empty() {
            return json!({"status": "failed", "retcode": 1400, "message": "缺 file / md5 / path", "data": null});
        }
        路 = _本地音频路径(名);
    }
    if 路.is_empty() || !std::path::Path::new(&路).exists() {
        return json!({"status": "failed", "retcode": 1404, "message": "本地找不到这个语音（QQ 要先收下并落盘）", "data": null});
    }
    let 数据 = match std::fs::read(&路) { Ok(d) => d, Err(e) => return json!({"status": "failed", "retcode": 1500, "message": format!("读语音失败：{}", e), "data": null}) };
    let wav = match crate::silk::转wav(&数据) { Ok(w) => w, Err(e) => return json!({"status": "failed", "retcode": 1500, "message": format!("转码失败：{}", e), "data": null}) };
    let 出 = params.get("out").and_then(|v| v.as_str()).map(|s| s.to_string()).unwrap_or_else(|| {
        let p = std::path::Path::new(&路);
        p.with_extension("wav").to_string_lossy().to_string()
    });
    if let Err(e) = std::fs::write(&出, &wav) {
        return json!({"status": "failed", "retcode": 1500, "message": format!("写 WAV 失败：{}", e), "data": null});
    }
    let 秒 = crate::silk::时长(&数据).unwrap_or(0.0);
    let _ = 端;
    json!({"status": "ok", "retcode": 0, "data": {
        "path": 出, "url": format!("file://{}", 出), "size": wav.len(), "seconds": 秒
    }})
}
