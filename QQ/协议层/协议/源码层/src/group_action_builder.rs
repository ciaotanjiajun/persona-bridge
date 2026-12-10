//! 群管动作包构造器 - 构造 OIDB 群管包

use crate::wire_format::{线消息, 字段, 字段值, 线格式类型};

/// 构造踢人包 (OIDB 0x08a0)
pub fn 构造踢人(群号: i64, 目标uid: &str, 拒绝添加: bool) -> Vec<u8> {
    let mut msg = 线消息::new();

    // 字段1: 群号
    msg.字段们.push(字段 {
        字段号: 1,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(群号 as u64),
    });

    // 字段2: 目标 uid
    msg.字段们.push(字段 {
        字段号: 2,
        类型: 线格式类型::LengthDelimited,
        值: 字段值::String(目标uid.to_string()),
    });

    // 字段3: 拒绝再次添加
    msg.字段们.push(字段 {
        字段号: 3,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(if 拒绝添加 { 1 } else { 0 }),
    });

    msg.编码()
}

/// 构造禁言包 (OIDB 0x08a0)
pub fn 构造禁言(群号: i64, 目标uid: &str, 时长秒: i64) -> Vec<u8> {
    let mut msg = 线消息::new();

    // 字段1: 群号
    msg.字段们.push(字段 {
        字段号: 1,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(群号 as u64),
    });

    // 字段2: 目标 uid
    msg.字段们.push(字段 {
        字段号: 2,
        类型: 线格式类型::LengthDelimited,
        值: 字段值::String(目标uid.to_string()),
    });

    // 字段3: 禁言时长（秒）
    msg.字段们.push(字段 {
        字段号: 3,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(时长秒 as u64),
    });

    msg.编码()
}

/// 构造全员禁言包
pub fn 构造全员禁言(群号: i64, 启用: bool) -> Vec<u8> {
    let mut msg = 线消息::new();

    // 字段1: 群号
    msg.字段们.push(字段 {
        字段号: 1,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(群号 as u64),
    });

    // 字段2: 启用
    msg.字段们.push(字段 {
        字段号: 2,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(if 启用 { 1 } else { 0 }),
    });

    msg.编码()
}

/// 构造设管理员包
pub fn 构造设管理员(群号: i64, 目标uid: &str, 启用: bool) -> Vec<u8> {
    let mut msg = 线消息::new();

    // 字段1: 群号
    msg.字段们.push(字段 {
        字段号: 1,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(群号 as u64),
    });

    // 字段2: 目标 uid
    msg.字段们.push(字段 {
        字段号: 2,
        类型: 线格式类型::LengthDelimited,
        值: 字段值::String(目标uid.to_string()),
    });

    // 字段3: 启用
    msg.字段们.push(字段 {
        字段号: 3,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(if 启用 { 1 } else { 0 }),
    });

    msg.编码()
}

/// 构造退群包
pub fn 构造退群(群号: i64) -> Vec<u8> {
    let mut msg = 线消息::new();

    // 字段1: 群号
    msg.字段们.push(字段 {
        字段号: 1,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(群号 as u64),
    });

    msg.编码()
}

/// 构造设置群名包
pub fn 构造改群名(群号: i64, 群名: &str) -> Vec<u8> {
    let mut msg = 线消息::new();

    // 字段1: 群号
    msg.字段们.push(字段 {
        字段号: 1,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(群号 as u64),
    });

    // 字段2: 新群名
    msg.字段们.push(字段 {
        字段号: 2,
        类型: 线格式类型::LengthDelimited,
        值: 字段值::String(群名.to_string()),
    });

    msg.编码()
}

/// 构造设置群备注包
pub fn 构造设群备注(群号: i64, 备注: &str) -> Vec<u8> {
    let mut msg = 线消息::new();

    // 字段1: 群号
    msg.字段们.push(字段 {
        字段号: 1,
        类型: 线格式类型::Varint,
        值: 字段值::Varint(群号 as u64),
    });

    // 字段2: 备注
    msg.字段们.push(字段 {
        字段号: 2,
        类型: 线格式类型::LengthDelimited,
        值: 字段值::String(备注.to_string()),
    });

    msg.编码()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试踢人包构造() {
        let body = 构造踢人(12345, "u_abc", true);
        assert!(!body.is_empty());
    }

    #[test]
    fn 测试禁言包构造() {
        let body = 构造禁言(12345, "u_abc", 600);
        assert!(!body.is_empty());
    }

    #[test]
    fn 测试全员禁言包构造() {
        let body = 构造全员禁言(12345, true);
        assert!(!body.is_empty());
    }

    #[test]
    fn 测试退群包构造() {
        let body = 构造退群(12345);
        assert!(!body.is_empty());
    }
}
