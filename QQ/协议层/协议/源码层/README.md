# QQ 协议端 - Rust 实现

替代 `协议端.py` 和 `持久化.py`。

## 目录结构

```
源码层/
├── Cargo.toml
├── README.md
└── src/
    ├── lib.rs           # 入口
    ├── persistence.rs   # 持久化 (SQLite)
    ├── protocol.rs      # 协议端主逻辑
    └── codec.rs         # 编解码器
```

## 构建

```bash
cargo build --release
```

## 测试

```bash
cargo test
```

## 功能

- **持久化 (persistence.rs)**: SQLite 存储 uid 表、消息索引、消息历史、请求表
- **协议端 (protocol.rs)**: OneBot 11 协议端主实现
- **编解码器 (codec.rs)**: NT 包 ↔ OneBot 消息转换

## 进度

- [x] 持久化模块
- [x] 协议端骨架
- [ ] 完整动作处理
- [ ] 网络通信
- [ ] 消息编解码完整实现
