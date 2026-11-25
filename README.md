# 连接 · persona-bridge —— 把各平台接成 OneBot

> 桥 / 协议端：把「人用的平台」接进来（现有 QQ、哔哩哔哩），统一翻成 **OneBot** 递给机器人。
> 平台和协议版本都只是这一侧的适配问题——接新平台不该动机器人，换协议版本也不该。
> 配套仓库：[**persona-machine**](https://github.com/ciaotanjiajun/persona-machine) —— 机器人本体（人格 / 记忆 / 对话 / 控制台）。

![Python](https://img.shields.io/badge/Python-3.8B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Linux-FCC624?logo=linux&logoColor=black)
![OneBot](https://img.shields.io/badge/OneBot-11%20%7C%2012-blue)
![License](https://img.shields.io/badge/License-MIT-green)

---

## 这是什么

这个仓库只干一件事：**把某个号接上，然后吐 OneBot**。默认 11，同时讲 12，老调用一条都不用改。它不认识「人格」这个词——那个号是谁的，是机器人那边的事。

- **QQ 协议层**（`QQ/协议层/`）：自己在 Python 里解 NT 包，QQ 的 `serviceCmd` / protobuf 字段号都在这里，69 个 action 分支
- **QQ 载荷层**（`QQ/载荷层/`）：C 源码，`ptrace + dlopen` 注入客户端进程，挂钩收发包入口，40 字节 QHP1 帧走本地 socket
- **QQ 宿主层**（`QQ/宿主层/`）：注入器、构建、本机绑定、巡检
- **哔哩哔哩**（`哔哩哔哩/协议层/`）：纯 HTTP 轮询私信，同样吐 OneBot，不用注入
- **OneBot**（`OneBot/`）：帧 / 通道 / HTTP 动作服务 / 事件投递 / `OneBot端` 基类
- **面板**（`面板/`）：连接控制台，`:8000`

---

## 架构

```
        你的 QQ（客户端，自己登录，不归这个项目管）
              │  ptrace + dlopen
              ▼
    ┌──────────────────────┐
    │ 载荷层  libqqhook.so  │  C：挂钩收包 / 发包入口
    └──────────┬───────────┘   本地 unix socket，QHP1 帧（40 字节头）
               │  control（下发） / recv（上行）
               ▼
    ┌──────────────────────┐
    │ 协议层  协议端.py      │  QQ 的 serviceCmd / protobuf 知识
    └──────────┬───────────┘
               │
               ▼        ┌───────────────┐
    ┌──────────────────┐ │ 哔哩哔哩/协议层 │← 纯 HTTP 轮询，同样吐 OneBot
    │ OneBot/服务端.py  │←┘               │
    │ 帧 · 通道 · HTTP  │                 │
    └──────────┬───────┘
               │  OneBot 11 / 12：HTTP action（:3000）+ 事件 POST
               ▼
        persona-machine（机器人本体，:8080/onebot）
```

**三层判据**（新增平台时照着分）：

1. **是「对接」还是「她自己」？** 对接 → 这里；记忆、人设、对话 → `persona-machine`。
2. **换掉 QQ 还改不改？** 不改 → `OneBot/`；整份不要了 → `QQ/`。
3. **要不要现场构建？** 要 → `载荷层/`（按平台编译、按版本扫锚点）、`宿主层/`（绑本机地址）；不要 → `协议层/`（纯 Python + JSON）。

**为什么 OneBot 不在 QQ 底下**：OneBot 11 是「对机器人」的协议，不是「对 QQ」的。QQ 的 `serviceCmd`、protobuf 字段号，OneBot 一个都不认识；换成微信，这一侧一个字都不用改。

---

## OneBot 12

一句话：**动作两代都收，事件按配置推一代。** 翻译全在 `OneBot/v12.py`，不含 QQ 知识。

- **动作**：`/get_self_info`、`/send_message`、`/get_supported_actions` 这类 12 的名字，
  由 `v12.py` 翻成 11 的动作去执行，结果再翻回 12 的形状（ID 全变字符串）。
  11 的 `send_group_msg`、`get_login_info` 原样直通 —— 新旧客户端同时接在同一个端口上。
- **认代**：路径带 `/v12/` 前缀，或请求头 `X-OneBot-Version: 12`，
  或动作名只有 12 才有，三条命中一条就按 12 处理。同名的动作只能靠前两条区分。
- **事件**：`账号/<号>/账号信息.yaml` 里写 `协议版本: 12`，推出去的就是 12 格式
  段数组 + `self` 对象 + 字符串 ID；不写就是 11，保持原样。

为什么不双发：动作是请求，谁发谁选代；事件是推送，接收方只有一套解析，
同一个 `message` 键不能既是 CQ 串又是段数组。所以是「动作双栈 + 事件按开关」。

对端要是 12 的机器人，`persona-machine` 的入口已经把 12 事件翻回内部形状，
两代接上去行为一致。

---

## 和「机器人」那半边的关系

两个**独立项目**，各自能单独跑、单独装、单独改：

- 本仓库不知道机器人住在哪、数据放哪。以前协议端会往 `机器/数据/`、`机器/日志/` 里
  塞自己的东西（巡检状态、聊天记录页），现在全搬回自己家里了：
  巡检状态在 `QQ/宿主层/巡检/状态.json`，投递流水在 `共享/日志/事件流水.jsonl`。
- 唯一通道是 OneBot 的 HTTP：本仓库把事件 POST 到机器人的 `:8080/onebot`，
  机器人反过来请求 `:3000` 的 action。对端换成别家实现也一样接。
- `共享/` 是**连接自己**的目录（连接控制台自己的前端与鉴权小件），
  不是「两边共用」的仓库 —— 机器人那边有它自己的一份副本，互不依赖。

两个控制台都想记住「现在看的是哪个人格 / 什么外观」，落在一份约定文件里：
`$XDG_STATE_HOME/persona/两端状态.json`（默认 `~/.local/state/persona/`）。
运行时约定，不是代码依赖。

---

## 目录结构

```
连接/
├── QQ/
│   ├── 协议层/      转成 OneBot 的方法 + 接口目录 + 编解码
│   ├── 载荷层/      载荷 C 源码（注入进客户端的那份）
│   ├── 宿主层/      注入器 · 构建 · 本机绑定 · 巡检
│   └── 实验/        抓包样本与试验场（不进 Git）
├── 哔哩哔哩/协议层/  私信 → OneBot（轮询，无注入）
├── OneBot/          QHP1 帧 / 通道 / HTTP / 投递 / OneBot端基类
│   ├── v12.py       OneBot 12 兼容层：动作名与事件格式的翻译，纯函数
│   └── 层路径.py     ★ 所有跨层目录关系只写在这一个文件
├── 面板/            连接控制台，:8000
├── 账号/<平台>/<uin>/ 一个号一个目录：端口 / 投递 / token（不进 Git）
├── 共享/            连接控制台自己带的一份（前端层 / 鉴权 / 两端状态）
└── 架构说明.md 逆向笔记.md 配置结构说明.md …
```

---

## 快速开始

```bash
# 1. 起协议端（需要本机 QQ 已登录）
python3 QQ/协议层/协议端.py --账号 <你的uin>        # OneBot 动作服务 127.0.0.1:3000

# 2. 起连接控制台
python3 面板/服务.py                              # http://127.0.0.1:8000
```

投递地址写在 `账号/QQ/<uin>/账号信息.yaml`（指向机器人的 `:8080/onebot`），
token 写在 `账号/QQ/<uin>/账号信息.yaml` 与机器人侧 `网络配置.yaml` 的端点表里，两边要一致。

> Debian 系默认 `ptrace_scope=1`，注入器 attach 会被拒（`Operation not permitted`）：
> `echo 0 | sudo tee /proc/sys/kernel/yama/ptrace_scope`

---

## 配置在哪

| 要配什么 | 文件 |
|---|---|
| 这个号用哪个端口、往哪投递、token | `账号/<平台>/<uin>/账号信息.yaml` |
| 推出去的事件用 OneBot 哪一代 | 同一个文件的 `协议版本`，不写就是 11 |
| 面板显示与账号索引 | `面板/面板配置.yaml`、`账号索引.yaml`（模板：`账号索引.示例.yaml`） |
| 本机地址绑定 | `QQ/宿主层/本机绑定.json`（自动生成，不进 Git） |

**这个仓库里没有任何账号数据**：uin 目录、cookie、token、注入产物、抓包样本全在 `.gitignore` 里。

---

## 免责声明

自用项目，只在 Linux 上验证过；Windows / macOS 只做到「控制台能起」，注入那条没做过。
这一侧会注入你自己的客户端进程、复用它已经登录的会话，**请只在自己的号上折腾**，别拿去干违反平台条款的事。

## License

MIT
