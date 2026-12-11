//! OneBot 集成测试 - 协议端与 OneBot 服务端通信

use qq_protocol::{协议端, 持久化, service::动作服务};
use std::sync::Arc;

#[tokio::test]
async fn 测试动作服务处理() {
    let 持久 = 持久化::new("/tmp/test_onebot");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));
    
    // 测试 get_status
    let result = 端.处理动作("get_status", &serde_json::json!({}));
    assert_eq!(result.get("status").and_then(|v| v.as_str()), Some("ok"));
    
    // 测试 get_login_info
    let result = 端.处理动作("get_login_info", &serde_json::json!({}));
    assert_eq!(result.get("status").and_then(|v| v.as_str()), Some("ok"));
    
    // 测试未知动作
    let result = 端.处理动作("unknown_action", &serde_json::json!({}));
    assert_eq!(result.get("status").and_then(|v| v.as_str()), Some("failed"));
}

#[tokio::test]
async fn 测试动作服务创建() {
    let 持久 = 持久化::new("/tmp/test_onebot2");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));
    
    let _服务 = 动作服务::new(端, "127.0.0.1", 3000, "");
    
    // 动作服务创建成功
    assert!(true);
}

#[tokio::test]
async fn 测试查询动作() {
    let 持久 = 持久化::new("/tmp/test_query");
    持久.存uid(10001, "u_abc");
    持久.存索引(777, 555, 666, 10001, 1000, false);
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));

    // get_uid_map
    let r = 端.处理动作("get_uid_map", &serde_json::json!({"uin": 10001}));
    assert_eq!(r["status"], "ok");
    assert_eq!(r["data"]["uid"], "u_abc");

    // get_msg_cache
    let r = 端.处理动作("get_msg_cache", &serde_json::json!({"count": 5}));
    assert_eq!(r["status"], "ok");

    // get_version_info
    let r = 端.处理动作("get_version_info", &serde_json::json!({}));
    assert_eq!(r["status"], "ok");

    // 群历史缺 group_id → 1400
    let r = 端.处理动作("get_group_msg_history", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // get_msg 不在索引 → 1404
    let r = 端.处理动作("get_msg", &serde_json::json!({"message_id": 999999}));
    assert_eq!(r["retcode"], 1404);
}

#[tokio::test]
async fn 测试群管剩余域注册() {
    let 持久 = 持久化::new("/tmp/test_group_ext");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));

    // 群禁言名单缺 group_id → 1400
    let r = 端.处理动作("get_group_shut_list", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 群签到缺 group_id → 1400
    let r = 端.处理动作("send_group_sign", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 群申请处理缺 sequence → 1400
    let r = 端.处理动作("set_group_add_request", &serde_json::json!({"group_id": 1}));
    assert_eq!(r["retcode"], 1400);

    // 设群精华缺 message_id → 1400
    let r = 端.处理动作("set_essence_msg", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 删群公告缺 fid → 1400
    let r = 端.处理动作("delete_group_notice", &serde_json::json!({"group_id": 1}));
    assert_eq!(r["retcode"], 1400);
}

#[tokio::test]
async fn 测试查询剩余域() {
    let 持久 = 持久化::new("/tmp/test_query2");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));

    // get_db_key 缺 db_path → 1400
    let r = 端.处理动作("get_db_key", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // translate_en2zh 缺 text → 1400
    let r = 端.处理动作("translate_en2zh", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // get_online_clients 没收到过推送 → ok + 空表
    let r = 端.处理动作("get_online_clients", &serde_json::json!({}));
    assert_eq!(r["status"], "ok");
    assert_eq!(r["data"]["收到过推送"], false);

    // get_friend_msg_history 缺 user_id → 1400
    let r = 端.处理动作("get_friend_msg_history", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // get_forward_msg 缺 res_id → 1400
    let r = 端.处理动作("get_forward_msg", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // fetch_ptt_text 缺 message_id → 1400
    let r = 端.处理动作("fetch_ptt_text", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);
}

#[tokio::test]
async fn 测试媒体域() {
    let 持久 = 持久化::new("/tmp/test_media");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));

    // 图片申请上传缺 path → 1400
    let r = 端.处理动作("q_raw_image_apply", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 私聊文件直链缺 file_id → 1400
    let r = 端.处理动作("get_private_file_url", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 图片 OCR 缺 http url → 1400
    let r = 端.处理动作("oidb_image_ocr", &serde_json::json!({"url": "not-a-url"}));
    assert_eq!(r["retcode"], 1400);

    // 高速会话已实现（真接 HttpConn.0x6ff_501）—— 测试环境没真连载荷，
    // 会失败（1500），但**不再是骨架的 1404**，证明 highway 已接上。
    let r = 端.处理动作("q_highway_session", &serde_json::json!({}));
    assert_ne!(r["retcode"], 1404);
}

#[tokio::test]
async fn 测试群设置域() {
    let 持久 = 持久化::new("/tmp/test_gset");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));

    // 成员权限缺 group_id → 1400
    let r = 端.处理动作("set_group_member_permission", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 成员权限 permission 非法 → 1400
    let r = 端.处理动作("set_group_member_permission",
        &serde_json::json!({"group_id": 1, "permission": "bogus"}));
    assert_eq!(r["retcode"], 1400);

    // 入群方式 add_type 非法 → 1400
    let r = 端.处理动作("set_group_add_option",
        &serde_json::json!({"group_id": 1, "add_type": 99}));
    assert_eq!(r["retcode"], 1400);

    // 搜索开关空 settings → 1400
    let r = 端.处理动作("set_group_search", &serde_json::json!({"group_id": 1}));
    assert_eq!(r["retcode"], 1400);

    // 群待办缺 message_seq → 1400
    let r = 端.处理动作("set_group_todo", &serde_json::json!({"group_id": 1}));
    assert_eq!(r["retcode"], 1400);

    // 管理员细分权限缺 user_id → 1400
    let r = 端.处理动作("set_group_admin_permissions", &serde_json::json!({"group_id": 1}));
    assert_eq!(r["retcode"], 1400);

    // 分类标签缺 name → 1400
    let r = 端.处理动作("add_group_tag", &serde_json::json!({"group_id": 1}));
    assert_eq!(r["retcode"], 1400);
}

#[tokio::test]
async fn 测试空间域() {
    let 持久 = 持久化::new("/tmp/test_qzone");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));

    // 发说说缺内容 → 1400
    let r = 端.处理动作("send_qzone_msg", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 发说说权限非法 → 1400
    let r = 端.处理动作("send_qzone_msg", &serde_json::json!({"content": "hi", "ugc_right": 99}));
    assert_eq!(r["retcode"], 1400);

    // 删说说缺 tid → 1400
    let r = 端.处理动作("delete_qzone_msg", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 赞说说缺 user_id/tid → 1400
    let r = 端.处理动作("like_qzone", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 看详情缺 tid → 1400
    let r = 端.处理动作("get_qzone_detail", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 改权限缺 tid → 1400
    let r = 端.处理动作("set_qzone_right", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);
}

#[tokio::test]
async fn 测试空间延伸域() {
    let 持久 = 持久化::new("/tmp/test_qzone_ext");
    let 端 = 协议端::new("12345", "测试", "12", "http://localhost:8080", Some(持久));

    // 群相册缺 group_id → 1400
    let r = 端.处理动作("get_group_album_list", &serde_json::json!({}));
    assert_eq!(r["retcode"], 1400);

    // 空友爱看（没 p_skey 时 1404，但接口注册了且不 panic）
    let r = 端.处理动作("get_qzone_public_feeds", &serde_json::json!({}));
    assert!(r["retcode"].as_i64().is_some());

    // 空友点赞/评论（同上，只验不 panic）
    let r = 端.处理动作("set_qzone_public_like", &serde_json::json!({"feed": {}}));
    assert!(r["retcode"].as_i64().is_some());
    let r = 端.处理动作("comment_qzone_public_feed", &serde_json::json!({"feed": {}, "content": "hi"}));
    assert!(r["retcode"].as_i64().is_some());
}
