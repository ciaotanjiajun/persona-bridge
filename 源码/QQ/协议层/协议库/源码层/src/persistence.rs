//! 持久化 —— SQLite 持久化（uid 表 + 消息索引 + 消息历史 + 请求表）
//!
//! 替代之前的 JSON 文件 + 内存字典方案：
//!   · uid 表     — uin ↔ uid 映射
//!   · 消息索引   — message_id → 群号/序号/发送者/时间
//!   · 消息历史   — 最近 N 条消息内容
//!   · 请求表    — friend/group request
//!
//! 数据库位置：连接/账号/<平台>/<uin>/运行时/协议端.db
//! 一个号一个库，多开不串。WAL 模式读写不锁。

use parking_lot::Mutex;
use rusqlite::{params, Connection, Result as SqlResult};
use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

const 消息历史上限: i64 = 5000;
const 索引上限: i64 = 20000;

/// 一个账号的 SQLite 存储。线程安全（内部锁）。
pub struct 持久化 {
    db: Mutex<Option<Connection>>,
}

fn now_secs() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

impl 持久化 {
    /// 创建持久化实例，传入账号目录路径
    pub fn new(账号目录: &str) -> Self {
        let db_path = if 账号目录.is_empty() {
            String::new()
        } else {
            format!("{}/协议端.db", 账号目录)
        };

        let db = if db_path.is_empty() {
            None
        } else {
            Self::建库(&db_path)
        };

        Self {
            db: Mutex::new(db),
        }
    }

    fn 建库(db_path: &str) -> Option<Connection> {
        if let Some(parent) = Path::new(db_path).parent() {
            let _ = std::fs::create_dir_all(parent);
        }

        match Connection::open(db_path) {
            Ok(conn) => {
                let _ = conn.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;");
                Self::建表(&conn);
                Some(conn)
            }
            Err(e) => {
                log::error!("SQLite 初始化失败：{}", e);
                None
            }
        }
    }

    fn 建表(conn: &Connection) {
        let _ = conn.execute_batch(
            r#"
            CREATE TABLE IF NOT EXISTS uid表 (
                uin   INTEGER PRIMARY KEY,
                uid   TEXT NOT NULL,
                更新  REAL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS 消息索引 (
                mid     INTEGER PRIMARY KEY,
                群号    INTEGER,
                序号    INTEGER DEFAULT 0,
                发送者  INTEGER,
                时间    INTEGER DEFAULT 0,
                私聊    INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS 消息历史 (
                mid      INTEGER PRIMARY KEY,
                群号     INTEGER,
                私聊     INTEGER DEFAULT 0,
                发送者   INTEGER,
                时间     INTEGER DEFAULT 0,
                内容     TEXT,
                消息类型 TEXT DEFAULT 'message'
            );
            CREATE TABLE IF NOT EXISTS 请求表 (
                flag      TEXT PRIMARY KEY,
                kind      TEXT NOT NULL,
                sub_type  TEXT DEFAULT '',
                user_id   INTEGER DEFAULT 0,
                group_id  INTEGER DEFAULT 0,
                comment   TEXT DEFAULT '',
                time      INTEGER DEFAULT 0,
                状态      TEXT DEFAULT 'pending'
            );
            CREATE TABLE IF NOT EXISTS 群名表 (
                群号  INTEGER PRIMARY KEY,
                群名  TEXT,
                更新  REAL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_历史_群号 ON 消息历史(群号);
            CREATE INDEX IF NOT EXISTS idx_历史_时间 ON 消息历史(时间);
            CREATE INDEX IF NOT EXISTS idx_请求_状态 ON 请求表(状态);
            "#,
        );
    }

    // ---------------------------------------------------------- 群名表
    /// 记群名（从实时消息 头.8.f7 学到）—— 群列表应答不带群名，只能从消息学。
    pub fn 存群名(&self, 群号: i64, 群名: &str) {
        if 群号 == 0 || 群名.is_empty() {
            return;
        }
        let db = self.db.lock();
        if let Some(conn) = db.as_ref() {
            let _ = conn.execute(
                "INSERT OR REPLACE INTO 群名表(群号, 群名, 更新) VALUES(?1,?2,?3)",
                params![群号, 群名, now_secs()],
            );
        }
    }
    /// 查群名（get_group_list 补群名用）
    pub fn 查群名(&self, 群号: i64) -> Option<String> {
        let db = self.db.lock();
        let conn = db.as_ref()?;
        let mut stmt = conn.prepare("SELECT 群名 FROM 群名表 WHERE 群号=?1").ok()?;
        let mut rows = stmt.query(params![群号]).ok()?;
        if let Some(row) = rows.next().ok()? {
            return row.get::<_, Option<String>>(0).ok().flatten();
        }
        None
    }

    // ---------------------------------------------------------- uid 表

    pub fn 存uid(&self, uin: i64, uid: &str) {
        if uin == 0 || uid.is_empty() {
            return;
        }
        let db = self.db.lock();
        if let Some(conn) = db.as_ref() {
            let _ = conn.execute(
                "INSERT OR REPLACE INTO uid表(uin, uid, 更新) VALUES(?1,?2,?3)",
                params![uin, uid, now_secs()],
            );
        }
    }

    pub fn 查uid(&self, uin: i64) -> Option<String> {
        if uin == 0 {
            return None;
        }
        let db = self.db.lock();
        let conn = db.as_ref()?;
        let mut stmt = conn.prepare("SELECT uid FROM uid表 WHERE uin=?1").ok()?;
        let mut rows = stmt.query(params![uin]).ok()?;
        rows.next().ok()?.and_then(|row| row.get(0).ok())
    }

    pub fn 查uin(&self, uid: &str) -> Option<i64> {
        if uid.is_empty() {
            return None;
        }
        let db = self.db.lock();
        let conn = db.as_ref()?;
        let mut stmt = conn.prepare("SELECT uin FROM uid表 WHERE uid=?1").ok()?;
        let mut rows = stmt.query(params![uid]).ok()?;
        rows.next().ok()?.and_then(|row| row.get(0).ok())
    }

    pub fn 全部uid(&self) -> Vec<(i64, String)> {
        let db = self.db.lock();
        let conn = match db.as_ref() {
            Some(c) => c,
            None => return vec![],
        };
        let mut stmt = match conn.prepare("SELECT uin, uid FROM uid表") {
            Ok(s) => s,
            Err(_) => return vec![],
        };
        let rows = match stmt.query_map([], |row| Ok((row.get(0)?, row.get(1)?))) {
            Ok(r) => r,
            Err(_) => return vec![],
        };
        rows.filter_map(|r| r.ok()).collect()
    }

    // ---------------------------------------------------------- 消息索引

    pub fn 存索引(&self, mid: i64, 群号: i64, 序号: i64, 发送者: i64, 时间: i64, 私聊: bool) {
        if mid == 0 {
            return;
        }
        let db = self.db.lock();
        if let Some(conn) = db.as_ref() {
            let _ = conn.execute(
                "INSERT OR REPLACE INTO 消息索引(mid,群号,序号,发送者,时间,私聊) VALUES(?1,?2,?3,?4,?5,?6)",
                params![mid, 群号, 序号, 发送者, 时间, if 私聊 { 1 } else { 0 }],
            );
            // 超限裁剪
            if let Ok(cnt) = conn.query_row("SELECT COUNT(*) FROM 消息索引", [], |r| r.get::<_, i64>(0)) {
                if cnt > 索引上限 {
                    let _ = conn.execute(
                        "DELETE FROM 消息索引 WHERE mid IN (SELECT mid FROM 消息索引 ORDER BY 时间 ASC LIMIT ?1)",
                        params![cnt - 索引上限],
                    );
                }
            }
        }
    }

    pub fn 查索引(&self, mid: i64) -> Option<serde_json::Value> {
        if mid == 0 {
            return None;
        }
        let db = self.db.lock();
        let conn = db.as_ref()?;
        let mut stmt = conn
            .prepare("SELECT 群号,序号,发送者,时间,私聊 FROM 消息索引 WHERE mid=?1")
            .ok()?;
        let mut rows = stmt.query(params![mid]).ok()?;
        rows.next().ok()?.and_then(|row| {
            Some(serde_json::json!({
                "群号": row.get::<_, i64>(0).unwrap_or(0),
                "序号": row.get::<_, i64>(1).unwrap_or(0),
                "发送者": row.get::<_, i64>(2).unwrap_or(0),
                "时间": row.get::<_, i64>(3).unwrap_or(0),
                "私聊": row.get::<_, i64>(4).unwrap_or(0) != 0,
            }))
        })
    }

    pub fn 最新序号(&self, 群号: i64) -> i64 {
        if 群号 == 0 {
            return 0;
        }
        let db = self.db.lock();
        let conn = match db.as_ref() {
            Some(c) => c,
            None => return 0,
        };
        conn.query_row(
            "SELECT MAX(序号) FROM 消息索引 WHERE 群号=?1",
            params![群号],
            |r| r.get::<_, Option<i64>>(0),
        )
        .ok()
        .flatten()
        .unwrap_or(0)
    }

    // ---------------------------------------------------------- 消息历史

    pub fn 存消息(&self, mid: i64, 群号: i64, 发送者: i64, 时间: i64, 内容: &str, 私聊: bool, 消息类型: &str) {
        if mid == 0 {
            return;
        }
        let db = self.db.lock();
        if let Some(conn) = db.as_ref() {
            let _ = conn.execute(
                "INSERT OR REPLACE INTO 消息历史(mid,群号,私聊,发送者,时间,内容,消息类型) VALUES(?1,?2,?3,?4,?5,?6,?7)",
                params![mid, 群号, if 私聊 { 1 } else { 0 }, 发送者, 时间, 内容, 消息类型],
            );
            // 超限裁剪
            if let Ok(cnt) = conn.query_row("SELECT COUNT(*) FROM 消息历史", [], |r| r.get::<_, i64>(0)) {
                if cnt > 消息历史上限 {
                    let _ = conn.execute(
                        "DELETE FROM 消息历史 WHERE mid IN (SELECT mid FROM 消息历史 ORDER BY 时间 ASC LIMIT ?1)",
                        params![cnt - 消息历史上限],
                    );
                }
            }
        }
    }

    pub fn 查消息(&self, mid: i64) -> Option<serde_json::Value> {
        if mid == 0 {
            return None;
        }
        let db = self.db.lock();
        let conn = db.as_ref()?;
        let mut stmt = conn
            .prepare("SELECT 群号,私聊,发送者,时间,内容,消息类型 FROM 消息历史 WHERE mid=?1")
            .ok()?;
        let mut rows = stmt.query(params![mid]).ok()?;
        rows.next().ok()?.and_then(|row| {
            Some(serde_json::json!({
                "群号": row.get::<_, i64>(0).unwrap_or(0),
                "私聊": row.get::<_, i64>(1).unwrap_or(0) != 0,
                "发送者": row.get::<_, i64>(2).unwrap_or(0),
                "时间": row.get::<_, i64>(3).unwrap_or(0),
                "内容": row.get::<_, String>(4).unwrap_or_default(),
                "消息类型": row.get::<_, String>(5).unwrap_or_default(),
            }))
        })
    }

    pub fn 拉历史(&self, 群号: Option<i64>, 私聊: bool, 发送者: Option<i64>, 条数: i64, 倒序: bool) -> Vec<serde_json::Value> {
        let db = self.db.lock();
        let conn = match db.as_ref() {
            Some(c) => c,
            None => return vec![],
        };

        let mut where_parts = vec!["私聊=?".to_string()];
        let mut param_vals: Vec<Box<dyn rusqlite::ToSql>> = vec![Box::new(if 私聊 { 1 } else { 0 })];

        if let Some(g) = 群号 {
            where_parts.push("群号=?".to_string());
            param_vals.push(Box::new(g));
        }
        if let Some(u) = 发送者 {
            where_parts.push("发送者=?".to_string());
            param_vals.push(Box::new(u));
        }

        let where_clause = format!("WHERE {}", where_parts.join(" AND "));
        let order = if 倒序 { "DESC" } else { "ASC" };
        let sql = format!(
            "SELECT mid,群号,私聊,发送者,时间,内容,消息类型 FROM 消息历史 {} ORDER BY 时间 {} LIMIT ?",
            where_clause, order
        );

        let mut stmt = match conn.prepare(&sql) {
            Ok(s) => s,
            Err(_) => return vec![],
        };

        let mut all_params: Vec<&dyn rusqlite::ToSql> = param_vals.iter().map(|p| p.as_ref()).collect();
        all_params.push(&条数);

        let rows = match stmt.query_map(all_params.as_slice(), |row| {
            Ok(serde_json::json!({
                "mid": row.get::<_, i64>(0)?,
                "群号": row.get::<_, i64>(1)?,
                "私聊": row.get::<_, i64>(2)? != 0,
                "发送者": row.get::<_, i64>(3)?,
                "时间": row.get::<_, i64>(4)?,
                "内容": row.get::<_, String>(5)?,
                "消息类型": row.get::<_, String>(6)?,
            }))
        }) {
            Ok(r) => r,
            Err(_) => return vec![],
        };
        rows.filter_map(|r| r.ok()).collect()
    }

    pub fn 统计(&self) -> serde_json::Value {
        let db = self.db.lock();
        let conn = match db.as_ref() {
            Some(c) => c,
            None => return serde_json::json!({}),
        };
        let uid数: i64 = conn.query_row("SELECT COUNT(*) FROM uid表", [], |r| r.get(0)).unwrap_or(0);
        let 索引数: i64 = conn.query_row("SELECT COUNT(*) FROM 消息索引", [], |r| r.get(0)).unwrap_or(0);
        let 历史数: i64 = conn.query_row("SELECT COUNT(*) FROM 消息历史", [], |r| r.get(0)).unwrap_or(0);
        let 请求: i64 = conn
            .query_row("SELECT COUNT(*) FROM 请求表 WHERE 状态='pending'", [], |r| r.get(0))
            .unwrap_or(0);

        serde_json::json!({
            "uid数": uid数,
            "索引数": 索引数,
            "历史数": 历史数,
            "待处理请求": 请求
        })
    }

    // ---------------------------------------------------------- 请求表

    pub fn 存请求(&self, flag: &str, kind: &str, sub_type: &str, user_id: i64, group_id: i64, comment: &str, 时间: i64) {
        if flag.is_empty() {
            return;
        }
        let db = self.db.lock();
        if let Some(conn) = db.as_ref() {
            let _ = conn.execute(
                "INSERT OR IGNORE INTO 请求表(flag,kind,sub_type,user_id,group_id,comment,time,状态) VALUES(?1,?2,?3,?4,?5,?6,?7,'pending')",
                params![flag, kind, sub_type, user_id, group_id, comment, 时间],
            );
        }
    }

    pub fn 查请求(&self, kind: Option<&str>, 状态: &str, 条数: i64) -> Vec<serde_json::Value> {
        let db = self.db.lock();
        let conn = match db.as_ref() {
            Some(c) => c,
            None => return vec![],
        };

        let sql = if kind.is_some() {
            format!(
                "SELECT flag,kind,sub_type,user_id,group_id,comment,time FROM 请求表 WHERE 状态=?1 AND kind=?2 ORDER BY time DESC LIMIT ?3"
            )
        } else {
            "SELECT flag,kind,sub_type,user_id,group_id,comment,time FROM 请求表 WHERE 状态=?1 ORDER BY time DESC LIMIT ?2".to_string()
        };

        let mut stmt = match conn.prepare(&sql) {
            Ok(s) => s,
            Err(_) => return vec![],
        };

        let mapper = |row: &rusqlite::Row| -> SqlResult<serde_json::Value> {
            Ok(serde_json::json!({
                "flag": row.get::<_, String>(0)?,
                "kind": row.get::<_, String>(1)?,
                "sub_type": row.get::<_, String>(2)?,
                "user_id": row.get::<_, i64>(3)?,
                "group_id": row.get::<_, i64>(4)?,
                "comment": row.get::<_, String>(5)?,
                "time": row.get::<_, i64>(6)?,
            }))
        };

        let rows = if let Some(k) = kind {
            stmt.query_map(params![状态, k, 条数], mapper)
        } else {
            stmt.query_map(params![状态, 条数], mapper)
        };

        match rows {
            Ok(r) => r.filter_map(|r| r.ok()).collect(),
            Err(_) => vec![],
        }
    }

    pub fn 清请求(&self, flag: &str, 状态: &str) {
        if flag.is_empty() {
            return;
        }
        let db = self.db.lock();
        if let Some(conn) = db.as_ref() {
            let _ = conn.execute(
                "UPDATE 请求表 SET 状态=?1 WHERE flag=?2",
                params![状态, flag],
            );
        }
    }

    pub fn close(&self) {
        let mut db = self.db.lock();
        *db = None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn 创建测试持久化() -> (持久化, std::path::PathBuf) {
        let dir = std::env::temp_dir().join(format!("test_db_{}_{}", std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        let _ = std::fs::create_dir_all(&dir);
        let p = 持久化::new(&dir.to_string_lossy());
        (p, dir)
    }

    #[test]
    fn 测试uid存取() {
        let (p, dir) = 创建测试持久化();
        p.存uid(12345, "u_abc");
        assert_eq!(p.查uid(12345), Some("u_abc".to_string()));
        assert_eq!(p.查uin("u_abc"), Some(12345));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn 测试消息索引() {
        let (p, dir) = 创建测试持久化();
        p.存索引(1001, 12345, 1, 67890, 1000000, false);
        let idx = p.查索引(1001).unwrap();
        assert_eq!(idx["群号"], serde_json::json!(12345));
        assert_eq!(p.最新序号(12345), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn 测试消息历史() {
        let (p, dir) = 创建测试持久化();
        p.存消息(2001, 12345, 67890, 1000000, "hello", false, "message");
        let msg = p.查消息(2001).unwrap();
        assert_eq!(msg["内容"], serde_json::json!("hello"));
        let hist = p.拉历史(Some(12345), false, None, 10, true);
        assert_eq!(hist.len(), 1);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn 测试请求表() {
        let (p, dir) = 创建测试持久化();
        p.存请求("flag1", "friend", "", 123, 0, "hi", 1000000);
        let reqs = p.查请求(None, "pending", 10);
        assert_eq!(reqs.len(), 1);
        p.清请求("flag1", "approved");
        let reqs = p.查请求(None, "pending", 10);
        assert_eq!(reqs.len(), 0);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn 测试统计() {
        let (p, dir) = 创建测试持久化();
        p.存uid(1, "u_a");
        let stats = p.统计();
        assert_eq!(stats["uid数"], serde_json::json!(1));
        let _ = std::fs::remove_dir_all(&dir);
    }
}
