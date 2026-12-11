# OneBot

QQ 协议层的 OneBot v12 对外服务。Rust 内核 + Python 入口。

## 目录

| 路径 | 说明 |
|---|---|
| `源码层/` | Rust 源码（`src/`，含 `服务端.rs`、`网络.rs` 两个 bin 与 lib） |
| `dist/` | **编译产物 / 发布物**（`onebot-服务端`、`onebot-网络`、`SHA256SUMS.txt` 校验清单） |
| `docs/` | 过程文档（搬移计划、进度总结、最终完成报告） |
| `*.py` | Python 运行入口（服务端、来源、网络、v12、轮询骨架、日志控制、层路径） |

## 源码 vs 发布物（照 NeroNet：两者分离，禁止混用）

- **仓库只应版本管理 `源码层/`**，`dist/` 是 `cargo build` 的产物。
- `dist/` 里的 `onebot-服务端`、`onebot-网络` 对应 `源码层/Cargo.toml` 的两个 `[[bin]]`，
  重编：`cd 源码层 && cargo build --release`，产物在 `源码层/target/release/`，复制进 `dist/` 并更新 `SHA256SUMS.txt`。
- `dist/SHA256SUMS.txt` 是发布物校验清单（`sha256sum *` 生成），改动发布物后必须同步更新。

## 构建

```bash
cd 源码层
cargo build --release
```
