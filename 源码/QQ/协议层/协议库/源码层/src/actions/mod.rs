//! 接口注册系统 - Rust 实现
//! 替代 接口/注册.py

pub mod message;
pub mod account;
pub mod group;
pub mod group_ext;
pub mod media;
pub mod group_settings;
pub mod qzone;
pub mod qzone_ext;
pub mod group_file;
pub mod friend;
pub mod query;
pub mod sticker;
pub mod forward;
pub mod flash;
pub mod flash_send;
pub mod alias;

use std::collections::HashMap;
use std::sync::Arc;

/// 动作处理函数类型
pub type 动作处理者 = Arc<dyn Fn(&crate::protocol::协议端, &serde_json::Value) -> serde_json::Value + Send + Sync>;

/// 接口注册表
pub struct 接口注册表 {
    表: HashMap<String, 动作处理者>,
}

impl 接口注册表 {
    pub fn new() -> Self {
        Self {
            表: HashMap::new(),
        }
    }

    /// 注册动作处理者
    pub fn 注册(&mut self, 名字: &str, 处理者: 动作处理者) {
        self.表.insert(名字.to_string(), 处理者);
    }

    /// 获取动作处理者
    pub fn 拿(&self, 名字: &str) -> Option<&动作处理者> {
        self.表.get(名字)
    }

    /// 获取所有已注册的动作名
    pub fn 全部(&self) -> Vec<String> {
        let mut 名字们: Vec<String> = self.表.keys().cloned().collect();
        名字们.sort();
        名字们
    }

    /// 载入所有接口模块
    pub fn 载入(&mut self) {
        self._注册消息();
        self._注册账号();
        self._注册群管();
        self._注册查询();
        self._注册表情();
        self._注册转发();
        self._注册闪传();
        self._注册别名();
        self._注册媒体();
        self._注册群设置();
        self._注册空间();
        self._注册空间延伸();
    }

    fn _注册消息(&mut self) {
        self.注册("send_msg", Arc::new(message::发消息));
        self.注册("send_group_msg", Arc::new(message::发消息));
        self.注册("send_private_msg", Arc::new(message::发消息));
        self.注册("delete_msg", Arc::new(message::撤回));
    }

    fn _注册账号(&mut self) {
        self.注册("get_account_list", Arc::new(account::账号清单));
        self.注册("logout", Arc::new(account::退出登录));
        self.注册("get_status", Arc::new(account::取状态));
        self.注册("get_login_info", Arc::new(account::取登录信息));
        self.注册("get_version_info", Arc::new(account::取版本信息));
        self.注册("request_decrypt_key", Arc::new(account::解密钥匙));
        self.注册("get_cookies", Arc::new(account::取cookie));
        self.注册("get_cookies_str", Arc::new(account::取cookie));
        self.注册("get_csrf_token", Arc::new(account::取令牌));
        self.注册("get_credentials", Arc::new(account::取凭据));
        // 第 1 批缺口动作：资料/账号设置
        self.注册("set_self_longnick", Arc::new(account::设个性签名));
        self.注册("set_qq_profile", Arc::new(account::设资料));
        self.注册("set_qq_avatar", Arc::new(account::设头像));
        self.注册("set_input_status", Arc::new(account::设输入状态));
        // 第 3 批：点赞域
        self.注册("get_profile_like", Arc::new(account::取获赞));
        self.注册("get_like_list", Arc::new(account::获赞列表));
        self.注册("send_like", Arc::new(account::点赞或戳一戳));
        self.注册("friend_poke", Arc::new(account::点赞或戳一戳));
        self.注册("group_poke", Arc::new(account::点赞或戳一戳));
        self.注册("get_stranger_info", Arc::new(account::取陌生人资料));
        self.注册("oidb_fetch_user_profile", Arc::new(account::取陌生人资料));
    }

    fn _注册群管(&mut self) {
        self.注册("set_group_kick", Arc::new(group::踢人));
        self.注册("set_group_ban", Arc::new(group::禁言));
        self.注册("set_group_whole_ban", Arc::new(group::全员禁言));
        self.注册("set_group_admin", Arc::new(group::设管理员));
        self.注册("set_group_leave", Arc::new(group::退群));
        self.注册("set_group_name", Arc::new(group::改群名));
        self.注册("set_group_card", Arc::new(group::改群名片));
        self.注册("set_group_special_title", Arc::new(group::设头衔));
        self.注册("set_group_remark", Arc::new(group::设群备注));
        // 群管延伸（2026-12-10）：群扩展信息 / 群头像 / 群列表别名
        self.注册("oidb_fetch_group_ext_info", Arc::new(group_ext::群扩展信息));
        self.注册("set_group_portrait", Arc::new(group_ext::改群头像));
        self.注册("get_group_honor_info", Arc::new(group_ext::取群荣誉));
        self.注册("oidb_get_group_honor_info", Arc::new(group_ext::取群荣誉));
        self.注册("get_group_signed_list", Arc::new(group_ext::群今日签到名单));
        self.注册("oidb_fetch_group_list", Arc::new(query::取群列表));
        // 群管剩余域（group_ext.rs）：精华/签到/荣誉/禁言名单/群申请/群公告
        self.注册("set_essence_msg", Arc::new(group_ext::设群精华));
        self.注册("delete_essence_msg", Arc::new(group_ext::撤群精华));
        self.注册("get_essence_msg_list", Arc::new(group_ext::群精华列表));
        self.注册("q_essence_list", Arc::new(group_ext::群精华列表));
        self.注册("send_group_sign", Arc::new(group_ext::群签到));
        self.注册("set_group_sign", Arc::new(group_ext::群签到));
        self.注册("oidb_send_group_sign", Arc::new(group_ext::群签到));
        self.注册("get_group_shut_list", Arc::new(group_ext::群禁言名单));
        self.注册("get_group_system_msg", Arc::new(group_ext::群申请列表));
        self.注册("set_group_add_request", Arc::new(group_ext::群申请处理));
        self.注册("get_group_notice", Arc::new(group_ext::取群公告));
        self.注册("send_group_notice", Arc::new(group_ext::发群公告));
        self.注册("delete_group_notice", Arc::new(group_ext::删群公告));
        self._注册好友();
        self._注册群文件();
    }

    fn _注册群文件(&mut self) {
        self.注册("get_group_file_count", Arc::new(group_file::群文件数));
        self.注册("get_group_file_system_info", Arc::new(group_file::群文件空间));
        self.注册("get_group_files", Arc::new(group_file::群文件列表));
        self.注册("get_group_files_by_folder", Arc::new(group_file::群文件列表));
        self.注册("q_raw_files", Arc::new(group_file::群文件列表));
        self.注册("get_group_file_url", Arc::new(group_file::群文件链接));
        self.注册("q_raw_file_url", Arc::new(group_file::群文件链接));
        self.注册("delete_group_file", Arc::new(group_file::删群文件));
        self.注册("rename_group_file", Arc::new(group_file::改名群文件));
        self.注册("move_group_file", Arc::new(group_file::移动群文件));
        self.注册("create_group_file_folder", Arc::new(group_file::建群目录));
        self.注册("delete_group_file_folder", Arc::new(group_file::删群目录));
        self.注册("rename_group_file_folder", Arc::new(group_file::目录改名));
        // —— 群文件延伸（2026-12-10 搬）——
        self.注册("upload_group_file", Arc::new(group_file::上传群文件));
        self.注册("q_raw_share_link", Arc::new(group_file::群分享链接));
        self.注册("get_group_share_link", Arc::new(group_file::群分享链接));
        self.注册("get_group_tags", Arc::new(group_file::群标签));
        self.注册("q_raw_tags", Arc::new(group_file::群标签));
        self.注册("get_group_todo_list", Arc::new(group_file::群待办));
        self.注册("q_raw_todo", Arc::new(group_file::群待办));
        self.注册("oidb_publish_group_file", Arc::new(group_file::发布群文件));
        self.注册("publish_group_file", Arc::new(group_file::发布群文件));
        self.注册("oidb_trans_group_file", Arc::new(group_file::转存群文件));
        self.注册("trans_group_file", Arc::new(group_file::转存群文件));
    }

    fn _注册好友(&mut self) {
        self.注册("set_friend_remark", Arc::new(friend::设好友备注));
        self.注册("set_friends_category", Arc::new(friend::设好友分组));
        self.注册("delete_friend", Arc::new(friend::删好友));
        self.注册("clear_friend_remark", Arc::new(friend::清好友备注));
        self.注册("set_friend_add_request", Arc::new(friend::好友申请处理));
        // —— 好友域延伸（2026-12-10 搬）——
        self.注册("oidb_fetch_friend_list_page", Arc::new(query::取好友列表));
        self.注册("oidb_fetch_user_profile_by_uid", Arc::new(friend::按uid查资料));
        self.注册("oidb_get_stranger_status", Arc::new(friend::在线状态));
        self.注册("get_unidirectional_friend_list", Arc::new(friend::单向好友));
        self.注册("oidb_get_unidirectional_friend_list", Arc::new(friend::单向好友));
        self.注册("get_doubt_friends_add_request", Arc::new(friend::陌生申请列表));
        self.注册("set_doubt_friends_add_request", Arc::new(friend::陌生申请处理));
    }

    fn _注册查询(&mut self) {
        self.注册("get_friend_list", Arc::new(query::取好友列表));
        self.注册("get_group_list", Arc::new(query::取群列表));
        self.注册("get_group_info", Arc::new(query::取群信息));
        self.注册("get_group_member_list", Arc::new(query::取群成员列表));
        self.注册("get_group_member_list_raw", Arc::new(query::取群成员列表原始));
        self.注册("oidb_get_admin_permissions", Arc::new(query::取管理权限));
        self.注册("get_group_admin_permissions", Arc::new(query::取管理权限));
        self.注册("get_group_member_info", Arc::new(query::取群成员信息));
        self.注册("get_msg_cache", Arc::new(query::取本地消息缓存));
        self.注册("get_local_msg_history", Arc::new(query::取本地消息缓存));
        self.注册("get_uid_map", Arc::new(query::取uid映射));
        self.注册("get_group_msg_history", Arc::new(query::取群历史));
        self.注册("get_msg", Arc::new(query::取单条消息));
        self.注册("mark_msg_as_read", Arc::new(query::标记已读));
        self.注册("get_at_all_remain", Arc::new(query::艾特全体剩余));
        self.注册("oidb_get_at_all_remain", Arc::new(query::艾特全体剩余));
        self.注册("get_group_at_all_remain", Arc::new(query::艾特全体剩余));
        self.注册("oidb_dump", Arc::new(query::原始转储));
        // 查询剩余域
        self.注册("get_db_key", Arc::new(query::取库密钥));
        self.注册("q_raw_dbkey", Arc::new(query::取库密钥));
        self.注册("translate_en2zh", Arc::new(query::英翻中));
        self.注册("en2zh", Arc::new(query::英翻中));
        self.注册("get_online_clients", Arc::new(query::在线设备));
        self.注册("get_friend_msg_history", Arc::new(query::取私聊历史));
        self.注册("get_private_msg_history", Arc::new(query::取私聊历史));
        self.注册("oidb_fetch_download_rkeys", Arc::new(query::下载rkey));
        self.注册("get_forward_msg", Arc::new(query::取合并转发));
        self.注册("q_raw_forward", Arc::new(query::取合并转发));
        self.注册("fetch_ptt_text", Arc::new(query::语音转文字));
        self.注册("get_ptt_text", Arc::new(query::语音转文字));
        self.注册("get_record_text", Arc::new(query::语音转文字));
        self.注册("decode_voice", Arc::new(query::语音转码));
        self.注册("voice_to_wav", Arc::new(query::语音转码));
        // 查询域延伸（2026-12-10）
        self.注册("oidb_fetch_robot_uin_ranges", Arc::new(query::机器人号段));
        self.注册("oidb_fetch_ai_voice_list", Arc::new(query::AI语音列表));
        self.注册("oidb_fetch_ai_voice", Arc::new(query::AI语音合成));
    }

    fn _注册表情(&mut self) {
        self.注册("get_favorite_stickers", Arc::new(sticker::拉收藏表情列表));
        self.注册("fetch_custom_face_list", Arc::new(sticker::拉收藏表情列表));
        self.注册("oidb_fetch_custom_face_list", Arc::new(sticker::拉收藏表情列表));
        self.注册("delete_favorite_sticker", Arc::new(sticker::删收藏表情));
        self.注册("delete_custom_face", Arc::new(sticker::删收藏表情));
        self.注册("oidb_delete_custom_face", Arc::new(sticker::删收藏表情));
        self.注册("set_group_reaction", Arc::new(sticker::设表情回应));
        // 第 4 批：表情域补全
        self.注册("set_msg_emoji_like", Arc::new(sticker::设表情回应按开关));
        self.注册("oidb_set_msg_emoji_like", Arc::new(sticker::设表情回应按开关));
        self.注册("fetch_sys_faces", Arc::new(sticker::拉系统表情));
        self.注册("search_sys_faces", Arc::new(sticker::拉系统表情));
        self.注册("fetch_face_entity", Arc::new(sticker::查单个表情));
        self.注册("send_custom_face", Arc::new(sticker::发收藏表情));
        self.注册("add_favorite_sticker", Arc::new(sticker::加收藏表情));
        self.注册("delete_group_reaction", Arc::new(sticker::撤表情回应));
        self.注册("unset_group_reaction", Arc::new(sticker::撤表情回应));
        self.注册("get_emoji_likes", Arc::new(sticker::看表情回应者));
        self.注册("fetch_emoji_like", Arc::new(sticker::看表情回应者));
        self.注册("get_msg_emoji_likes", Arc::new(sticker::看表情回应者));
        self.注册("oidb_get_emoji_likes", Arc::new(sticker::看表情回应者));
        self.注册("fetch_reaction_summary", Arc::new(sticker::表情回应汇总));
        self.注册("oidb_fetch_reaction_summary", Arc::new(sticker::表情回应汇总));
        self.注册("modify_custom_face", Arc::new(sticker::改表情备注));
        self.注册("fetch_custom_face_detail", Arc::new(sticker::拉表情备注));
        self.注册("order_custom_face", Arc::new(sticker::表情移动指令));
        self.注册("move_custom_face_to_front", Arc::new(sticker::表情移动到最前));
        self.注册("move_custom_face", Arc::new(sticker::表情移动到最前));
    }

    fn _注册转发(&mut self) {
        self.注册("send_forward_msg", Arc::new(forward::发合并转发));
        self.注册("send_json_card", Arc::new(forward::发LightApp卡片));
        self.注册("send_tuwen_ark", Arc::new(forward::发图文ark));
        self.注册("send_ark_share", Arc::new(forward::取ark推荐卡));
        self.注册("send_group_ark_share", Arc::new(forward::取ark推荐卡));
        self.注册("share_group_ex", Arc::new(forward::取ark推荐卡));
    }

    fn _注册闪传(&mut self) {
        self.注册("list_filesets", Arc::new(flash::闪传列表));
        self.注册("send_group_flash", Arc::new(flash_send::发闪传文件));
        self.注册("q_flash_group", Arc::new(flash_send::发闪传文件));
        self.注册("oidb_list_filesets", Arc::new(flash::闪传列表));
        self.注册("get_fileset_detail", Arc::new(flash::闪传详情));
        self.注册("oidb_get_fileset_detail", Arc::new(flash::闪传详情));
        self.注册("get_fileset_info", Arc::new(flash::闪传详情));
        self.注册("oidb_get_download_url", Arc::new(flash::文件集下载信息));
        self.注册("get_download_url", Arc::new(flash::文件集下载信息));
        self.注册("get_flash_download_url", Arc::new(flash::文件集下载信息));
        self.注册("delete_flash_file", Arc::new(flash::删闪传文件));
        self.注册("rename_flash_file", Arc::new(flash::改闪传文件));
    }

    fn _注册别名(&mut self) {
        self.注册("get_group_root_files", Arc::new(alias::群根目录文件));
        self.注册("upload_private_file", Arc::new(alias::私聊传文件));
        self.注册("can_send_image", Arc::new(alias::能发图));
        self.注册("can_send_record", Arc::new(alias::能发语音));
        self.注册("get_web_credentials", Arc::new(alias::网页凭据));
        self.注册("get_group_requests", Arc::new(alias::加群请求列表));
        self.注册("get_friend_requests", Arc::new(alias::好友申请列表));
    }

    fn _注册媒体(&mut self) {
        self.注册("q_raw_image_apply", Arc::new(media::图片申请上传));
        self.注册("get_private_file_url", Arc::new(media::私聊文件直链));
        self.注册("oidb_get_private_file_url", Arc::new(media::私聊文件直链));
        self.注册("oidb_image_ocr", Arc::new(media::图片OCR));
        self.注册("q_highway_session", Arc::new(media::高速会话));
        self.注册("q_highway_try", Arc::new(media::试传一帧));
    }

    fn _注册群设置(&mut self) {
        // 0x89a_0 settings 族
        self.注册("set_group_member_permission", Arc::new(group_settings::设成员权限));
        self.注册("oidb_set_member_permission", Arc::new(group_settings::设成员权限));
        self.注册("set_group_add_option", Arc::new(group_settings::设入群方式));
        self.注册("oidb_set_add_option", Arc::new(group_settings::设入群方式));
        self.注册("set_new_member_history_visibility", Arc::new(group_settings::设新成员历史));
        self.注册("oidb_set_new_member_history_visibility", Arc::new(group_settings::设新成员历史));
        self.注册("set_group_search", Arc::new(group_settings::设群搜索开关));
        self.注册("oidb_set_group_search", Arc::new(group_settings::设群搜索开关));
        // 分类标签
        self.注册("add_group_tag", Arc::new(group_settings::加群分类标签));
        self.注册("oidb_add_group_tag", Arc::new(group_settings::加群分类标签));
        self.注册("delete_group_tag", Arc::new(group_settings::删群分类标签));
        self.注册("oidb_delete_group_tag", Arc::new(group_settings::删群分类标签));
        // 管理员接验证
        self.注册("set_group_admin_receive_verify", Arc::new(group_settings::设管理员接验证));
        self.注册("oidb_set_group_admin_receive_verify", Arc::new(group_settings::设管理员接验证));
        // 群待办
        self.注册("set_group_todo", Arc::new(group_settings::设群待办));
        self.注册("oidb_set_group_todo", Arc::new(group_settings::设群待办));
        self.注册("complete_group_todo", Arc::new(group_settings::完成群待办));
        self.注册("oidb_complete_group_todo", Arc::new(group_settings::完成群待办));
        self.注册("cancel_group_todo", Arc::new(group_settings::取消群待办));
        self.注册("oidb_cancel_group_todo", Arc::new(group_settings::取消群待办));
        // 管理员细分权限
        self.注册("set_group_admin_permissions", Arc::new(group_settings::设管理员细分权限));
        self.注册("oidb_set_admin_permissions", Arc::new(group_settings::设管理员细分权限));
    }

    fn _注册空间(&mut self) {
        self.注册("send_qzone_msg", Arc::new(qzone::发说说));
        self.注册("post_qzone_feed", Arc::new(qzone::发说说));
        self.注册("delete_qzone_msg", Arc::new(qzone::删说说));
        self.注册("like_qzone", Arc::new(qzone::赞说说));
        self.注册("unlike_qzone", Arc::new(qzone::赞说说));
        self.注册("get_qzone_detail", Arc::new(qzone::看说说详情));
        self.注册("set_qzone_right", Arc::new(qzone::改说说权限));
        self.注册("get_qzone_feed", Arc::new(qzone::说说列表));
        self.注册("get_qzone_feeds", Arc::new(qzone::说说列表));
    }

    fn _注册空间延伸(&mut self) {
        self.注册("get_group_album_list", Arc::new(qzone_ext::取群相册));
        self.注册("get_qun_album_list", Arc::new(qzone_ext::取群相册));
        self.注册("get_qzone_public_feeds", Arc::new(qzone_ext::取空友爱看));
        self.注册("set_qzone_public_like", Arc::new(qzone_ext::空友点赞));
        self.注册("comment_qzone_public_feed", Arc::new(qzone_ext::空友评论));
    }
}

/// 全局接口注册表
pub static 接口表: once_cell::sync::Lazy<parking_lot::RwLock<接口注册表>> =
    once_cell::sync::Lazy::new(|| {
        let mut 表 = 接口注册表::new();
        表.载入();
        parking_lot::RwLock::new(表)
    });
