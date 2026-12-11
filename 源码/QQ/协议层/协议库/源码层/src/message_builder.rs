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
pub const 命令名_发长消息: &str = "trpc.group.long_msg_interface.MsgService.SsoSendLongMsg";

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
    // _成员字段开关：Python 里是 10..201 **逐个全开（步长 1）**。
    // 之前误写成 step_by(10)（只开 10,20,…,200），把 11 群名片 / 12 等级 /
    // 17 专属头衔 / 107 权限 全漏了 → 应答里没有这些字段 → 解析只能回
    // card=""、level="0"、title=""、role 全是 "member"（连群主都认不出）。
    // 真机实测：只开 10,20,… 时应答成员只有 {1,10,100,200}；全开后才带
    // 11/12/17/107，role 才能映射 owner/admin。2026-12-11 真机联调修。
    for 号 in 10u64..=201 {
        开关.extend(变长(号, 1));
    }
    体.extend(字节段(4, &开关));
    if !cookie.is_empty() {
        体.extend(字节段(15, cookie));
    }
    构造Oidb(4071, 3, &体, 0)
}

/// 群详情 FetchGroupDetail 0x88d_0 { 1: { 1 群号, 2 flags } }
/// 群详情 FetchGroupDetail —— OidbSvcTrpcTcp.0x88d_0（真机抓包 cap-000178 逆出）
///
/// 真实请求结构（4 个样本一致）：
///   OidbBase{1:2189, 2:0, 4:body, 12:0}
///   body = { 1:537099973(固定值), 2:config }
///   config = { 1:群号, 2:flags(369字节全字段开关), 3:0, 4:0, 5:0, 6:"" }
///   应答 OidbGroupDetailFlags = {1 ownerUid, 2 createTime, 5 maxMemberCount,
///        6 memberCount, 15 name(群名), 16 noticePreview, 24 question, …}
/// **关键**：群号在 config.f1（不是 body.f1，那是固定值 537099973）；
/// flags 是一整块 369 字节的字段开关（不是逐个变长），少了 QQ 会回
/// "Analyze oidb body parameter meet error"。2026-12-11 真机联调逆出。
const _群详情固定: u64 = 537099973;
const _群详情flags: &[u8] = &[
    0x08,0x01,0x10,0x01,0x18,0x01,0x20,0x01,0x28,0x01,0x30,0x01,0x38,0x01,0x40,0x01,0x48,0x01,
    0x50,0x01,0x58,0x01,0x60,0x01,0x68,0x01,0x70,0x01,0x7a,0x00,0x82,0x01,0x00,0x8a,0x01,0x00,
    0x92,0x01,0x00,0x98,0x01,0x01,0xa0,0x01,0x01,0xa8,0x01,0x01,0xb0,0x01,0x01,0xb8,0x01,0x01,
    0xc2,0x01,0x00,0xca,0x01,0x00,0xd0,0x01,0x01,0xd8,0x01,0x01,0xe0,0x01,0x01,0xe8,0x01,0x01,
    0xf0,0x01,0x01,0xf8,0x01,0x01,0x82,0x02,0x00,0x8a,0x02,0x00,0x90,0x02,0x01,0x9a,0x02,0x00,
    0xa0,0x02,0x01,0xa8,0x02,0x01,0xb0,0x02,0x01,0xba,0x02,0x00,0xc2,0x02,0x00,0xca,0x02,0x10,
    0x0a,0x00,0x10,0x01,0x1a,0x00,0x20,0x01,0x28,0x01,0x30,0x01,0x38,0x01,0x42,0x00,0xd2,0x02,
    0x0e,0x0a,0x00,0x10,0x01,0x18,0x01,0x20,0x01,0x28,0x01,0x32,0x00,0x38,0x01,0xd8,0x02,0x01,
    0xe2,0x02,0x1e,0x08,0x01,0x12,0x0a,0x08,0x01,0x10,0x01,0x18,0x01,0x20,0x01,0x28,0x01,0x18,
    0x01,0x20,0x01,0x2a,0x0a,0x08,0x01,0x10,0x01,0x18,0x01,0x20,0x01,0x28,0x01,0xe8,0x02,0x01,
    0xf0,0x02,0x01,0xf8,0x02,0x01,0x80,0x03,0x01,0x88,0x03,0x01,0x90,0x03,0x01,0x98,0x03,0x01,
    0xa0,0x03,0x01,0xa8,0x03,0x01,0xb0,0x03,0x01,0xb8,0x03,0x01,0xc0,0x03,0x01,0xd0,0x03,0x01,
    0xd8,0x03,0x01,0xe0,0x03,0x01,0xea,0x03,0x00,0xf0,0x03,0x01,0xf8,0x03,0x01,0x80,0x04,0x01,
    0x88,0x04,0x01,0x90,0x04,0x01,0x98,0x04,0x01,0xa0,0x04,0x01,0xa8,0x04,0x01,0xb0,0x04,0x01,
    0xb8,0x04,0x01,0xc0,0x04,0x01,0xd0,0x04,0x01,0xd8,0x04,0x01,0xe0,0x04,0x01,0xe8,0x04,0x01,
    0xf0,0x04,0x01,0xf8,0x04,0x01,0x80,0x05,0x01,0x88,0x05,0x01,0x90,0x05,0x01,0x98,0x05,0x01,
    0xa0,0x05,0x01,0xa8,0x05,0x01,0xb0,0x05,0x01,0xb8,0x05,0x01,0xc0,0x05,0x01,0xca,0x05,0x00,
    0xd8,0x05,0x01,0xe0,0x05,0x01,0xea,0x05,0x00,0xf0,0x05,0x01,0xf8,0x05,0x01,0x80,0x06,0x01,
    0x90,0x06,0x01,0x98,0x06,0x01,0xa0,0x06,0x01,0xa8,0x06,0x01,0xb0,0x06,0x01,0xba,0x06,0x00,
    0xc0,0x06,0x01,0xd0,0x06,0x01,0xe0,0x06,0x01,0xf2,0x06,0x00,0x98,0x07,0x01,0xa0,0x07,0x01,
    0xaa,0x07,0x00,0xb2,0x07,0x00,0xb8,0x07,0x01,
];
pub fn 构造群详情(群号: i64, _自号: i64) -> (String, Vec<u8>) {
    let mut config = Vec::new();
    config.extend(含零变长(1, 群号 as u64));       // config.f1 = 群号（0 也写）
    config.extend(字节段(2, _群详情flags));         // config.f2 = flags(369B 全字段开关)
    config.extend(含零变长(3, 0));                 // config.f3 = 0（显式）
    config.extend(含零变长(4, 0));                 // config.f4 = 0（显式）
    config.extend(含零变长(5, 0));                 // config.f5 = 0（显式）
    config.extend(含空字节(6, b""));               // config.f6 = ""（显式空串）
    let mut body = Vec::new();
    body.extend(含零变长(1, _群详情固定));          // body.f1 = 固定值 537099973
    body.extend(字节段(2, &config));               // body.f2 = config
    构造Oidb(2189, 0, &body, 0)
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

/// 名片点赞 SendLike 0x7e5_104
/// body{ targetUid, sourceId=71, count } —— **字段号是 11/12/13，不是 1/2/3**！
/// 写成 1/2/3 服务端回 1001「被点赞 QQ 号非法」（它去 #1 找 uid，那里空）。
/// 字段号从参照物 __write_OidbLike 的 tag 读（90/98/106）。对应 Python 构造点赞。
pub fn 构造点赞(目标uid: &str, 次数: u64) -> (String, Vec<u8>) {
    let mut 体 = Vec::new();
    体.extend(字节段(11, 目标uid.as_bytes()));
    体.extend(变长(12, 71));
    体.extend(变长(13, 次数));
    构造Oidb(2021, 104, &体, 0)
}

/// 自定义表情（收藏表情）—— Elem #8 customFace。
/// 关键字段：#1 guid=空 · #2 filePath=md5hex.png · #13 md5(二进制) · #14/15/16 url · #22宽 #23高 #25大小。
/// 对应 Python 自定义表情元素。
pub fn 自定义表情元素(md5: &[u8], 文件名: &str, 大小: u64, 宽: u64, 高: u64, 缩略图url: &str) -> Vec<u8> {
    let 名 = if 文件名.is_empty() {
        format!("{}.png", hex::encode(md5))
    } else {
        文件名.to_string()
    };
    let mut body = Vec::new();
    body.extend(字节段(1, b""));                 // guid
    body.extend(字节段(2, 名.as_bytes()));       // filePath
    body.extend(字节段(13, md5));                // md5 二进制
    if !缩略图url.is_empty() {
        body.extend(字节段(14, 缩略图url.as_bytes()));
        body.extend(字节段(15, 缩略图url.as_bytes()));
        body.extend(字节段(16, 缩略图url.as_bytes()));
    }
    body.extend(变长(22, 宽));
    body.extend(变长(23, 高));
    body.extend(变长(25, 大小));
    字节段(8, &body)
}

/// 改自己资料通用版 SetSelfProfile 0x112a_2
/// Oidb0x112aReq{ 1: uin, 2: { 1: tag, 2: 值 } } —— tag 决定改什么（102=个性签名）。
/// 对应 Python 编解码/消息构造.py 的 构造改自己属性。
pub fn 构造改自己属性(自己uin: i64, tag: u64, 值: &str) -> (String, Vec<u8>) {
    let mut 内 = Vec::new();
    内.extend(变长(1, tag));
    内.extend(字节段(2, 值.as_bytes()));
    let mut 体 = Vec::new();
    体.extend(变长(1, 自己uin as u64));
    体.extend(字节段(2, &内));
    构造Oidb(4394, 2, &体, 0)
}

/// 改自己个性签名 SetSelfLongNick 0x112a_2（tag=102）
/// 对应 Python 的 构造改昵称（名字有歧义，它做的是 tag 102 = 个性签名）。
pub fn 构造改昵称(自己uin: i64, 内容: &str) -> (String, Vec<u8>) {
    构造改自己属性(自己uin, 102, 内容)
}

/// 输入状态 SetInputStatus 0xcd4_1
/// { 1: { 1: uid, 2: chatType, 3: eventType } } —— 第一项叫 reqBody，外面还包一层。
/// eventType=1 正在输入、2 正在录音。对应 Python 的 构造输入状态。
pub fn 构造输入状态(uid: &str, 聊天类型: u64, 事件: u64) -> (String, Vec<u8>) {
    let mut 内 = Vec::new();
    内.extend(字节段(1, uid.as_bytes()));
    内.extend(变长(2, 聊天类型));
    内.extend(变长(3, 事件));
    let 体 = 字节段(1, &内); // 请求表第一项就叫 reqBody —— 外面还包一层
    构造Oidb(3284, 1, &体, 0)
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

    #[test]
    fn 测试群文件上传申请构造() {
        let (cmd, body) = 构造群文件上传申请(123, "/", "a.txt", "/tmp/a.txt", 5, &[1u8;20], &[2u8;16], 4, 102, 6);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x6d6_0");
        // 外层 #1 是 file 块
        let m = crate::wire_format::线消息::解码(&body).unwrap();
        assert_eq!(m.取varint(1), Some(1750)); // OidbBase command
        assert_eq!(m.取varint(2), None);    // subCommand=0 被变长省略
        let f = crate::wire_format::线消息::解码(m.取bytes(4).unwrap()).unwrap(); // body{1:file}
        let f = crate::wire_format::线消息::解码(f.取bytes(1).unwrap()).unwrap();
        assert_eq!(f.取varint(1), Some(123));   // 群号
        assert_eq!(f.取varint(2), Some(4));     // appId=4（上传专用，不是 7）
        assert_eq!(f.取varint(3), Some(102));   // busId
        assert_eq!(f.取varint(4), Some(6));     // entrance
        assert_eq!(f.取string(6), Some("a.txt")); // 名字
        assert_eq!(f.取string(7), Some("/tmp/a.txt")); // #7 本地绝对路径
        assert_eq!(f.取varint(8), Some(5));     // 大小
        assert_eq!(f.取bytes(10).unwrap().len(), 20); // #10 随机 20 字节
        assert_eq!(f.取varint(15), Some(1));
    }

    #[test]
    fn 测试发布群文件构造() {
        let (cmd, body) = 构造发布群文件(777, "FID", 102);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x6d9_4");
        let m = crate::wire_format::线消息::解码(&body).unwrap();
        let 外体 = crate::wire_format::线消息::解码(m.取bytes(4).unwrap()).unwrap(); // OidbBase#4
        let b = crate::wire_format::线消息::解码(外体.取bytes(5).unwrap()).unwrap(); // body{5:...}
        assert_eq!(b.取varint(1), Some(777));
        assert_eq!(b.取varint(2), Some(2));    // type=2
        let info = crate::wire_format::线消息::解码(b.取bytes(3).unwrap()).unwrap();
        assert_eq!(info.取varint(1), Some(102)); // busId
        assert_eq!(info.取string(2), Some("FID"));
        assert_eq!(info.取varint(5), Some(1));  // field5=1（分支判据）
    }

    #[test]
    fn 测试转存群文件构造() {
        let (cmd, body) = 构造转存群文件(555, "FID2", 7, 102);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x6d9_0");
        let m = crate::wire_format::线消息::解码(&body).unwrap();
        let 外体 = crate::wire_format::线消息::解码(m.取bytes(4).unwrap()).unwrap();
        let 内 = crate::wire_format::线消息::解码(外体.取bytes(1).unwrap()).unwrap(); // #1 transFile
        assert_eq!(内.取varint(1), Some(555));
        assert_eq!(内.取varint(2), Some(7));    // appId
        assert_eq!(内.取varint(3), Some(102));
        assert_eq!(内.取string(4), Some("FID2"));
    }

    #[test]
    fn 测试群分享链接构造() {
        let (cmd, body) = 构造群分享链接(888);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x9060_3");
        let m = crate::wire_format::线消息::解码(&body).unwrap();
        let m = crate::wire_format::线消息::解码(m.取bytes(4).unwrap()).unwrap(); // OidbBase#4
        assert_eq!(m.取varint(1), Some(2)); // type=2
        // group 在 #12，内层 1/3/4（跳过 #2）
        let g = crate::wire_format::线消息::解码(m.取bytes(12).unwrap()).unwrap();
        assert_eq!(g.取varint(1), Some(888));
        assert_eq!(g.取varint(4), Some(1)); // needShortUrl
    }

    #[test]
    fn 测试群文件上传完成构造() {
        let (cmd, body) = 构造群文件上传完成(999, "FID3", 4, 102);
        assert_eq!(cmd, "OidbSvcTrpcTcp.0x6d9_4");
        let m = crate::wire_format::线消息::解码(&body).unwrap();
        let 外 = crate::wire_format::线消息::解码(m.取bytes(4).unwrap()).unwrap(); // OidbBase#4
        let inner = crate::wire_format::线消息::解码(外.取bytes(5).unwrap()).unwrap(); // body#5 = {1,2,3}
        assert_eq!(inner.取varint(1), Some(999));
        assert_eq!(inner.取varint(2), Some(4));
        let f = crate::wire_format::线消息::解码(inner.取bytes(3).unwrap()).unwrap(); // 内文件
        assert_eq!(f.取varint(1), Some(102));
        assert_eq!(f.取string(2), Some("FID3"));
        assert_eq!(f.取string(4), Some("{}"));
        assert_eq!(f.取varint(5), Some(1));
    }
}

// ============ 第 3 批：陌生申请（0xd69_0 / 3442）============
// 照 Python 编解码/消息构造.py 的 构造陌生申请*（实测字段号）。

/// 陌生申请列表 GetDoubtBuddyReq 0xd69_0 { 1: 1, 2: { 1: num, 2: uk } }
/// **两层**：外层 #1=1，内层 #1=条数 #2=游标（少一层服务端只回空 body）。
pub fn 构造陌生申请列表(条数: u64, uk: &[u8]) -> (String, Vec<u8>) {
    let mut 内 = Vec::new();
    内.extend(变长(1, 条数));
    内.extend(字节段(2, uk));
    let mut 体 = Vec::new();
    体.extend(变长(1, 1));
    体.extend(字节段(2, &内));
    构造Oidb(3433, 0, &体, 0)
}

/// 陌生申请拒绝 RejectDoubtBuddyReq 0xd69_0 { 1: 1, 3: { 1: uid } }
pub fn 构造陌生申请拒绝(uid: &str) -> (String, Vec<u8>) {
    let mut 内 = Vec::new();
    内.extend(字节段(1, uid.as_bytes()));
    let mut 体 = Vec::new();
    体.extend(变长(1, 1));
    体.extend(字节段(3, &内));
    构造Oidb(3433, 0, &体, 0)
}

/// 陌生申请同意 approve-doubt-buddy-req 3442 { 1: selfUid(空), 2: targetUid }
pub fn 构造陌生申请同意(uid: &str) -> (String, Vec<u8>) {
    let mut 体 = Vec::new();
    体.extend(字节段(1, b""));                 // selfUid 空串，服务端按当前登录号
    体.extend(字节段(2, uid.as_bytes()));
    构造Oidb(3442, 0, &体, 0)
}

// ================================ 群文件域（0x6d6 / 0x6d9 一族） ================================

/// 群分享链接 GetGroupShareLink 0x9060_3。
/// 请求：{ 1: type=2, 12: { 1: groupCode, 3: additionalParam(空), 4: needShortUrl=1 } }。
/// 关键：**group 在 #12**（不是 #2），group 内字段是 1/3/4（跳过 #2）；type=2，保留位=1。
pub fn 构造群分享链接(群号: i64) -> (String, Vec<u8>) {
    let 群内 = {
        let mut v = Vec::new();
        v.extend(变长(1, 群号 as u64));
        v.extend(字节段(3, b""));
        v.extend(变长(4, 1));
        v
    };
    let mut 体 = Vec::new();
    体.extend(变长(1, 2));
    体.extend(字节段(12, &群内));
    构造Oidb(36960, 3, &体, 1)
}

/// 群标签 GetGroupCategoryTags 0x967c_0 { 1: groupClass }
pub fn 构造群标签(群类型: u64) -> (String, Vec<u8>) {
    构造Oidb(38524, 0, &变长(1, 群类型), 0)
}

/// 群待办 0x9474_0 { 1: groupId, 2: bannerFlag=1 }
pub fn 构造群待办(群号: i64) -> (String, Vec<u8>) {
    let mut 体 = Vec::new();
    体.extend(变长(1, 群号 as u64));
    体.extend(变长(2, 1));
    构造Oidb(38004, 0, &体, 0)
}

/// 发布群文件（把已上传文件发成群里文件气泡）0x6d9_4。
/// 体：{ 5: { 1 群号, 2 type=2, 3 info{ 1 busiType(busId 默认 102), 2 fileId,
///                                    3 随机31位, 5 field5=1 } } }。
/// field5=true 是服务端反序列化分支判据，别省。返回 (cmd, body)，保留位=1。
pub fn 构造发布群文件(群号: i64, 文件id: &str, bus_id: u64) -> (String, Vec<u8>) {
    use std::time::{SystemTime, UNIX_EPOCH};
    let 随机 = (SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.subsec_nanos() as u64).unwrap_or(0) ^ 0x5bd1) & 0x7fffffff;
    let 内 = {
        let mut v = Vec::new();
        v.extend(变长(1, bus_id));
        v.extend(字节段(2, 文件id.as_bytes()));
        v.extend(变长(3, 随机));
        v.extend(变长(5, 1));
        v
    };
    let 体 = {
        let mut v = Vec::new();
        v.extend(变长(1, 群号 as u64));
        v.extend(变长(2, 2));
        v.extend(字节段(3, &内));
        v
    };
    构造Oidb(1753, 4, &字节段(5, &体), 1)
}

/// 转存群文件（临时文件转永久）0x6d9_0。
/// 体：{ 1: { 1 群号, 2 appId=7, 3 busId=102, 4 fileId } } —— 走 **#1 transFile**（不是 publish 的 #5）。
/// 机器人非管理员时服务端回 `only admin can upload`（权限问题，协议没错）。
pub fn 构造转存群文件(群号: i64, 文件id: &str, app_id: u64, bus_id: u64) -> (String, Vec<u8>) {
    let 内 = {
        let mut v = Vec::new();
        v.extend(变长(1, 群号 as u64));
        v.extend(变长(2, app_id));
        v.extend(变长(3, bus_id));
        v.extend(字节段(4, 文件id.as_bytes()));
        v
    };
    构造Oidb(1753, 0, &字节段(1, &内), 1)
}

/// 群文件上传申请 UploadGroupFile 0x6d6_0。
/// body { 1: file { 1 群号, 2 appId=4(上传专用，不是列表族的 7), 3 busId=102, 4 entrance=6,
///                  5 目标文件夹, 6 文件名, 7 本地绝对路径, 8 大小, 9 sha1, 10 随机20字节,
///                  11 md5, 15 1 } }。
/// #7 填本地绝对路径、#10 按随机 20 字节（照 QQ 自己那条 cap-000046.bin），漏了文件不落地。
pub fn 构造群文件上传申请(
    群号: i64,
    文件夹: &str,
    名字: &str,
    本地路径: &str,
    大小: u64,
    sha1: &[u8],
    md5: &[u8],
    app_id: u64,
    bus_id: u64,
    entrance: u64,
) -> (String, Vec<u8>) {
    use std::time::{SystemTime, UNIX_EPOCH};
    let 纳 = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos() as u64).unwrap_or(0);
    let 随机20: Vec<u8> = (0..20u64).map(|i| (((纳 >> (i % 8 * 8)) & 0xff) ^ (i as u64 * 37)) as u8).collect();
    let 内 = {
        let mut v = Vec::new();
        v.extend(变长(1, 群号 as u64));
        v.extend(变长(2, app_id));
        v.extend(变长(3, bus_id));
        v.extend(变长(4, entrance));
        v.extend(字节段(5, 文件夹.as_bytes()));
        v.extend(字节段(6, 名字.as_bytes()));
        v.extend(字节段(7, 本地路径.as_bytes()));
        v.extend(含零变长(8, 大小));
        v.extend(字节段(9, sha1));
        v.extend(字节段(10, &随机20));
        v.extend(字节段(11, md5));
        v.extend(变长(15, 1));
        v
    };
    构造Oidb(1750, 0, &字节段(1, &内), 1)
}

/// 群文件「上传完成」收尾 0x6d9_4（传完字节后必发，缺了列表里看不到文件）。
/// body #4 → #5 { 1 群号, 2 appId=4, 3 { 1 busId, 2 fileId, 3 随机31位, 4 "{}", 5 1 } }。
/// #3#3 那条 32 位抓包看不出含义，按随机发。
pub fn 构造群文件上传完成(群号: i64, 文件id: &str, app_id: u64, bus_id: u64) -> (String, Vec<u8>) {
    use std::time::{SystemTime, UNIX_EPOCH};
    let 随机 = (SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.subsec_nanos() as u64).unwrap_or(0) ^ 0x2f31) & 0x7fffffff;
    let 内文件 = {
        let mut v = Vec::new();
        v.extend(变长(1, bus_id));
        v.extend(字节段(2, 文件id.as_bytes()));
        v.extend(含零变长(3, 随机));
        v.extend(字节段(4, b"{}"));
        v.extend(变长(5, 1));
        v
    };
    let 内 = {
        let mut v = Vec::new();
        v.extend(变长(1, 群号 as u64));
        v.extend(变长(2, app_id));
        v.extend(字节段(3, &内文件));
        v
    };
    构造Oidb(1753, 4, &字节段(5, &内), 1)
}

/// 群文件 highway 上传扩展 bytesReqExtendInfo —— 结构同私聊那份，三处按群改：
///   #100 busiBuff { 1 busId, 100 senderUin, 200 receiverUin=群号, 400 groupCode=群号 }
///   #200 fileEntry 的 uploadKey 用回包 **fileKey**（私聊是 fileAddon）
///   #200 = 0（私聊是 1），没有 #3。
/// 对照 Python 组群文件扩展。
#[allow(clippy::too_many_arguments)]
pub fn 组群文件扩展(
    文件名: &str,
    大小: u64,
    md5: &[u8],
    check_key: &[u8],
    file_key: &[u8],
    file_id: &str,
    bus_id: u64,
    自己uin: i64,
    群号: i64,
    主机名: &str,
    端口: u64,
) -> Vec<u8> {
    let 业务 = {
        let mut v = Vec::new();
        v.extend(变长(1, bus_id));
        v.extend(变长(100, 自己uin as u64));
        v.extend(变长(200, 群号 as u64));
        v.extend(变长(400, 群号 as u64));
        v
    };
    let 文件项 = {
        let mut v = Vec::new();
        v.extend(变长(100, 大小));
        v.extend(字节段(200, md5));
        v.extend(字节段(300, check_key));
        v.extend(字节段(400, md5));
        v.extend(字节段(600, file_id.as_bytes()));
        v.extend(字节段(700, file_key));
        v
    };
    let 客户端 = {
        let mut v = Vec::new();
        v.extend(变长(100, 3));
        v.extend(字节段(200, b"100"));
        v.extend(变长(300, 3));
        v.extend(字节段(400, b"1.1.1"));
        v.extend(变长(600, 4));
        v
    };
    let 名 = 字节段(100, 文件名.as_bytes());
    // 主机 = 字节段(200, 字节段(1, 内))；内 = {1:1, 2:主机} + {2:端口} 拼在同一 #1 块
    let 主机内 = {
        let mut v = Vec::new();
        v.extend(变长(1, 1));
        v.extend(字节段(2, 主机名.as_bytes()));
        v.extend(变长(2, 端口));
        v
    };
    let 主机 = 字节段(200, &字节段(1, &主机内));
    let 项 = {
        let mut v = Vec::new();
        v.extend(字节段(100, &业务));
        v.extend(字节段(200, &文件项));
        v.extend(字节段(300, &客户端));
        v.extend(字节段(400, &名));
        v.extend(字节段(500, &主机));
        v
    };
    let mut 出 = Vec::new();
    出.extend(变长(1, 100));
    出.extend(变长(2, 1));
    出.extend(字节段(100, &项));
    出.extend(变长(200, 0));
    出
}
