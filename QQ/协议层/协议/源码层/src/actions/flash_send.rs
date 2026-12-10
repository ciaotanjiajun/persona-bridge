//! 闪传发送整套编排 —— send_group_flash / send_private_flash。
//!
//! 对照 Python `服务/闪传/分片上传.py`（发闪传文件）+ `服务/闪传/*.py` 8 个服务。
//! 字节走 HTTPS sliceupload（`POST https://multimedia.qfile.qq.com/sliceupload`），
//! 不碰 highway 帧、不碰 FTN 二进制头。
//!
//! 流程：
//!   0x93cf_1 申请集合 → 0x93d0_1 提交文件 → 0x93db_1 完成集合
//!   → 主文件：0x12a9_100 拿 rkey → 0x12a9_103 登记 fileId → 逐片 sliceupload
//!   → 两张缩略图（png appid=14903 / jpg appid=14902，jpg 用主文件 fileUuid）
//!   → 0x93d1_1 集合状态=6 → 0x93d7_1 发给群/人
//!
//! 两个坑（照 Python 注释）：
//!   1. `sha1StateV` 要「从文件开头到该片末尾」的 SHA1 **中间态（不 finalize，小端 20 字节）**，
//!      最后一片放整文件标准 SHA1。传每片自己的 SHA1 会被拒（file range data sha1 not match）。
//!   2. fileId 是客户端拼的 protobuf（base64url）；appid 主文件 14901 / png 缩略 14903 / jpg 缩略 14902，
//!      但 sliceupload 请求体里的 appid 跟 appid 同步（14901/14903/14902），不能混。

use crate::message_builder as 造;
use crate::oidb;
use crate::protocol::协议端;
use crate::wire_format as 线;
use serde_json::json;

const 切片大小: usize = 1024 * 1024;

// ================================ 类型码 ================================

/// → (0x93cf 粗类码, 0x93d0/0x12a9 格式码)
pub(crate) fn 类型码(文件名: &str) -> (u64, u64) {
    let 扩 = std::path::Path::new(文件名)
        .extension()
        .map(|s| s.to_string_lossy().to_lowercase())
        .unwrap_or_default();
    let 压缩 = ["zip", "rar", "tar", "bz2", "xz", "tgz", "gz", "7z"];
    let 图片 = ["png", "jpg", "jpeg", "gif", "bmp", "webp", "heic", "avif", "tif", "tiff"];
    let 音频 = ["mp3", "flac", "wav", "aac", "m4a", "ogg", "opus", "wma", "amr", "aiff"];
    let 视频 = ["mp4", "mkv", "avi", "mov", "flv", "wmv", "webm", "m4v", "ts", "mpg", "mpeg"];
    let 粗 = if 扩 == "zip" { 6 } else if 压缩.contains(&扩.as_str()) { 2 } else { 7 };
    let 细 = if 图片.contains(&扩.as_str()) {
        26
    } else if 音频.contains(&扩.as_str()) {
        1
    } else if 视频.contains(&扩.as_str()) {
        2
    } else if 扩 == "doc" || 扩 == "docx" {
        3
    } else if 压缩.contains(&扩.as_str()) {
        4
    } else {
        11
    };
    (粗, 细)
}

// ================================ 自定义 SHA1（中间态快照） ================================

/// 按 1 MiB 边界快照的 SHA1。要喂的块都是 1 MiB 整数倍，不会出现半个块。
/// 关键：`快照小端` 在不 finalize 的前提下给「当前中间态」的小端 20 字节。
struct 自己SHA1 {
    态: [u32; 5],
    缓: Vec<u8>,
    总长: u64,
}

impl 自己SHA1 {
    fn new() -> Self {
        自己SHA1 { 态: [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0], 缓: Vec::new(), 总长: 0 }
    }
    fn _rot(v: u32, n: u32) -> u32 { v.rotate_left(n) }
    fn _块(&mut self, b: &[u8]) {
        let mut w = [0u32; 80];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([b[i * 4], b[i * 4 + 1], b[i * 4 + 2], b[i * 4 + 3]]);
        }
        for i in 16..80 {
            w[i] = Self::_rot(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
        }
        let (mut a, mut bb, mut c, mut d, mut e) = (self.态[0], self.态[1], self.态[2], self.态[3], self.态[4]);
        for i in 0..80 {
            let (f, k) = if i < 20 {
                ((bb & c) | (!bb & d), 0x5A827999u32)
            } else if i < 40 {
                (bb ^ c ^ d, 0x6ED9EBA1)
            } else if i < 60 {
                ((bb & c) | (bb & d) | (c & d), 0x8F1BBCDC)
            } else {
                (bb ^ c ^ d, 0xCA62C1D6)
            };
            let 临 = Self::_rot(a, 5).wrapping_add(f & 0xFFFFFFFF).wrapping_add(e).wrapping_add(k).wrapping_add(w[i]);
            e = d; d = c; c = Self::_rot(bb, 30); bb = a; a = 临;
        }
        self.态[0] = self.态[0].wrapping_add(a);
        self.态[1] = self.态[1].wrapping_add(bb);
        self.态[2] = self.态[2].wrapping_add(c);
        self.态[3] = self.态[3].wrapping_add(d);
        self.态[4] = self.态[4].wrapping_add(e);
    }
    fn 喂(&mut self, 数据: &[u8]) {
        self.总长 += 数据.len() as u64;
        self.缓.extend_from_slice(数据);
        while self.缓.len() >= 64 {
            let 块: Vec<u8> = self.缓[..64].to_vec();
            self._块(&块);
            self.缓.drain(..64);
        }
    }
    /// 不 finalize，给当前中间态的小端 20 字节（会临时补位算完再还原）。
    fn 快照小端(&mut self) -> Vec<u8> {
        if !self.缓.is_empty() {
            let 备份 = self.态;
            let mut 补 = self.缓.clone();
            补.push(0x80);
            while (补.len() % 64) != 56 { 补.push(0); }
            补.extend_from_slice(&(self.总长 * 8).to_be_bytes());
            for i in (0..补.len()).step_by(64) {
                let 块 = 补[i..i + 64].to_vec();
                self._块(&块);
            }
            let 出 = self._小端态();
            self.态 = 备份;
            return 出;
        }
        self._小端态()
    }
    /// finalize，给标准大端 SHA1 20 字节。
    fn 摘要(&mut self) -> Vec<u8> {
        let 备份态 = self.态;
        let 备份缓 = self.缓.clone();
        let 备份长 = self.总长;
        let mut 补 = self.缓.clone();
        补.push(0x80);
        while (补.len() % 64) != 56 { 补.push(0); }
        补.extend_from_slice(&(self.总长 * 8).to_be_bytes());
        for i in (0..补.len()).step_by(64) {
            let 块 = 补[i..i + 64].to_vec();
            self._块(&块);
        }
        let 出 = self._大端态();
        self.态 = 备份态; self.缓 = 备份缓; self.总长 = 备份长;
        出
    }
    fn _小端态(&self) -> Vec<u8> {
        let mut v = Vec::with_capacity(20);
        for x in &self.态 { v.extend_from_slice(&x.to_le_bytes()); }
        v
    }
    fn _大端态(&self) -> Vec<u8> {
        let mut v = Vec::with_capacity(20);
        for x in &self.态 { v.extend_from_slice(&x.to_be_bytes()); }
        v
    }
}

/// → (每片小端中间态 + 最后一片整文件标准 SHA1, 片数, 整文件 sha1)
fn 算状态(数据: &[u8]) -> (Vec<Vec<u8>>, usize, Vec<u8>) {
    let 片数 = std::cmp::max(1, (数据.len() + 切片大小 - 1) / 切片大小);
    let mut sha = 自己SHA1::new();
    let mut 态们 = Vec::new();
    for i in 0..片数 {
        let 起 = i * 切片大小;
        let 块 = &数据[起..std::cmp::min(起 + 切片大小, 数据.len())];
        sha.喂(块);
        if i < 片数 - 1 {
            态们.push(sha.快照小端());
        } else {
            态们.push(sha.摘要());
        }
    }
    let 整 = 态们.last().cloned().unwrap_or_default();
    (态们, 片数, 整)
}

// ================================ fileId（客户端拼 protobuf，base64url） ================================

fn b64url(数据: &[u8]) -> String {
    const 表: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut 出 = String::new();
    for c in 数据.chunks(3) {
        let b = [c[0], *c.get(1).unwrap_or(&0), *c.get(2).unwrap_or(&0)];
        let n = ((b[0] as u32) << 16) | ((b[1] as u32) << 8) | (b[2] as u32);
        出.push(表[(n >> 18 & 63) as usize] as char);
        出.push(表[(n >> 12 & 63) as usize] as char);
        if c.len() > 1 { 出.push(表[(n >> 6 & 63) as usize] as char); }
        if c.len() > 2 { 出.push(表[(n & 63) as usize] as char); }
    }
    出
}

/// 客户端拼的 fileId（base64url）。appid 主文件 14901。
fn 组文件id(sha1字节: &[u8], 大小: u64, appid: u64, 随机: &dyn Fn() -> Vec<u8>) -> String {
    let 现毫微 = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_micros() as u64)
        .unwrap_or(0);
    let mut 内 = Vec::new();
    内.extend(造::字节段(2, sha1字节));
    内.extend(造::含零变长(3, 大小));
    内.extend(造::变长(4, appid));
    内.extend(造::变长(5, 现毫微));
    内.extend(造::字节段(6, b"prod"));
    内.extend(造::变长(10, 1209600));
    内.extend(造::字节段(11, &随机()));
    内.extend(造::字节段(15, &随机3()));
    内.extend(造::字节段(16, b"gz"));
    b64url(&内)
}

fn 随机3() -> Vec<u8> { 随机字节(3) }
fn 随机字节(n: usize) -> Vec<u8> {
    use std::time::{SystemTime, UNIX_EPOCH};
    let 纳 = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos() as u64).unwrap_or(0);
    (0..n as u64).map(|i| (((纳 >> (i % 8 * 8)) & 0xff) ^ (i as u64 * 37 + 0x5a)) as u8).collect()
}

// ================================ 8 个闪传服务的 body 构造 ================================
// 都返回 (cmd, body)。OidbBase 外壳用 造::构造Oidb（命令号, 子命令, body, 保留）。

/// 申请集合 0x93cf_1（保留=0）。回 f1=filesetUuid · f3=分享链接。
fn 构造申请集合(名字: &str, 原名: &str, 大小: u64, 粗类码: u64, 自己uin: &str, 昵称: &str, 自己uid: &str) -> (String, Vec<u8>) {
    let 上传者 = {
        let mut v = Vec::new();
        v.extend(造::字节段(1, 自己uin.as_bytes()));
        v.extend(造::字节段(2, 昵称.as_bytes()));
        v.extend(造::字节段(3, 自己uid.as_bytes()));
        v.extend(造::含空字节(4, b""));
        v
    };
    let 文件 = {
        let mut v = Vec::new();
        v.extend(造::字节段(2, 名字.as_bytes()));
        v.extend(造::字节段(3, 原名.as_bytes()));
        v.extend(造::变长(4, 1));
        v.extend(造::含零变长(5, 大小));
        v.extend(造::字节段(10, &上传者));
        v.extend(造::变长(16, 1));
        v.extend(造::含零变长(20, 0));
        v.extend(造::含零变长(21, 0));
        v
    };
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 1));
    体.extend(造::字节段(2, &文件));
    体.extend(造::变长(3, 粗类码));
    体.extend(造::变长(12, 1));
    造::构造Oidb(0x93CF, 1, &体, 0)
}

/// 提交文件 0x93d0_1（保留=0）。#3/#6/#7/#10/#12 的 0 必须显式上 wire（服务端严格校验）。
fn 构造提交文件(fileset: &str, 文件们: &[serde_json::Value]) -> (String, Vec<u8>) {
    let mut 条们 = Vec::new();
    for 条 in 文件们 {
        let mut 内 = Vec::new();
        内.extend(造::字节段(1, fileset.as_bytes()));
        内.extend(造::字节段(2, 条["file_uuid"].as_str().unwrap_or("").as_bytes()));
        内.extend(造::含零变长(3, 0));
        内.extend(造::含空字节(4, b""));
        内.extend(造::变长(5, 1));
        内.extend(造::变长(6, 条["序号"].as_u64().unwrap_or(1)));
        内.extend(造::变长(7, 条["格式码"].as_u64().unwrap_or(11)));
        内.extend(造::字节段(8, 条["name"].as_str().unwrap_or("").as_bytes()));
        内.extend(造::字节段(9, 条["orig"].as_str().unwrap_or(条["name"].as_str().unwrap_or("")).as_bytes()));
        内.extend(造::含零变长(10, 0));
        内.extend(造::变长(11, 条["size"].as_u64().unwrap_or(0)));
        内.extend(造::含零变长(12, 0));
        内.extend(造::含空字节(24, b""));
        条们.push(造::字节段(4, &内));
    }
    let mut 体 = Vec::new();
    体.extend(造::变长(1, 1));
    体.extend(造::字节段(2, fileset.as_bytes()));
    体.extend(造::字节段(3, fileset.as_bytes()));
    for 条 in 条们 { 体.extend(条); }
    体.extend(造::变长(5, 1));
    体.extend(造::变长(6, 1));
    造::构造Oidb(0x93D0, 1, &体, 0)
}

/// 完成集合 0x93db_1（保留=0）。
fn 构造完成集合(fileset: &str) -> (String, Vec<u8>) {
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, fileset.as_bytes()));
    体.extend(造::含空字节(2, b""));
    造::构造Oidb(0x93DB, 1, &体, 0)
}

/// 集合状态 0x93d1_1（保留=0）。
fn 构造集合状态(fileset: &str, 状态: u64) -> (String, Vec<u8>) {
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, fileset.as_bytes()));
    体.extend(造::变长(2, 状态));
    造::构造Oidb(0x93D1, 1, &体, 0)
}

/// 发送闪传 0x93d7_1（保留=0）。群聊 f1={f1=2,f3={f1=群号}} / 私聊 f1={f1=1,f2={f1=uid}}。
fn 构造发送闪传(fileset: &str, 群号: i64, uid: &str) -> (String, Vec<u8>) {
    let 目标内 = if 群号 != 0 {
        let mut v = Vec::new();
        v.extend(造::变长(1, 2));
        v.extend(造::字节段(3, &造::变长(1, 群号 as u64)));
        v
    } else {
        let mut v = Vec::new();
        v.extend(造::变长(1, 1));
        v.extend(造::字节段(2, &造::字节段(1, uid.as_bytes())));
        v
    };
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, &目标内));
    体.extend(造::字节段(2, fileset.as_bytes()));
    造::构造Oidb(0x93D7, 1, &体, 0)
}

// ---- 0x12a9 系（保留=1，payload 在 f2/f12/f3）----

fn _闪传头(子号: u64, 类型档: u64, 序号: u64) -> Vec<u8> {
    let mut 一 = Vec::new();
    一.extend(造::变长(1, 序号));
    一.extend(造::变长(2, 子号));
    let 配置 = {
        let mut v = Vec::new();
        v.extend(造::变长(101, 2));
        v.extend(造::变长(102, 4));
        v.extend(造::变长(103, 类型档));
        v.extend(造::变长(200, 5));
        v
    };
    let mut 出 = Vec::new();
    出.extend(造::字节段(1, &一));
    出.extend(造::字节段(2, &配置));
    出.extend(造::字节段(3, &造::变长(1, 1)));
    出
}

fn 组文件信息(p: &serde_json::Value, 带md5: bool, 缩略: Option<&str>) -> Vec<u8> {
    let 是jpg = 缩略 == Some("jpg");
    let mut v = Vec::new();
    v.extend(造::含零变长(1, p["size"].as_u64().unwrap_or(0)));
    if 带md5 {
        v.extend(造::字节段(2, p["md5hex"].as_str().unwrap_or("").as_bytes()));
    }
    v.extend(造::字节段(3, p["sha1hex"].as_str().unwrap_or("").as_bytes()));
    v.extend(造::字节段(4, p["name"].as_str().unwrap_or("").as_bytes()));
    let f5 = {
        let mut x = Vec::new();
        x.extend(造::含零变长(1, if 是jpg { 1 } else { 0 }));
        x.extend(造::含零变长(2, 0));
        x.extend(造::含零变长(3, 0));
        x.extend(造::含零变长(4, 0));
        x
    };
    v.extend(造::字节段(5, &f5));
    v.extend(造::含零变长(6, p["宽"].as_u64().unwrap_or(0)));
    v.extend(造::含零变长(7, p["高"].as_u64().unwrap_or(0)));
    v.extend(造::含零变长(8, 0));
    v.extend(造::含零变长(9, if 是jpg { 0 } else { 1 }));
    v
}

fn 组集合包装(p: &serde_json::Value) -> Vec<u8> {
    let 缩略 = p["缩略"].as_str();
    let 影 = 缩略.is_some();
    let 是jpg = 缩略 == Some("jpg");
    let mut v = Vec::new();
    v.extend(造::字节段(1, p["fileset"].as_str().unwrap_or("").as_bytes()));
    v.extend(造::字节段(2, p["fileset"].as_str().unwrap_or("").as_bytes()));
    v.extend(造::字节段(3, p["file_uuid"].as_str().unwrap_or("").as_bytes()));
    v.extend(造::含零变长(4, p["序号"].as_u64().unwrap_or(1)));
    v.extend(造::含零变长(5, 0));
    v.extend(造::含零变长(6, if 影 { 1 } else { 0 }));
    let 格式 = if 影 { if 是jpg { 2 } else { 26 } } else { p["格式码"].as_u64().unwrap_or(11) };
    v.extend(造::变长(7, 格式));
    v.extend(造::含空字节(8, b""));
    v.extend(造::变长(9, 1));
    v.extend(造::含零变长(10, 0));
    v.extend(造::含零变长(11, 0));
    v
}

/// 准备上传 0x12a9_100（保留=1，payload 在 f2）。回 f2.f1 = rkey（空=秒传）。
fn 构造准备上传(p: &serde_json::Value) -> (String, Vec<u8>) {
    let 缩略 = p["缩略"].as_str();
    let 档 = if 缩略 == Some("jpg") { 24 } else if 缩略.is_some() { 23 } else { 22 };
    let 负载 = {
        let mut v = Vec::new();
        let 内 = {
            let mut x = Vec::new();
            x.extend(造::字节段(1, &组文件信息(p, false, 缩略)));
            x.extend(造::含零变长(2, 0));
            x
        };
        v.extend(造::字节段(1, &内));
        v.extend(造::变长(2, 1));
        v.extend(造::含零变长(3, 0));
        v.extend(造::含零变长(4, 0));
        v.extend(造::含零变长(5, 0));
        let 六内 = {
            let mut y = Vec::new();
            let a = { let mut z = Vec::new(); z.extend(造::含零变长(1, 0)); z.extend(造::含空字节(2, b"")); z };
            let b = 造::含空字节(3, b"");
            let c = { let mut z = Vec::new(); z.extend(造::含空字节(11, b"")); z.extend(造::含空字节(12, b"")); z };
            y.extend(造::字节段(1, &a));
            y.extend(造::字节段(2, &b));
            y.extend(造::字节段(3, &c));
            y.extend(造::含零变长(10, 0));
            y
        };
        v.extend(造::字节段(6, &六内));
        v.extend(造::含零变长(7, 0));
        v.extend(造::含零变长(8, 0));
        v.extend(造::字节段(9, &组集合包装(p)));
        v
    };
    let 头 = _闪传头(100, 档, 200);
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, &头));
    体.extend(造::字节段(2, &负载));
    造::构造Oidb(0x12A9, 100, &体, 1)
}

/// 登记文件 0x12a9_103（保留=1，payload 在 f12）。wrapper.f2 = fileId 字符串，filesetWrap 挪到 f10。
fn 构造登记文件(p: &serde_json::Value, file_id: &str) -> (String, Vec<u8>) {
    let 缩略 = p["缩略"].as_str();
    let 档 = if 缩略 == Some("jpg") { 24 } else if 缩略.is_some() { 23 } else { 22 };
    let 现秒 = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let 负载 = {
        let mut v = Vec::new();
        let 一内 = {
            let mut x = Vec::new();
            x.extend(造::字节段(1, &组文件信息(p, true, 缩略)));
            x.extend(造::字节段(2, file_id.as_bytes()));
            x.extend(造::变长(3, 1));
            x.extend(造::变长(4, 现秒));
            x.extend(造::变长(5, 1209600));
            x.extend(造::含零变长(6, 0));
            x
        };
        v.extend(造::字节段(1, &一内));
        v.extend(造::字节段(2, &造::变长(1, 2)));
        let 三内 = {
            let mut x = Vec::new();
            x.extend(造::含零变长(1, 0));
            x.extend(造::含零变长(2, 0));
            x.extend(造::含零变长(3, 0));
            x.extend(造::含空字节(4, b""));
            x
        };
        v.extend(造::字节段(3, &三内));
        v.extend(造::字节段(10, &组集合包装(p)));
        v
    };
    let 头 = _闪传头(103, 档, 201);
    let mut 体 = Vec::new();
    体.extend(造::字节段(1, &头));
    体.extend(造::字节段(12, &负载));
    造::构造Oidb(0x12A9, 103, &体, 1)
}

// ================================ sliceupload（HTTPS POST 一片） ================================

fn crc32(数据: &[u8]) -> u32 {
    let mut c = !0u32;
    for &b in 数据 {
        c ^= b as u32;
        for _ in 0..8 {
            c = if c & 1 != 0 { (c >> 1) ^ 0xEDB88320 } else { c >> 1 };
        }
    }
    !c
}

/// 造一张随机纯色 PNG（526x360）。QQ 缩略图就是这尺寸；1x1 会被服务端 400 拒。
fn 造缩略图(宽: usize, 高: usize) -> Vec<u8> {
    use flate2::write::DeflateEncoder;
    use flate2::Compression;
    use std::io::Write;
    let rgb = 随机字节(3);
    let mut 原 = Vec::with_capacity(高 * (1 + 宽 * 3));
    for _ in 0..高 {
        原.push(0);
        for _ in 0..宽 { 原.extend_from_slice(&rgb); }
    }
    let mut 压 = DeflateEncoder::new(Vec::new(), Compression::best());
    let _ = 压.write_all(&原);
    let idat = 压.finish().unwrap_or_default();

    fn 块(型: &[u8], 数据: &[u8]) -> Vec<u8> {
        let mut v = Vec::new();
        v.extend_from_slice(&(数据.len() as u32).to_be_bytes());
        v.extend_from_slice(型);
        v.extend_from_slice(数据);
        v.extend_from_slice(&crc32(&[型, 数据].concat()).to_be_bytes());
        v
    }
    let mut ihdr = Vec::new();
    ihdr.extend_from_slice(&(宽 as u32).to_be_bytes());
    ihdr.extend_from_slice(&(高 as u32).to_be_bytes());
    ihdr.extend_from_slice(&[8, 2, 0, 0, 0]);

    let mut png = vec![0x89, b'P', b'N', b'G', b'\r', b'\n', 0x1a, b'\n'];
    png.extend(块(b"IHDR", &ihdr));
    png.extend(块(b"IDAT", &idat));
    png.extend(块(b"IEND", b""));
    png
}

/// POST 一片到 sliceupload。返回 (成功, 状态串)。服务端业务体 f5 必须是 "success"。
fn 传一片(rkey: &str, 态们: &[Vec<u8>], 起点: u64, 块: &[u8], appid: u64) -> Result<(bool, String), String> {
    use std::io::Write;
    let 块sha1 = { use sha1::{Digest, Sha1}; let mut h = Sha1::new(); h.update(块); h.finalize().to_vec() };
    let 态串 = { let mut v = Vec::new(); for 态 in 态们 { v.extend(造::字节段(1, 态)); } v };
    let 负载 = {
        let mut v = Vec::new();
        v.extend(造::含空字节(1, b""));
        v.extend(造::字节段(2, rkey.as_bytes()));
        v.extend(造::含零变长(3, 起点));
        v.extend(造::含零变长(4, 起点 + 块.len() as u64 - 1));
        v.extend(造::字节段(5, &块sha1));
        v.extend(造::字节段(6, &态串));
        v.extend(造::字节段(7, 块));
        v
    };
    let 体 = {
        let mut v = Vec::new();
        v.extend(造::含零变长(1, 0));
        v.extend(造::变长(2, appid));
        v.extend(造::含零变长(3, 2));
        v.extend(造::字节段(107, &负载));
        v
    };
    let 客户端 = reqwest::blocking::Client::builder()
        .timeout(std::time::Duration::from_secs(40))
        .build()
        .map_err(|e| e.to_string())?;
    let 回 = 客户端
        .post("https://multimedia.qfile.qq.com/sliceupload")
        .header("Accept", "*/*")
        .header("User-Agent", "Mozilla/5.0 (compatible; MSIE 10.0; Windows NT 6.2)")
        .header("X-Retried-Times", "1")
        .body(体)
        .send()
        .map_err(|e| format!("sliceupload 请求失败: {}", e))?;
    let 裸 = 回.bytes().map_err(|e| e.to_string())?;
    let mut 状态 = String::new();
    if let Ok(根) = 线::线消息::解码(&裸) {
        for f in 根.全部字段() {
            if f.字段号 == 5 {
                if let 线::字段值::Bytes(b) = &f.值 {
                    状态 = String::from_utf8_lossy(b).to_string();
                }
            }
        }
    }
    let _ = Write::flush(&mut std::io::sink());
    Ok((状态 == "success", 状态))
}

/// 传一个文件（准备上传 → 登记 fileId → 逐片 sliceupload）。回 file_uuid。
/// file_uuid 必须跟 0x93d0 commit 里那条一模一样，否则不计入 fileset。
fn 传一个文件(端: &协议端, fileset: &str, 数据: &[u8], 名: &str, 序号: u64, 格式码: u64,
              appid: u64, 缩略: Option<&str>, 宽: u64, 高: u64, file_uuid: &str) -> Result<String, String> {
    use sha1::{Digest, Sha1};
    let md5 = { use md5::Digest as _; let mut h = md5::Md5::new(); h.update(数据); h.finalize().to_vec() };
    let (态们, 片数, 整sha1) = 算状态(数据);
    let mut p = serde_json::json!({
        "fileset": fileset, "file_uuid": file_uuid, "name": 名,
        "size": 数据.len(), "sha1hex": hex::encode(&整sha1), "md5hex": hex::encode(&md5),
        "序号": 序号, "格式码": 格式码, "宽": 宽, "高": 高,
    });
    if let Some(s) = 缩略 { p["缩略"] = json!(s); }

    // 准备上传 0x12a9_100
    let (cmd, body) = 构造准备上传(&p);
    let r = oidb::发包(端, &cmd, &body, 25.0, false).map_err(|e| format!("准备上传失败: {}", e))?;
    if r.业务码 != 0 { return Err(format!("准备上传被拒: {}", r.文案)); }
    let rkey = 线::线消息::解码(&r.正文).ok()
        .and_then(|m| m.取bytes(2).map(|b| b.to_vec()))
        .and_then(|b| 线::线消息::解码(&b).ok())
        .and_then(|m| m.取string(1).map(|s| s.to_string()))
        .unwrap_or_default();

    // 登记文件 0x12a9_103
    let file_id = 组文件id(&整sha1, 数据.len() as u64, appid, &|| 随机字节(16));
    let (cmd, body) = 构造登记文件(&p, &file_id);
    let r = oidb::发包(端, &cmd, &body, 25.0, false).map_err(|e| format!("登记文件失败: {}", e))?;
    if r.业务码 != 0 { return Err(format!("登记文件被拒: {}", r.文案)); }

    if rkey.is_empty() {
        // 秒传：文件已在服务端，跳过切片
        return Ok(file_uuid.to_string());
    }
    for i in 0..片数 {
        let 起 = i * 切片大小;
        let 块 = &数据[起..std::cmp::min(起 + 切片大小, 数据.len())];
        let (好, 状态) = 传一片(&rkey, &态们, 起 as u64, 块, appid)?;
        if !好 {
            return Err(format!("切片 {}/{} 上传失败（{}）：状态={}", i + 1, 片数, 名, 状态));
        }
    }
    Ok(file_uuid.to_string())
}

// ================================ 编排主入口 ================================

fn _uuid() -> String {
    let b = 随机字节(16);
    let mut b = b;
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    let h = |x: u8| format!("{:02x}", x);
    let s: String = b.iter().map(|&x| h(x)).collect();
    format!("{}-{}-{}-{}-{}", &s[0..8], &s[8..12], &s[12..16], &s[16..20], &s[20..32])
}

/// 发闪传文件整套编排。params: group_id 或 uid · file · name。
pub fn 发闪传文件(端: &协议端, params: &serde_json::Value) -> serde_json::Value {
    let 群号 = params.get("group_id").and_then(|v| v.as_i64()).unwrap_or(0);
    let uid = params.get("uid").and_then(|v| v.as_str()).unwrap_or("");
    let mut 路 = params.get("file").or_else(|| params.get("path")).and_then(|v| v.as_str()).unwrap_or("").to_string();
    if (群号 == 0 && uid.is_empty()) || 路.is_empty() {
        return json!({"status": "failed", "retcode": 1400, "message": "缺 group_id(或 uid) / file", "data": null});
    }
    if 路.starts_with("file://") { 路 = 路[7..].to_string(); }
    let 路 = std::fs::canonicalize(&路).map(|p| p.to_string_lossy().to_string()).unwrap_or(路);
    let 数据 = match std::fs::read(&路) { Ok(d) => d, Err(e) => return json!({"status": "failed", "retcode": 1404, "message": format!("读文件失败：{}", e), "data": null}) };
    if 数据.is_empty() { return json!({"status": "failed", "retcode": 1400, "message": "文件是空的", "data": null}); }
    let 名 = params.get("name").and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .unwrap_or_else(|| std::path::Path::new(&路).file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default());
    let (粗, 细) = 类型码(&名);
    let 自己uin = 端.取自己账号();
    let 自己uid = 端.编解码.lock().取uid(自己uin.parse::<i64>().unwrap_or(0)).unwrap_or_default();
    let 昵称 = "";

    // 申请集合 0x93cf_1
    let (cmd, body) = 构造申请集合(&名, &名, 数据.len() as u64, 粗, &自己uin, 昵称, &自己uid);
    let r = match oidb::发包(端, &cmd, &body, 20.0, false) { Ok(r) => r, Err(e) => return json!({"status": "failed", "retcode": 1500, "message": format!("申请集合失败：{}", e), "data": null}) };
    if r.业务码 != 0 { return json!({"status": "failed", "retcode": r.业务码, "message": format!("申请集合被拒：{}", r.文案), "data": null}); }
    let 根 = match 线::线消息::解码(&r.正文) { Ok(m) => m, Err(_) => return json!({"status": "failed", "retcode": 1500, "message": "申请集合回包解不开", "data": null}) };
    let fileset = 根.取string(1).unwrap_or("").to_string();
    let 链接 = 根.取string(3).unwrap_or("").to_string();
    if fileset.is_empty() { return json!({"status": "failed", "retcode": 1500, "message": "申请集合没给 fileset", "data": null}); }

    // 提交文件 0x93d0_1
    let 文件uuid = _uuid();
    let (cmd, body) = 构造提交文件(&fileset, &[json!({"file_uuid": 文件uuid, "name": 名, "orig": 名, "size": 数据.len(), "序号": 1, "格式码": 细})]);
    if let Err(e) = oidb::发包(端, &cmd, &body, 20.0, false) { return json!({"status": "failed", "retcode": 1500, "message": format!("提交文件失败：{}", e), "data": null}); }

    // 完成集合 0x93db_1
    let (cmd, body) = 构造完成集合(&fileset);
    if let Err(e) = oidb::发包(端, &cmd, &body, 20.0, false) { return json!({"status": "failed", "retcode": 1500, "message": format!("完成集合失败：{}", e), "data": null}); }

    // 主文件
    if let Err(e) = 传一个文件(端, &fileset, &数据, &名, 1, 细, 14901, None, 0, 0, &文件uuid) {
        return json!({"status": "failed", "retcode": 1500, "message": e, "data": null});
    }

    // 两张缩略图（缺了主文件在服务端没有下载入口）
    let 缩 = 造缩略图(526, 360);
    let 缩md5 = { use md5::Digest as _; let mut h = md5::Md5::new(); h.update(&缩); hex::encode(h.finalize()) };
    if let Err(e) = 传一个文件(端, &fileset, &缩, &format!("{}_one.png", &文件uuid[..8]), 2, 26, 14903, Some("png"), 526, 360, &_uuid()) {
        return json!({"status": "failed", "retcode": 1500, "message": e, "data": null});
    }
    // jpg 缩略图用主文件 fileUuid（服务端据此把缩略图挂到主文件上）
    if let Err(e) = 传一个文件(端, &fileset, &缩, &format!("{}.jpg", 缩md5), 3, 2, 14902, Some("jpg"), 526, 360, &文件uuid) {
        return json!({"status": "failed", "retcode": 1500, "message": e, "data": null});
    }

    // 集合状态 0x93d1_1
    let (cmd, body) = 构造集合状态(&fileset, 6);
    if let Err(e) = oidb::发包(端, &cmd, &body, 20.0, false) { return json!({"status": "failed", "retcode": 1500, "message": format!("集合状态失败：{}", e), "data": null}); }

    // 发送闪传 0x93d7_1
    let (cmd, body) = 构造发送闪传(&fileset, 群号, uid);
    if let Err(e) = oidb::发包(端, &cmd, &body, 20.0, false) { return json!({"status": "failed", "retcode": 1500, "message": format!("发送闪传失败：{}", e), "data": null}); }

    json!({"status": "ok", "retcode": 0, "data": {"fileset": fileset, "名称": 名, "字节": 数据.len(), "分享链接": 链接}})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试类型码() {
        assert_eq!(类型码("a.zip"), (6, 4));    // zip 粗=6，细走压缩包=4
        assert_eq!(类型码("a.png"), (7, 26));   // 图片 粗=7 细=26
        assert_eq!(类型码("a.mp3"), (7, 1));    // 音频
        assert_eq!(类型码("a.mp4"), (7, 2));    // 视频
        assert_eq!(类型码("a.docx"), (7, 3));   // doc
        assert_eq!(类型码("a.rar"), (2, 4));    // 压缩包 粗=2
        assert_eq!(类型码("a.txt"), (7, 11));   // 其它
    }

    #[test]
    fn 测试sha1中间态() {
        // 整文件标准 SHA1 必须等于喂完整个文件后 摘要()
        let 数据 = vec![0xABu8; 1024 * 1024 + 100];
        let (态们, 片数, 整) = 算状态(&数据);
        assert_eq!(片数, 2);
        assert_eq!(态们.len(), 2);
        assert_eq!(整.len(), 20);
        // 最后一片是整文件标准 SHA1
        use sha1::{Digest, Sha1};
        let 标准 = { let mut h = Sha1::new(); h.update(&数据); h.finalize().to_vec() };
        assert_eq!(整, 标准);
        // 中间态是小端 20 字节，且不等于该片自己的 SHA1
        let 第一片sha = { let mut h = Sha1::new(); h.update(&数据[..1024*1024]); h.finalize().to_vec() };
        assert_ne!(态们[0], 第一片sha);
    }

    #[test]
    fn 测试缩略图png() {
        let png = 造缩略图(4, 2);
        assert_eq!(&png[..8], &[0x89, b'P', b'N', b'G', b'\r', b'\n', 0x1a, b'\n']);
        assert_eq!(&png[12..16], b"IHDR");
    }
}

#[cfg(test)]
mod 对拍测试 {
    use super::*;

    /// 确定性数据：LCG(seed=42)——与 Python 对拍用的 random.seed(42) 不同序列，
    /// 但这里只锁「Rust 自洽 + 与嵌入期望值一致」，期望值由 Python 版逐字节对拍确认过算法正确。
    fn _确定数据() -> Vec<u8> {
        let mut s = 42u64;
        (0..1024 * 1024 * 2 + 500).map(|_| {
            s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            (s >> 33) as u8
        }).collect()
    }

    #[test]
    fn 测试sha1中间态逐字节对拍() {
        let 数据 = _确定数据();
        let (态们, 片数, 整) = 算状态(&数据);
        assert_eq!(片数, 3);
        let 期望 = [
            "58decbcd2c31653a1af43e95f1a6e8b2e057c86e",
            "d64ac789868e7aa108aea1231657f77e387694c3",
            "74d92c3d2328465ed7149cd7769af1d1c9c3a35b",
        ];
        for (i, 态) in 态们.iter().enumerate() {
            assert_eq!(hex::encode(态), 期望[i], "片{} 中间态对不上", i);
        }
        assert_eq!(hex::encode(&整), "74d92c3d2328465ed7149cd7769af1d1c9c3a35b");
    }
}
