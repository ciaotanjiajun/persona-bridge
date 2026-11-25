/*
 * 注入器.c —— 往**已经跑起来的进程**里挂 .so（Linux / x86_64）
 *
 * 为什么要自己写：载荷平时靠 LD_PRELOAD 在启动时挂上，这招对"已经开着的 QQ"没用。
 * 参照物能接管已开的 QQ，是因为它自带 injector（Windows 远程 LoadLibraryW、
 * Linux 走 ptrace+dlopen）。我们不想依赖它、更不想被它的升级节奏带着走，
 * 所以自己留一份 —— 只有两百行，读得完、改得动。
 *
 * 原理（标准做法，没有黑魔法）：
 *   1. PTRACE_ATTACH 抓住目标，存下全部寄存器
 *   2. 读 /proc/<pid>/maps 拿到目标的 libc 加载基址；我们自己的 libc 基址也读得到，于是
 *          remote_dlopen = remote_libc_base + (our_dlopen - our_libc_base)
 *      （同一个 libc 文件，符号偏移一致，这个换算是成立的）
 *   3. 把 .so 路径写到目标栈上 rsp 下面一段没用到的空间
 *   4. 造一个假返回地址 0，rip 指向 dlopen，rdi=路径，rsi=RTLD_NOW
 *   5. 放它跑。dlopen 返回时跳 0 → SIGSEGV，我们把这个信号收下
 *   6. 读 rax（dlopen 返回值），恢复寄存器，PTRACE_DETACH
 *
 * 用法：
 *   注入器 <pid> <绝对路径.so>     挂到指定进程
 *   注入器 auto <绝对路径.so>      自己找 QQ 主进程（comm=qq、cmdline 里没有 --type=）
 *   注入器 --检查 <pid>            只报能不能注入，不真挂
 *
 * 说明：
 *   · 目标被打断的那条指令不会被重复执行（我们恢复的是原寄存器，rip 也回原位），
 *     但栈红区里那几十字节会被我们覆盖 —— 这是这类注入的通病，实际上没影响。
 *   · 注入成功后 .so 的构造函数立刻跑；挂错进程时载荷自己会判出来并且什么都不做。
 */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ptrace.h>
#include <sys/types.h>
#include <sys/user.h>
#include <sys/wait.h>
#include <unistd.h>

#define 借用栈 0x800          /* 在目标栈上借用这么多字节放 .so 路径 */

/* ---------------- 小工具 ---------------- */

static unsigned long 取模块基址(pid_t pid, const char *关键字) {
  char 路[64];
  snprintf(路, sizeof(路), "/proc/%d/maps", (int)pid);
  FILE *f = fopen(路, "r");
  if (!f) return 0;
  char 行[2048];
  unsigned long 基 = 0;
  while (fgets(行, sizeof(行), f)) {
    if (!strstr(行, 关键字)) continue;
    unsigned long 起 = 0, 止 = 0, 偏移 = 0;
    char 权限[8] = {0};
    if (sscanf(行, "%lx-%lx %7s %lx", &起, &止, 权限, &偏移) != 4) continue;
    if (!起) continue;
    unsigned long 这基 = 起 - 偏移;
    if (!基 || 这基 < 基) 基 = 这基;      /* 同一库可能有多段，取最小的那个 */
  }
  fclose(f);
  return 基;
}

/* 按 .so 的路径找基址。
 *
 * 为什么不能只用"qqhook"关键字：一个进程里可能同时映射着好几份（半卸载放不掉的那些
 * 加上现役这一份），各自的符号偏移还不一样。取错那一份，"卸载/启动"就打在别的镜像上，
 * 现役这份纹丝不动（实测过）。所以认路径，不认关键字。 */
static unsigned long 取基址按路径(pid_t pid, const char *路径) {
  if (!路径 || !*路径) return 0;
  char 路[64];
  snprintf(路, sizeof(路), "/proc/%d/maps", (int)pid);
  FILE *f = fopen(路, "r");
  if (!f) return 0;
  char 行[2048];
  unsigned long 基 = 0;
  while (fgets(行, sizeof(行), f)) {
    unsigned long 起 = 0, 止 = 0, 偏移 = 0;
    char 权限[8] = {0};
    if (sscanf(行, "%lx-%lx %7s %lx", &起, &止, 权限, &偏移) != 4) continue;
    char *p = strchr(行, '/');
    if (!p) continue;
    size_t n = strlen(p);
    while (n && (p[n - 1] == '\n' || p[n - 1] == ' ')) p[--n] = 0;
    const char *尾 = " (deleted)";
    size_t 尾长 = strlen(尾);
    if (n > 尾长 && strcmp(p + n - 尾长, 尾) == 0) { n -= 尾长; p[n] = 0; }
    if (strcmp(p, 路径) != 0) continue;
    unsigned long 这基 = 起 - 偏移;
    if (!基 || 这基 < 基) 基 = 这基;
  }
  fclose(f);
  return 基;
}

static int 是qq主进程(pid_t pid) {
  char 路[64], 缓冲[4096];
  snprintf(路, sizeof(路), "/proc/%d/comm", (int)pid);
  FILE *f = fopen(路, "r");
  if (!f) return 0;
  int ok = 0;
  if (fgets(缓冲, sizeof(缓冲), f)) {
    缓冲[strcspn(缓冲, "\n")] = 0;
    ok = (strcmp(缓冲, "qq") == 0);
  }
  fclose(f);
  if (!ok) return 0;
  snprintf(路, sizeof(路), "/proc/%d/cmdline", (int)pid);
  f = fopen(路, "r");
  if (!f) return 0;
  size_t n = fread(缓冲, 1, sizeof(缓冲) - 1, f);
  fclose(f);
  缓冲[n] = 0;
  for (size_t i = 0; i < n; i++)
    if (缓冲[i] == 0) 缓冲[i] = ' ';
  return strstr(缓冲, "--type=") == NULL;
}

static pid_t 找qq主进程(void) {
  DIR *d = opendir("/proc");
  if (!d) return -1;
  struct dirent *e;
  pid_t 命中 = -1;
  while ((e = readdir(d))) {
    if (e->d_name[0] < '0' || e->d_name[0] > '9') continue;
    pid_t pid = (pid_t)atoi(e->d_name);
    if (pid == getpid()) continue;
    if (是qq主进程(pid)) {
      if (命中 > 0) {
        fprintf(stderr, "[注入] 有多个 QQ 主进程（%d / %d），请显式给 pid\n", (int)命中, (int)pid);
        closedir(d);
        return -1;
      }
      命中 = pid;
    }
  }
  closedir(d);
  return 命中;
}

/* 在目标进程里找一块能安全放字符串的栈空间。
 *
 * 为什么不能就放 rsp-0x800：那片是**将来要用的**栈空间，dlopen 自己的调用帧
 * 往下一长就把字符串盖掉了 —— 实测会崩在 dlopen 内部（rax=0，rip 落在 libc 里）。
 * 所以要么放得足够远（3 万字节以下），要么就认输。
 * 这里顺带确认那块内存真的是映射着的（栈默认 8MB，正常够）。 */
static unsigned long 找放字符串的地址(pid_t pid, unsigned long rsp, size_t 需要) {
  char 路[64];
  snprintf(路, sizeof(路), "/proc/%d/maps", (int)pid);
  FILE *f = fopen(路, "r");
  if (!f) return 0;
  char 行[2048];
  unsigned long 区起 = 0, 区止 = 0;
  while (fgets(行, sizeof(行), f)) {
    unsigned long 起 = 0, 止 = 0;
    char 权限[8] = {0};
    if (sscanf(行, "%lx-%lx %7s", &起, &止, 权限) != 3) continue;
    if (rsp >= 起 && rsp < 止) { 区起 = 起; 区止 = 止; break; }
  }
  fclose(f);
  if (!区起) return 0;
  const unsigned long 留白 = 0x8000;              /* 往下躲 32KB，dlopen 爬不到 */
  unsigned long 址 = (rsp - 留白) & ~(unsigned long)0xF;
  if (址 <= 区起 + 0x1000) return 0;              /* 躲太狠就顶到栈底了，换个策略 */
  if (址 + 需要 >= rsp) return 0;
  if (!strstr("", "")) {}                         /* no-op，保持 -Wall 安静 */
  return 址;
}

static int 写目标内存(pid_t pid, unsigned long 地址, const void *数据, size_t 长) {
  const unsigned char *p = (const unsigned char *)数据;
  for (size_t i = 0; i < 长; i += sizeof(long)) {
    long 块 = 0;
    memcpy(&块, p + i, 长 - i < sizeof(long) ? 长 - i : sizeof(long));
    if (ptrace(PTRACE_POKEDATA, pid, (void *)(地址 + i), (void *)块) != 0) return -1;
  }
  return 0;
}

/* 载荷暂存 —— 把 .so 复制成「按内容取名」的副本再注入。
 *
 * 为什么非要这样：dlopen 对**同一个路径**的第二次加载直接返回旧句柄，
 * 构造函数不会重跑。改了 .so 再注入同一个文件名，新代码根本没进内存，
 * 表现出来是"注入说成功了、行为还是旧的"（实测踩过，当时靠手工改文件名绕）。
 * 按内容哈希命名：内容变了名字跟着变，内容没变就复用同一个文件，不堆垃圾。
 * 这招是照 SnowNative / NotRainMeow 的 stagePayload 抄的。
 */
static const char *暂存so(const char *源, char *出, size_t 容量) {
  FILE *f = fopen(源, "rb");
  if (!f) return NULL;
  unsigned long long 哈希 = 1469598103934665603ULL;      /* FNV-1a 64 */
  unsigned char 块[64 * 1024];
  size_t n;
  while ((n = fread(块, 1, sizeof 块, f)) > 0)
    for (size_t i = 0; i < n; i++) { 哈希 ^= 块[i]; 哈希 *= 1099511628211ULL; }
  fclose(f);

  const char *目录 = getenv("XDG_RUNTIME_DIR");
  if (!目录 || !*目录) 目录 = "/tmp";
  snprintf(出, 容量, "%s/qqhook-%016llx.so", 目录, 哈希);
  if (access(出, R_OK) == 0) return 出;                  /* 同一份内容，复用 */

  FILE *入 = fopen(源, "rb");
  FILE *出f = fopen(出, "wb");
  if (!入 || !出f) {
    if (入) fclose(入);
    if (出f) fclose(出f);
    return NULL;
  }
  while ((n = fread(块, 1, sizeof 块, 入)) > 0) fwrite(块, 1, n, 出f);
  fclose(入);
  fclose(出f);
  return 出;
}

/* 在目标进程里调一次函数。
 *
 * 手法：attach → 借一段栈放字符串（可选）→ 伪造返回地址（让它一返回就跳 0，
 * 靠 SIGSEGV 接手）→ 设 rip/rdi/rsi → CONT → 等停 → rax 就是返回值 → 还原寄存器、detach。
 *
 * 两个必须守的规矩（都是实测踩出来的）：
 *  1 栈要 16 字节对齐（进函数时 rsp%16==8），否则 libc 里的 movaps 直接崩；
 *  2 orig_rax 要设成 -1：目标多半正卡在 sleep/epoll_wait 里，不取消这次系统调用，
 *    内核的"系统调用重启"会把我们改的 rip 搅掉（表现为还没进 dlopen 就 SIGILL）。
 *
 * 返回 0 表示调用完成（*结果 是 rax），其它值是错误码。
 */
static int 远程调用(pid_t pid, unsigned long 函数, unsigned long a0, unsigned long a1,
                    const char *字符串, unsigned long *结果) {
  *结果 = 0;
  if (ptrace(PTRACE_ATTACH, pid, 0, 0) != 0) {
    fprintf(stderr, "[注入] attach 失败：%s（看看 ptrace_scope / 是不是别人的进程）\n",
            strerror(errno));
    return 5;
  }
  int 状态 = 0;
  waitpid(pid, &状态, 0);

  struct user_regs_struct 原寄存器, 新寄存器;
  if (ptrace(PTRACE_GETREGS, pid, 0, &原寄存器) != 0) {
    fprintf(stderr, "[注入] 读寄存器失败：%s\n", strerror(errno));
    ptrace(PTRACE_DETACH, pid, 0, 0);
    return 5;
  }
  新寄存器 = 原寄存器;

  if (字符串) {
    unsigned long 路径址 = 找放字符串的地址(pid, 原寄存器.rsp, strlen(字符串) + 16);
    if (!路径址) 路径址 = 原寄存器.rsp - 借用栈;      /* 兜底：还按老办法来 */
    if (写目标内存(pid, 路径址, 字符串, strlen(字符串) + 1) != 0) {
      fprintf(stderr, "[注入] 往目标栈写字符串失败：%s\n", strerror(errno));
      ptrace(PTRACE_DETACH, pid, 0, 0);
      return 6;
    }
    a0 = 路径址;
  }

  unsigned long 返回址 = (原寄存器.rsp - 8) & ~(unsigned long)0xF;
  返回址 |= 8;
  long 零 = 0;
  if (ptrace(PTRACE_POKEDATA, pid, (void *)返回址, (void *)零) != 0) {
    fprintf(stderr, "[注入] 写返回地址失败：%s\n", strerror(errno));
    ptrace(PTRACE_DETACH, pid, 0, 0);
    return 6;
  }

  新寄存器.orig_rax = (unsigned long)-1;
  新寄存器.rip = 函数;
  新寄存器.rdi = a0;
  新寄存器.rsi = a1;
  新寄存器.rsp = 返回址;
  if (ptrace(PTRACE_SETREGS, pid, 0, &新寄存器) != 0) {
    fprintf(stderr, "[注入] 写寄存器失败：%s\n", strerror(errno));
    ptrace(PTRACE_DETACH, pid, 0, 0);
    return 6;
  }

  ptrace(PTRACE_CONT, pid, 0, 0);
  int 收到 = 0;
  for (;;) {
    if (waitpid(pid, &状态, 0) < 0) {
      fprintf(stderr, "[注入] 等目标时出错：%s\n", strerror(errno));
      ptrace(PTRACE_DETACH, pid, 0, 0);
      return 7;
    }
    if (WIFEXITED(状态) || WIFSIGNALED(状态)) {
      fprintf(stderr, "[注入] 目标在这一步退出了（可能它自己崩了）\n");
      return 7;
    }
    if (!WIFSTOPPED(状态)) continue;
    收到 = WSTOPSIG(状态);
    if (收到 == SIGSEGV || 收到 == SIGTRAP || 收到 == SIGILL) break;
    ptrace(PTRACE_CONT, pid, 0, (void *)(long)收到);
  }

  struct user_regs_struct 出;
  if (ptrace(PTRACE_GETREGS, pid, 0, &出) == 0) {
    *结果 = 出.rax;
    if (getenv("INJECTOR_DEBUG"))
      fprintf(stderr, "[调试] 停住时 sig=%d rip=0x%llx rax=0x%llx 原rip=0x%llx 原rsp=0x%llx\n",
              收到, (unsigned long long)出.rip, (unsigned long long)出.rax,
              (unsigned long long)原寄存器.rip, (unsigned long long)原寄存器.rsp);
  }
  ptrace(PTRACE_SETREGS, pid, 0, &原寄存器);
  ptrace(PTRACE_DETACH, pid, 0, 0);
  return 0;
}

/* 载荷的卸载入口：载荷自己把钩子还原、socket 关掉、线程叫停。
 * 它不 dlclose 自己（glibc 不肯 unmap 还挂着 TLS 析构的对象——SnowNative 也是为这个
 * 才改用朴素 pthread），所以"卸载"的实际效果是：钩子没了、通道关了、协议端断了，
 * 镜像还留在进程里。想再挂不必重新 dlopen：远程调 start 那个导出就能复活。 */
static int 调载荷导出(pid_t pid, const char *so路径, const char *符号名, const char *标签) {
  unsigned long 远端基 = 取基址按路径(pid, so路径);
  if (!远端基) {
    远端基 = 取模块基址(pid, "qqhook");
    if (!远端基) {
      fprintf(stderr, "[%s] 这个进程里没找到载荷（maps 里没有 qqhook*）\n", 标签);
      return 9;
    }
    fprintf(stderr, "[%s] ⚠ 进程里没有映射着 %s 的镜像，退而用别的 qqhook 基址 0x%lx\n"
                    "           —— 符号偏移可能对不上，调用未必真的落到你说的那份上\n",
            标签, so路径, 远端基);
  }
  void *本句柄 = dlopen(so路径, RTLD_NOW);
  if (!本句柄) {
    fprintf(stderr, "[%s] 本地打不开 %s：%s\n", 标签, so路径, dlerror());
    return 10;
  }
  void *本地符号 = dlsym(本句柄, 符号名);
  Dl_info 信息;
  if (!本地符号 || !dladdr(本地符号, &信息) || !信息.dli_fbase) {
    fprintf(stderr, "[%s] 取不到导出符号 %s 的偏移\n", 标签, 符号名);
    return 10;
  }
  unsigned long 远端函数 = 远端基 + ((unsigned long)本地符号 - (unsigned long)信息.dli_fbase);

  printf("[%s] pid=%d 载荷基址=0x%lx 入口=0x%lx\n", 标签, (int)pid, 远端基, 远端函数);
  unsigned long 结果 = 0;
  int 码 = 远程调用(pid, 远端函数, 0, 0, NULL, &结果);
  if (码) return 码;
  printf("[%s] 调用完成，返回 %lu\n", 标签, 结果);
  /* dlopen 同一个路径的第二次加载直接返回旧句柄，构造函数不会重跑。
   * 暂存文件是按内容取名的，所以「同一份内容再注入一次」正好会命中这个坑：
   * 打印"成功"、其实什么都没发生（SnowNative 那边也是这个规矩，
   * 它直接报 "already loaded at 0x…" 让人转去 resume）。 */
  if (标签 && strcmp(标签, "注入") == 0 && 结果) {
    if ((unsigned long)结果 == 远端基) {
      printf("[注入] 注意：返回的基址就是原先那份 0x%lx —— 这是命中旧句柄，"
             "构造函数没重跑，服务没重新起来\n"
             "        要复活请用 --启动（热启动），别指望再 dlopen 一次\n",
             远端基);
    }
  }
  return 结果 ? 0 : 11;
}

/* 卸载：钩子还原、socket 关掉、线程叫停。镜像留在进程里，想再挂用 --启动。 */
static int 卸载载荷(pid_t pid, const char *so路径) {
  return 调载荷导出(pid, so路径, "qqhook_stop_dynamic", "卸载");
}

/* 启动：卸载过（或者进程里镜像还在但服务停了）时，直接远程调 start 复活，
 * 不用重新 dlopen —— dlopen 同路径不会重跑构造函数。 */
static int 启动载荷(pid_t pid, const char *so路径) {
  return 调载荷导出(pid, so路径, "qqhook_start_dynamic", "启动");
}

/* 等这个基址真的从 maps 里消失。
 *
 * 为什么非等不可：载荷里那个 dlclose 是 **detach 出去的线程** 跑的 ——
 * 远程调用一返回只代表"已经排上队"，不代表镜像走了。这时候上层要是紧接着再注入，
 * 新镜像会在旧镜像还没退干净的进程里开工，两边抢同一批入口和 socket。
 * SnowNative 的 qq-native 同样收这一步，它的说法是 "waiting for the `…`"。
 */
static int 等基址消失(pid_t pid, const char *路径, unsigned long 基址, int 毫秒) {
  for (int 等 = 0; 等 < 毫秒; 等 += 100) {
    if (取基址按路径(pid, 路径) != 基址) return 1;
    usleep(100 * 1000);
  }
  return 0;
}

/* 全量卸载：连镜像一起放掉（钩子还原、通道关、线程 join、dlclose），
 * 并且**等到镜像真的没了**才回话 —— 结论只有两种，不许含糊。 */
static int 全卸载(pid_t pid, const char *so路径) {
  unsigned long 基 = 取基址按路径(pid, so路径);
  int 码 = 调载荷导出(pid, so路径, "qqhook_unload_dynamic", "全卸载");
  if (码) return 码;
  if (!基) return 0;
  if (等基址消失(pid, so路径, 基, 5000)) {
    printf("[全卸载] 镜像已释放 · base 0x%lx 从 maps 里没了（the module is gone）\n", 基);
  } else {
    printf("[全卸载] 半卸载：钩子已还原、通道已关、槽位已让出，"
           "但 base 0x%lx 还映射着\n"
           "         多半是还有对象被引用/路径被覆盖过，dlclose 放不掉。"
           "要复活走 --启动（热启动）；\n"
           "         想换新载荷就先改内容（暂存名跟着变）再注入\n", 基);
  }
  return 0;
}

/* ---------------- 主流程 ---------------- */

int main(int argc, char **argv) {
  if (argc < 3) {
    fprintf(stderr,
            "用法：\n"
            "  %s <pid> <绝对路径.so>     挂到指定进程\n"
            "  %s auto <绝对路径.so>      自己找 QQ 主进程\n"
            "  %s --检查 <pid>            只报能不能注入\n"
            "  %s --卸载 <pid> <载荷.so>  把已经挂上的载荷摘下来（钩子还原、通道关闭）\n"
            "  %s --启动 <pid> <载荷.so>  让进程里已有的载荷重新跑起来（不用重新 dlopen）\n"
            "  %s --全卸载 <pid> <载荷.so> 连镜像一起放掉（可再注入一份新的）\n",
            argv[0], argv[0], argv[0], argv[0], argv[0], argv[0]);
    return 2;
  }

  int 只检查 = (strcmp(argv[1], "--检查") == 0);
  int 要卸载 = (strcmp(argv[1], "--卸载") == 0);
  int 要启动 = (strcmp(argv[1], "--启动") == 0);
  int 全卸 = (strcmp(argv[1], "--全卸载") == 0);
  if ((要卸载 || 要启动 || 全卸) && argc < 4) {
    fprintf(stderr, "[卸载] 还要给载荷 .so 的绝对路径：%s --卸载 <pid> <载荷.so>\n", argv[0]);
    return 2;
  }

  /* 可选：--运行时 <目录> —— 注入前写一个指针文件，载荷初始化时读它。
     注入到已运行的进程时没有环境变量可用，这是唯一的通道。 */
  const char *运行时 = getenv("QQHOOK_RUNTIME_DIR");
  for (int i = 1; i < argc - 1; i++) {
    if (strcmp(argv[i], "--运行时") == 0) { 运行时 = argv[i + 1]; break; }
  }
  const char *目标参 = argv[(只检查 || 要卸载 || 要启动 || 全卸) ? 2 : 1];
  const char *so路径 = 只检查 ? "" : argv[(要卸载 || 要启动 || 全卸) ? 3 : 2];

  pid_t pid;
  if (strcmp(目标参, "auto") == 0) {
    pid = 找qq主进程();
    if (pid <= 0) {
      fprintf(stderr, "[注入] 没找到唯一的 QQ 主进程\n");
      return 3;
    }
  } else {
    pid = (pid_t)atoi(目标参);
  }
  if (pid <= 0) {
    fprintf(stderr, "[注入] pid 不对：%s\n", 目标参);
    return 2;
  }

  if (!只检查) {
    if (so路径[0] != '/') {
      fprintf(stderr, "[注入] .so 要给绝对路径（目标进程的 cwd 跟我们不一样）\n");
      return 2;
    }
    if (access(so路径, R_OK) != 0) {
      fprintf(stderr, "[注入] 读不到 %s：%s\n", so路径, strerror(errno));
      return 2;
    }
  }

  if (要卸载) return 卸载载荷(pid, so路径);
  if (要启动) return 启动载荷(pid, so路径);
  if (全卸) return 全卸载(pid, so路径);

  /* 按内容暂存：改过 .so 也能直接再注入，不用手工换文件名 */
  static char 暂存[PATH_MAX];
  const char *实际 = 暂存so(so路径, 暂存, sizeof 暂存);
  if (!实际) {
    fprintf(stderr, "[注入] 暂存 .so 失败：%s\n", strerror(errno));
    return 2;
  }
  if (strcmp(实际, so路径) != 0) printf("[注入] 载荷已按内容暂存 → %s\n", 实际);
  so路径 = 实际;

  unsigned long 远端libc = 取模块基址(pid, "libc.so");
  unsigned long 自己libc = 取模块基址(getpid(), "libc.so");
  if (!远端libc || !自己libc) {
    fprintf(stderr, "[注入] 定位 libc 失败（远端 %lx 自己 %lx）\n", 远端libc, 自己libc);
    return 4;
  }
  void *本dlopen = dlsym(RTLD_DEFAULT, "dlopen");
  if (!本dlopen) {
    fprintf(stderr, "[注入] 自己这边找不到 dlopen\n");
    return 4;
  }
  unsigned long 远端dlopen = 远端libc + ((unsigned long)本dlopen - 自己libc);

  printf("[注入] pid=%d 远端 libc=0x%lx  远端 dlopen=0x%lx\n",
         (int)pid, 远端libc, 远端dlopen);
  if (只检查) {
    printf("[注入] 只检查，未动手。要真挂：%s %d %s\n", argv[0], (int)pid, "<绝对路径.so>");
    return 0;
  }
  if (strlen(so路径) + 1 > 借用栈) {
    fprintf(stderr, "[注入] 路径太长\n");
    return 2;
  }

  if (运行时 && *运行时) {
    const char *xdg = getenv("XDG_RUNTIME_DIR");
    char 指针[512];
    if (xdg && *xdg) {
      snprintf(指针, sizeof(指针), "%s/qqhook.runtime", xdg);
      FILE *f = fopen(指针, "w");
      if (f) {
        fprintf(f, "%s\n", 运行时);
        fclose(f);
        printf("[注入] 运行时目录写进 %s → %s\n", 指针, 运行时);
      } else {
        fprintf(stderr, "[注入] 写 %s 失败：%s（载荷会退回 $XDG_RUNTIME_DIR）\n",
                指针, strerror(errno));
      }
    }
  }

  const unsigned long 注入前基 = 取基址按路径(pid, so路径);
  unsigned long 句柄 = 0;
  int 调码 = 远程调用(pid, 远端dlopen, 0, 2, so路径, &句柄);   /* RTLD_NOW */
  if (调码) return 调码;

  if (句柄) {
    printf("[注入] dlopen 返回 0x%lx（%s → pid %d）\n", 句柄, so路径, (int)pid);
    /* 同路径第二次 dlopen 返回的是旧句柄，构造函数不重跑 —— 这一步必须说出来，
     * 否则上层会以为"注入成功"接着去用一条根本没起来的通道。 */
    if (注入前基 && 句柄 == 注入前基) {
      printf("[注入] 注意：这就是注入前已经映射着的 base 0x%lx —— 命中旧句柄，"
             "构造函数没重跑\n"
             "        没起来的话走 --启动（热启动），或者换一份内容不同的载荷\n",
             句柄);
    } else {
      printf("[注入] 新镜像已挂上（注入前 base=0x%lx）\n", 注入前基);
    }
    return 0;
  }
  fprintf(stderr, "[注入] dlopen 返回 0（失败）：加载阶段就被拒了，"
                  "看看 .so 是不是缺依赖、或者架构不对\n");
  return 8;
}
