#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""持久化.py —— SQLite 持久化（uid 表 + 消息索引 + 消息历史）

替代之前的 JSON 文件 + 内存字典方案：
  · uid 表     — uin ↔ uid 映射（原来写 uid表.json，现在进 SQLite）
  · 消息索引   — message_id → 群号/序号/发送者/时间（原来内存字典，重启丢）
  · 消息历史   — 最近 N 条消息内容（原来只有 events.jsonl 全文，检索慢）

数据库位置：连接/账号/<平台>/<uin>/运行时/协议端.db
一个号一个库，多开不串。WAL 模式读写不锁。
"""

import json
import os
import sqlite3
import threading
import time

import 日志控制

消息历史上限 = 5000      # 超过就裁掉最老的
索引上限 = 20000         # 消息索引上限（撤回/引用查得到就行，不用无限大）


class 持久化:
    """一个账号的 SQLite 存储。线程安全（内部锁）。"""

    def __init__(self, 账号目录):
        self._锁 = threading.Lock()
        self._db = None
        self._路 = os.path.join(账号目录, "协议端.db") if 账号目录 else ""
        if self._路:
            self._建库()

    def _建库(self):
        try:
            os.makedirs(os.path.dirname(self._路), exist_ok=True)
            self._db = sqlite3.connect(self._路, check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._建表()
        except Exception as e:  # noqa: BLE001
            日志控制.打("错误", "SQLite 初始化失败：%s" % e)
            self._db = None

    def _建表(self):
        self._db.executescript("""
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
                kind      TEXT NOT NULL,      -- 'friend' / 'group'
                sub_type  TEXT DEFAULT '',
                user_id   INTEGER DEFAULT 0,
                group_id  INTEGER DEFAULT 0,
                comment   TEXT DEFAULT '',
                time      INTEGER DEFAULT 0,
                状态      TEXT DEFAULT 'pending'   -- pending / approved / rejected
            );
            CREATE INDEX IF NOT EXISTS idx_历史_群号 ON 消息历史(群号);
            CREATE INDEX IF NOT EXISTS idx_历史_时间 ON 消息历史(时间);
            CREATE INDEX IF NOT EXISTS idx_请求_状态 ON 请求表(状态);
        """)
        self._db.commit()

    # ---------------------------------------------------------- uid 表
    def 存uid(self, uin, uid):
        if not self._db or not uin or not uid:
            return
        try:
            with self._锁:
                self._db.execute(
                    "INSERT OR REPLACE INTO uid表(uin, uid, 更新) VALUES(?,?,?)",
                    (int(uin), str(uid), time.time()))
                self._db.commit()
        except Exception as e:  # noqa: BLE001
            日志控制.打("详细", "存uid 失败：%s" % e)

    def 查uid(self, uin):
        if not self._db or not uin:
            return None
        try:
            with self._锁:
                row = self._db.execute(
                    "SELECT uid FROM uid表 WHERE uin=?", (int(uin),)).fetchone()
            return row[0] if row else None
        except Exception:
            return None

    def 查uin(self, uid):
        if not self._db or not uid:
            return None
        try:
            with self._锁:
                row = self._db.execute(
                    "SELECT uin FROM uid表 WHERE uid=?", (str(uid),)).fetchone()
            return row[0] if row else None
        except Exception:
            return None

    def 全部uid(self):
        if not self._db:
            return {}
        try:
            with self._锁:
                rows = self._db.execute("SELECT uin, uid FROM uid表").fetchall()
            return {int(k): v for k, v in rows}
        except Exception:
            return {}

    # ---------------------------------------------------------- 消息索引
    def 存索引(self, mid, 群号, 序号, 发送者, 时间, 私聊=False):
        if not self._db or not mid:
            return
        try:
            with self._锁:
                self._db.execute(
                    "INSERT OR REPLACE INTO 消息索引(mid,群号,序号,发送者,时间,私聊) "
                    "VALUES(?,?,?,?,?,?)",
                    (int(mid), int(群号 or 0), int(序号 or 0), int(发送者 or 0),
                     int(时间 or 0), 1 if 私聊 else 0))
                self._db.commit()
                # 超限裁剪（保留最新）
                cnt = self._db.execute("SELECT COUNT(*) FROM 消息索引").fetchone()[0]
                if cnt > 索引上限:
                    self._db.execute(
                        "DELETE FROM 消息索引 WHERE mid IN "
                        "(SELECT mid FROM 消息索引 ORDER BY 时间 ASC LIMIT ?)",
                        (cnt - 索引上限,))
                    self._db.commit()
        except Exception as e:  # noqa: BLE001
            日志控制.打("详细", "存索引 失败：%s" % e)

    def 查索引(self, mid):
        if not self._db or not mid:
            return None
        try:
            with self._锁:
                row = self._db.execute(
                    "SELECT 群号,序号,发送者,时间,私聊 FROM 消息索引 WHERE mid=?",
                    (int(mid),)).fetchone()
            if row:
                return {"群号": row[0], "序号": row[1], "发送者": row[2],
                        "时间": row[3], "私聊": bool(row[4])}
            return None
        except Exception:
            return None

    def 最新序号(self, 群号):
        """本地索引里这个群最新的消息序号。"""
        if not self._db or not 群号:
            return 0
        try:
            with self._锁:
                row = self._db.execute(
                    "SELECT MAX(序号) FROM 消息索引 WHERE 群号=?",
                    (int(群号),)).fetchone()
            return int(row[0] or 0) if row else 0
        except Exception:
            return 0

    # ---------------------------------------------------------- 消息历史
    def 存消息(self, mid, 群号, 发送者, 时间, 内容, 私聊=False, 消息类型="message"):
        if not self._db or not mid:
            return
        try:
            内容文 = 内容 if isinstance(内容, str) else json.dumps(内容, ensure_ascii=False, default=str)
            with self._锁:
                self._db.execute(
                    "INSERT OR REPLACE INTO 消息历史(mid,群号,私聊,发送者,时间,内容,消息类型) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (int(mid), int(群号 or 0), 1 if 私聊 else 0,
                     int(发送者 or 0), int(时间 or 0), 内容文, 消息类型))
                self._db.commit()
                # 超限裁剪
                cnt = self._db.execute("SELECT COUNT(*) FROM 消息历史").fetchone()[0]
                if cnt > 消息历史上限:
                    self._db.execute(
                        "DELETE FROM 消息历史 WHERE mid IN "
                        "(SELECT mid FROM 消息历史 ORDER BY 时间 ASC LIMIT ?)",
                        (cnt - 消息历史上限,))
                    self._db.commit()
        except Exception as e:  # noqa: BLE001
            日志控制.打("详细", "存消息 失败：%s" % e)

    def 查消息(self, mid):
        if not self._db or not mid:
            return None
        try:
            with self._锁:
                row = self._db.execute(
                    "SELECT 群号,私聊,发送者,时间,内容,消息类型 FROM 消息历史 WHERE mid=?",
                    (int(mid),)).fetchone()
            if row:
                return {"群号": row[0], "私聊": bool(row[1]), "发送者": row[2],
                        "时间": row[3], "内容": row[4], "消息类型": row[5]}
            return None
        except Exception:
            return None

    def 拉历史(self, 群号=None, 私聊=False, 发送者=None, 条数=50, 倒序=True):
        """按条件检索消息历史。"""
        if not self._db:
            return []
        条件 = []
        参数 = []
        if 群号 is not None:
            条件.append("群号=?")
            参数.append(int(群号))
        条件.append("私聊=?")
        参数.append(1 if 私聊 else 0)
        if 发送者 is not None:
            条件.append("发送者=?")
            参数.append(int(发送者))
        where = " WHERE " + " AND ".join(条件) if 条件 else ""
        order = "DESC" if 倒序 else "ASC"
        try:
            with self._锁:
                rows = self._db.execute(
                    "SELECT mid,群号,私聊,发送者,时间,内容,消息类型 FROM 消息历史%s "
                    "ORDER BY 时间 %s LIMIT ?" % (where, order),
                    tuple(参数) + (int(条数),)).fetchall()
            return [{"mid": r[0], "群号": r[1], "私聊": bool(r[2]), "发送者": r[3],
                     "时间": r[4], "内容": r[5], "消息类型": r[6]} for r in rows]
        except Exception:
            return []

    def 统计(self):
        """概览页要的统计。"""
        if not self._db:
            return {}
        try:
            with self._锁:
                uid数 = self._db.execute("SELECT COUNT(*) FROM uid表").fetchone()[0]
                索引数 = self._db.execute("SELECT COUNT(*) FROM 消息索引").fetchone()[0]
                历史数 = self._db.execute("SELECT COUNT(*) FROM 消息历史").fetchone()[0]
                请求 = self._db.execute("SELECT COUNT(*) FROM 请求表 WHERE 状态='pending'").fetchone()[0]
            return {"uid数": uid数, "索引数": 索引数, "历史数": 历史数, "待处理请求": 请求}
        except Exception:
            return {}

    # ---------------------------------------------------------- 请求表
    def 存请求(self, flag, kind, sub_type="", user_id=0, group_id=0,
              comment="", 时间=0):
        """记一条 friend/group request（OneBot request 事件）。重复 flag 用 OR IGNORE。"""
        if not self._db or not flag:
            return
        try:
            with self._锁:
                self._db.execute(
                    "INSERT OR IGNORE INTO 请求表"
                    "(flag,kind,sub_type,user_id,group_id,comment,time,状态) "
                    "VALUES(?,?,?,?,?,?,?,'pending')",
                    (str(flag), str(kind), str(sub_type or ""),
                     int(user_id or 0), int(group_id or 0), str(comment or ""),
                     int(时间 or 0)))
                self._db.commit()
        except Exception as e:  # noqa: BLE001
            日志控制.打("详细", "存请求 失败：%s" % e)

    def 查请求(self, kind=None, 状态="pending", 条数=50):
        """拉请求列表。kind='friend' / 'group' / None=全部。"""
        if not self._db:
            return []
        条件 = ["状态=?"]
        参数 = [str(状态 or "pending")]
        if kind:
            条件.append("kind=?")
            参数.append(str(kind))
        where = " WHERE " + " AND ".join(条件)
        try:
            with self._锁:
                rows = self._db.execute(
                    "SELECT flag,kind,sub_type,user_id,group_id,comment,time "
                    "FROM 请求表%s ORDER BY time DESC LIMIT ?" % where,
                    tuple(参数) + (int(条数),)).fetchall()
            return [{"flag": r[0], "kind": r[1], "sub_type": r[2], "user_id": r[3],
                     "group_id": r[4], "comment": r[5], "time": r[6]} for r in rows]
        except Exception:
            return []

    def 清请求(self, flag, 状态="approved"):
        """把一条请求标成 approved / rejected。"""
        if not self._db or not flag:
            return
        try:
            with self._锁:
                self._db.execute("UPDATE 请求表 SET 状态=? WHERE flag=?",
                                 (str(状态), str(flag)))
                self._db.commit()
        except Exception as e:  # noqa: BLE001
            日志控制.打("详细", "清请求 失败：%s" % e)

    def close(self):
        if self._db:
            try:
                self._db.close()
            except Exception:
                pass
            self._db = None
