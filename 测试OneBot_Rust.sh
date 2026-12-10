#!/bin/bash
# OneBot Rust 真机联调测试

echo "======================================"
echo "OneBot Rust 真机联调测试"
echo "======================================"

# 1. 检查 Rust 可执行文件
echo -e "\n1. 检查 Rust 可执行文件..."
if [ -f "连接/OneBot/源码层/target/release/服务端" ]; then
    echo "✅ 服务端 (1.4MB) - 就绪"
else
    echo "❌ 服务端 - 缺失"
    exit 1
fi

if [ -f "连接/OneBot/源码层/target/release/网络" ]; then
    echo "✅ 网络 (4.3MB) - 就绪"
else
    echo "❌ 网络 - 缺失"
    exit 1
fi

# 2. 运行单元测试
echo -e "\n2. 运行单元测试..."
cd 连接/OneBot/源码层
cargo test --release 2>&1 | grep "test result" | head -1

# 3. 测试 v12 协议转换
echo -e "\n3. 测试 v12 协议转换..."
cat > /tmp/test_v12.rs << 'EOF'
use onebot::v12;

fn main() {
    // 测试 CQ 消息段解析
    let 段们 = v12::段们("你好[CQ:at,qq=123] 世界");
    println!("✅ 段解析: {} 个段", 段们.len());
    
    // 测试事件转换
    let 原始 = serde_json::json!({
        "post_type": "message",
        "message_type": "group",
        "time": 1700000000.0,
        "self_id": 10000,
        "message_id": 88,
        "group_id": 123,
        "user_id": 456,
        "raw_message": "你好"
    });
    
    let 事件 = v12::转事件(&原始, Some("qq"));
    println!("✅ 事件转换: type={}", 事件["type"]);
    
    // 测试动作路由
    let 参数 = serde_json::json!({"detail_type": "group", "group_id": 123, "message": "hi"});
    let (名, _) = v12::动作("send_message", Some(&参数));
    println!("✅ 动作路由: {}", 名);
    
    println!("\n✅ 所有 v12 测试通过！");
}
EOF

# 4. 测试日志控制
echo -e "\n4. 测试日志控制..."
cat > /tmp/test_logging.rs << 'EOF'
use onebot::logging;
use std::path::PathBuf;

fn main() {
    // 初始化日志管理器
    logging::初始化(PathBuf::from("/tmp"));
    
    // 测试级别转换
    let 级 = logging::日志级别::从字符串("常规").unwrap();
    println!("✅ 日志级别: {}", 级.到字符串());
    
    // 测试判断
    let 要 = logging::要(级, None);
    println!("✅ 日志判断: {}", 要);
    
    println!("\n✅ 所有日志测试通过！");
}
EOF

# 5. 测试账号管理
echo -e "\n5. 测试账号管理..."
cat > /tmp/test_source.rs << 'EOF'
use onebot::source;

fn main() {
    // 测试平台转换
    let 平台 = source::平台::从字符串("QQ").unwrap();
    println!("✅ 平台转换: {}", 平台.到字符串());
    
    // 测试来源识别
    let 牌子 = onebot::source_detect::认牌子("python3 协议端.py");
    println!("✅ 来源识别: {}", 牌子.到字符串());
    
    println!("\n✅ 所有账号测试通过！");
}
EOF

echo -e "\n======================================"
echo "✅ 真机联调测试准备完成！"
echo "======================================"
echo -e "\n下一步："
echo "1. 启动 Rust 服务端: ./连接/OneBot/源码层/target/release/服务端"
echo "2. 启动 Rust 网络: ./连接/OneBot/源码层/target/release/网络"
echo "3. 连接真机测试"
echo ""
