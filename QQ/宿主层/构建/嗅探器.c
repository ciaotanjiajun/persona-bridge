/*
 * 嗅探器.c —— 独立版「进程内 HTTP 出站嗅探」，用注入器 dlopen 进去就能用
 *
 * 为什么单独一份：载荷里那份必须跟 QQ 主进程共存，钩 libc 的 write 太热，
 * 2026-11-21 把 QQ 主进程拖死两次。这份是**单独注入到 QQ 的 network service
 * 子进程**（--type=utility --utility-sub-type=network.mojom.NetworkService）里跑的，
 * 崩了顶多网络进程重启，主进程一点事没有。
 *
 * 做法：把 send / sendto / sendmsg / write / writev 的入口改成跳同签名的 C 替身，
 * 替身里先看一眼值不值得落盘，再转调 __libc_send 这类内部别名（不动跳板，
 * 绕开 RIP 相对指令那堆坑）。构造函数里自动下钩，不需要额外调用。
 *
 * 只看值得看的：HTTP 请求行 / /ftn_handler / bmd5= / qun.qq.com / qzone / ptlogin2 /
 * x-checkkey / highway 帧头 '(' / TLS 记录。同一个 fd 命中后 2.5 秒内的后续写入
 * 一起落盘（帧体跟在 HTTP 头后面）。同一个 fd + 同样开头 32 字节 3 秒内只落一次。
 *
 * 落盘：$SNIFF_DIR（默认 /tmp/qqsniff）/ <毫秒>-<序号>.bin；另写一个 已挂.txt 标记装好了。
 * 构建：cc -O2 -fPIC -shared -o 产物/嗅探器.so 构建/嗅探器.c -ldl
 * 用法：产物/注入器 <network-service pid> 产物/嗅探器.so
 *       （想摘掉：产物/注入器 --卸载 <pid> 产物/嗅探器.so —— 导出符号 嗅探停）
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/uio.h>
#include <unistd.h>

#define 单条上限 (512u * 1024)
#define 最多条数 120
#define 前缀长 256
#define 前缀槽 8
#define 钩长 14

typedef ssize_t (*send_fn)(int, const void *, size_t, int);
typedef ssize_t (*sendto_fn)(int, const void *, size_t, int, const struct sockaddr *, socklen_t);
typedef ssize_t (*sendmsg_fn)(int, const struct msghdr *, int);
typedef ssize_t (*write_fn)(int, const void *, size_t);
typedef ssize_t (*writev_fn)(int, const struct iovec *, int);

static send_fn 真send;
static sendto_fn 真sendto;
static sendmsg_fn 真sendmsg;
static write_fn 真write;
static writev_fn 真writev;

static unsigned g_序号 = 0;
static __thread int t_忙 = 0;
static __thread int t_fd[前缀槽];
static __thread size_t t_长[前缀槽];
static __thread char t_前[前缀槽][前缀长];
static __thread long t_盯[前缀槽];
static __thread struct { int fd; unsigned 印; long 时; } t_近[8];

static const char *词表[] = {
    "/ftn_handler", "bmd5=", "qun.qq.com", "qzone.qq.com", "ptlogin2",
    "x-checkkey", "h5.qzone", NULL
};

static void 裸写(int fd, const void *buf, size_t n) {
    const char *p = (const char *)buf;
    while (n > 0) {
        ssize_t w = syscall(SYS_write, fd, p, n);
        if (w <= 0) {
            if (w < 0 && errno == EINTR) continue;
            return;
        }
        p += w;
        n -= (size_t)w;
    }
}

static long 毫秒(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (long)tv.tv_sec * 1000 + tv.tv_usec / 1000;
}

static const char *取目录(void) {
    static char 目录[256];
    const char *d = getenv("SNIFF_DIR");
    snprintf(目录, sizeof 目录, "%s", (d && *d) ? d : "/tmp/qqsniff");
    mkdir(目录, 0700);
    return 目录;
}

static unsigned 印记(const void *buf, size_t n) {
    const unsigned char *p = (const unsigned char *)buf;
    unsigned h = 2166136261u;
    size_t 探 = n < 32 ? n : 32;
    for (size_t i = 0; i < 探; i++) { h ^= p[i]; h *= 16777619u; }
    return h;
}

static int 重复(int fd, unsigned 印) {
    long 现 = 毫秒();
    int 空 = 0;
    for (int i = 0; i < 8; i++) {
        if (t_近[i].fd == fd && t_近[i].印 == 印 && 现 - t_近[i].时 < 3000) return 1;
        if (!t_近[i].时 || 现 - t_近[i].时 > 3000) 空 = i;
    }
    t_近[空].fd = fd; t_近[空].印 = 印; t_近[空].时 = 现;
    return 0;
}

static int 槽(int fd, int 建) {
    int 空 = -1, 老 = 0;
    for (int i = 0; i < 前缀槽; i++) {
        if (t_fd[i] == fd) return i;
        if (t_fd[i] < 0 && 空 < 0) 空 = i;
        if (t_fd[i] >= 0 && t_长[i] < t_长[老]) 老 = i;
    }
    if (!建) return -1;
    int 用 = 空 >= 0 ? 空 : 老;
    t_fd[用] = fd; t_长[用] = 0; t_盯[用] = 0; t_前[用][0] = 0;
    return 用;
}

static int 是插座(int fd) {
    int 型 = 0;
    socklen_t 长 = sizeof 型;
    return getsockopt(fd, SOL_SOCKET, SO_TYPE, &型, &长) == 0;
}

static const char *命中(const char *p, size_t n) {
    size_t 探 = n < 256 ? n : 256;
    if (探 >= 4) {
        static const char *法[] = {"POST", "GET ", "PUT ", "HEAD", NULL};
        for (int i = 0; 法[i]; i++)
            if (memcmp(p, 法[i], 4) == 0) return "HTTP请求行";
    }
    if (探 >= 3 && (unsigned char)p[0] == 0x16 && (unsigned char)p[1] == 0x03) return "TLS记录";
    if (探 >= 9 && (unsigned char)p[0] == '(') return "highway帧";
    for (int i = 0; 词表[i]; i++) {
        size_t 长 = strlen(词表[i]);
        if (长 > 探) continue;
        for (size_t j = 0; j + 长 <= 探; j++)
            if (memcmp(p + j, 词表[i], 长) == 0) return 词表[i];
    }
    return NULL;
}

static void 落盘(const char *who, int fd, const char *前, size_t 前长,
                 const void *buf, size_t n, const char *命) {
    char 路[512];
    snprintf(路, sizeof 路, "%s/%ld-%04u.bin", 取目录(), 毫秒(), ++g_序号);
    int f = open(路, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (f < 0) return;
    char 摘要[256];
    int 长 = snprintf(摘要, sizeof 摘要, "# %s fd=%d 本次=%zu 前缀=%zu 命中=%s\n",
                      who, fd, n, 前长, 命);
    裸写(f, 摘要, (size_t)长);
    if (前长) 裸写(f, 前, 前长);
    裸写(f, buf, n);
    close(f);
}

static void 看(const char *who, int fd, const void *buf, size_t n) {
    if (t_忙 || !buf || n < 4 || n > 单条上限 || g_序号 >= 最多条数) return;
    unsigned char c0 = ((const unsigned char *)buf)[0];
    if (!(c0 == 'P' || c0 == 'G' || c0 == 'H' || c0 == '(' || c0 == 0x16)) return;

    int 位 = 槽(fd, 1);
    if (位 < 0) return;
    size_t 前长 = t_长[位];
    char 合[前缀长 + 256];
    size_t 合长 = 前长 < 前缀长 ? 前长 : 前缀长;
    if (合长) memcpy(合, t_前[位], 合长);
    size_t 加 = n < 256 ? n : 256;
    if (合长 + 加 > sizeof 合) 加 = sizeof 合 - 合长;
    memcpy(合 + 合长, buf, 加);
    const char *命 = 命中(合, 合长 + 加);

    {
        size_t 留 = n < 前缀长 ? n : 前缀长;
        const char *b = (const char *)buf + (n - 留);
        if (前长 + 留 > 前缀长) {
            size_t 丢 = 前长 + 留 - 前缀长;
            memmove(t_前[位], t_前[位] + 丢, 前长 - 丢);
            前长 -= 丢;
        }
        memcpy(t_前[位] + 前长, b, 留);
        前长 += 留;
        t_长[位] = 前长;
    }

    if (命) {
        if (!是插座(fd)) return;
        if (重复(fd, 印记(buf, n))) return;
        t_盯[位] = 毫秒();
    } else {
        long 现 = 毫秒();
        if (!t_盯[位] || 现 - t_盯[位] > 2500) return;
        命 = "延续";
    }
    t_忙 = 1;
    落盘(who, fd, 合, 合长, buf, n, 命);
    t_忙 = 0;
}

/* ---------------- 同签名替身 ---------------- */

static ssize_t 嗅_send(int fd, const void *buf, size_t n, int flags) {
    看("send", fd, buf, n);
    return 真send ? 真send(fd, buf, n, flags)
                  : (ssize_t)syscall(SYS_sendto, fd, buf, n, (unsigned)flags, NULL, 0);
}

static ssize_t 嗅_sendto(int fd, const void *buf, size_t n, int flags,
                         const struct sockaddr *addr, socklen_t 长) {
    看("sendto", fd, buf, n);
    return 真sendto ? 真sendto(fd, buf, n, flags, addr, 长) : -1;
}

static ssize_t 嗅_sendmsg(int fd, const struct msghdr *msg, int flags) {
    if (msg && msg->msg_iov && msg->msg_iovlen > 0) {
        char 合[1024];
        size_t 合长 = 0;
        for (size_t i = 0; i < msg->msg_iovlen && 合长 < sizeof 合; i++) {
            size_t 取 = msg->msg_iov[i].iov_len;
            if (合长 + 取 > sizeof 合) 取 = sizeof 合 - 合长;
            memcpy(合 + 合长, msg->msg_iov[i].iov_base, 取);
            合长 += 取;
        }
        if (合长) 看("sendmsg", fd, 合, 合长);
    }
    return 真sendmsg ? 真sendmsg(fd, msg, flags) : -1;
}

static ssize_t 嗅_write(int fd, const void *buf, size_t n) {
    看("write", fd, buf, n);
    return 真write ? 真write(fd, buf, n) : (ssize_t)syscall(SYS_write, fd, buf, n);
}

static ssize_t 嗅_writev(int fd, const struct iovec *iov, int cnt) {
    if (iov && cnt > 0) {
        char 合[1024];
        size_t 合长 = 0;
        for (int i = 0; i < cnt && 合长 < sizeof 合; i++) {
            size_t 取 = iov[i].iov_len;
            if (合长 + 取 > sizeof 合) 取 = sizeof 合 - 合长;
            memcpy(合 + 合长, iov[i].iov_base, 取);
            合长 += 取;
        }
        if (合长) 看("writev", fd, 合, 合长);
    }
    return 真writev ? 真writev(fd, iov, cnt) : -1;
}

/* ---------------- 下钩 ---------------- */

typedef struct { uint64_t 目标; size_t 序言长; uint64_t 跳板; } 钩条;
static 钩条 g_钩[8];
static int g_钩数 = 0;

static int 改权限(uint64_t 地址, size_t 长, int 可写) {
    long 页 = sysconf(_SC_PAGESIZE);
    uint64_t 起 = 地址 & ~((uint64_t)页 - 1);
    uint64_t 尾 = (地址 + 长 + (uint64_t)页 - 1) & ~((uint64_t)页 - 1);
    return mprotect((void *)(uintptr_t)起, (size_t)(尾 - 起),
                    PROT_READ | PROT_EXEC | (可写 ? PROT_WRITE : 0));
}

static int 钩一个(const char *名, void *替身) {
    void *目标 = dlsym(RTLD_DEFAULT, 名);
    if (!目标) return -1;
    long 页 = sysconf(_SC_PAGESIZE);
    uint8_t *跳板 = mmap(NULL, (size_t)页, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (跳板 == MAP_FAILED) return -2;
    memcpy(跳板, 目标, 钩长);
    跳板[钩长 + 0] = 0xFF; 跳板[钩长 + 1] = 0x25;
    跳板[钩长 + 2] = 0; 跳板[钩长 + 3] = 0; 跳板[钩长 + 4] = 0; 跳板[钩长 + 5] = 0;
    uint64_t 回 = (uint64_t)(uintptr_t)目标 + 钩长;
    memcpy(跳板 + 钩长 + 6, &回, 8);
    mprotect(跳板, (size_t)页, PROT_READ | PROT_EXEC);

    if (改权限((uint64_t)(uintptr_t)目标, 钩长, 1) != 0) return -3;
    uint8_t 桩[钩长];
    桩[0] = 0xFF; 桩[1] = 0x25; 桩[2] = 0; 桩[3] = 0; 桩[4] = 0; 桩[5] = 0;
    uint64_t 址 = (uint64_t)(uintptr_t)替身;
    memcpy(桩 + 6, &址, 8);
    memcpy(目标, 桩, 钩长);
    __builtin___clear_cache((char *)目标, (char *)目标 + 钩长);
    改权限((uint64_t)(uintptr_t)目标, 钩长, 0);

    if (g_钩数 < 8) {
        g_钩[g_钩数].目标 = (uint64_t)(uintptr_t)目标;
        g_钩[g_钩数].序言长 = 钩长;
        g_钩[g_钩数].跳板 = (uint64_t)(uintptr_t)跳板;
        g_钩数++;
    }
    return 0;
}

__attribute__((visibility("default"))) int 嗅探起(void) {
    真send = (send_fn)dlsym(RTLD_DEFAULT, "__libc_send");
    真sendto = (sendto_fn)dlsym(RTLD_DEFAULT, "__libc_sendto");
    真sendmsg = (sendmsg_fn)dlsym(RTLD_DEFAULT, "__libc_sendmsg");
    真write = (write_fn)dlsym(RTLD_DEFAULT, "__libc_write");
    真writev = (writev_fn)dlsym(RTLD_DEFAULT, "__libc_writev");
    int 好 = 0;
    好 += (钩一个("send", (void *)嗅_send) == 0);
    好 += (钩一个("sendto", (void *)嗅_sendto) == 0);
    好 += (钩一个("sendmsg", (void *)嗅_sendmsg) == 0);
    /* 主进程里钩 write 太热（2026-11-21 把 QQ 拖死两次）。要往主进程注入时，
       先 touch /tmp/qqsniff/只socket，只钩 send/sendmsg/sendto 这三个插座专用的。 */
    char 标[320];
    snprintf(标, sizeof 标, "%s/只socket", 取目录());
    if (access(标, F_OK) == 0) {
        好 += 100;   /* 标记一下：只socket 模式 */
    } else {
        好 += (钩一个("write", (void *)嗅_write) == 0);
        好 += (钩一个("writev", (void *)嗅_writev) == 0);
    }
    char 路[320];
    snprintf(路, sizeof 路, "%s/已挂.txt", 取目录());
    int f = open(路, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (f >= 0) {
        char 行[160];
        int 长 = snprintf(行, sizeof 行, "pid=%d 挂了 %d 个 · 目录 %s\n",
                          (int)getpid(), 好, 取目录());
        裸写(f, 行, (size_t)长);
        close(f);
    }
    return 好;
}

__attribute__((visibility("default"))) int 嗅探停(void) {
    int 复原 = 0;
    for (int i = 0; i < g_钩数; i++) {
        if (改权限(g_钩[i].目标, g_钩[i].序言长, 1) == 0) {
            memcpy((void *)(uintptr_t)g_钩[i].目标, (void *)(uintptr_t)g_钩[i].跳板,
                   g_钩[i].序言长);
            改权限(g_钩[i].目标, g_钩[i].序言长, 0);
            复原++;
        }
    }
    g_钩数 = 0;
    return 复原;
}

__attribute__((constructor)) static void 初始化(void) {
    嗅探起();
}
