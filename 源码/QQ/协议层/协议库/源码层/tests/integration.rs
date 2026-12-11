//! 集成测试 - 协议端与载荷层通信

use qq_protocol::{协议端, 持久化, hook::假钩子};

#[tokio::test]
async fn 测试假钩子发包() {
    let mut 钩子 = 假钩子::new();
    let result = 钩子.发包("test.cmd", b"hello", false).await;
    assert!(result.is_ok());
}

#[tokio::test]
async fn 测试持久化() {
    let 持久 = 持久化::new("/tmp/test_qq");
    
    // 测试 uid 存取
    持久.存uid(12345, "test_uid");
    let uid = 持久.查uid(12345);
    assert_eq!(uid, Some("test_uid".to_string()));
    
    // 测试消息存取
    持久.存消息(1, 100, 200, 1000, "hello", false, "message");
    let msg = 持久.查消息(1);
    assert!(msg.is_some());
}

#[test]
fn 测试协议端创建() {
    let 持久 = 持久化::new("/tmp/test_qq2");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));
    
    assert_eq!(端.账号, "12345");
    assert_eq!(端.昵称, "测试");
}
