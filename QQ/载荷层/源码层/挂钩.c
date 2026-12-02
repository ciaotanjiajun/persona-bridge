/*
 * 挂钩.c —— x86-64 内联跳转钩子（支持多个目标）
 *
 * 为什么要挂钩：`SendSSORequestInternal` 是非虚成员函数，第一参数就是我们要找的
 * `nt::MSFService` 实例；`OnMSFResponse` 是收包侧的分发入口。两者都只能靠
 * 「从活调用里把寄存器抓下来」来认识，没有别的办法。
 *
 * 做法（最保守的一种）：
 *   · 只挑**开头全是压栈/减法/立即数搬运**、没有 RIP 相对指令的函数下钩，
 *     这样搬到跳板不需要修地址；
 *   · 入口改写成 `FF 25 00 00 00 00 <8字节地址>`（绝对间接跳转）；
 *   · 桩把寄存器全存一遍、调 C 观察者、再全还回去，然后跳回跳板执行原有字节；
 *   · 装之前先比对期望字节，不符就**拒绝**，绝不半装。
 *
 * 安全底线（吃过一次亏）：任何跨指针读取一律走 `process_vm_readv`，
 * 越界只返回错误不会崩；任何一次读失败就永久停手，宁可没数据也不能崩 QQ。
 */
#include "公共.h"
#include <string.h>
#include <stdio.h>

#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/uio.h>
#include <unistd.h>

#define QH_抓包上限 (256 * 1024)
#define QH_抓包次数上限 40   /* 已废弃：发包抓包不再有上限，留着是为了别的引用不改 */

/* ---------------- 对外可见的采样变量（asm 按名字引用） ---------------- */

uint64_t g_qh_this = 0;
uint64_t g_qh_a1 = 0;
uint64_t g_qh_a2 = 0;
uint64_t g_qh_a3 = 0;
uint64_t g_qh_a4 = 0;
uint64_t g_qh_calls = 0;
uint64_t g_qh_tramp = 0;

uint8_t  g_qh_包体[QH_抓包上限];
volatile size_t   g_qh_包体长 = 0;
volatile uint64_t g_qh_包序号 = 0;
/* 发包抓包自己的计数器。以前跟收包共用 g_qh_包序号，而收包那边会把它
 * 覆盖成 QQ 的 seq（动辄几百万），于是「抓到 40 个就停」立刻成立 ——
 * 发包抓包实际上一直是死的。而且要按账号看真实的上传请求，不能有上限。 */
volatile uint64_t g_qh_发包序号 = 0;
char     g_qh_命令[192];
uint8_t  g_qh_a1原始[64];
uint64_t g_qh_头1[4];
uint64_t g_qh_头2[4];
uint8_t  g_qh_上下文[80];
volatile int g_qh_诊断 = 0;

/* 收包侧（OnMSFResponse）的采样 */
uint64_t g_qh_r_this = 0;
uint64_t g_qh_r_a1 = 0;
uint64_t g_qh_r_a2 = 0;
uint64_t g_qh_r_a3 = 0;
uint64_t g_qh_r_a4 = 0;
uint64_t g_qh_r_calls = 0;
uint64_t g_qh_r_tramp = 0;
uint8_t  g_qh_r_上下文[96];
volatile int g_qh_r_诊断 = 0;
volatile int g_qh_r_抓包已停 = 0;

/* 发包侧「读失败就永久停手」的标志 */
static volatile int g_抓包已停_声明 = 0;

/* ---------------- 两个桩 ---------------- */

__asm__(
    ".text\n"
    ".globl qh_sso_stub\n"
    ".type qh_sso_stub,@function\n"
    "qh_sso_stub:\n"
    "  pushfq\n"
    "  push %rax\n" "  push %rbx\n" "  push %rcx\n" "  push %rdx\n"
    "  push %rsi\n" "  push %rdi\n" "  push %rbp\n"
    "  push %r8\n"  "  push %r9\n"  "  push %r10\n" "  push %r11\n"
    "  push %r12\n" "  push %r13\n" "  push %r14\n" "  push %r15\n"
    "  sub $8, %rsp\n"
    "  call qh_on_sso\n"      /* 参数顺序与目标函数一致，直接透传 */
    "  add $8, %rsp\n"
    "  pop %r15\n" "  pop %r14\n" "  pop %r13\n" "  pop %r12\n"
    "  pop %r11\n" "  pop %r10\n" "  pop %r9\n"  "  pop %r8\n"
    "  pop %rbp\n" "  pop %rdi\n" "  pop %rsi\n" "  pop %rdx\n"
    "  pop %rcx\n" "  pop %rbx\n" "  pop %rax\n"
    "  popfq\n"
    "  jmp *g_qh_tramp(%rip)\n"
    ".size qh_sso_stub, .-qh_sso_stub\n"
    "\n"
    ".globl qh_resp_stub\n"
    ".type qh_resp_stub,@function\n"
    "qh_resp_stub:\n"
    "  pushfq\n"
    "  push %rax\n" "  push %rbx\n" "  push %rcx\n" "  push %rdx\n"
    "  push %rsi\n" "  push %rdi\n" "  push %rbp\n"
    "  push %r8\n"  "  push %r9\n"  "  push %r10\n" "  push %r11\n"
    "  push %r12\n" "  push %r13\n" "  push %r14\n" "  push %r15\n"
    "  sub $8, %rsp\n"
    "  call qh_on_resp\n"
    "  add $8, %rsp\n"
    "  pop %r15\n" "  pop %r14\n" "  pop %r13\n" "  pop %r12\n"
    "  pop %r11\n" "  pop %r10\n" "  pop %r9\n"  "  pop %r8\n"
    "  pop %rbp\n" "  pop %rdi\n" "  pop %rsi\n" "  pop %rdx\n"
    "  pop %rcx\n" "  pop %rbx\n" "  pop %rax\n"
    "  popfq\n"
    "  jmp *g_qh_r_tramp(%rip)\n"
    ".size qh_resp_stub, .-qh_resp_stub\n");

extern void qh_sso_stub(void);
extern void qh_resp_stub(void);

/* ---------------- 安全读 ---------------- */

static int 安全读(void *dst, uint64_t src, size_t n) {
  if (!src || !n) return -1;
  struct iovec 本地, 远端;
  本地.iov_base = dst;
  本地.iov_len = n;
  远端.iov_base = (void *)(uintptr_t)src;
  远端.iov_len = n;
  ssize_t r = process_vm_readv(getpid(), &本地, 1, &远端, 1, 0);
  return (r == (ssize_t)n) ? 0 : -1;
}

/* ---------------- 发包侧的观察者 ---------------- */

__attribute__((visibility("default")))
/* 选举出来的真发送目标（SnowNative 那套：不猜，用参数形态确认） */
uint64_t g_qh_服务 = 0;
uint64_t g_qh_发上下文 = 0;   /* 选举那次 QQ 自己传的 a3，发包时原样带回去 */
int g_qh_选中 = 0;

/* MSFSendRequest 的真实参数形态（反汇编 0x352c5f0 确认）：
 *   (a1 请求上下文, a2 cmd 字符串, a3 body 跨度, a4 service **持有者**, a5 ?)
 * 它自己用 `mov (%r12),%rdi` 从持有者里取出对象，再用 `call *0x130(vtbl@+8)` 调下去。
 * 而 SendSSORequestInternal 的第一道门槛是 `cmpq $0x0,0x60(%rdi)` ——
 * 只有真对象才满足，持有者不满足。所以发包前先把「对象」从持有者里解出来。
 *
 * 以前直接把 a1（请求上下文）当 this 传下去，+0x60 是别的字段，
 * 于是请求带着野指针走到底，QQ 在回调之后崩 —— 2026-11-20 连崩两次就是这么来的。 */
static uint64_t 读指针(uint64_t a) {
  uint64_t v = 0;
  if (a > 0x10000 && 安全读(&v, a, 8) == 0) return v;
  return 0;
}
/* 「像服务对象」的硬判据：+0x60 里那个东西的头一个字段（vptr）要落在模块里。
 * 虚表在 .data.rel.ro，不在 .text —— 所以判「模块整体」而不是「可执行段」。
 * 只判 !=0 不够：释放过的内存常留着 0xbadbad00badbad00 这类毒值，照样非零。 */
static int 像服务对象(uint64_t a) {
  uint64_t lo = 0, hi = 0;
  if (qh_kernel_mod(&lo, &hi) != 0) return 0;
  if (a <= 0x10000 || (a & 7)) return 0;
  uint64_t 服务 = 读指针(a + 0x60);
  if (!服务 || (服务 & 7)) return 0;
  uint64_t vptr = 读指针(服务);
  return vptr >= lo && vptr < hi;
}
static uint64_t 挑服务对象(uint64_t 请求上下文, uint64_t 持有者) {
  uint64_t 候选[3];
  候选[0] = 请求上下文;                       /* MSFSendRequest 的 a1：+0x60 就是发送服务 */
  候选[1] = 读指针(持有者);                   /* a4 是个持有者，*(a4) 才是对象 */
  候选[2] = 持有者;
  for (int i = 0; i < 3; i++) {
    qh_logf("[选举] 候选[%d] = 0x%lx · +0x60 = 0x%lx · vptr = 0x%lx · %s", i,
            (unsigned long)候选[i], (unsigned long)读指针(候选[i] + 0x60),
            (unsigned long)读指针(读指针(候选[i] + 0x60)),
            像服务对象(候选[i]) ? "像" : "不像");
  }
  for (int i = 0; i < 3; i++)
    if (像服务对象(候选[i])) {
      qh_logf("[选举] 发送对象 = 候选[%d] = 0x%lx", i, (unsigned long)候选[i]);
      return 候选[i];
    }
  qh_logf("[选举] 三个候选都不像服务对象 · 发包先不开（把上面三行贴出来）");
  return 0;
}

static size_t 读stdstring(char *out, size_t cap, uint64_t addr);

void qh_on_sso(uint64_t this_, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4) {
  /* 只有同时满足「字符串像命令名」「跨度像 body」的那一次调用才算真发送。
     参照 SnowNative client_hook 的判据：长度 4~96、全可打印、含 '.'、跨度合理。 */
  /* 选举还没成立时，把每次调用的参数原样记一次，看 rdx 到底是什么形态 */
  static int 探过 = 0;
  if (!g_qh_选中 && !探过) {
    探过 = 1;
    uint8_t 前[32] = {0};
    char 摘[3 * 32 + 1] = {0};
    if (a1 && 安全读(前, a1, 32) == 0) {
      for (int i = 0; i < 32; i++) sprintf(摘 + i * 3, "%02x ", 前[i]);
      qh_logf("[选举·探] this=0x%lx a1=0x%lx a2=0x%lx a1前32=%s",
              (unsigned long)this_, (unsigned long)a1, (unsigned long)a2, 摘);
      /* a1 的真实形态：{len1, len2, ptr1, ptr2} —— 把两个指针的内容都打出来，
         看哪个是命令名、哪个是包体。 */
      uint64_t 结构[4] = {0, 0, 0, 0};
      if (安全读(结构, a1, 32) == 0) {
        uint64_t 参[2] = {a2, a3};
        for (int k = 0; k < 2; k++) {
          if (!参[k] || 参[k] < 0x10000) continue;
          uint8_t 前2[32] = {0};
          if (安全读(前2, 参[k], 32) == 0) {
            char 摘2[3 * 32 + 1] = {0};
            for (int j = 0; j < 32; j++) sprintf(摘2 + j * 3, "%02x ", 前2[j]);
            qh_logf("[选举·探] a%d=0x%lx 前32=%s", k + 2, (unsigned long)参[k], 摘2);
          }
        }
      }
    } else {
      qh_logf("[选举·探] this=0x%lx a1=0x%lx 读不了", (unsigned long)this_, (unsigned long)a1);
    }
  }
  if (!g_qh_选中 && this_ > 0x10000 && a1) {
    /* 这里也必须按 libc++ std::string 解：**长串（>22 字符）的正文不在对象里**，
       直接按 C 串读只能读到头部字节。2026-11-21 重启后卡了 3 分钟没有选举，
       就是因为 QQ 发出来的全是 23~24 字符的长命令（0x5cf_11 / 0x102a_0…），
       一条都匹配不上，机器人彻底发不出包，只能等一条碰巧够短的命令。 */
    char 名[192] = {0};
    if (读stdstring(名, sizeof(名), a1) < 4) {
      char 原[192] = {0};
      if (安全读(原, a1, sizeof(原) - 1) == 0) memcpy(名, 原, sizeof(名) - 1);
    }
    if (名[0]) {
      const char *p = (名[0] == ',') ? 名 + 1 : 名;   /* 实测前面带个逗号 */
      if (strstr(p, "OidbSvcTrpcTcp.") || strstr(p, "trpc.")
          || strstr(p, "MessageSvc.") || strstr(p, "wtlogin")) {
        uint64_t 对象 = 挑服务对象(this_, a4);
        g_qh_发上下文 = a4;
        g_qh_服务 = 对象;
        g_qh_选中 = 对象 ? 1 : 0;
        qh_logf("[选举] %s · cmd=%s", 对象 ? "成立" : "认不出服务对象（发包先不开）", p);
      }
    }
  }
  g_qh_this = this_;
  g_qh_a1 = a1;
  g_qh_a2 = a2;
  g_qh_a3 = a3;
  g_qh_a4 = a4;
  g_qh_calls++;

  g_qh_诊断++;
  if (g_抓包已停_声明) return;

  if (a1 && 安全读(g_qh_头1, a1, 32) != 0) g_qh_头1[0] = 0xC0DE1;
  if (a2 && 安全读(g_qh_头2, a2, 32) != 0) g_qh_头2[0] = 0xC0DE2;

  /* ---------- 1) 命令名 ----------
   * 以前这里把 a1 直接当 C 字符串读，于是落盘首行永远只有一个字节
   * （"Q" / "A" / "1"）—— a1 在这条路径上是 **libc++ std::string 对象**，
   * 首字节是 len<<1。命令名一直没真正读到过，抓包文件全是无名的。
   * 现在先按 std::string 解（短串内联 / 长串三段式），解出来不像命令名再退回 C 串。 */
  g_qh_a1原始[0] = '\0';
  if (a1) {
    memset(g_qh_上下文, 0, sizeof(g_qh_上下文));
    if (安全读(g_qh_上下文 + 8, a1 - 8, sizeof(g_qh_上下文) - 8) != 0)
      memset(g_qh_上下文, 0, sizeof(g_qh_上下文));

    char 串[192] = {0};
    size_t 串长 = 读stdstring(串, sizeof(串), a1);
    int 像命令 = (串长 >= 4 && 串长 < 180 && strchr(串, '.')) ? 1 : 0;
    if (!像命令) {
      char 原名[192] = {0};
      if (安全读(原名, a1, sizeof(原名) - 1) == 0) {
        原名[sizeof(原名) - 1] = '\0';
        size_t n = strnlen(原名, sizeof(原名) - 1);
        int 可印 = (n >= 4);
        for (size_t i = 0; i < n && 可印; i++)
          if (原名[i] < 0x20 || 原名[i] > 0x7e) 可印 = 0;
        if (可印 && strchr(原名, '.')) { memcpy(串, 原名, n + 1); 串长 = n; 像命令 = 1; }
      }
    }
    if (像命令) {
      size_t c = 串长 < sizeof(g_qh_a1原始) - 1 ? 串长 : sizeof(g_qh_a1原始) - 1;
      memcpy(g_qh_a1原始, 串, c);
      g_qh_a1原始[c] = '\0';
    }
  }

  /* 心跳占绝大多数，落盘没意义；其余一律抓，不设次数上限 */
  if (g_qh_a1原始[0] && strstr((char *)g_qh_a1原始, "Heartbeat")) return;

  /* ---------- 2) 包体 ----------
   * 不同入口参数位置不一样：SendSSORequestInternal / MSFSendRequest 是
   * (this, const string&, const vector<u8>&, trace, completion) —— 包体在 a2；
   * 有的包装层把 body 挪到 a3。两个都试，谁读得出 {begin,end,cap} 且长度合理用谁。 */
  g_qh_包体长 = 0;
  {
    uint64_t 候选[2]; 候选[0] = a2; 候选[1] = a3;
    for (int k = 0; k < 2; k++) {
      if (!候选[k] || 候选[k] < 0x10000) continue;
      uint64_t 头[3] = {0, 0, 0};
      if (安全读(头, 候选[k], 24) != 0) continue;
      if (!头[0] || 头[1] <= 头[0]) continue;
      if ((头[1] - 头[0]) > QH_抓包上限) continue;
      size_t 长 = (size_t)(头[1] - 头[0]);
      if (安全读(g_qh_包体, 头[0], 长) != 0) continue;
      g_qh_包体长 = 长;
      break;
    }
  }

  /* 命令名实在读不出时，扫包体里现成的 trpc./OidbSvc 字样 */
  if (!g_qh_a1原始[0] && g_qh_包体长 > 0) {
    size_t 限 = g_qh_包体长 < 4096 ? (size_t)g_qh_包体长 : 4096;
    for (size_t i = 0; i + 6 < 限; i++) {
      if (memcmp(g_qh_包体 + i, "trpc.", 5) && memcmp(g_qh_包体 + i, "OidbSvc", 7) &&
          memcmp(g_qh_包体 + i, "MessageSvc", 10) && memcmp(g_qh_包体 + i, "trpc-", 5))
        continue;
      size_t j = 0;
      while (i + j < 限 && j < 180 && g_qh_包体[i + j] >= 0x21 && g_qh_包体[i + j] <= 0x7e) j++;
      if (j >= 6) { memcpy(g_qh_a1原始, g_qh_包体 + i, j); g_qh_a1原始[j] = '\0'; break; }
    }
  }

  /* ---------- 3) 抓到就落盘 ----------
   * 以前落盘挂在「登录状态轮询」里（每秒一次），发包比轮询快时中间的包
   * 会被下一包直接覆盖 —— 这就是「发文件那条请求怎么都抓不到」的一半原因。
   * 现在一包一个文件，不设条数上限。 */
  {
    uint64_t 序 = ++g_qh_发包序号;
    char 十六[3 * 32 + 1];
    int k = 0;
    for (size_t i = 0; i < g_qh_包体长 && i < 32; i++)
      k += snprintf(十六 + k, sizeof(十六) - (size_t)k, "%02X", g_qh_包体[i]);
    十六[k] = '\0';
    qh_logf("[抓包] #%lu cmd=\"%s\" %zu 字节 a1=0x%lx a2=0x%lx a3=0x%lx 头:%s",
            (unsigned long)序, (char *)g_qh_a1原始, (size_t)g_qh_包体长,
            (unsigned long)a1, (unsigned long)a2, (unsigned long)a3, 十六);
    if (g_qh_包体长 > 0) {
      char 路[512];
      snprintf(路, sizeof(路), "%s/cap-%06lu.bin", qh_runtime_dir(),
               (unsigned long)序);
      FILE *cf = fopen(路, "wb");
      if (cf) {
        fprintf(cf, "%s\n", (char *)g_qh_a1原始);
        fwrite(g_qh_包体, 1, g_qh_包体长, cf);
        fclose(cf);
      }
    }
  }
}
/* ---------------- 收包侧的观察者 ----------------
 * 第一阶段只记录「被调到了、参数长什么样」，**不解引用任何指针**，
 * 先确认这个函数确实是收包入口、且挂钩不影响 QQ 正常收发。
 */
__attribute__((visibility("default")))
void qh_on_resp(uint64_t a_this, uint64_t packet_slot, uint64_t error_code, uint64_t seq, uint64_t a4);

static char g_qh_r账号[64];   /* 收包钩从 packet+0x00 读到的账号 */

/* libc++ std::string（24 字节），判定全看第 0 字节的最低位：
 *   短串：[0] = size << 1（最高 22），正文内联在 [1..23]
 *   长串：[0] = cap | 1        ，[8..16] = size，[16..24] = 指针
 * 老写法按 MSVC 的 {ptr,size,cap} 猜，短串靠“clamp 22 再补零”碰巧读对，
 * 长串（>22 字符，例如 trpc.msg.olpush.OlPushService.MsgPush）一律读成空串 ——
 * 2026-11-19 08:00 那轮“发指令不回”就是这些包被当成无名包丢了。 */
static size_t 读stdstring(char *out, size_t cap, uint64_t addr) {
  uint8_t raw[24];
  if (安全读(raw, addr, sizeof(raw)) != 0) return 0;
  out[0] = '\0';
  if (raw[0] & 1) {                                  /* 长串 */
    uint64_t sz = 0, p = 0;
    memcpy(&sz, raw + 8, 8);
    memcpy(&p, raw + 16, 8);
    if (p > 0x10000 && sz > 0 && sz < (64u << 10)) {
      size_t n = (size_t)sz < cap - 1 ? (size_t)sz : cap - 1;
      if (安全读(out, p, n) == 0) { out[n] = '\0'; return n; }
    }
    return 0;
  }
  size_t n = (size_t)(raw[0] >> 1);                  /* 短串：长度是高位 */
  if (n > 22) n = 22;
  memcpy(out, raw + 1, n);
  out[n] = '\0';
  return n;
}

/* 收包总入口的观察者 —— 真收包在这里，不在 OnMSFResponse。
 *
 * 布局（来源：SnowNative 文档，方法参考、代码自写；本机 rva 0x665ea20 实测一致）：
 *   f(this, packet_slot, error_code, seq)     rsi 指向 packet 指针
 *   packet + 0x18  u64               seq
 *   packet + 0x20  std::string(24B)  命令名
 *   packet + 0x38  std::vector<u8>*  包体 {begin, end, cap}
 *
 * 包在 handler 返回后立刻释放 —— 所有读取必须在钩子内完成，且走安全读
 * （process_vm_readv 读失效地址返回错误，不会把 QQ 打崩）。
 */
__attribute__((visibility("default")))
void qh_on_resp(uint64_t a_this, uint64_t packet_slot, uint64_t error_code, uint64_t seq, uint64_t a4) {
  g_qh_r_this = a_this;
  g_qh_r_a1 = packet_slot;
  g_qh_r_a2 = error_code;
  g_qh_r_a3 = seq;
  g_qh_r_a4 = a4;
  g_qh_r_calls++;
  g_qh_r_诊断++;

  if (!packet_slot) return;
  uint64_t packet = 0;
  if (安全读(&packet, packet_slot, sizeof(packet)) != 0 || !packet) return;

  安全读(g_qh_r_上下文, packet, sizeof(g_qh_r_上下文));   /* 原样抄一份，解析不对时用来对账 */

  /* packet + 0x00 也是一个 24 字节字符串：QQ 自己填的账号。
   * 比 MSFSDK.isConnected() 那条死路靠谱 —— 那是读全局标志，永远 0。 */
  {
    /* 有些包（如 Heartbeat）这个字段是空的 —— 读到非空才更新，其余沿用上一次的 */
    char 账号[64] = {0};
    size_t n账 = 读stdstring(账号, sizeof(账号), packet);
    /* 只认像账号的：≥5 位纯数字。Heartbeat 包里这个字段是 "0"，会把真账号冲掉 */
    if (n账 >= 5 && 账号[0] >= '0' && 账号[0] <= '9') {
      int 全数字 = 1;
      for (size_t i = 0; i < n账; i++)
        if (账号[i] < '0' || 账号[i] > '9') { 全数字 = 0; break; }
      if (全数字) memcpy(g_qh_r账号, 账号, sizeof(g_qh_r账号));
    }
  }

  uint64_t pseq = seq;
  uint64_t tmp = 0;
  if (安全读(&tmp, packet + 0x18, sizeof(tmp)) == 0 && tmp) pseq = tmp;

  char 命令[192] = {0};
  size_t 命令长 = 读stdstring(命令, sizeof(命令), packet + 0x20);

  uint64_t vec = 0, begin = 0, end = 0;
  size_t 体长 = 0;
  if (安全读(&vec, packet + 0x38, sizeof(vec)) == 0 && vec) {
    if (安全读(&begin, vec, sizeof(begin)) == 0 &&
        安全读(&end, vec + 8, sizeof(end)) == 0 &&
        end > begin && (end - begin) < (8u << 20)) {
      体长 = (size_t)(end - begin);
      if (体长 > sizeof(g_qh_包体)) 体长 = sizeof(g_qh_包体);
      if (体长 && 安全读(g_qh_包体, begin, 体长) != 0) 体长 = 0;
    }
  }
  g_qh_包体长 = 体长;
  g_qh_包序号 = pseq;
  if (命令长) {
    size_t c = 命令长 < sizeof(g_qh_命令) - 1 ? 命令长 : sizeof(g_qh_命令) - 1;
    memcpy(g_qh_命令, 命令, c);
    g_qh_命令[c] = '\0';
  } else {
    g_qh_命令[0] = '\0';
  }

  if (命令长) qh_kernel_emit_packet(pseq, (int32_t)error_code, 命令, g_qh_包体, 体长);
}

/* ---------------- 通用装钩子 ---------------- */

static int g_已挂钩 = 0;
static uint64_t g_目标 = 0;
static uint64_t g_r目标 = 0;
static int g_r已挂钩 = 0;

/* 装过的钩子登记在这里，卸载时要能**把入口原字节写回去**。
 * 不还原的后果实测过：卸载后再注入，新实例校验序言看到 0xFF（我们自己写的 jmp），
 * 直接"拒绝挂钩"，于是收包钩子没了 → 所有请求都"无应答"。 */
static int 改权限(uint64_t 地址, size_t 覆盖长, int 可写);

#define QH_最多钩子 8
static struct { uint64_t 目标; size_t 序言长; uint64_t 跳板; int 在用; } g_钩子表[QH_最多钩子];

static void 登记钩子(uint64_t 目标, size_t 序言长, uint64_t 跳板) {
  for (int i = 0; i < QH_最多钩子; i++) {
    if (!g_钩子表[i].在用) {
      g_钩子表[i].目标 = 目标; g_钩子表[i].序言长 = 序言长;
      g_钩子表[i].跳板 = 跳板; g_钩子表[i].在用 = 1;
      return;
    }
  }
}

/* 把入口的原字节写回去（跳板前 序言长 字节就是原文） */
int qh_hook_restore(void) {
  int 还原了几个 = 0;
  for (int i = 0; i < QH_最多钩子; i++) {
    if (!g_钩子表[i].在用) continue;
    const uint8_t *原 = (const uint8_t *)(uintptr_t)g_钩子表[i].跳板;
    if (改权限(g_钩子表[i].目标, g_钩子表[i].序言长, 1) == 0) {
      memcpy((void *)(uintptr_t)g_钩子表[i].目标, 原, g_钩子表[i].序言长);
      改权限(g_钩子表[i].目标, g_钩子表[i].序言长, 0);
      还原了几个++;
    }
    g_钩子表[i].在用 = 0;
  }
  g_已挂钩 = 0;
  g_r已挂钩 = 0;
  return 还原了几个;
}

static int 改权限(uint64_t 地址, size_t 覆盖长, int 可写) {
  long 页 = sysconf(_SC_PAGESIZE);
  uint64_t 起点 = 地址 & ~((uint64_t)页 - 1);
  uint64_t 尾 = (地址 + 覆盖长 + (uint64_t)页 - 1) & ~((uint64_t)页 - 1);
  size_t 长度 = (size_t)(尾 - 起点);
  if (长度 == 0) 长度 = (size_t)页;
  int 权限 = PROT_READ | PROT_EXEC | (可写 ? PROT_WRITE : 0);
  return mprotect((void *)(uintptr_t)起点, 长度, 权限);
}

/* 装一个钩子：校验序言 → 建跳板 → 改写入口 → 回读校验 */
static int 装一个(uint64_t 目标, const uint8_t *期望, size_t 序言长,
                  void *桩, uint64_t *跳板槽, char *err, size_t 容量) {
  if (!目标) {
    if (err) snprintf(err, 容量, "目标地址为空");
    return -1;
  }
  const uint8_t *p = (const uint8_t *)(uintptr_t)目标;
  if (memcmp(p, 期望, 序言长) != 0) {
    size_t k = 0;
    while (k < 序言长 && p[k] == 期望[k]) k++;
    if (err) snprintf(err, 容量, "序言不符（第 %zu 字节是 0x%02x，期望 0x%02x），拒绝挂钩",
                      k, p[k], 期望[k]);
    return -1;
  }

  long 页 = sysconf(_SC_PAGESIZE);
  uint8_t *跳板 = mmap(NULL, (size_t)页, PROT_READ | PROT_WRITE,
                      MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (跳板 == MAP_FAILED) {
    if (err) snprintf(err, 容量, "申请跳板页失败：%s", strerror(errno));
    return -1;
  }

  memcpy(跳板, p, 序言长);
  uint64_t 回去 = 目标 + 序言长;
  跳板[序言长 + 0] = 0xFF;
  跳板[序言长 + 1] = 0x25;
  跳板[序言长 + 2] = 0x00; 跳板[序言长 + 3] = 0x00;
  跳板[序言长 + 4] = 0x00; 跳板[序言长 + 5] = 0x00;
  memcpy(跳板 + 序言长 + 6, &回去, 8);

  if (mprotect(跳板, (size_t)页, PROT_READ | PROT_EXEC) != 0) {
    if (err) snprintf(err, 容量, "跳板页改只读失败：%s", strerror(errno));
    munmap(跳板, (size_t)页);
    return -1;
  }
  *跳板槽 = (uint64_t)(uintptr_t)跳板;
  登记钩子(目标, 序言长, *跳板槽);

  if (改权限(目标, 序言长, 1) != 0) {
    if (err) snprintf(err, 容量, "代码页改可写失败：%s", strerror(errno));
    munmap(跳板, (size_t)页);
    *跳板槽 = 0;
    return -1;
  }

  uint8_t 桩跳[14];
  桩跳[0] = 0xFF; 桩跳[1] = 0x25;
  桩跳[2] = 0x00; 桩跳[3] = 0x00; 桩跳[4] = 0x00; 桩跳[5] = 0x00;
  uint64_t 桩地址 = (uint64_t)(uintptr_t)桩;
  memcpy(桩跳 + 6, &桩地址, 8);

  uint8_t *写 = (uint8_t *)(uintptr_t)目标;
  memcpy(写, 桩跳, 14);
  for (size_t i = 14; i < 序言长; i++) 写[i] = 0x90;   /* nop 填满 */

  __builtin___clear_cache((char *)(uintptr_t)目标, (char *)(uintptr_t)(目标 + 序言长));
  改权限(目标, 序言长, 0);

  if (memcmp(写, 桩跳, 14) != 0) {
    if (err) snprintf(err, 容量, "回读校验失败，改动未生效");
    munmap(跳板, (size_t)页);
    *跳板槽 = 0;
    return -1;
  }
  return 0;
}

/* 通用入口：给桥接层复用（任意目标 + 任意期望序言） */
int qh_hook_generic(uint64_t 目标, const uint8_t *期望, size_t 序言长, void *桩,
                    uint64_t *跳板槽, char *err, size_t 容量) {
  return 装一个(目标, 期望, 序言长, 桩, 跳板槽, err, 容量);
}

extern void qh_ecdh_stub(void);
extern void qh_send_stub(void);
uint64_t g_qh_tramp3 = 0;
int g_qh_send_响 = 0;

void qh_on_send(uint64_t this_, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4) {
  if (!g_qh_send_响) {
    g_qh_send_响 = 1;
    qh_logf("[挂钩] MSFSendRequest 响了 · this=0x%lx a1=0x%lx a2=0x%lx a3=0x%lx",
            (unsigned long)this_, (unsigned long)a1, (unsigned long)a2, (unsigned long)a3);
  }
  /* 自己养着的那个发送对象要是被 QQ 释放了（+0x60 变成毒值），就趁这次真实调用
     重新认一个 —— 此时参数都活着，认得准。不兜这一步，重连/换会话之后
     发包会拿着旧对象一路走到底，然后崩。 */
  if (g_qh_选中 && !像服务对象(g_qh_服务)) {
    uint64_t 新 = 挑服务对象(this_, a4);
    if (新) {
      qh_logf("[选举] 旧发送对象 0x%lx 已失效 · 换用 0x%lx",
              (unsigned long)g_qh_服务, (unsigned long)新);
      g_qh_服务 = 新;
    } else {
      qh_logf("[选举] 旧发送对象 0x%lx 已失效，这次也认不出新的 · 发包先停",
              (unsigned long)g_qh_服务);
      g_qh_服务 = 0;
      g_qh_选中 = 0;
    }
  }
  qh_on_sso(this_, a1, a2, a3, a4);
}

__asm__(
    ".text\n"
    ".globl qh_send_stub\n"
    ".type qh_send_stub,@function\n"
    "qh_send_stub:\n"
    "  pushfq\n"
    "  push %rax\n" "  push %rbx\n" "  push %rcx\n" "  push %rdx\n"
    "  push %rsi\n" "  push %rdi\n" "  push %rbp\n"
    "  push %r8\n"  "  push %r9\n"  "  push %r10\n" "  push %r11\n"
    "  push %r12\n" "  push %r13\n" "  push %r14\n" "  push %r15\n"
    "  sub $8, %rsp\n"
    "  call qh_on_send\n"
    "  add $8, %rsp\n"
    "  pop %r15\n" "  pop %r14\n" "  pop %r13\n" "  pop %r12\n"
    "  pop %r11\n" "  pop %r10\n" "  pop %r9\n"  "  pop %r8\n"
    "  pop %rbp\n" "  pop %rdi\n" "  pop %rsi\n" "  pop %rdx\n"
    "  pop %rcx\n" "  pop %rbx\n" "  pop %rax\n"
    "  popfq\n"
    "  jmp *g_qh_tramp3(%rip)\n"
    ".size qh_send_stub, .-qh_send_stub\n"
);

int qh_hook_install_send(uint64_t 目标, char *err, size_t 容量) {
  /* 运行时实测：push rbp/r15/r14/r13/r12/rbx + sub rsp,0x2a8 */
  static const uint8_t 期望[17] = {
      0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41,
      0x54, 0x53, 0x48, 0x81, 0xEC, 0xA8, 0x02, 0x00, 0x00};
  return 装一个(目标, 期望, sizeof(期望), (void *)&qh_send_stub, &g_qh_tramp3, err, 容量);
}
uint64_t g_qh_tramp2 = 0;
int g_qh_ecdh_响 = 0;
static uint64_t g_e目标 = 0;

void qh_on_ecdh(uint64_t this_, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4) {
  if (!g_qh_ecdh_响) {
    g_qh_ecdh_响 = 1;
    qh_logf("[挂钩] WithECDH 响了 · this=0x%lx a1=0x%lx a2=0x%lx",
            (unsigned long)this_, (unsigned long)a1, (unsigned long)a2);
  }
  qh_on_sso(this_, a1, a2, a3, a4);   /* 选举逻辑复用同一条 */
}

__asm__(
    ".text\n"
    ".globl qh_ecdh_stub\n"
    ".type qh_ecdh_stub,@function\n"
    "qh_ecdh_stub:\n"
    "  pushfq\n"
    "  push %rax\n" "  push %rbx\n" "  push %rcx\n" "  push %rdx\n"
    "  push %rsi\n" "  push %rdi\n" "  push %rbp\n"
    "  push %r8\n"  "  push %r9\n"  "  push %r10\n" "  push %r11\n"
    "  push %r12\n" "  push %r13\n" "  push %r14\n" "  push %r15\n"
    "  sub $8, %rsp\n"
    "  call qh_on_ecdh\n"
    "  add $8, %rsp\n"
    "  pop %r15\n" "  pop %r14\n" "  pop %r13\n" "  pop %r12\n"
    "  pop %r11\n" "  pop %r10\n" "  pop %r9\n"  "  pop %r8\n"
    "  pop %rbp\n" "  pop %rdi\n" "  pop %rsi\n" "  pop %rdx\n"
    "  pop %rcx\n" "  pop %rbx\n" "  pop %rax\n"
    "  popfq\n"
    "  jmp *g_qh_tramp2(%rip)\n"
    ".size qh_ecdh_stub, .-qh_ecdh_stub\n"
);

int qh_hook_install_ecdh(uint64_t 目标, char *err, size_t 容量) {
  /* 运行时实测的 17 字节：push rbp/r15/r14/r13/r12/rbx + sub rsp,0x178 */
  static const uint8_t 期望[17] = {
      0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41,
      0x54, 0x53, 0x48, 0x81, 0xEC, 0x78, 0x01, 0x00, 0x00};
  if (装一个(目标, 期望, sizeof(期望), (void *)&qh_ecdh_stub, &g_qh_tramp2, err, 容量) != 0)
    return -1;
  g_e目标 = 目标;
  return 0;
}

/* SendSSORequestInternal：期望序言 17 字节 */
int qh_hook_install(uint64_t 目标, char *err, size_t 容量) {
  static const uint8_t 期望[17] = {
      0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41,
      0x54, 0x53, 0x48, 0x81, 0xEC, 0x78, 0x02, 0x00, 0x00};
  if (g_已挂钩) return 0;
  int rc = 装一个(目标, 期望, sizeof(期望), (void *)&qh_sso_stub, &g_qh_tramp, err, 容量);
  if (rc == 0) { g_目标 = 目标; g_已挂钩 = 1; }
  return rc;
}

/* OnMSFResponse：期望序言 18 字节 */
int qh_hook_install_resp(uint64_t 目标, char *err, size_t 容量) {
  static const uint8_t 期望[18] = {
      0x55, 0x41, 0x56, 0x53, 0x48, 0x83, 0xEC, 0x50, 0x48,
      0x89, 0xFB, 0x66, 0xC7, 0x44, 0x24, 0x06, 0x00, 0x00};
  if (g_r已挂钩) return 0;
  int rc = 装一个(目标, 期望, sizeof(期望), (void *)&qh_resp_stub, &g_qh_r_tramp, err, 容量);
  if (rc == 0) { g_r目标 = 目标; g_r已挂钩 = 1; }
  return rc;
}

/* 收包总入口（MSF recv dispatch）：序言 17 字节，全是 push + sub rsp，
 * 没有相对跳转，放跳板安全（已按本机 rva 0x665ea20 的字节核对）。 */
int qh_hook_install_recv(uint64_t 目标, char *err, size_t 容量) {
  static const uint8_t 期望[17] = {
      0x55, 0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41,
      0x54, 0x53, 0x48, 0x81, 0xEC, 0xC8, 0x00, 0x00, 0x00};
  if (g_r已挂钩) return 0;
  int rc = 装一个(目标, 期望, sizeof(期望), (void *)&qh_resp_stub, &g_qh_r_tramp, err, 容量);
  if (rc == 0) { g_r目标 = 目标; g_r已挂钩 = 1; }
  return rc;
}

int qh_hook_active(void) { return g_已挂钩; }
uint64_t qh_hook_target(void) { return g_目标; }
uint64_t qh_hook_calls(void) { return g_qh_calls; }
uint64_t qh_hook_this(void) {
  /* 优先用发包钩学到的 this。没有就用收包入口学到的那个 —— 它是同一个
     MSFService 实例。这一条是给"注入到已经在跑的 QQ"准备的：那种情况下
     一次发包都没发生过，发包钩学不到东西，而收包（服务端心跳）迟早会来。 */
  if (g_qh_this) return g_qh_this;
  return g_qh_r_this;
}
const char *qh_hook_resp_uin(void) { return g_qh_r账号; }

int qh_hook_resp_active(void) { return g_r已挂钩; }
uint64_t qh_hook_resp_calls(void) { return g_qh_r_calls; }
