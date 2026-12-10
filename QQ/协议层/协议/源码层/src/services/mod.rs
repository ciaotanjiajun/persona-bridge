//! 服务层模块 - 媒体上传、群文件等服务

pub mod media;
pub mod group_file;
pub mod web_cred;

pub use media::媒体服务;
pub use group_file::群文件服务;
