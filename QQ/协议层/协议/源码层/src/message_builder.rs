//! 消息包构造器 - 构造 NT 消息发送包
//!
//! 对应 Python 的 编解码/消息构造.py。
//! 字段号全部照 Python/实测抓包对过，别乱动：
//!   MessageSvc.PbSendMsg:
//!     #1 routingHead · #2 contentHead · #3 messageBody · #4 客户端序号 ·
//!     #5 随机 · #12 ctrl{ 1 时间戳 }
//!   RichText.elems 是 **repeated #2**（每个 Elem 各占一条）。
//!   MessageBody{ 1: richText }。

use crate::wire_format::{线消息, 字段, 字段值, 线格式类型};

pub const 命令名: &str = "MessageSvc.PbSendMsg";
pub const 命令名_群撤回: &str = "trpc.msg.msg_svc.MsgService.SsoGroupRecallMsg";
pub const 命令名_私聊撤回: &str = "trpc.msg.msg_svc.MsgService.SsoC2CRecallMsg";
pub const 命令名_群历史: &str = "trpc.msg.register_proxy.RegisterProxy.SsoGetGroupMsg";
pub const 命令名_已读上报: &str = "trpc.msg.msg_svc.MsgService.SsoReadedReport";
pub const 命令名_私聊按序号: &str = "trpc.msg.register_proxy.RegisterProxy.SsoGetC2cMsg";
pub const 命令名_私聊历史: &str = "trpc.msg.register_proxy.RegisterProxy.SsoGetRoamMsg";
pub const 命令名_取合并转发: &str = "trpc.group.long_msg_interface.MsgService.SsoRecvLongMsg";

const _C2C_CMD: u64 = 11;
const _OIDB_CMD_前缀: &str = "OidbSvcTrpcTcp.";

// ================================ 低层编码 ================================

/// 变长整数编码（varint）
pub fn 变长编码(mut 值: u64) -> Vec<u8> {
    let mut 出 = Vec::new();
    loop {
        let b = (值 & 0x7F) as u8;
        值 >>= 7;
        if 值 == 0 {
            出.push(b);
            break;
        }
        出.push(b | 0x80);
    }
    出
}

/// 写一个 varint 字段（值 0 时不写 —— 贴近 protobuf 惯例）
pub fn 变长(号: u64, 值: u64) -> Vec<u8> {
    if 值 == 0 {
        return Vec::new();
    }
    含零变长(号, 值)
}

/// 写一个**允许为 0** 的 varint 字段（关全员禁言 state=0 这种"0 即指令"的场合用）
pub fn 含零变长(号: u64, 值: u64) -> Vec<u8> {
    let mut 出 = 变长编码((号 << 3) | 0);
    出.extend(变长编码(值));
    出
}

/// 写一个 length-delimited 字段（空数据不写）
pub fn 字节段(号: u64, 数据: &[u8]) -> Vec<u8> {
    if 数据.is_empty() {
        return Vec::new();
    }
    含空字节(号, 数据)
}

/// 写一个**允许为空**的 length-delimited 字段（清空群名片这类"空值即清除"用）
pub fn 含空字节(号: u64, 数据: &[u8]) -> Vec<u8> {
    let mut 出 = 变长编码((号 << 3) | 2);
    出.extend(变长编码(数据.len() as u64));
    出.extend_from_slice(数据);
    出
}

/// Elem{ text: TextElem{ 1: 文本 } }
pub fn 文本元素(文本: &str) -> Vec<u8> {
    字节段(1, &字节段(1, 文本.as_bytes()))
}

/// Elem{ 51: LightApp{ 1: 0x01 + deflate(JSON) } } —— 卡片/小程序/合并转发预览卡
pub fn 卡片元素(载荷: &str) -> Vec<u8> {
    use flate2::write::DeflateEncoder;
    use flate2::Compression;
    use std::io::Write;
    let mut 压 = DeflateEncoder::new(Vec::new(), Compression::best());
    let _ = 压.write_all(载荷.as_bytes());
    let 压字节 = 压.finish().unwrap_or_default();
    let mut 数据 = vec![0x01];
    数据.extend(压字节);
    字节段(51, &字节段(1, &数据))
}

// ================================ Oidb 外壳 ================================

/// OidbBase{ 1: command, 2: subCommand, 4: body, 12: 保留 }
/// `保留` 置 1 的场合（0xfe1_2 / 0xfe5_2 这类 uinForm）不能漏，漏了恒回业务码。
pub fn 构造Oidb(命令: u64, 子命令: u64, body: &[u8], 保留: u64) -> (String, Vec<u8>) {
    let mut 内 = Vec::new();
    内.extend(变长(1, 命令));
    内.extend(变长(2, 子命令));
    内.extend(字节段(4, body));
    内.extend(变长(12, 保留));
    (format!("{}0x{:x}_{}", _OIDB_CMD_前缀, 命令, 子命令), 内)
}

// ================================ 发送请求 ================================

fn _路由和内容头(群号: Option<i64>, 用户号: Option<i64>, 对方uid: &str) -> (Vec<u8>, Vec<u8>) {
    if let Some(gid) = 群号 {
        let 路由 = 字节段(2, &变长(1, gid as u64));
        let 内容头 = 变长(1, 1);
        (路由, 内容头)
    } else {
        let mut 路由内 = 变长(1, 用户号.unwrap_or(0) as u64);
        if !对方uid.is_empty() {
            路由内.extend(字节段(2, 对方uid.as_bytes()));
        }
        let 路由 = 字节段(1, &路由内);
        let mut 内容头 = 变长(1, 1);
        内容头.extend(变长(3, _C2C_CMD));
        (路由, 内容头)
    }
}

/// 纯文本发送请求（MessageSvc.PbSendMsg）
pub fn 构造请求(
    文本: &str,
    群号: Option<i64>,
    用户号: Option<i64>,
    对方uid: &str,
    随机: u64,
    客户端序号: u64,
    时间戳: u64,
) -> Vec<u8> {
    let (路由, 内容头) = _路由和内容头(群号, 用户号, 对方uid);
    let 元素 = 文本元素(文本);
    let 富文本 = 字节段(2, &元素); // RichText{ elems = 2 }
    let 消息体 = 字节段(1, &富文本); // MessageBody{ richText = 1 }
    let mut 出 = Vec::new();
    出.extend(字节段(1, &路由));
    出.extend(字节段(2, &内容头));
    出.extend(字节段(3, &消息体));
    出.extend(变长(4, 客户端序号));
    出.extend(变长(5, 随机));
    出.extend(字节段(12, &变长(1, 时间戳))); // ctrl{ msgFlag }
    出
}

/// 多段元素发送请求。`元素们` 是若干**已编好的 Elem 字节**。
/// **RichText.elems 是 repeated，每个元素各占一个 #2**。
pub fn 构造请求多段(
    元素们: &[Vec<u8>],
    群号: Option<i64>,
    用户号: Option<i64>,
    对方uid: &str,
    随机: u64,
    客户端序号: u64,
    时间戳: u64,
) -> Vec<u8> {
    let (路由, 内容头) = _路由和内容头(群号, 用户号, 对方uid);
    let mut 富文本 = Vec::new();
    for 元素 in 元素们 {
        富文本.extend(字节段(2, 元素)); // RichText{ elems = 2 × N }
    }
    let 消息体 = 字节段(1, &富文本);
    let mut 出 = Vec::new();
    出.extend(字节段(1, &路由));
    出.extend(字节段(2, &内容头));
    出.extend(字节段(3, &消息体));
    出.extend(变长(4, 客户端序号));
    出.extend(变长(5, 随机));
    出.extend(字节段(12, &变长(1, 时间戳)));
    出
}

/// 从 PbSendMsg 请求体读回 客户端序号(#4)/随机(#5)/时间(#12#1) —— 私聊撤回的唯一凭据。
pub fn 取发送参数(体: &[u8]) -> serde_json::Value {
    let mut 客户端序号 = 0u64;
    let mut 随机 = 0u64;
    let mut 时间 = 0u64;
    if let Ok(根) = 线消息::解码(体) {
        for f in 根.全部字段() {
            match (&f.值, f.字段号) {
                (字段值::Varint(v), 4) => 客户端序号 = *v,
                (字段值::Varint(v), 5) => 随机 = *v,
                (字段值::Bytes(b), 12) => {
                    if let Ok(内) = 线消息::解码(b) {
                        if let Some(v) = 内.取varint(1) {
                            时间 = v;
                        }
                    }
                }
                _ => {}
            }
        }
    }
    serde_json::json!({
        "客户端序号": 客户端序号,
        "随机": 随机,
        "时间": 时间,
    })
}

/// 解 SendMessageResponse：
/// #1 result · #2 errMsg · #3 timestamp1 · #11 groupSequence · #14 privateSequence
pub fn 解发送回包(体: &[u8]) -> serde_json::Value {
    let mut 结果 = 0u64;
    let mut 说明 = String::new();
    let mut 时间 = 0u64;
    let mut 群序号 = 0u64;
    let mut 私聊序号 = 0u64;
    if let Ok(根) = 线消息::解码(体) {
        for f in 根.全部字段() {
            match (&f.值, f.字段号) {
                (字段值::Varint(v), 1) => 结果 = *v,
                (字段值::Varint(v), 3) => 时间 = *v,
                (字段值::Varint(v), 11) => 群序号 = *v,
                (字段值::Varint(v), 14) => 私聊序号 = *v,
                (字段值::Bytes(b), 2) => 说明 = String::from_utf8_lossy(b).to_string(),
                _ => {}
            }
        }
    }
    serde_json::json!({
        "result": 结果,
        "errMsg": 说明,
        "时间": 时间,
        "群序号": 群序号,
        "私聊序号": 私聊序号,
    })
}

// ================================ 撤回 ================================

/// 群消息撤回。序号 = MsgPush 元信息 #5（message_seq），不是 message_id。
pub fn 构造群撤回(群号: i64, 序号: i64) -> Vec<u8> {
    let mut 信息 = Vec::new();
    信息.extend(变长(1, 序号 as u64));
    信息.extend(变长(2, 0));
    信息.extend(变长(3, 0));
    let mut 出 = Vec::new();
    出.extend(变长(1, 1));
    出.extend(变长(2, 群号 as u64));
    出.extend(字节段(3, &信息));
    出.extend(字节段(4, &变长(1, 0)));
    出
}

/// 私聊撤回。字段位置逐字节对过 QQ 自己的包（cap-000969.bin）：
///   #1 type · #3 targetUid · #4 info · #5 settings{1:0,2:0} · #6 = 0
///   info: #1 客户端序号 #2 随机 #3 消息号 #4 时间 #5=0 #6 序号
///   消息号 = (0x1000000 << 32) | (随机 & 0xFFFFFFFF)
pub fn 构造私聊撤回(
    目标uid: &str,
    序号: i64,
    random: i64,
    时间: i64,
    客户端序号: i64,
) -> Vec<u8> {
    let mut 信息 = Vec::new();
    信息.extend(含零变长(1, 客户端序号 as u64));
    信息.extend(变长(2, random as u64));
    信息.extend(变长(3, (0x1000000 << 32) | ((random as u64) & 0xFFFFFFFF)));
    信息.extend(变长(4, 时间 as u64));
    信息.extend(含零变长(5, 0));
    信息.extend(变长(6, 序号 as u64));
    let mut 设置 = Vec::new();
    设置.extend(含零变长(1, 0));
    设置.extend(含零变长(2, 0));
    let mut 出 = Vec::new();
    出.extend(变长(1, 1));
    出.extend(字节段(3, 目标uid.as_bytes()));
    出.extend(字节段(4, &信息));
    出.extend(字节段(5, &设置));
    出.extend(含零变长(6, 0));
    出
}

// ================================ 历史/已读 ================================

/// 拉 [起序号, 止序号] 群消息。一包一段，调用方自己切片（别撞频率限制）。
pub fn 构造拉群历史(群号: i64, 起序号: i64, 止序号: i64) -> Vec<u8> {
    let mut 信息 = Vec::new();
    信息.extend(变长(1, 群号 as u64));
    信息.extend(变长(2, 起序号 as u64));
    信息.extend(变长(3, 止序号 as u64));
    let mut 出 = Vec::new();
    出.extend(字节段(1, &信息));
    出.extend(变长(2, 1));
    出
}

/// 已读上报。群们 [(群号, lastReadSeq)]；私聊们 [(uid, lastReadTime, lastReadSeq)]。
/// 请求 #1 群列表{1 群号, 2 序号}、#2 私聊列表{2 uid, 3 时间, 4 序号}
pub fn 构造已读上报(群们: &[(i64, i64)], 私聊们: &[(String, i64, i64)]) -> Vec<u8> {
    let mut 出 = Vec::new();
    for (群号, 序号) in 群们 {
        let mut 条 = Vec::new();
        条.extend(变长(1, *群号 as u64));
        条.extend(变长(2, (*序号).max(0) as u64));
        出.extend(字节段(1, &条));
    }
    for (uid, 时间, 序号) in 私聊们 {
        let mut 条 = Vec::new();
        条.extend(字节段(2, uid.as_bytes()));
        条.extend(变长(3, (*时间).max(0) as u64));
        条.extend(变长(4, (*序号).max(0) as u64));
        出.extend(字节段(2, &条));
    }
    出
}

/// 私聊按「会话序号」取一段（SsoGetC2cMsg）：#2 uid · #3 起 · #4 止
pub fn 构造私聊按序号(对方uid: &str, 起序号: i64, 止序号: i64) -> Vec<u8> {
    let mut 出 = Vec::new();
    出.extend(字节段(2, 对方uid.as_bytes()));
    出.extend(变长(3, 起序号.max(0) as u64));
    出.extend(变长(4, 止序号.max(1) as u64));
    出
}

/// 私聊漫游历史（SsoGetRoamMsg）：#1 uid · #2 时间游标 · #3 随机游标 · #4 条数 · #5 方向
pub fn 构造拉私聊历史(对方uid: &str, 时间: i64, 随机: i64, 条数: i64, 方向: bool) -> Vec<u8> {
    let mut 出 = Vec::new();
    出.extend(字节段(1, 对方uid.as_bytes()));
    出.extend(变长(2, 时间 as u64));
    出.extend(变长(3, 随机 as u64));
    出.extend(变长(4, 条数.clamp(1, 200) as u64));
    出.extend(变长(5, if 方向 { 1 } else { 0 }));
    出
}

/// 取合并转发（SsoRecvLongMsg）：#1{1{1 自己uid}} · #2 resId · #3 acquire · #15 settings
pub fn 构造取合并转发(res_id: &str, 自己uid: &str) -> Vec<u8> {
    let mut 内 = Vec::new();
    内.extend(字节段(1, &字节段(1, 自己uid.as_bytes())));
    内.extend(字节段(2, res_id.as_bytes()));
    内.extend(变长(3, 1));
    let mut 设置 = Vec::new();
    设置.extend(变长(1, 2));
    设置.extend(变长(2, 0));
    设置.extend(变长(3, 0));
    设置.extend(变长(4, 0));
    let mut 出 = Vec::new();
    出.extend(字节段(1, &内));
    出.extend(字节段(15, &设置));
    出
}

// ================================ 常用 OIDB 构造 ================================

/// 戳一戳 SendPoke：0xed3_1 { 1 uin, 2 groupUin, 5 friendUin, 6 ext }
pub fn 构造戳一戳(目标uin: i64, 群号: Option<i64>) -> (String, Vec<u8>) {
    let 群 = 群号.unwrap_or(0);
    let mut poke = Vec::new();
    poke.extend(变长(1, 目标uin as u64));
    poke.extend(变长(2, 群 as u64));
    poke.extend(变长(5, if 群 == 0 { 目标uin as u64 } else { 0 }));
    poke.extend(变长(6, 0));
    构造Oidb(3795, 1, &poke, 0)
}

/// 群成员列表 FetchGroupMemberListPage：0xfe7_3 { 1 群号, 4 字段开关, 15 cookie }
pub fn 构造群成员列表(群号: i64, cookie: &[u8]) -> (String, Vec<u8>) {
    let mut 体 = 变长(1, 群号 as u64);
    let mut 开关 = Vec::new();
    // _成员字段开关：Python 里是 10..201 全开
    for 号 in (10u64..=201).step_by(10) {
        开关.extend(变长(号, 1));
    }
    体.extend(字节段(4, &开关));
    if !cookie.is_empty() {
        体.extend(字节段(15, cookie));
    }
    构造Oidb(4071, 3, &体, 0)
}

/// 群详情 FetchGroupDetail 0x88d_0 { 1: { 1 群号, 2 flags } }
pub fn 构造群详情(群号: i64, flags: u64) -> (String, Vec<u8>) {
    let mut 体内 = Vec::new();
    体内.extend(变长(1, 群号 as u64));
    体内.extend(变长(2, flags));
    let 体 = 字节段(1, &体内);
    构造Oidb(2189, 0, &体, 0)
}

/// 名片获赞 GetLike 0x7ed：sub 13=查自己 / 12=查别人
pub fn 构造取获赞(uid: &str, start: i64, limit: i64, 查自己: bool) -> (String, Vec<u8>) {
    let mut 体 = Vec::new();
    体.extend(字节段(1, uid.as_bytes()));
    体.extend(变长(2, 1));
    体.extend(变长(3, 1));
    体.extend(变长(4, 0));
    体.extend(变长(21, 1));
    体.extend(变长(22, start as u64));
    体.extend(变长(23, limit as u64));
    构造Oidb(2029, if 查自己 { 13 } else { 12 }, &体, 0)
}

/// 英译中 0x990_2
pub fn 构造翻译(en: &str, zh: &str, 词们: &[String]) -> (String, Vec<u8>) {
    let mut 翻译体 = Vec::new();
    翻译体.extend(字节段(1, en.as_bytes()));
    翻译体.extend(字节段(2, zh.as_bytes()));
    for 词 in 词们 {
        翻译体.extend(字节段(3, 词.as_bytes()));
    }
    let mut 体 = Vec::new();
    体.extend(字节段(2, &翻译体));
    体.extend(变长(10, 1));
    体.extend(变长(12, 1));
    构造Oidb(0x990, 2, &体, 0)
}

/// repeated varint —— **不打包**：每个元素自己带一个 tag。
/// 踩过的坑：按 protobuf 惯例写成 packed（一个长度 + 一串 varint），
/// 服务端直接回 160101004（看着像"接口没权限"，其实是它按非 packed 解析，
/// 把长度字节当成了元素）。参照物是逐元素写 tag 的。
fn _重复(号: u64, 值们: &[u64]) -> Vec<u8> {
    let mut 出 = Vec::new();
    for &v in 值们 {
        出.extend(变长(号, v));
    }
    出
}

/// 好友列表 FetchFriendListPage 0xfd4_1
///
/// 字段表（从参照物 __write_OidbFriendListRequest 的 tag 机械还原）：
///   #2 friendCount 一页多少条 · #4 field4 · #6 field6 · #7 field7=2147483647
///   #5 cookie 翻页用（第一页空）
///   #10001 body[] { #1 type, #2 { #1 numbers[] } }  type=1 资料键 / type=4 分组键
///   #10002 repeated [13578,13579,13573,13572,13568]
///   #10003 = 4051
///
/// 字段 10001/10002/10003 的 tag 是**三字节 varint**（0x8a 0xf1 0x04），
/// 别当成 5 号 —— 早先按空体发回的都是业务码。
pub fn 构造好友列表(条数: u64, cookie: &[u8]) -> (String, Vec<u8>) {
    // 资料键（参照物 FetchFriendListPage.serialize 原样抄的）
    let 资料键: [u64; 19] = [
        103, 102, 20002, 27394, 102, 105, 107, 20003, 20004, 20020, 20009, 20011, 20016,
        20021, 20031, 20037, 41756, 41757, 42241,
    ];
    let mut 体 = Vec::new();
    体.extend(变长(2, 条数));
    体.extend(变长(4, 0));
    体.extend(变长(6, 1));
    体.extend(变长(7, 2147483647));
    体.extend(字节段(5, cookie));
    // type=1：要哪些资料键
    let mut 键体 = Vec::new();
    键体.extend(变长(1, 1));
    键体.extend(字节段(2, &_重复(1, &资料键)));
    体.extend(字节段(10001, &键体));
    // type=4：要哪些分组键
    let mut 组体 = Vec::new();
    组体.extend(变长(1, 4));
    组体.extend(字节段(2, &_重复(1, &[100, 101, 102])));
    体.extend(字节段(10001, &组体));
    // #10002 repeated（非 packed！）
    体.extend(_重复(10002, &[13578, 13579, 13573, 13572, 13568]));
    体.extend(变长(10003, 4051));
    构造Oidb(4052, 1, &体, 0)
}

/// 群列表 0xfe5_2 —— 开关表全置 1（这一族有 33+8+2 个开关）
///
/// 请求体：#1 { 开关们 varint[] } · #2 { 3=1 } · #3 { 5=1, 6=1 }
pub fn 构造群列表() -> (String, Vec<u8>) {
    let 开: [u64; 30] = [
        1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
        22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 5001,
    ];
    let mut 内 = Vec::new();
    内.extend(字节段(1, &_重复(1, &开)));
    内.extend(字节段(2, &变长(3, 1)));
    let mut 三 = Vec::new();
    三.extend(变长(5, 1));
    三.extend(变长(6, 1));
    内.extend(字节段(3, &三));
    构造Oidb(4069, 2, &字节段(1, &内), 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试文本消息构造() {
        let body = 构造请求("hello", Some(12345), None, "", 1, 2, 3);
        assert!(!body.is_empty());
        let 参数 = 取发送参数(&body);
        assert_eq!(参数["随机"], serde_json::json!(1));
        assert_eq!(参数["客户端序号"], serde_json::json!(2));
        assert_eq!(参数["时间"], serde_json::json!(3));
    }

    #[test]
    fn 测试变长编码() {
        assert_eq!(变长编码(0), vec![0]);
        assert_eq!(变长编码(1), vec![1]);
        assert_eq!(变长编码(300), vec![0xAC, 0x02]);
    }

    #[test]
    fn 测试oidb构造() {
        let (cmd, body) = 构造Oidb(2215, 0, b"xx", 1);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x8a7_0");
        assert!(!body.is_empty());
    }

    #[test]
    fn 测试好友列表构造() {
        let (cmd, body) = 构造好友列表(300, b"");
        assert_eq!(cmd, "OidbSvcTrpcTcp.0xfd4_1");
        assert!(!body.is_empty());
        // 验证含三字节 tag 的 #10001 字段（0x8a 0xf1 0x04）
        assert!(body.windows(3).any(|w| w == [0x8a, 0xf1, 0x04]));
    }

    #[test]
    fn 测试群列表构造() {
        let (cmd, body) = 构造群列表();
        assert_eq!(cmd, "OidbSvcTrpcTcp.0xfe5_2");
        assert!(!body.is_empty());
    }

    #[test]
    fn 测试重复非packed() {
        // repeated varint 必须逐元素带 tag，不能 packed
        let out = _重复(1, &[10, 20, 30]);
        // 3 个元素，每个 2 字节（tag 0x08 + 值）
        assert_eq!(out.len(), 6);
        assert_eq!(out[0], 0x08); // tag: field 1, wire type 0
    }
}
