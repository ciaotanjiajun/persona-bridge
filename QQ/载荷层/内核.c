/*
 * 内核.c —— QQ 交互层
 *
 * 当前阶段已接入：
 *   1. 定位 wrapper.node（从 /proc/self/maps 拿路径和加载基址）
 *   2. 跑锚点发现引擎，拿到各锚点的文件内地址
 *   3. 换算成运行时地址，**校验落在模块可执行段内**之后才敢调用
 *   4. 调 MSFSDK::sharedInstance() 取 MG SDK 单例，再调 isConnected() 判在线
 *
 * 尚未接入：收包 hook、发包。
 */
#include "公共.h"
#include "锚点.h"

#include <dlfcn.h>
#include <fcntl.h>
#include <sys/uio.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <string.h>

/* ---------------- 类型 ---------------- */

typedef void *(*fn_void_ptr)(void);
typedef int (*fn_int_self)(void *self);

/* ---------------- 状态 ---------------- */

static int g_state = 0;          /* 0=未开始 1=就绪 2=失败 */
static int g_attempts = 0;
static void *g_wrapper = NULL;   /* dlopen 句柄 */
static char g_wrapper_path[512];
static uint64_t g_base = 0;
static void *g_msf = NULL;

/* 默认开、显式关：0/off/false/no 才算关。见 2.5 那段注释的来由。 */
static int 开关开着(const char *名) {
  const char *v = getenv(名);
  if (!v || !*v) return 1;
  if (!strcmp(v, "0") || !strcmp(v, "off") || !strcmp(v, "false") || !strcmp(v, "no"))
    return 0;
  return 1;
}
static fn_int_self g_is_connected = NULL;
static int g_connected = 0;
static char g_uin[32] = "0";
static uint64_t g_uin_num = 0;

/* 模块的可执行段范围，调用前用来兜底校验 */
static uint64_t g_text_lo = 0, g_text_hi = 0;
/* 模块整体映射范围（含 .data.rel.ro / .data / .bss），用来校验对象 vptr */
static uint64_t g_mod_lo = 0, g_mod_hi = 0;

#define QH_发送上限 (256 * 1024)
static void *g_packet_cb = NULL;
static uint64_t g_发包入口 = 0;   /* 自动推导出的 (this,cmd,body) 入口 */
static uint64_t g_发送入口 = 0;   /* 按名字定位的 SendSSORequestInternal 真入口 */

void qh_kernel_set_packet_cb(qh_packet_cb cb) { g_packet_cb = (void *)cb; }

/* 挂钩里解析出一个包后，从这里交给协议端（入口.c 的 on_packet → QH_OP_RECV_PACKET） */
void qh_kernel_emit_packet(uint64_t seq, int32_t error, const char *cmd,
                           const uint8_t *body, size_t n) {
  if (!g_packet_cb || !cmd || !cmd[0]) return;
  const char *uin = qh_hook_resp_uin();
  if (!uin || !uin[0]) uin = "0";
  /* error 以前写死 0：应答体为空时根本分不清「成功」还是「失败」，
     撤回/群管这类没 body 的回包就只能瞎猜。现在把 MSF 的 error_code 原样带上去。 */
  ((qh_packet_cb)g_packet_cb)((uint16_t)seq, error, cmd, uin, body, n);
}

/* ---------------- 工具 ---------------- */

/* 从 /proc/self/maps 找 wrapper.node：返回路径，并记录基址与可执行段范围 */
static int locate_wrapper(void) {
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return 0;
  char line[4096];
  int found = 0;
  g_base = 0;
  g_text_lo = g_text_hi = 0;
  g_mod_lo = g_mod_hi = 0;

  while (fgets(line, sizeof(line), f)) {
    if (!strstr(line, "wrapper.node")) continue;
    /* 形如：7f...-7f... r-xp 00000000 fd:01 12345 /path/wrapper.node */
    char perms[8] = {0};
    uint64_t lo = 0, hi = 0;
    if (sscanf(line, "%lx-%lx %7s", &lo, &hi, perms) != 3) continue;

    if (!found) {
      char *slash = strchr(line, '/');
      if (slash) {
        size_t n = strlen(slash);
        while (n && (slash[n - 1] == '\n' || slash[n - 1] == '\r')) n--;
        if (n >= sizeof(g_wrapper_path)) n = sizeof(g_wrapper_path) - 1;
        memcpy(g_wrapper_path, slash, n);
        g_wrapper_path[n] = '\0';
        found = 1;
      }
    }
    if (perms[2] == 'x') {           /* r-xp */
      if (!g_text_lo || lo < g_text_lo) g_text_lo = lo;
      if (hi > g_text_hi) g_text_hi = hi;
    }
    /* 基址取最低的读映射起点 */
    if (!g_base || lo < g_base) g_base = lo;
    if (!g_mod_lo || lo < g_mod_lo) g_mod_lo = lo;
    if (hi > g_mod_hi) g_mod_hi = hi;
  }
  fclose(f);
  return found && g_base && g_text_lo;
}

/* 调用前逐字节确认目标在模块可执行段里，防止算错地址把 QQ 打崩 */
static int addr_ok(uint64_t va) {
  return g_text_lo && va >= g_text_lo && va < g_text_hi;
}

/* 给挂钩侧用：模块可执行段 / 模块整体（含 .data.rel.ro 里的虚表） */
int qh_kernel_text(uint64_t *lo, uint64_t *hi) {
  if (!g_text_lo || !lo || !hi) return -1;
  *lo = g_text_lo;
  *hi = g_text_hi;
  return 0;
}
int qh_kernel_mod(uint64_t *lo, uint64_t *hi) {
  if (!g_mod_lo || !lo || !hi) return -1;
  *lo = g_mod_lo;
  *hi = g_mod_hi;
  return 0;
}

/* 诊断：把一个地址落在哪个映射里打出来 */
static void describe_addr(const char *tag, uint64_t va) {
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return;
  char line[4096];
  while (fgets(line, sizeof(line), f)) {
    uint64_t lo = 0, hi = 0;
    char perms[8] = {0};
    if (sscanf(line, "%lx-%lx %7s", &lo, &hi, perms) != 3) continue;
    if (va >= lo && va < hi) {
      char *nl = strchr(line, '\n');
      if (nl) *nl = '\0';
      qh_logf("[内核] %s 0x%lx 落在 %s", tag, (unsigned long)va, line);
      fclose(f);
      return;
    }
  }
  fclose(f);
  qh_logf("[内核] %s 0x%lx 不在任何映射内（未映射）", tag, (unsigned long)va);
}

/* 地址是否落在可读映射里（返回 1 并把 perms 拷出去） */
static int mapping_of(uint64_t va, char *perms_out, size_t cap) {
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return 0;
  char line[4096];
  int found = 0;
  while (fgets(line, sizeof(line), f)) {
    uint64_t lo = 0, hi = 0;
    char perms[8] = {0};
    if (sscanf(line, "%lx-%lx %7s", &lo, &hi, perms) != 3) continue;
    if (va >= lo && va < hi) {
      if (perms_out && cap) snprintf(perms_out, cap, "%s", perms);
      found = 1;
      break;
    }
  }
  fclose(f);
  return found;
}

/* 单例对象判定：MSF::MSFSDK 不是多态类（没有虚表），所以不能靠 vptr 校验。
 * 改为：落在可读映射内，且随后调用成员函数的返回值自洽。 */
static int ptr_usable(void *p) {
  if (!p) return 0;
  char perms[8] = {0};
  if (!mapping_of((uint64_t)(uintptr_t)p, perms, sizeof(perms))) return 0;
  return perms[0] == 'r';
}

/* ---------------- 按 RTTI 在内存里找 nt::MSFService 实例 ----------------
 * 思路与官方一致：对象首字段是 vptr，而 vptr[-1] 指向 typeinfo。
 * 所以扫内存找一个「值落在 wrapper 的 .data.rel.ro 里、且其前 8 字节等于
 * MSFService typeinfo 地址」的 qword，它所在位置就是对象地址。
 *
 * 用 /proc/self/mem + pread 读，越界只会返回 EIO，不会把 QQ 打崩。
 */
typedef struct { uint64_t addr; uint64_t vptr; } qh_obj;

/* 单趟扫内存，收集「vptr 落在模块内 且 vptr[-1] == typeinfo」的候选对象 */
static int scan_vptr_cands(uint64_t typeinfo_va, qh_obj *out, int cap) {
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return 0;
  int fd = open("/proc/self/mem", O_RDONLY | O_CLOEXEC);
  if (fd < 0) { fclose(f); return 0; }

  char line[4096];
  int found = 0;
  size_t budget = 1536u * 1024u * 1024u;
  static uint8_t buf[1 << 20];

  while (fgets(line, sizeof(line), f) && budget > 0) {
    uint64_t lo = 0, hi = 0;
    char perms[8] = {0};
    if (sscanf(line, "%lx-%lx %7s", &lo, &hi, perms) != 3) continue;
    if (perms[0] != 'r' || perms[1] != 'w') continue;
    if (strstr(line, "wrapper.node")) continue;

    uint64_t sz = hi - lo;
    if (!sz) continue;
    if (sz > budget) sz = budget;
    budget -= sz;

    uint64_t pos = lo;
    while (pos < lo + sz) {
      size_t chunk = (size_t)((lo + sz) - pos);
      if (chunk > sizeof(buf)) chunk = sizeof(buf);
      ssize_t n = pread(fd, buf, chunk, (off_t)pos);
      if (n <= 0) break;
      for (ssize_t i = 0; i + 8 <= n; i += 8) {
        uint64_t w;
        memcpy(&w, buf + i, 8);
        if (w < g_mod_lo || w >= g_mod_hi) continue;
        uint64_t ti = 0;
        if (pread(fd, &ti, 8, (off_t)(w - 8)) != 8) continue;
        if (ti != typeinfo_va) continue;
        if (found < cap) { out[found].addr = pos + (uint64_t)i; out[found].vptr = w; }
        found++;
      }
      pos += (uint64_t)n;
    }
  }
  close(fd);
  fclose(f);
  return found;
}

/* 在一个候选对象里找 uin：直接存成整数、或存成指向数字串的指针，都算。
 * 这是官方 find_logged_in_service 的思路——登录态的服务对象里一定带着账号。 */
static int probe_uin(uint64_t obj, char *out, size_t cap, uint64_t *num_out) {
  int fd = open("/proc/self/mem", O_RDONLY | O_CLOEXEC);
  if (fd < 0) return 0;
  static uint8_t blk[2048];
  ssize_t n = pread(fd, blk, sizeof(blk), (off_t)obj);
  int hit = 0;
  for (ssize_t i = 0; i + 8 <= n && !hit; i += 8) {
    uint64_t w;
    memcpy(&w, blk + i, 8);
    /* 1) uin 直接以整数形式存在（8~12 位） */
    if (w >= 100000000ULL && w < 1000000000000ULL) {
      snprintf(out, cap, "%llu", (unsigned long long)w);
      if (num_out) *num_out = w;
      hit = 1;
      break;
    }
    /* 2) uin 存在堆上的 std::string 里，对象里只放指针 */
    if (w > 0x10000 && (w < obj || w > obj + (uint64_t)n)) {
      char dig[24] = {0};
      if (pread(fd, dig, sizeof(dig) - 1, (off_t)w) == (ssize_t)(sizeof(dig) - 1)) {
        int alldig = 1, cnt = 0;
        for (int k = 0; k < 23 && dig[k]; k++) {
          if (dig[k] < '0' || dig[k] > '9') { alldig = 0; break; }
          cnt++;
        }
        if (alldig && cnt >= 6 && cnt <= 12) {
          snprintf(out, cap, "%s", dig);
          if (num_out) *num_out = strtoull(dig, NULL, 10);
          hit = 1;
        }
      }
    }
  }
  close(fd);
  return hit;
}

/* 找「首字段等于指定虚表地址」的对象，并读出它的 +8（std::function functor 的捕获值）。 */
static int scan_functors(uint64_t vtable_va, uint64_t *objs, uint64_t *slots, int cap) {
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return 0;
  int fd = open("/proc/self/mem", O_RDONLY | O_CLOEXEC);
  if (fd < 0) { fclose(f); return 0; }
  char line[4096];
  int found = 0;
  size_t budget = 1536u * 1024u * 1024u;
  static uint8_t buf[1 << 20];
  while (fgets(line, sizeof(line), f) && budget > 0) {
    uint64_t lo = 0, hi = 0;
    char perms[8] = {0};
    if (sscanf(line, "%lx-%lx %7s", &lo, &hi, perms) != 3) continue;
    if (perms[0] != 'r' || perms[1] != 'w') continue;
    if (strstr(line, "wrapper.node")) continue;
    uint64_t sz = hi - lo;
    if (!sz) continue;
    if (sz > budget) sz = budget;
    budget -= sz;
    uint64_t pos = lo;
    while (pos < lo + sz) {
      size_t chunk = (size_t)((lo + sz) - pos);
      if (chunk > sizeof(buf)) chunk = sizeof(buf);
      ssize_t n = pread(fd, buf, chunk, (off_t)pos);
      if (n <= 0) break;
      for (ssize_t i = 0; i + 16 <= n; i += 8) {
        uint64_t w, slot;
        memcpy(&w, buf + i, 8);
        if (w != vtable_va) continue;
        memcpy(&slot, buf + i + 8, 8);
        if (found < cap) { objs[found] = pos + (uint64_t)i; slots[found] = slot; }
        found++;
      }
      pos += (uint64_t)n;
    }
  }
  close(fd);
  fclose(f);
  return found;
}

/* 交叉验证：这个 vptr 指向的虚表里，必须能找到 SendSSORequestInternal 的入口。
 * 光靠 vptr[-1]==typeinfo 会假阳性（会把 vtable 槽位当成对象），
 * 而「虚表里含有已知成员函数」是很难凑巧成立的强证据。 */
static int vtable_has(uint64_t vptr, uint64_t fn_va) {
  int fd = open("/proc/self/mem", O_RDONLY | O_CLOEXEC);
  if (fd < 0) return 0;
  uint64_t ent[256];
  ssize_t n = pread(fd, ent, sizeof(ent), (off_t)vptr);
  close(fd);
  if (n <= 0) return 0;
  int cnt = (int)(n / 8);
  for (int i = 0; i < cnt; i++)
    if (ent[i] == fn_va) return 1;
  return 0;
}

/* ---------------- 自动推导「友好发包入口」 ----------------
 * SendSSORequestInternal 的第 4 个参数是个回调对象，自己造会崩。
 * 但模块里有几个薄包装，它们在栈上把回调建好后转调，签名只要 (this, cmd, body)。
 * 识别特征：转调前一条是 `xor %ecx,%ecx`（第3参数置 0），再往上是 `mov %rsp,%r8`。
 * 这样即使 QQ 换版本，只要包装还在，就能自动找回来。
 */
static int 安全读地址(void *dst, uint64_t src, size_t n) {
  if (!src || !n) return -1;
  struct iovec 本地 = { dst, n }, 远端 = { (void *)(uintptr_t)src, n };
  return process_vm_readv(getpid(), &本地, 1, &远端, 1, 0) == (ssize_t)n ? 0 : -1;
}

static uint64_t 推导发包入口(uint64_t sso, uint64_t *全部, int *个数, int 上限,
                              char *err, size_t 容量) {
  *个数 = 0;
  if (!sso || !addr_ok(sso)) {
    if (err) snprintf(err, 容量, "SendSSORequestInternal 地址不可用");
    return 0;
  }
  uint64_t 起 = g_text_lo, 止 = g_text_hi;
  uint8_t 块[1 << 16];
  uint64_t 候选[16];
  int 候选数 = 0;

  for (uint64_t 基 = 起; 基 + 5 < 止; 基 += sizeof(块)) {
    size_t 长 = (size_t)((止 - 基) < sizeof(块) ? (止 - 基) : sizeof(块));
    if (安全读地址(块, 基, 长) != 0) break;
    for (size_t i = 2; i + 5 <= 长; i++) {
      if (块[i] != 0xE8) continue;
      int32_t 偏;
      memcpy(&偏, 块 + i + 1, 4);
      if (基 + i + 5 + (int64_t)偏 != sso) continue;
      /* 转调前一条是 xor ecx,ecx */
      if (块[i - 2] == 0x31 && 块[i - 1] == 0xC9) {
        if (候选数 < 16) 候选[候选数] = 基 + i;   /* 先记指令地址 */
        候选数++;
      }
    }
    if (基 + 长 >= 止) break;
  }

  /* 把指令地址回溯成函数入口 */
  *个数 = 候选数 < 16 ? 候选数 : 16;
  for (int i = 0; i < *个数; i++) 全部[i] = 候选[i] - g_base;   /* 转成文件内 vaddr */
  if (*个数 > 0) {
    uint64_t 入[16];
    qh_resolve_func_starts(g_wrapper_path, 全部, 入, *个数);
    for (int i = 0; i < *个数; i++) 全部[i] = 入[i] ? (g_base + 入[i]) : 0;
  }
  (void)上限;
  return *个数 > 0 ? 全部[0] : 0;
}

/* ---------------- 启动 ---------------- *//* ---------------- 启动 ---------------- */

/* ---------------- 状态播报（照 SnowNative 的教训） ----------------
 *
 * 病根：以前 kernel_start 试到第 90 次就 `放弃` 并把状态钉成失败 —— 可人可能是
 * 五分钟之后才登录，这中间日志里就一句"放弃"，看着像挂了，其实只是还没登录。
 * 现在分三态、永不放弃，而且**同一状态最多 30 秒说一次**：
 *   等模块（QQ 还没加载完 / 还在登录页）
 *   模块就位但没收到包（还没登录 —— 这不是故障）
 *   已登录 uin=xxx
 */
static int g_报态 = -1;
static time_t g_报时 = 0;
static unsigned g_报重 = 0;

void qh_kernel_report_state(void) {
  int 态;
  char 话[256];
  if (g_state == 1) {
    const char *包uin = qh_hook_resp_uin();
    if ((包uin && 包uin[0] && strcmp(包uin, "0")) || g_uin_num) {
      态 = 2;
      snprintf(话, sizeof 话, "[内核] 已登录 uin=%s（发包入口%s）",
               (包uin && 包uin[0]) ? 包uin : g_uin,
               g_发包入口 ? "已就位" : "还没有");
    } else {
      态 = 1;
      snprintf(话, sizeof 话, "[内核] 模块与钩子已就位，还没收到任何包：QQ 大概还没登录"
               "（这不是故障，等它登录；同一状态 30 秒才说一次）");
    }
  } else if (g_state == 2) {
    态 = 3;
    snprintf(话, sizeof 话, "[内核] 已停止（载荷卸载或不再重试）");
  } else {
    态 = 0;
    snprintf(话, sizeof 话, "[内核] 等 wrapper.node 起来（第 %d 次尝试，还在等，不是失败）",
             g_attempts);
  }

  time_t 现在 = time(NULL);
  if (态 == g_报态 && 现在 - g_报时 < 30) { g_报重++; return; }
  if (态 == g_报态 && g_报重)
    qh_logf("%s（这 %ld 秒内重复了 %u 次，状态没变）", 话, (long)(现在 - g_报时), g_报重);
  else
    qh_logf("%s", 话);
  g_报态 = 态;
  g_报时 = 现在;
  g_报重 = 0;
}

int qh_kernel_start(void) {
  if (g_state == 2) return -1;      /* 已确定失败，不再重试 */
  if (g_state == 1) return 0;
  /* 以前这里试满 90 次就"放弃"并把状态钉死 —— 可人可能几分钟后才登录，
     日志里只剩一句"放弃"，看着像挂了。现在只计数、永不放弃，
     由 qh_kernel_report_state() 按状态说清楚在等什么（同一状态 30 秒一次）。 */
  g_attempts++;

  if (!locate_wrapper()) {
    return -1;
  }

  qh_logf("[内核] wrapper.node = %s", g_wrapper_path);
  qh_logf("[内核] 加载基址 0x%lx，可执行段 0x%lx-0x%lx，模块整体 0x%lx-0x%lx",
          (unsigned long)g_base, (unsigned long)g_text_lo, (unsigned long)g_text_hi,
          (unsigned long)g_mod_lo, (unsigned long)g_mod_hi);

  /* 1) 锚点发现 */
  int nr = qh_rule_count();
  qh_hit *hits = calloc((size_t)nr, sizeof(*hits));
  if (!hits) { g_state = 2; return -1; }
  char err[256] = {0};
  if (qh_discover(g_wrapper_path, hits, nr, err, sizeof(err)) != 0) {
    qh_logf("[内核] 锚点发现失败：%s", err);
    free(hits);
    g_state = 2;
    return -1;
  }


  /* 2) 字符串锚点的 xref 要回溯到函数入口 */
  {
    uint64_t pcs[32], ent[32];
    int m = 0, idx[32];
    for (int i = 0; i < nr && m < 32; i++) {
      if (hits[i].method == QH_METHOD_STR_EXACT || hits[i].method == QH_METHOD_STR_PART) {
        pcs[m] = hits[i].vaddr; idx[m] = i; m++;
      }
    }
    if (m) {
      qh_resolve_func_starts(g_wrapper_path, pcs, ent, m);
      for (int k = 0; k < m; k++)
        if (ent[k]) hits[idx[k]].vaddr = ent[k];
    }
  }

  int miss = 0;
  for (int i = 0; i < nr; i++) {
    if (hits[i].method) {
      qh_logf("[内核] 锚点 %-24s 档%d  0x%lx → 运行时 0x%lx", hits[i].name,
              hits[i].rung, (unsigned long)hits[i].vaddr,
              (unsigned long)(g_base + hits[i].vaddr));
    } else {
      miss++;
      qh_logf("[内核] 锚点 %-24s 缺失", hits[i].name);
    }
  }
  qh_logf("[内核] 锚点命中 %d/%d", nr - miss, nr);

  /* 2.5) 装钩子：从活调用里抓 SendSSORequestInternal 的 this 与参数布局。
   *
   * 开关语义是**默认开、显式关**（QQHOOK_HOOK=0/off/false 才关）。
   * 以前写的是"有环境变量才开" —— 对 LD_PRELOAD 启动没问题，
   * 但**注入到已经在跑的进程**时根本没有环境变量（env 在启动时就定死了），
   * 于是钩子被静默跳过：锚点全都找到了、发包入口也推导出来了，
   * 却一条收发都抓不到，还报 "this 为空"。2026-11-20 踩的。 */
  if (开关开着("QQHOOK_HOOK")) {
    uint64_t sso = 0;
    for (int i = 0; i < nr; i++)
      if (!strcmp(hits[i].name, "SendSSORequestInternal") && hits[i].method)
        sso = g_base + hits[i].vaddr;
    if (!sso) {
      qh_logf("[挂钩] 找不到 SendSSORequestInternal，跳过");
    } else if (!addr_ok(sso)) {
      qh_logf("[挂钩] 地址不在可执行段，拒绝挂钩");
    } else {
      char e[256] = {0};
      if (qh_hook_install(sso, e, sizeof(e)) == 0)
        qh_logf("[挂钩] 已挂在 0x%lx，等一次真实调用", (unsigned long)sso);
      else
        qh_logf("[挂钩] 放弃：%s", e);
    }
  }

  /* 2.8) 回路测试：用推导出的入口，把我们自己造的一个包发出去，
   *      看钩子能不能抓到它 —— 自带验证，不需要碰机器人任何业务。 */
  /* 发包入口是核心功能，**无条件推导** —— 以前它躲在 QQHOOK_SENDTEST 里，
   * 于是平时跑的时候 g_发包入口 一直是空的，发消息静默失败。 */
  {
    uint64_t sso = 0;
    for (int i = 0; i < nr; i++)
      if (!strcmp(hits[i].name, "SendSSORequestInternal") && hits[i].method)
        sso = g_base + hits[i].vaddr;
    uint64_t 入口[16];
    int 个数 = 0;
    char e2[256] = {0};
    uint64_t fn = 推导发包入口(sso, 入口, &个数, 16, e2, sizeof(e2));
    qh_logf("[发包] 找到 %d 个候选包装，选用 0x%lx", 个数, (unsigned long)fn);
    for (int i = 0; i < 个数; i++)
      qh_logf("[发包]   候选[%d] = 0x%lx", i, (unsigned long)入口[i]);
    if (!fn) qh_logf("[发包] 推导失败：%s", e2);
    else {
      g_发包入口 = fn;
      qh_logf("[发包] 入口就绪 0x%lx（%d 个候选）", (unsigned long)fn, 个数);
    }
  }

  /* 2.6) 收包侧：挂 MSF 收包总入口（不再挂 OnMSFResponse —— 实测它从不触发）
   *      定位靠 QQ 自己打的 "MSF recv seq:{} cmd:{} data_size:{}, error_code:{}"。
   *      这一处同时承载「请求的应答」和「主动推送 ...MsgPush」，挂一个就够。 */
  if (开关开着("QQHOOK_HOOK_RESP")) {
    uint64_t rp = 0;
    const char *用名 = NULL;
    for (int i = 0; i < nr; i++)
      if (hits[i].method && !strcmp(hits[i].name, "MSFRecvDispatch")) {
        rp = g_base + hits[i].vaddr;
        用名 = "MSFRecvDispatch";
        break;
      }
    if (!rp) {
      for (int i = 0; i < nr; i++)
        if (hits[i].method && !strcmp(hits[i].name, "OnMSFResponse")) {
          rp = g_base + hits[i].vaddr;
          用名 = "OnMSFResponse(兜底)";
          break;
        }
    }
    if (!rp) {
      qh_logf("[收包] 找不到收包入口，跳过");
    } else if (!addr_ok(rp)) {
      qh_logf("[收包] 地址不在可执行段，拒绝挂钩");
    } else {
      char e3[256] = {0};
      int rc = qh_hook_install_recv(rp, e3, sizeof(e3));
      if (rc == 0)
        qh_logf("[收包] 已挂在 %s 0x%lx", 用名, (unsigned long)rp);
      else
        qh_logf("[收包] 放弃：%s", e3);
    }
  }

  /* 3) dlopen 自己拿一份 wrapper.node 句柄（不额外加载，只取已加载的） */
  g_wrapper = dlopen(g_wrapper_path, RTLD_NOW | RTLD_NOLOAD);
  qh_logf("[内核] dlopen(wrapper.node) = %s", g_wrapper ? "成功" : dlerror());

  /* 4) MSFSDK::sharedInstance() + isConnected() */
  const char *want[2] = {"MSFSDK_sharedInstance", "MSFSDK_isConnected"};
  uint64_t addr[2] = {0, 0};
  for (int i = 0; i < nr; i++) {
    for (int k = 0; k < 2; k++)
      if (!strcmp(hits[i].name, want[k]) && hits[i].method)
        addr[k] = g_base + hits[i].vaddr;
  }

  if (!addr_ok(addr[0])) {
    qh_logf("[内核] sharedInstance 地址不在可执行段，拒绝调用");
    free(hits);
    g_state = 2;
    return -1;
  }

  fn_void_ptr p_shared = (fn_void_ptr)(uintptr_t)addr[0];
  g_msf = p_shared();
  qh_logf("[内核] MSFSDK 单例 = %p", g_msf);

  if (g_msf) describe_addr("单例对象", (uint64_t)(uintptr_t)g_msf);

  if (!ptr_usable(g_msf)) {
    qh_logf("[内核] 单例指针不可用，放弃");
    free(hits);
    g_state = 2;
    return -1;
  }

  if (addr_ok(addr[1])) {
    g_is_connected = (fn_int_self)(uintptr_t)addr[1];
    int raw = g_is_connected(g_msf);
    if (raw != 0 && raw != 1) {
      qh_logf("[内核] isConnected() 返回 %d，不自洽，判定单例不可信，放弃", raw);
      free(hits);
      g_state = 2;
      return -1;
    }
    g_connected = raw;
    qh_logf("[内核] isConnected() = %d", g_connected);
  } else {
    qh_logf("[内核] isConnected 未解析到，登录态改为按单例存在判定");
    g_connected = 1;
  }

  /* 4.5) 找活的 nt::MSFService 实例：typeinfo 初筛 + 虚表交叉验证 */
  if (getenv("QQHOOK_SCAN")) {
    uint64_t ti = 0, sso = 0;
    for (int i = 0; i < nr; i++) {
      if (!hits[i].method) continue;
      if (!strcmp(hits[i].name, "MSFServiceRTTI")) ti = g_base + hits[i].vaddr;
      if (!strcmp(hits[i].name, "SendSSORequestInternal")) sso = g_base + hits[i].vaddr;
    }
    /* 4.5a) 扫 std::function functor：抓 SendSSORequestInternal 的包装对象 */
    {
      qh_obj cands[64];
      int nc = scan_vptr_cands(ti, cands, 64);
      (void)nc;
      uint64_t fobjs[32], fslots[32];
      uint64_t fvtable = g_base + 0x8e819d8;   /* 由 .rela.dyn 反查得出，见架构说明 */
      int nf = scan_functors(fvtable, fobjs, fslots, 32);
      qh_logf("[扫描] functor 虚表=0x%lx 命中对象 %d 个", (unsigned long)fvtable, nf);
      for (int i = 0; i < nf && i < 8; i++)
        qh_logf("[扫描]   functor 0x%-14lx 捕获值=0x%lx", (unsigned long)fobjs[i],
                (unsigned long)fslots[i]);
    }

    if (ti) {
      qh_obj cands[64];
      int nc = scan_vptr_cands(ti, cands, 64);
      qh_logf("[扫描] typeinfo=0x%lx 初筛候选 %d 个", (unsigned long)ti, nc);
      int good = 0;
      for (int i = 0; i < nc && i < 64; i++) {
        int vt = sso ? vtable_has(cands[i].vptr, sso) : 0;
        char uin[32] = {0};
        uint64_t un = 0;
        int has = probe_uin(cands[i].addr, uin, sizeof(uin), &un);
        qh_logf("[扫描]   候选 0x%-14lx vptr=0x%-14lx 虚表含SendSSO=%d uin=%s",
                (unsigned long)cands[i].addr, (unsigned long)cands[i].vptr, vt,
                has ? uin : "-");
        if (has) good++;
      }
      qh_logf("[扫描] 交叉验证通过 %d 个", good);
    }
  }

  /* 5) UIN：由启动环境给（QQ 由我们自己的 systemd 单元拉起，可控） */
  const char *uin = getenv("QQHOOK_UIN");
  if (uin && *uin) {
    snprintf(g_uin, sizeof(g_uin), "%s", uin);
    g_uin_num = strtoull(uin, NULL, 10);
  }
  /* 把两个候选入口的**运行时**字节打出来：文件偏移不等于虚拟地址，
     直接按 vaddr 读 .node 文件拿到的是垃圾（实测过），只能从映射后的内存读。 */
  {
    struct { const char *名; uint64_t 址; } 候选[3] = {
      {"SendSSORequestInternal", g_发送入口}, {"SendSSORequestWithECDH", 0},
      {"MSFSendRequest", 0}};
    for (int i = 0; i < nr; i++) {
      if (!hits[i].name || !hits[i].vaddr) continue;
      if (strstr(hits[i].name, "WithECDH")) 候选[1].址 = g_base + hits[i].vaddr;
      if (strstr(hits[i].name, "MSFSendRequest")) 候选[2].址 = g_base + hits[i].vaddr;
    }
    for (int i = 0; i < 3; i++) {
      if (!候选[i].址) continue;
      uint8_t b[24] = {0};
      char 摘[3 * 24 + 1] = {0};
      if (安全读地址(b, 候选[i].址, 24) == 0) {
        for (int k = 0; k < 24; k++) snprintf(摘 + k * 3, 4, "%02x ", b[k]);
        qh_logf("[序言] %-24s @0x%lx %s", 候选[i].名, (unsigned long)候选[i].址, 摘);
      } else {
        qh_logf("[序言] %-24s @0x%lx 读不出", 候选[i].名, (unsigned long)候选[i].址);
      }
    }
  }

  /* 第二条候选也挂上：QQ 的日常流量可能走 WithECDH，而不是 SendSSORequestInternal */
  for (int i = 0; i < nr; i++) {
    if (hits[i].name && strstr(hits[i].name, "WithECDH") && hits[i].vaddr) {
      char e2[128] = {0};
      if (qh_hook_install_ecdh(g_base + hits[i].vaddr, e2, sizeof(e2)) == 0)
        qh_logf("[内核] 第二条钩子已挂 WithECDH @0x%lx",
                (unsigned long)(g_base + hits[i].vaddr));
      else
        qh_logf("[内核] WithECDH 挂钩失败：%s", e2);
      break;
    }
  }

  /* 第三条：MSFSendRequest —— 由 "msf.SendMsfRequest" 日志行的 xref 定位，
     这才是 QQ 实际打日志的那条出站路径 */
  for (int i = 0; i < nr; i++) {
    if (hits[i].name && strstr(hits[i].name, "MSFSendRequest") && hits[i].vaddr) {
      char e3[128] = {0};
      if (qh_hook_install_send(g_base + hits[i].vaddr, e3, sizeof(e3)) == 0)
        qh_logf("[内核] 第三条钩子已挂 MSFSendRequest @0x%lx",
                (unsigned long)(g_base + hits[i].vaddr));
      else
        qh_logf("[内核] MSFSendRequest 挂钩失败：%s", e3);
      break;
    }
  }

  qh_logf("[内核] UIN = %s", g_uin);

  /* 真实发送入口：按名字锚点拿（探针实测 wrapper.node 里 +0x352b720，
     和 SnowNative 文档写的完全一致）。**只记录，不调用** —— 参数里的回调对象没搞定之前，
     扫机器码猜出来的封装调一次就把 QQ 打死过。 */
  for (int i = 0; i < nr; i++) {
    if (hits[i].name && strstr(hits[i].name, "SendSSORequestInternal") && hits[i].vaddr) {
      g_发送入口 = g_base + hits[i].vaddr;
      qh_logf("[内核] 发送入口 = 0x%lx（名字锚点 → xref 回溯后的函数入口）",
              (unsigned long)g_发送入口);
      break;
    }
  }
  if (!g_发送入口)
    qh_logf("[内核] 发送入口没定位到（锚点 SendSSORequestInternal 未命中）");



  /* 出站嗅探（进程内版）：**默认关**，要 QH_SNIFF=1 才挂。
     2026-11-21 教训：它给 libc 的 write 下了 14 字节硬跳，QQ 是 99 线程的
     Chromium，热路径上改这几条指令直接把 QQ 拖死/打崩了两次。
     要抓协议时再显式开，抓完就关。 */
  {
    const char *嗅 = getenv("QH_SNIFF");
    if (嗅 && *嗅 && strcmp(嗅, "0") != 0) qh_嗅探起();
  }

  free(hits);
  g_state = 1;
  qh_logf("[内核] 就绪");
  return 0;
}

/* 停止 = 回到「还没开始」，**不是**「确定失败」。
 *
 * 以前这里写 g_state = 2（同"放弃"那个终态），于是卸载再启动之后
 * qh_kernel_start() 第一行就 return -1，发包入口永远是 0 ——
 * 表现是通道好好的、包也 push 进队列了，服务端一条都不回
 * （实测：连 0x8a7_0 这种实证接口都"无应答"）。卸载能复活，就必须让它能重新发现。 */
void qh_kernel_stop(void) {
  int 还原 = qh_hook_restore();     /* 入口原字节先写回去，下一次注入才挂得上 */
  if (还原) qh_logf("[内核] 已还原 %d 个钩子", 还原);
  g_state = 0;
  g_attempts = 0;
  g_发包入口 = 0;
}

int qh_kernel_login_state(char *uin_out, size_t cap, uint64_t *uin_num) {
  if (g_state != 1) {
    if (uin_out && cap) uin_out[0] = '\0';
    if (uin_num) *uin_num = 0;
    return 0;
  }
  /* 收包侧观测 */
  {
    static uint64_t 上次 = 0;
    uint64_t c = qh_hook_resp_calls();
    if (c != 上次) {
      上次 = c;
      extern uint64_t g_qh_r_a1, g_qh_r_a2, g_qh_r_a3, g_qh_r_a4;
      extern uint8_t g_qh_r_上下文[];
      char 上[3 * 96 + 1];
      int m = 0;
      for (int i = 0; i < 96 && m < (int)sizeof(上) - 3; i++)
        m += snprintf(上 + m, sizeof(上) - (size_t)m, "%02x", g_qh_r_上下文[i]);
      上[m] = 0;
      qh_logf("[收包] 第 %lu 次 cmd=\"%s\" uin=\"%s\" 包体%zu 字节",
              (unsigned long)c, g_qh_命令, qh_hook_resp_uin(), (size_t)g_qh_包体长);
      qh_logf("[收包]   packet: %s", 上);
    }
  }

  /* 回路测试：回放刚才抓到的那一个包，看自己的钩子能不能立刻看到 */
  if (getenv("QQHOOK_SENDGO")) {
    static int 已发 = 0;
    if (!已发 && g_发包入口 && qh_hook_this() && g_qh_包体长 > 0 && g_qh_a1原始[0]) {
      已发 = 1;
      static char    发_cmd[192];
      static uint8_t 发_体[8192];
      static struct { uint64_t b, e, c; } 发_vec;

      snprintf(发_cmd, sizeof(发_cmd), "%s", (char *)g_qh_a1原始);
      size_t n = g_qh_包体长;
      if (n > sizeof(发_体)) n = sizeof(发_体);
      memcpy(发_体, g_qh_包体, n);
      发_vec.b = (uint64_t)(uintptr_t)发_体;
      发_vec.e = 发_vec.b + n;
      发_vec.c = 发_vec.e;

      uint64_t 前 = g_qh_包序号, 次数前 = qh_hook_calls();
      typedef void (*发送_fn)(void *, const char *, void *);
      qh_logf("[发包] 回放 cmd=\"%s\" 包体%zu字节，调用 0x%lx …", 发_cmd, n,
              (unsigned long)g_发包入口);
      ((发送_fn)(uintptr_t)g_发包入口)((void *)(uintptr_t)qh_hook_this(), 发_cmd, &发_vec);
      usleep(200000);
      qh_logf("[发包] 调用返回：包序号 %lu→%lu，钩子调用 %lu→%lu  %s",
              前, (unsigned long)g_qh_包序号, (unsigned long)次数前,
              (unsigned long)qh_hook_calls(),
              (g_qh_包序号 > 前) ? "✅ 自己发的包被自己抓到了" : "❌ 没抓到");
    }
  }

  /* 钩子捕获情况（每秒查一次，有变化才打） */
  {
    static uint64_t 上次次数 = 0;
    uint64_t 次数 = qh_hook_calls();
    if (次数 != 上次次数) {
      上次次数 = 次数;
      qh_logf("[挂钩] 第 %lu 次调用  this=0x%lx", (unsigned long)次数,
              (unsigned long)qh_hook_this());
      extern uint64_t g_qh_头1[], g_qh_头2[];
      extern volatile int g_qh_诊断;
      static int 上次诊 = 0;
      if (g_qh_诊断 != 上次诊) {
        上次诊 = g_qh_诊断;
        qh_logf("[诊断] 观察者调用 %d 次  a1头=[%lx %lx %lx %lx]  a2头=[%lx %lx %lx %lx]",
                g_qh_诊断,
                (unsigned long)g_qh_头1[0], (unsigned long)g_qh_头1[1],
                (unsigned long)g_qh_头1[2], (unsigned long)g_qh_头1[3],
                (unsigned long)g_qh_头2[0], (unsigned long)g_qh_头2[1],
                (unsigned long)g_qh_头2[2], (unsigned long)g_qh_头2[3]);
      }
      /* 发包落盘已经挪进挂钩里（抓到就写，一包一个文件），
         这里再写一遍会跟它抢同一个文件名。 */
    }
  }

  /* 每次查询都重新问一次连接状态，掉线能立刻反映出来 */
  if (g_is_connected && g_msf) g_connected = g_is_connected(g_msf) ? 1 : 0;
  if (uin_out && cap) snprintf(uin_out, cap, "%s", g_uin);
  if (uin_num) *uin_num = g_uin_num;
  return g_connected;
}

/* ---------------- 发包所需的三种「活结构」----------------
 * 依据 SnowNative（GPL-3.0, payload-linux/src/hook.rs）里已验证跑通的调用形态，
 * 自己用 C 重写，不抄代码：
 *   send(this, const std::string&, const vector<u8>&, trace_map*, completion*)
 * 第 2 个参数不是 C 字符串，是 **libc++ std::string 对象**（32 字节）；
 * 第 5 个是 0x28 字节的 completion（5 个 u64，[2]=manager [3]=invoke）。
 * 少给或给错 → 请求发不出去；把 completion 塞到第 4 槽 → QQ 直接崩。
 */

/* libc++ std::string：<=22 字节走短串（内联，首字节 = len<<1），否则长串（首字节=容量|1） */
static void 写libcxx串(uint8_t storage[32], uint8_t backing[256], const char *text) {
  size_t len = strlen(text);
  memset(storage, 0, 32);
  if (len <= 22) {
    storage[0] = (uint8_t)(len << 1);
    memcpy(storage + 1, text, len);
  } else {
    size_t 长 = len < 255 ? len : 255;
    memcpy(backing, text, 长);
    backing[长] = 0;
    size_t 容量 = (长 + 16) & ~(size_t)15;
    storage[0] = (uint8_t)(容量 | 1);
    memcpy(storage + 8, &长, 8);
    uint64_t 指针 = (uint64_t)(uintptr_t)backing;
    memcpy(storage + 16, &指针, 8);
  }
}

/* 惰性 manager / invoker：QQ 会把 completion 里的这对指针**克隆一份**，
 * 之后可能真去调那份拷贝。
 *
 * 原版（我们第一版）在这里什么都不做 —— 于是克隆出来的槽是**没填过的内存**，
 * QQ 一用就崩，而且崩在回调之后，日志上看着像"发包成功才崩"。这是 2026-11-20
 * 连崩两次的第二个原因。
 *
 * SnowNative 的 payload-linux/src/hook.rs 里 inert_manager 的注释把话说得很明白：
 * "Only the clone operation matters: re-install the same pair on the destination
 *  so a copied completion is a no-op, not uninitialised memory."
 * 也就是：克隆时**把目标槽也写成我们这对空操作**，这样副本怎么被调都不会出事，
 * 而且一个版本地址都不依赖 —— 比"借 QQ 自己的空函数 thunk"更稳（那种要硬编码 RVA）。
 * libc++ 传进来的 dst 指着 manager 槽，payload 的两个字在它前面两格。 */
static void 惰性_invoker(uint64_t a, uint64_t b, uint64_t c, uint64_t d);
static void 惰性_manager(uint64_t *dst, uint64_t op, const uint8_t *src, uint64_t size,
                          uint64_t *out, uint64_t out_size) {
  static int 报过 = 0;
  if (!报过) { 报过 = 1; qh_logf("[发包] 完成回调被 QQ 走过一次（manager op=%llu）",
                                 (unsigned long long)op); }
  if (op != 0 || !dst) return;          /* 只处理克隆（op=0） */
  uint64_t *槽 = dst - 2;
  槽[0] = 0;
  槽[1] = 0;
  dst[0] = (uint64_t)(uintptr_t)&惰性_manager;
  dst[1] = (uint64_t)(uintptr_t)&惰性_invoker;
}
static void 惰性_invoker(uint64_t a, uint64_t b, uint64_t c, uint64_t d) {
  (void)a; (void)b; (void)c; (void)d;
}

/* 发包完成回调：QQ 在请求处理完后异步调用。Linux 上它的 body 永远是空的
 * （真正的应答从收包钩来），这里只记一笔，用来确认调用链真的走到底了。 */
static void 发送完成回调(void *请求, int 类型, int 状态, void *消息, void *体) {
  (void)请求; (void)消息; (void)体;
  qh_logf("[发包] 完成回调 kind=%d status=%d", 类型, 状态);
}

/* 发包走「按名字定位到的真入口」SendSSORequestInternal。
 *
 * 反汇编 0x352b720（2026-11-20 07:2x）得到的真实签名，和它自己在 wrapper.node 里
 * 的那两个包装（0x352c4f0 / 0x352c560）逐条对上：
 *
 *   SendSSORequestInternal(this rdi, cmd rsi, body rdx, want_reply ecx, 完成回调 r8)
 *     rsi  —— libc++ std::string*（32 字节，短串内联 / 长串拆指针）
 *     rdx  —— span {begin, end}（函数只读这两个字段，自己 memcpy 一份）
 *     r8   —— 0x20 字节的「空 std::function」：QQ 会把 [+0x10] 当函数指针
 *             `call *0x10(%r8)` 调一次，[+0x18] 是配对的 manager，
 *             调完它自己把这两个槽改回自己的空函数 thunk。
 *
 * 包装里还写着 `cmpq $0x0,0x60(%rdi)` —— this+0x60 是空的就直接走断言分支，
 * 所以 this 必须是真 MSFService（从 MSFSendRequest 的实参学到的那个）。
 *
 * 教训：之前直接调 MSFSendRequest(0x352c5f0) 并回灌它自己的 a3，
 * 那个 a3 指在调用方的栈帧里，早就是死指针 —— 一发 0x8a7_0 就把 QQ 打死。 */
static int 发包允许(void) {
  const char *v = getenv("QQHOOK_SEND");
  return v && *v && strcmp(v, "0") != 0;
}

int qh_kernel_send(const char *cmd, const uint8_t *body, size_t body_len,
                   uint8_t **out, size_t *out_len, int32_t *err,
                   char *msg, size_t msg_cap) {
  if (out) *out = NULL;
  if (out_len) *out_len = 0;

  if (!g_qh_选中) {
    qh_logf("[发包] 还没选举出真发送 · 等 QQ 自己发一条再试 · 拒绝用猜的入口");
    if (err) *err = 9004;
    if (msg && msg_cap)
      snprintf(msg, msg_cap, "发送入口未选举 · 先在 QQ 里随便发一条消息触发电选");
    return -1;
  }

  uint64_t self = g_qh_服务 ? g_qh_服务 : qh_hook_this();
  if (!self) {
    qh_logf("[发包] ✗ 失败：this 为空（还没从真实发包里学到 MSFService）");
    if (err) *err = 9003;
    if (msg && msg_cap)
      snprintf(msg, msg_cap, "还没学到 MSFService 的 this（需 QQHOOK_HOOK=1 且 QQ 有过一次自发包）");
    return -1;
  }

  if (!cmd || !cmd[0]) {
    if (err) *err = 9004;
    if (msg && msg_cap) snprintf(msg, msg_cap, "命令名为空");
    return -1;
  }
  if (body_len > QH_发送上限) {
    if (err) *err = 9005;
    if (msg && msg_cap) snprintf(msg, msg_cap, "包体过大（%zu > %d）", body_len, QH_发送上限);
    return -1;
  }

  /* QQ 可能在本次调用返回后才去读这块内存，所以命令与包体都放静态区，别用栈 */
  static char 发命令[256];
  static uint8_t 发体[QH_发送上限];
  static uint8_t 字符串[32];
  static uint8_t 后备[256];
  static uint64_t 跨度[2];
  static uint64_t completion[5];
  static uint64_t 零trace[8] = {0, 0, 0, 0, 0, 0, 0, 0};

  snprintf(发命令, sizeof(发命令), "%s", cmd);
  if (body_len) memcpy(发体, body, body_len);
  跨度[0] = (uint64_t)(uintptr_t)发体;
  跨度[1] = 跨度[0] + body_len;

  if (g_qh_tramp) {
    写libcxx串(字符串, 后备, 发命令);
    /* completion 是 **5 个 u64 = 0x28 字节**：state / unused / manager / invoke /
     * want-reply。以前只给了 4 格，第 5 格读到的是相邻静态内存 —— 侥幸是 0，
     * 但那是运气不是正确。 */
    completion[0] = 0;
    completion[1] = 0;
    completion[2] = (uint64_t)(uintptr_t)&惰性_manager;
    completion[3] = (uint64_t)(uintptr_t)&惰性_invoker;
    completion[4] = 0;
    qh_logf("[发包] →SendSSORequestInternal cmd=\"%s\" %zu 字节 this=0x%lx",
            发命令, body_len, (unsigned long)self);
    /* 第 4 个参数是 trace_map*（SnowNative 的签名：
     *   SendMsfRequest(this, const string&, const vector<uint8_t>&, trace_map*, completion*)
     * 以前传裸 0 —— 反汇编看它只取低字节当 bool，所以 0 也能跑，
     * 但给个合法的全零 trace 不花钱，就不留这个"能跑但不对"。 */
    ((void (*)(uint64_t, const void *, const void *, const void *, void *))(uintptr_t)g_qh_tramp)(
        self, 字符串, 跨度, 零trace, completion);
    if (err) *err = 0;
    if (msg && msg_cap) snprintf(msg, msg_cap, "已交给 SendSSORequestInternal");
    return 0;
  }

  /* 兜底：真入口没挂上时，只允许显式打开猜出来的封装做对照实验 */
  if (!发包允许() || !g_发包入口) {
    qh_logf("[发包] ✗ 真入口没挂上（g_qh_tramp=0）· 猜出来的封装要 QQHOOK_SEND=1 才用");
    if (err) *err = 9003;
    if (msg && msg_cap) snprintf(msg, msg_cap, "发包入口未就绪：SendSSORequestInternal 没挂上");
    return -1;
  }

  /* 兜底（对照实验用）：扫 `xor ecx,ecx; call SendSSORequestInternal` 猜出来的包装。
   * 包装 0x352c4f0 自己会造完成回调、把 want_reply 置 0，所以只传三个参数。
   * 两个候选只差 `add $-0x10,%rdi`，选错那个 this 就偏 16 字节 —— 别默认走这条路。 */
  qh_logf("[发包·兜底] → cmd=\"%s\" %zu 字节 this=0x%lx", 发命令, body_len,
          (unsigned long)self);
  写libcxx串(字符串, 后备, 发命令);
  ((void (*)(uint64_t, const void *, const void *))(uintptr_t)g_发包入口)(
      self, 字符串, 跨度);
  (void)发送完成回调;

  if (err) *err = 0;
  if (msg && msg_cap) snprintf(msg, msg_cap, "已交给猜出来的 SSO 包装");
  return 0;
}
