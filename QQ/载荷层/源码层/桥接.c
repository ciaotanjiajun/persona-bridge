/*
 * 桥接.c —— 拿到 napi_env，然后在 QQ 的 JS 线程上执行我们自己的 JS
 *
 * 技术来源：OpenQQ（AGPL-3.0）的 Linux bootstrap 思路。我们独立实现，
 * 并在本机 QQ 3.2.35 上逐条验证过（符号存在、结构体偏移、调用时机）。
 *
 * 三条走通的技术要点：
 *
 *  1. 腾讯把 Node 的标准入口 `napi_module_register` 改名成了
 *     `qq_magic_napi_register`（wrapper.node 里是 `U` 未定义符号），
 *     目的是让通用 N-API 加载器失效。它收到的 `napi_module*` 里
 *     **+16 就是 `nm_register_func`**，即真正会被 Node 调用的初始化回调。
 *
 *  2. **光在自己库里定义同名符号是没用的**——主程序的定义优先，wrapper.node
 *     的 PLT 绑不到我们这儿。所以必须**拦截 `dlopen`**，只在加载
 *     `wrapper.node` 的那一瞬间把目标函数入口改成跳转补丁，`dlopen` 返回后
 *     **立刻还原**。窗口极窄、只在主线程、此时进程基本静止，所以安全。
 *     （这跟之前用内联钩子改 node 启动早期高频函数是两回事——那种是真会崩。）
 *
 *  3. 补丁生效期间，我们的桩把 `module_ptr` 换成**克隆体**（改掉初始化回调），
 *     再交给原函数。原版初始化一定会被调用，wrapper.node 行为不变。
 */
#include "公共.h"

#include <dlfcn.h>
#include <limits.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef void *napi_env_t;
typedef void *napi_value_t;
typedef int napi_status_t;
typedef napi_value_t (*napi_addon_register_func)(napi_env_t, napi_value_t);

typedef struct {
  int nm_version;
  unsigned int nm_flags;
  const char *nm_filename;
  napi_addon_register_func nm_register_func;
  const char *nm_modname;
  void *nm_priv;
  void *reserved[4];
} napi_module_t;

#define QH_NAPI_OK 0
#define QH_补丁长 14

/* ---------------- JS 桥（第一版：确认能跑 + 摸底环境） ---------------- */

static const char *桥脚本 =
    "(function(){\n"
    "  var E = globalThis.__qqhook_exports;\n"
    "  var pm = process.mainModule;\n"
    "  var fs = pm.require('fs');\n"
    "  var path = pm.require('path');\n"
    "  var dir = process.env.QQHOOK_RUNTIME_DIR || '/run/user/1000/qqprobe';\n"
    "  var IN = path.join(dir, 'js-in.js');\n"
    "  var OUT = path.join(dir, 'js-out.txt');\n"
    "  function log(m){ try { fs.appendFileSync(path.join(dir, 'js.log'), '[js] '+m+'\\n'); } catch(e){} }\n"
    "  globalThis.__qqhook_exports = E;\n"
    "  globalThis.__qqhook_env = { fs: fs, path: path, dir: dir, log: log, E: E, pm: pm };\n"
    "  function pump(){\n"
    "    var src;\n"
    "    try { if (!fs.existsSync(IN)) return; src = fs.readFileSync(IN, 'utf8'); fs.unlinkSync(IN); } catch(e){ return; }\n"
    "    var out;\n"
    "    try {\n"
    "      var fn = new Function('E','pm','fs','path','dir','log', src);\n"
    "      out = fn(E, pm, fs, path, dir, log);\n"
    "      if (out === undefined) out = '(undefined)';\n"
    "      else if (typeof out !== 'string') out = JSON.stringify(out, null, 2);\n"
    "      fs.writeFileSync(OUT, 'OK\\n' + out);\n"
    "    } catch(e) { fs.writeFileSync(OUT, 'ERR\\n' + ((e && e.stack) || String(e))); }\n"
    "  }\n"
    "  setInterval(pump, 200);\n"
    "  log('实验通道就绪 dir=' + dir + ' E=' + (E ? Object.keys(E).length : 'null'));\n"
    "  return 'channel ready' + (E ? '' : ' (no exports)');\n"
    "})()";

/* ---------------- 日志 ---------------- */

void qh_bridge_log(const char *fmt, ...) {
  FILE *f = fopen("/run/user/1000/qqhook-napi.log", "a");
  if (!f) return;
  fprintf(f, "[%d] ", (int)getpid());
  va_list ap;
  va_start(ap, fmt);
  vfprintf(f, fmt, ap);
  va_end(ap);
  fputc('\n', f);
  fclose(f);
}

/* ---------------- 状态 ---------------- */

static volatile int g_启用 = 0;
static int g_主进程 = -1;
static void *g_真注册 = NULL;      /* 主程序里的原函数 */
static uint64_t g_跳板 = 0;        /* 原函数前 14 字节 + 跳回原函数+14 */
static uint8_t g_原字节[QH_补丁长];
static volatile int g_已补丁 = 0;
static volatile int g_已接管 = 0;
static volatile int g_桥已跑 = 0;
static napi_addon_register_func g_原初始化 = NULL;
static napi_module_t g_克隆;
static pthread_mutex_t g_锁 = PTHREAD_MUTEX_INITIALIZER;

/* 桩把「实际要交给原函数」的模块指针放这儿 */
void *g_待注册模块 = NULL;

extern void qh_modreg_stub(void);

/* ---------------- 桩 ---------------- */

__asm__(
    ".text\n"
    ".globl qh_modreg_stub\n"
    ".type qh_modreg_stub,@function\n"
    "qh_modreg_stub:\n"
    "  pushfq\n"
    "  push %rax\n" "  push %rbx\n" "  push %rcx\n" "  push %rdx\n"
    "  push %rsi\n" "  push %rdi\n" "  push %rbp\n"
    "  push %r8\n"  "  push %r9\n"  "  push %r10\n" "  push %r11\n"
    "  push %r12\n" "  push %r13\n" "  push %r14\n" "  push %r15\n"
    "  sub $8, %rsp\n"
    "  call qh_on_modreg\n"              /* rdi = module_ptr */
    "  add $8, %rsp\n"
    "  pop %r15\n" "  pop %r14\n" "  pop %r13\n" "  pop %r12\n"
    "  pop %r11\n" "  pop %r10\n" "  pop %r9\n"  "  pop %r8\n"
    "  pop %rbp\n" "  pop %rdi\n" "  pop %rsi\n" "  pop %rdx\n"
    "  pop %rcx\n" "  pop %rbx\n" "  pop %rax\n"
    "  popfq\n"
    "  mov g_待注册模块(%rip), %rdi\n"   /* 用观察者决定的模块指针 */
    "  jmp *g_跳板(%rip)\n"              /* 跳板里是原函数前 14 字节 + 跳回 */
    ".size qh_modreg_stub, .-qh_modreg_stub\n");

static napi_value_t 我们的初始化(napi_env_t env, napi_value_t exports);

/* ---------------- 观察者 ---------------- */

__attribute__((visibility("default")))
void qh_on_modreg(void *module_ptr) {
  g_待注册模块 = module_ptr;
  if (!module_ptr || g_已接管) return;

  napi_module_t *mod = (napi_module_t *)module_ptr;
  Dl_info info;
  memset(&info, 0, sizeof(info));
  const char *来源 = "?";
  int 是目标 = 0;
  if (mod->nm_register_func &&
      dladdr((void *)(uintptr_t)mod->nm_register_func, &info) && info.dli_fname) {
    来源 = info.dli_fname;
    if (strstr(info.dli_fname, "wrapper")) 是目标 = 1;
  }
  qh_bridge_log("[桥] 注册 name=%s 来自 %s", mod->nm_modname ? mod->nm_modname : "?", 来源);
  if (!是目标) return;

  g_原初始化 = mod->nm_register_func;
  g_克隆 = *mod;
  g_克隆.nm_register_func = 我们的初始化;
  g_待注册模块 = &g_克隆;          /* ← 关键：把要注册的换成克隆体 */
  g_已接管 = 1;
  qh_bridge_log("[桥] 已接管 wrapper 的初始化回调（克隆体 %p）", (void *)&g_克隆);
}

/* ---------------- napi_wrap 拦截：抓住所有 native 对象的 JS 包装 ----------------
 *
 * 为什么要它：QQ 的服务实例（session / msgService …）是 native 侧创建、再包成 JS 对象的，
 * 业务代码内部直接用 C++，不经过 JS prototype 方法 —— 所以给 prototype 打桩一次都不触发
 * （已实测 6 条路全空）。而 napi_wrap 是「每个包装对象都必经」的一步。
 *
 * 手法：改 wrapper.node 的 .rela.plt 里 napi_wrap 对应的 GOT 槽。
 * 这不是热函数内联补丁（不会切坏指令边界），只是把一个函数指针换掉，
 * 崩风险远低于之前的 napi_create_string_utf8 内联实验。
 */

#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>

static napi_status_t (*g_真wrap)(napi_env_t, napi_value_t, void *, void *, void *, void **);
static void *g_记数组 = NULL;
static napi_env_t g_记env = NULL;
static int g_记数 = 0;
#define QH_记上限 8000

static napi_status_t wrap桩(napi_env_t env, napi_value_t js, void *原生, void *尾参,
                             void *终结, void **结果) {
  napi_status_t st = g_真wrap(env, js, 原生, 尾参, 终结, 结果);
  if (st == QH_NAPI_OK && js) {
    if (!g_记env) g_记env = env;
    if (g_记env == env) {
      if (!g_记数组) {
        napi_status_t (*取全局)(napi_env_t, napi_value_t *) =
            dlsym(RTLD_DEFAULT, "napi_get_global");
        napi_status_t (*建数组)(napi_env_t, napi_value_t *) =
            dlsym(RTLD_DEFAULT, "napi_create_array");
        napi_status_t (*设属性)(napi_env_t, napi_value_t, const char *, napi_value_t) =
            dlsym(RTLD_DEFAULT, "napi_set_named_property");
        napi_value_t 全局 = NULL, 数组 = NULL;
        if (取全局 && 建数组 && 设属性 && 取全局(env, &全局) == QH_NAPI_OK &&
            建数组(env, &数组) == QH_NAPI_OK &&
            设属性(env, 全局, "__qqhook_wrapped", 数组) == QH_NAPI_OK) {
          g_记数组 = 数组;
          qh_bridge_log("[桥] wrap 桩已挂上 __qqhook_wrapped");
        }
      }
      if (g_记数组 && g_记数 < QH_记上限) {
        napi_status_t (*设元素)(napi_env_t, napi_value_t, uint32_t, napi_value_t) =
            dlsym(RTLD_DEFAULT, "napi_set_element");
        if (设元素 && 设元素(env, (napi_value_t)g_记数组, (uint32_t)g_记数++, js) != QH_NAPI_OK)
          g_记数--;   /* 写不进就别占位，索引得连续 */
      }
    }
  }
  return st;
}

/* 从 /proc/self/maps 取模块路径与加载基址（取第一个映射，就是基址） */
static int 找模块(const char *关键字, char *out, size_t cap, uint64_t *基址) {
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return -1;
  char 行[1024];
  int 成 = -1;
  while (fgets(行, sizeof 行, f)) {
    if (!strstr(行, 关键字)) continue;
    unsigned long 起 = 0;
    char 权限[8] = {0};
    if (sscanf(行, "%lx-%*lx %7s", &起, 权限) != 2) continue;
    const char *p = strchr(行, '/');
    if (!p) continue;
    size_t n = strlen(p);
    while (n > 0 && (p[n - 1] == '\n' || p[n - 1] == '\r' || p[n - 1] == ' ')) n--;
    if (n == 0 || n >= cap) continue;
    memcpy(out, p, n);
    out[n] = '\0';
    if (基址) *基址 = (uint64_t)起;
    成 = 0;
    break;
  }
  fclose(f);
  return 成;
}

/* 按符号名在 .rela.plt 里找 GOT 槽的虚拟偏移（相对加载基址） */
static uint64_t 找got槽(const char *路径, const char *符号) {
  int fd = open(路径, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return 0;
  struct stat st;
  if (fstat(fd, &st) != 0 || st.st_size < 64) { close(fd); return 0; }
  size_t 长 = (size_t)st.st_size;
  uint8_t *m = mmap(NULL, 长, PROT_READ, MAP_PRIVATE, fd, 0);
  close(fd);
  if (m == MAP_FAILED) return 0;

  uint64_t 结果 = 0;
  const Elf64_Ehdr *eh = (const Elf64_Ehdr *)m;
  if (eh->e_shoff && eh->e_shentsize == sizeof(Elf64_Shdr) && eh->e_shnum > 0 &&
      eh->e_shoff + (uint64_t)eh->e_shnum * sizeof(Elf64_Shdr) <= 长) {
    const Elf64_Shdr *sh = (const Elf64_Shdr *)(m + eh->e_shoff);
    const Elf64_Shdr *dynsym = NULL, *dynstr = NULL;
    for (int i = 0; i < eh->e_shnum; i++) {
      if (sh[i].sh_type != SHT_DYNSYM) continue;
      dynsym = &sh[i];
      if (sh[i].sh_link < (uint32_t)eh->e_shnum) dynstr = &sh[sh[i].sh_link];
      break;
    }
    if (dynsym && dynstr && dynsym->sh_entsize == sizeof(Elf64_Sym)) {
      const Elf64_Sym *syms = (const Elf64_Sym *)(m + dynsym->sh_offset);
      size_t nsym = (size_t)(dynsym->sh_size / sizeof(Elf64_Sym));
      const char *strs = (const char *)(m + dynstr->sh_offset);
      size_t strs长 = (size_t)dynstr->sh_size;
      for (int i = 0; i < eh->e_shnum && !结果; i++) {
        if (sh[i].sh_type != SHT_RELA || sh[i].sh_entsize != sizeof(Elf64_Rela)) continue;
        const Elf64_Rela *r = (const Elf64_Rela *)(m + sh[i].sh_offset);
        size_t n = (size_t)(sh[i].sh_size / sizeof(Elf64_Rela));
        for (size_t k = 0; k < n; k++) {
          uint32_t idx = (uint32_t)(r[k].r_info >> 32);
          if (idx == 0 || idx >= nsym) continue;
          uint32_t 名偏 = syms[idx].st_name;
          if (名偏 >= strs长) continue;
          if (strcmp(strs + 名偏, 符号) == 0) { 结果 = r[k].r_offset; break; }
        }
      }
    }
  }
  munmap(m, 长);
  return 结果;
}

static void 装wrap桩(napi_env_t env) {
  if (g_真wrap) return;
  char 路径[512] = {0};
  uint64_t 基址 = 0;
  if (找模块("wrapper.node", 路径, sizeof 路径, &基址) != 0) {
    qh_bridge_log("[桥] wrap 桩：maps 里没找到 wrapper.node");
    return;
  }
  uint64_t 偏移 = 找got槽(路径, "napi_wrap");
  if (!偏移) {
    qh_bridge_log("[桥] wrap 桩：.rela.plt 里没找到 napi_wrap");
    return;
  }
  void **槽 = (void **)(uintptr_t)(基址 + 偏移);
  long 页 = sysconf(_SC_PAGESIZE);
  uintptr_t 起 = (uintptr_t)槽 & ~(uintptr_t)(页 - 1);
  if (mprotect((void *)起, (size_t)页, PROT_READ | PROT_WRITE) != 0) {
    qh_bridge_log("[桥] wrap 桩：GOT 页改可写失败 errno=%d", errno);
    return;
  }
  g_真wrap = (napi_status_t (*)(napi_env_t, napi_value_t, void *, void *, void *, void **)) * 槽;
  *槽 = (void *)wrap桩;
  mprotect((void *)起, (size_t)页, PROT_READ);
  qh_bridge_log("[桥] wrap 桩装好：%s 基址=%p 偏移=0x%llx 原函数=%p", 路径,
                (void *)(uintptr_t)基址, (unsigned long long)偏移, (void *)g_真wrap);
}

/* ---------------- 跑 JS ---------------- */

static void 跑桥(napi_env_t env) {
  void *创建串_p = dlsym(RTLD_DEFAULT, "napi_create_string_utf8");
  void *跑脚本_p = dlsym(RTLD_DEFAULT, "napi_run_script");
  void *取串_p = dlsym(RTLD_DEFAULT, "napi_get_value_string_utf8");
  void *清异常_p = dlsym(RTLD_DEFAULT, "napi_get_and_clear_last_exception");
  if (!创建串_p || !跑脚本_p) {
    qh_bridge_log("[桥] 缺 napi 符号，放弃");
    return;
  }

  napi_value_t 脚本 = NULL;
  napi_status_t st = ((napi_status_t (*)(napi_env_t, const char *, size_t, napi_value_t *))创建串_p)
                         (env, 桥脚本, strlen(桥脚本), &脚本);
  if (st != QH_NAPI_OK || !脚本) {
    qh_bridge_log("[桥] 建脚本串失败 status=%d", st);
    return;
  }

  napi_value_t 结果 = NULL;
  st = ((napi_status_t (*)(napi_env_t, napi_value_t, napi_value_t *))跑脚本_p)(env, 脚本, &结果);
  if (st != QH_NAPI_OK) {
    qh_bridge_log("[桥] napi_run_script 失败 status=%d", st);
    if (清异常_p) {
      napi_value_t 异常 = NULL;
      ((napi_status_t (*)(napi_env_t, napi_value_t *))清异常_p)(env, &异常);
      qh_bridge_log("[桥] 已清掉挂起的异常");
    }
    return;
  }

  if (取串_p && 结果) {
    char 缓冲[4096];
    size_t 长 = 0;
    if (((napi_status_t (*)(napi_env_t, napi_value_t, char *, size_t, size_t *))取串_p)
            (env, 结果, 缓冲, sizeof(缓冲) - 1, &长) == QH_NAPI_OK) {
      缓冲[长] = '\0';
      qh_bridge_log("[桥] ✅ JS 在 QQ 里跑起来了，返回：\n%s", 缓冲);
      g_桥已跑 = 1;
      return;
    }
  }
  qh_bridge_log("[桥] JS 已执行（返回值没取到）");
  g_桥已跑 = 1;
}

static napi_value_t 我们的初始化(napi_env_t env, napi_value_t exports) {
  qh_bridge_log("[桥] 初始化被调用 env=%p", (void *)env);
  napi_value_t 结果 = exports;
  if (g_原初始化) 结果 = g_原初始化(env, exports);   /* 先让 wrapper 正常初始化 */

  /* 装wrap桩(env);  ← 已回滚：GOT 改 napi_wrap 导致 QQ SEGV（2026-11-19 04:54），根因待查，见 巡检记录 或 实验/ 笔记 */

  /* 把 wrapper.node 的 exports 挂到 JS 全局上 —— 这就是 QQ 的 NT API 入口 */
  napi_status_t (*取全局)(napi_env_t, napi_value_t *) = dlsym(RTLD_DEFAULT, "napi_get_global");
  napi_status_t (*设属性)(napi_env_t, napi_value_t, const char *, napi_value_t) =
      dlsym(RTLD_DEFAULT, "napi_set_named_property");
  napi_value_t 全局 = NULL;
  if (取全局 && 设属性 && 取全局(env, &全局) == QH_NAPI_OK && 全局) {
    napi_status_t st = 设属性(env, 全局, "__qqhook_exports", exports);
    qh_bridge_log("[桥] 挂 exports 到全局：status=%d", st);
  } else {
    qh_bridge_log("[桥] 挂 exports 失败（缺 napi_get_global / napi_set_named_property）");
  }

  if (!g_桥已跑) 跑桥(env);
  return 结果 ? 结果 : exports;
}

/* ---------------- 临时补丁 ---------------- */

static int 改权限(uint64_t 地址, size_t 长, int 可写) {
  long 页 = sysconf(_SC_PAGESIZE);
  uint64_t 起 = 地址 & ~((uint64_t)页 - 1);
  uint64_t 尾 = (地址 + 长 + (uint64_t)页 - 1) & ~((uint64_t)页 - 1);
  int 权 = PROT_READ | PROT_EXEC | (可写 ? PROT_WRITE : 0);
  return mprotect((void *)(uintptr_t)起, (size_t)(尾 - 起), 权);
}

static void *解析真注册(void) {
  void *p = dlsym(RTLD_DEFAULT, "qq_magic_napi_register");
  if (p) return p;
  char exe[PATH_MAX];
  ssize_t n = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
  if (n > 0) {
    exe[n] = '\0';
    void *h = dlopen(exe, RTLD_LAZY | RTLD_NOLOAD);
    if (h) {
      p = dlsym(h, "qq_magic_napi_register");
      if (p) return p;
    }
  }
  return NULL;
}

static int 上钩(void) {
  if (g_已补丁) return 0;
  if (!g_真注册) g_真注册 = 解析真注册();
  if (!g_真注册) {
    qh_bridge_log("[桥] 解析原注册函数失败");
    return -1;
  }

  /* 建跳板：原函数前 14 字节 + 绝对跳回 原函数+14 */
  if (!g_跳板) {
    long 页 = sysconf(_SC_PAGESIZE);
    uint8_t *板 = mmap(NULL, (size_t)页, PROT_READ | PROT_WRITE,
                      MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (板 == MAP_FAILED) return -1;
    memcpy(板, g_真注册, QH_补丁长);
    uint64_t 回 = (uint64_t)(uintptr_t)g_真注册 + QH_补丁长;
    板[QH_补丁长 + 0] = 0xFF;
    板[QH_补丁长 + 1] = 0x25;
    板[QH_补丁长 + 2] = 板[QH_补丁长 + 3] = 板[QH_补丁长 + 4] = 板[QH_补丁长 + 5] = 0x00;
    memcpy(板 + QH_补丁长 + 6, &回, 8);
    mprotect(板, (size_t)页, PROT_READ | PROT_EXEC);
    g_跳板 = (uint64_t)(uintptr_t)板;
  }

  uint64_t 址 = (uint64_t)(uintptr_t)g_真注册;
  memcpy(g_原字节, g_真注册, QH_补丁长);
  if (改权限(址, QH_补丁长, 1) != 0) {
    qh_bridge_log("[桥] 代码页改可写失败");
    return -1;
  }
  uint8_t 跳[QH_补丁长];
  跳[0] = 0xFF; 跳[1] = 0x25;
  跳[2] = 跳[3] = 跳[4] = 跳[5] = 0x00;
  uint64_t 桩 = (uint64_t)(uintptr_t)&qh_modreg_stub;
  memcpy(跳 + 6, &桩, 8);
  memcpy(g_真注册, 跳, QH_补丁长);
  __builtin___clear_cache((char *)(uintptr_t)址, (char *)(uintptr_t)(址 + QH_补丁长));
  改权限(址, QH_补丁长, 0);
  g_已补丁 = 1;
  return 0;
}

static void 下钩(void) {
  if (!g_已补丁 || !g_真注册) return;
  uint64_t 址 = (uint64_t)(uintptr_t)g_真注册;
  改权限(址, QH_补丁长, 1);
  memcpy(g_真注册, g_原字节, QH_补丁长);
  __builtin___clear_cache((char *)(uintptr_t)址, (char *)(uintptr_t)(址 + QH_补丁长));
  改权限(址, QH_补丁长, 0);
  g_已补丁 = 0;
}

/* ---------------- 拦截 dlopen：只在加载 wrapper.node 的瞬间上钩 ---------------- */

__attribute__((visibility("default")))
void *dlopen(const char *filename, int flags) {
  static void *(*真dlopen)(const char *, int) = NULL;
  if (!真dlopen) {
    真dlopen = (void *(*)(const char *, int))dlsym(RTLD_NEXT, "dlopen");
    if (!真dlopen) return NULL;
  }
  if (!g_启用 || !filename || getpid() != g_主进程)
    return 真dlopen(filename, flags);

  if (!strstr(filename, "wrapper"))
    return 真dlopen(filename, flags);

  qh_bridge_log("[桥] 即将加载 %s，临时上钩", filename);
  pthread_mutex_lock(&g_锁);
  int ok = 上钩();
  pthread_mutex_unlock(&g_锁);

  void *h = 真dlopen(filename, flags);

  if (ok == 0) {
    pthread_mutex_lock(&g_锁);
    下钩();
    g_待注册模块 = NULL;
    pthread_mutex_unlock(&g_锁);
    qh_bridge_log("[桥] 已还原补丁（dlopen 返回 %p）", h);
  }
  return h;
}

/* ---------------- 启动 ---------------- */

int qh_bridge_start(char *err, size_t 容量) {
  if (g_启用) return 0;
  g_主进程 = (int)getpid();
  g_启用 = 1;
  qh_bridge_log("[桥] 已启用（主进程 %d），等 wrapper.node 加载", g_主进程);
  (void)err;
  (void)容量;
  return 0;
}

int qh_bridge_ran(void) { return g_桥已跑; }
unsigned long qh_napi_calls(void) { return (unsigned long)g_已接管; }
