# 发包入口定位攻坚（2026-12-11）

## 参考关键发现（SnowNative resolve.rs + hook.rs）

### 1. 发包入口定位全链（resolve.rs::resolve）
```
find_string(strings, "msf.SendMsfRequest")  → 字符串地址
lea_hits(code, code_addr, string_addr)      → LEA 引用指令址
function_span(pdata, base, instruction)     → 函数 {begin, end}（校验 LEA 在函数内）
```
- 锚点串 **`msf.SendMsfRequest`**（wrapper.node 文件偏移 0x89b387，唯一）
- `MSFSendRequest` **不存在**（之前锚点串错了）
- `function_span` 用 `.pdata`（PE）/`.eh_frame`（ELF）二分，**校验 `rva ∈ [begin, end)`**

### 2. 序言长度（prologue_len + elf::instruction_len）
- `prologue_len(target)`：累加 `elf::instruction_len` 到 `>= 12` 字节（不是猜）
- `elf::instruction_len`（x86_64 完整 opcode 表）：未知 opcode 返回 None
- **已移植到我的 `_单指令长`**（替换旧简化版）

### 3. 基址（module()）
- SnowNative `module()` = `dl_iterate_phdr` → **`dlpi_addr`**（ELF 加载基址 = r--p 段起始）
- 不是 r-xp 段起始！
- `DEFAULT_SENDER_RVA = 0x352c5f0`（相对 dlpi_addr，SnowNative 3.2.35）
- 我们 3.2.36-55173：`dlpi_addr+0x352c5f0` 读到 `e3 ba 16...`（不是 SnowNative 的 `49 8b 4e 27`）→ **版本不符**

## 当前卡点
1. eh_frame 二分返回 `0x359be00` = 函数中部（`e3 ba 16`），**非真函数起始**
2. eh_frame 只解析 FDE `start_v`，**未用函数长度校验 LEA ∈ [begin, end)**
3. 序言对齐（往前 32 字节）没找到序言（`0x359be00-32` 是数据）

## 已完成（实证）
- ✅ 收包链路打通（QQ→载荷→协议端，收包计数实证）
- ✅ 发包钩子 ABI 5 参（service/cmd/body）正确
- ✅ 收包 body 双层解引用（read_vector_ptr）实证（len=600/1131）
- ✅ CAS 全局锁（跨 fork 唯一）
- ✅ SIGPIPE 修复（QQ 不崩）
- ✅ 完整 instruction_len 移植（能解 movaps 等）

## 下一步（照 SnowNative function_span）
1. eh_frame 解析 **FDE begin + length**（从 FDE 正文拿 address_range）
2. 二分后**校验 LEA ∈ [begin, begin+length)**，不符则取下一个 FDE
3. 或：从 LEA 址用完整 `instruction_len` 往前反汇编到序言（endbr64/push rbp）
4. 钩子覆盖长用 `prologue_len`（累加到 >= 12 字节，照 SnowNative）

## 进展更新（序言定位已修好）

### 序言定位/对齐（已实证）
- `0x359be00` 载荷层内部读 = `55`（push rbp 序言）✓
- 入口本身是序言 → 直接用（back=0）
- 钩子装OK（发包 `0x359be00` + 收包 `0x672ae30` 都装OK）
- 收包 `0x672ae30` = `55 41 57 41 56 41 55 41 54 53 48 81 ec c8`（完整序言，覆盖长 5）

### 关键矛盾（已实证）
- 载荷层 `入口=0x796b6779be00` 读 = `55`（序言）
- `/proc/mem` 读 `base+0x359be00` = `e9`（JMP）
- **差异根因**：`MemoryOps::模块基址`（dlpi_addr=r--p）vs `/proc/mem` base（r-xp 段）不同段
- 但载荷层内部一致（`安全读` 用同一基址），钩子装在 `55` 序言 ✓

### 当前卡点（精准）
- 发包钩子**装OK 但不触发**（send-*.txt 0），收包钩子**装OK 且触发**（收包计数 142+）
- 说明 **`0x359be00` 不是 QQ 发包收口**（它是别的函数，QQ 发包不走它）
- 锚点 `msf.SendMsfRequest` LEA 反推 `0x359be00`，但可能**多处 LEA**（log 串被多函数引用）

### 下一步（照 SnowNative candidates）
1. **遍历所有 LEA 候选**（不只 first）：`msf.SendMsfRequest` 被多函数 LEA，逐个试
2. 或对照收包：收包 `0x672ae30` 触发，发包收口应在类似位置（MSF 发送路径）
3. SnowNative `0x352c5f0`（sender）版本不符，需找本版本真发包 RVA

## 参考方法总结（SnowNative）
- `resolve_string(name)` → `candidates` → `span.0`（函数起始）+ `prologue`（序言长）
- `prologue_len`：累加 `elf::instruction_len` 到 >= 12 字节
- `elf::instruction_len`：完整 x86_64 opcode 表（已移植 `_单指令长`）
- `module()` = `dl_iterate_phdr` → `dlpi_addr`（ELF 基址）
- 锚点串 **`msf.SendMsfRequest`**（0x89b387，唯一）
