/*
 * 嗅探.c —— 进程内 HTTP 出站嗅探（给载荷用，不依赖 LD_PRELOAD）
 *
 * 为什么要这一份：LD_PRELOAD 那版（构建/出站嗅探.c）在 QQ 上靠不住 ——
 * QQ 启动后会 **re-exec 一次并按名字把 LD_* 剥掉**，真正跑 wrapper.node 的那个
 * 进程里根本没有嗅探。而载荷是 dlopen 进真进程的，从这里下钩才稳。
 *
 * 做法：把 libc 的 send / sendto / sendmsg / write / writev 入口改成跳我们的
 * **同签名 C 函数**，里面先看一眼是不是值得落盘的请求，再转调 `__libc_send`
 * 这类内部别名。为什么不用跳板：这几个函数开头带 RIP 相对指令，搬进跳板位移就错；
 * 而 __libc_* 别名没被我们动过，直接调用最省事。
 *
 * 只看「值得看的」：
 *   POST/GET/PUT/HEAD 请求行 · /ftn_handler · bmd5= · qun.qq.com / qzone.qq.com
 *   ptlogin2 · x-checkkey · highway 帧头 '(' · TLS 记录 16 03
 * 同一个 fd 命中后 2.5 秒内的后续写入一起落盘（帧体/数据块跟在 HTTP 头后面）。
 *
 * 落盘：$SNIFF_DIR（默认 /tmp/qqsniff）/ <毫秒>-<序号>.bin，
 *       第一行摘要，第二行起是「前缀 + 本次写入」的原始字节。
 */

#include "公共.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/uio.h>
#include <unistd.h>

#define 单条上限 (512u * 1024)
#define 最多条数 60
#define 前缀长 256
#define 前缀槽 8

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

static int g_起过 = 0;
static unsigned g_序号 = 0;
static __thread int t_忙 = 0;
static __thread int t_fd[前缀槽];
static __thread size_t t_长[前缀槽];
static __thread char t_前[前缀槽][前缀长];
static __thread long t_盯[前缀槽];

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

static int 槽(int fd, int 建) {
    int 空 = -1, 老 = 0;
    for (int i = 0; i < 前缀槽; i++) {
        if (t_fd[i] == fd) return i;
        if (t_fd[i] < 0 && 空 < 0) 空 = i;
        if (t_fd[i] >= 0 && t_长[i] < t_长[老]) 老 = i;
    }
    if (!建) return -1;
    int 用 = 空 >= 0 ? 空 : 老;
    t_fd[用] = fd;
    t_长[用] = 0;
    t_盯[用] = 0;
    t_前[用][0] = 0;
    return 用;
}

static const char *命中(const char *p, size_t n) {
    size_t 探 = n < 256 ? n : 256;
    if (探 >= 4) {
        static const char *法[] = {"POST", "GET ", "PUT ", "HEAD", NULL};
        for (int i = 0; 法[i]; i++)
            if (memcmp(p, 法[i], 4) == 0) return "HTTP请求行";
    }
    if (探 >= 3 && (unsigned char)p[0] == 0x16 && (unsigned char)p[1] == 0x03)
        return "TLS记录";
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
    const char *目录 = getenv("SNIFF_DIR");
    static char 目录缓存[256];
    if (目录 && *目录) snprintf(目录缓存, sizeof 目录缓存, "%s", 目录);
    else snprintf(目录缓存, sizeof 目录缓存, "%s/嗅探", qh_runtime_dir());
    mkdir(目录缓存, 0700);
    char 路[512];
    snprintf(路, sizeof 路, "%s/%ld-%04u.bin", 目录缓存, 毫秒(), ++g_序号);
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

/* 去重：同一个 fd + 同样开头 32 字节，3 秒内只落一次
 * （2026-11-21 那次「QQ 卡住」就是某个内部轮询的请求每几毫秒命中一次，
 *   一口气写了 800 个文件，把 QQ 直接拖死） */
static __thread struct { int fd; uint32_t 印; long 时; } t_近[8];

static uint32_t 印记(const void *buf, size_t n) {
    const unsigned char *p = (const unsigned char *)buf;
    uint32_t h = 2166136261u;
    size_t 探 = n < 32 ? n : 32;
    for (size_t i = 0; i < 探; i++) { h ^= p[i]; h *= 16777619u; }
    return h;
}

static int 重复(int fd, uint32_t 印) {
    long 现 = 毫秒();
    int 空 = 0;
    for (int i = 0; i < 8; i++) {
        if (t_近[i].fd == fd && t_近[i].印 == 印 && 现 - t_近[i].时 < 3000) return 1;
        if (!t_近[i].时 || 现 - t_近[i].时 > 3000) 空 = i;
    }
    t_近[空].fd = fd; t_近[空].印 = 印; t_近[空].时 = 现;
    return 0;
}

static int 是插座(int fd) {
    int 型 = 0;
    socklen_t 长 = sizeof 型;
    return getsockopt(fd, SOL_SOCKET, SO_TYPE, &型, &长) == 0;
}

static void 看(const char *who, int fd, const void *buf, size_t n) {
    if (t_忙 || !buf || n < 4 || n > 单条上限 || g_序号 >= 最多条数) return;
    unsigned char c0 = ((const unsigned char *)buf)[0];
    /* 绝大多数写入在这里就被排掉，代价是两次比较 */
    if (!(c0 == 'P' || c0 == 'G' || c0 == 'H' || c0 == '(' || c0 == 0x16 || c0 == 'B'))
        return;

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

    /* 更新滚动前缀 */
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
        if (!是插座(fd)) return;                 /* 写文件不算 */
        if (重复(fd, 印记(buf, n))) return;      /* 轮询式重复请求不落盘 */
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

/* ---- 同签名替身：跳来这里的意思是「有人要发包了」 ---- */

static ssize_t 嗅_send(int fd, const void *buf, size_t n, int flags) {
    看("send", fd, buf, n);
    return 真send ? 真send(fd, buf, n, flags) : (ssize_t)syscall(SYS_sendto, fd, buf, n, flags, NULL, 0);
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

/* 钩一个符号：期望字节直接从活进程里读当前 14 字节，所以永远“符合”。
 * **不动 真身槽** —— 真身是 __libc_* 那个别名，动它就成了自己调自己。 */
static int 钩符号(const char *名, void *替身) {
    void *目标 = dlsym(RTLD_DEFAULT, 名);
    if (!目标) return -1;
    uint8_t 期望[14];
    memcpy(期望, 目标, sizeof 期望);
    char 错[128] = {0};
    uint64_t 跳板 = 0;
    if (qh_hook_generic((uint64_t)(uintptr_t)目标, 期望, sizeof 期望, 替身, &跳板,
                        错, sizeof 错) != 0) {
        qh_logf("[嗅探] 挂 %s 失败：%s", 名, 错);
        return -2;
    }
    return 0;
}

void qh_嗅探起(void) {
    if (g_起过) return;
    g_起过 = 1;
    for (int i = 0; i < 前缀槽; i++) t_fd[i] = -1;
    /* 先拿内部别名当“真身”，再下钩，避免自己调自己 */
    真send = (send_fn)dlsym(RTLD_DEFAULT, "__libc_send");
    真sendto = (sendto_fn)dlsym(RTLD_DEFAULT, "__libc_sendto");
    真sendmsg = (sendmsg_fn)dlsym(RTLD_DEFAULT, "__libc_sendmsg");
    真write = (write_fn)dlsym(RTLD_DEFAULT, "__libc_write");
    真writev = (writev_fn)dlsym(RTLD_DEFAULT, "__libc_writev");
    int 挂了 = 0;
    挂了 += (钩符号("send", (void *)嗅_send) == 0);
    挂了 += (钩符号("sendto", (void *)嗅_sendto) == 0);
    挂了 += (钩符号("sendmsg", (void *)嗅_sendmsg) == 0);
    挂了 += (钩符号("write", (void *)嗅_write) == 0);
    /* writev 不挂：Chromium 里太热，收益小（写 socket 的活 send/sendmsg/write 已覆盖） */
    qh_logf("[嗅探] 已挂 %d 个出站函数 · 落盘目录 %s", 挂了,
            getenv("SNIFF_DIR") ? getenv("SNIFF_DIR") : "运行时的 嗅探/ 目录");
}
