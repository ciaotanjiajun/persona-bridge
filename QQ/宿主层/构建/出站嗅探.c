/*
 * 出站嗅探.c —— LD_PRELOAD 版的「HTTP 出站抓包」
 *
 * 为什么不用载荷里那套内联钩子：libc 的 send/write 开头基本都带 RIP 相对指令，
 * 搬到跳板里位移就错了，改起来容易把 QQ 打崩。LD_PRELOAD 直接换符号，
 * 一分钱风险都没有 —— 只在**启动 QQ 时**带上它就行（改天要用自己重启一次 QQ）。
 *
 * 只抓「值得看的」那一小撮：
 *   /ftn_handler            群文件上传（FTN 二进制头就在这条请求里）
 *   qun.qq.com / qzone      群公告、空间说说要的网页凭据
 *   ptlogin2                ptlogin 跳转
 *   x-checkkey              FTN 上传的校验头
 *   以十六进制 16 03 开头的    TLS 记录 —— 用来判断「到底是不是加密走的」
 *   以 POST/GET/PUT/HEAD 开头的  任何 HTTP 请求行
 *
 * 2026-11-21 第一版漏抓：QQ 自己传了一次群文件（17:58 那条 hiddify-tun-fix.sh），
 * 落盘目录一条都没有。原因八成是**请求头被拆成好几次小写**（第一版要求单次写入
 * ≥16 字节且自带关键词）。现在每个 fd 记一段滚动前缀，检测时把「前缀+本次写入」
 * 拼起来看，拆得再碎也能认出来。
 *
 * 落盘：$SNIFF_DIR（默认 /tmp/qqsniff）/ <毫秒>-<序号>.bin
 *      第一行摘要（函数 / fd / 对端 / 本次字节 / 前缀字节 / 命中词）
 *      第二行起：先前缀、再本次写入的原始字节
 * 上限：单条 4MB、总共 600 条。
 *
 * 构建：cc -O2 -fPIC -shared -o 产物/出站嗅探.so 构建/出站嗅探.c -ldl
 * 用法：LD_PRELOAD=/…/产物/出站嗅探.so /usr/bin/qq
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/types.h>
#include <sys/uio.h>
#include <unistd.h>

#define 单条上限 (4u * 1024 * 1024)
#define 最多条数 600
#define 前缀长 512
#define 前缀槽 64

static const char *关键词[] = {
    "/ftn_handler", "bmd5=", "qun.qq.com", "qzone.qq.com", "ptlogin2",
    "x-checkkey", "h5.qzone", NULL
};

static __thread int 正在抓 = 0;
static unsigned 序号 = 0;
static char 目录[256] = {0};

/* 每个 fd 一段滚动前缀（只跟当前线程有关，够用了） */
static __thread int 前缀fd[前缀槽];
static __thread size_t 前缀长_[前缀槽];
static __thread char 前缀[前缀槽][前缀长];
static __thread long 盯时[前缀槽];      /* 命中过的 fd 在 2.5 秒内的后续写入也落盘 */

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
static int 装过了 = 0;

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

static long 现在毫秒(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (long)tv.tv_sec * 1000 + tv.tv_usec / 1000;
}

static void 装好(void) {
    if (装过了) return;
    装过了 = 1;
    真send = (send_fn)dlsym(RTLD_NEXT, "send");
    真sendto = (sendto_fn)dlsym(RTLD_NEXT, "sendto");
    真sendmsg = (sendmsg_fn)dlsym(RTLD_NEXT, "sendmsg");
    真write = (write_fn)dlsym(RTLD_NEXT, "write");
    真writev = (writev_fn)dlsym(RTLD_NEXT, "writev");
    for (int i = 0; i < 前缀槽; i++) { 前缀fd[i] = -1; 盯时[i] = 0; }
}

static char *取前缀(int fd) {
    int 空 = -1, 老 = 0;
    for (int i = 0; i < 前缀槽; i++) {
        if (前缀fd[i] == fd) return 前缀[i];
        if (前缀fd[i] < 0 && 空 < 0) 空 = i;
        if (前缀fd[i] >= 0 && 前缀长_[i] < 前缀长_[老]) 老 = i;
    }
    int 用 = 空 >= 0 ? 空 : 老;
    前缀fd[用] = fd;
    前缀长_[用] = 0;
    前缀[用][0] = 0;
    return 前缀[用];
}

static size_t 取前缀长(int fd) {
    for (int i = 0; i < 前缀槽; i++)
        if (前缀fd[i] == fd) return 前缀长_[i];
    return 0;
}

static void 存前缀(int fd, const void *buf, size_t n) {
    char *p = 取前缀(fd);
    size_t 已有 = 取前缀长(fd);
    size_t 留 = n < 前缀长 ? n : 前缀长;
    const char *b = (const char *)buf + (n - 留);
    if (已有 + 留 > 前缀长) {
        size_t 丢 = 已有 + 留 - 前缀长;
        memmove(p, p + 丢, 已有 - 丢);
        已有 -= 丢;
    }
    memcpy(p + 已有, b, 留);
    已有 += 留;
    for (int i = 0; i < 前缀槽; i++)
        if (前缀fd[i] == fd) 前缀长_[i] = 已有;
}

/* 帧头 '('/0x28 也是要抓的：highway 的二进制头里没有可读关键词 */
static int 槽位(int fd) {
    for (int i = 0; i < 前缀槽; i++)
        if (前缀fd[i] == fd) return i;
    return -1;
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
    if (探 >= 9 && (unsigned char)p[0] == 0x28)
        return "highway帧";
    for (int i = 0; 关键词[i]; i++) {
        size_t 长 = strlen(关键词[i]);
        if (长 > 探) continue;
        for (size_t j = 0; j + 长 <= 探; j++)
            if (memcmp(p + j, 关键词[i], 长) == 0) return 关键词[i];
    }
    return NULL;
}

static void 对端(int fd, char *出, size_t 容量) {
    struct sockaddr_storage ss;
    socklen_t 长 = sizeof ss;
    出[0] = 0;
    if (getpeername(fd, (struct sockaddr *)&ss, &长) != 0) return;
    if (ss.ss_family == AF_INET) {
        struct sockaddr_in *in = (struct sockaddr_in *)&ss;
        char ip[32];
        inet_ntop(AF_INET, &in->sin_addr, ip, sizeof ip);
        snprintf(出, 容量, "%s:%d", ip, ntohs(in->sin_port));
    } else if (ss.ss_family == AF_INET6) {
        struct sockaddr_in6 *in6 = (struct sockaddr_in6 *)&ss;
        char ip[64];
        inet_ntop(AF_INET6, &in6->sin6_addr, ip, sizeof ip);
        snprintf(出, 容量, "[%s]:%d", ip, ntohs(in6->sin6_port));
    }
}

static void 抓(const char *who, int fd, const void *buf, size_t n) {
    if (正在抓 || !buf || n == 0 || n > 单条上限) return;
    size_t 前缀量 = 取前缀长(fd);
    char 合[前缀长 + 256];
    size_t 合长 = 0;
    if (前缀量) {
        char *p = 取前缀(fd);
        合长 = 前缀量 < 前缀长 ? 前缀量 : 前缀长;
        memcpy(合, p, 合长);
    }
    size_t 加 = n < 256 ? n : 256;
    if (合长 + 加 > sizeof 合) 加 = sizeof 合 - 合长;
    memcpy(合 + 合长, buf, 加);
    const char *命 = 命中(合, 合长 + 加);
    存前缀(fd, buf, n);                 /* 无论命中与否都更新前缀 */
    if (!命) {
        /* 同一个 fd 刚命中过 → 后面的（二进制/数据块）也一起落盘，
           不然只拿到 HTTP 头、拿不到 highway 帧本体 */
        int 槽 = 槽位(fd);
        long 现在 = 现在毫秒();
        if (槽 >= 0 && 盯时[槽] && 现在 - 盯时[槽] < 2500) 命 = "延续";
        else return;
    } else {
        int 槽 = 槽位(fd);
        if (槽 >= 0) 盯时[槽] = 现在毫秒();
    }
    if (序号 >= 最多条数) return;

    正在抓 = 1;
    if (!目录[0]) {
        const char *d = getenv("SNIFF_DIR");
        snprintf(目录, sizeof 目录, "%s", (d && *d) ? d : "/tmp/qqsniff");
        mkdir(目录, 0700);
    }
    char 远[128];
    对端(fd, 远, sizeof 远);
    unsigned 本 = ++序号;
    char 路[512];
    snprintf(路, sizeof 路, "%s/%ld-%04u.bin", 目录, 现在毫秒(), 本);
    int f = open(路, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (f >= 0) {
        char 摘要[320];
        int 长 = snprintf(摘要, sizeof 摘要, "# %s fd=%d 对端=%s 本次=%zu 前缀=%zu 命中=%s\n",
                          who, fd, 远[0] ? 远 : "?", n, 前缀量, 命);
        裸写(f, 摘要, (size_t)长);
        if (合长) 裸写(f, 合, 合长);
        裸写(f, buf, n);
        close(f);
    }
    正在抓 = 0;
}

__attribute__((constructor)) static void 初始化(void) {
    装好();
    if (getenv("SNIFF_OFF")) return;
    裸写(2, "[出站嗅探] 已挂上 · 落盘目录见 $SNIFF_DIR（默认 /tmp/qqsniff）\n", 72);
}

ssize_t write(int fd, const void *buf, size_t n) {
    装好();
    if (真write) 抓("write", fd, buf, n);
    return 真write ? 真write(fd, buf, n) : syscall(SYS_write, fd, buf, n);
}

ssize_t writev(int fd, const struct iovec *iov, int cnt) {
    装好();
    if (真writev && iov && cnt > 0) {
        char 合[1024];
        size_t 合长 = 0;
        for (int i = 0; i < cnt && 合长 < sizeof 合; i++) {
            size_t 取 = iov[i].iov_len;
            if (合长 + 取 > sizeof 合) 取 = sizeof 合 - 合长;
            memcpy(合 + 合长, iov[i].iov_base, 取);
            合长 += 取;
        }
        if (合长) 抓("writev", fd, 合, 合长);
    }
    return 真writev ? 真writev(fd, iov, cnt) : -1;
}

ssize_t send(int fd, const void *buf, size_t n, int flags) {
    装好();
    抓("send", fd, buf, n);
    return 真send ? 真send(fd, buf, n, flags) : -1;
}

ssize_t sendto(int fd, const void *buf, size_t n, int flags,
               const struct sockaddr *addr, socklen_t 长) {
    装好();
    抓("sendto", fd, buf, n);
    return 真sendto ? 真sendto(fd, buf, n, flags, addr, 长) : -1;
}

ssize_t sendmsg(int fd, const struct msghdr *msg, int flags) {
    装好();
    if (msg && msg->msg_iov && msg->msg_iovlen > 0) {
        char 合[1024];
        size_t 合长 = 0;
        for (size_t i = 0; i < msg->msg_iovlen && 合长 < sizeof 合; i++) {
            size_t 取 = msg->msg_iov[i].iov_len;
            if (合长 + 取 > sizeof 合) 取 = sizeof 合 - 合长;
            memcpy(合 + 合长, msg->msg_iov[i].iov_base, 取);
            合长 += 取;
        }
        if (合长) 抓("sendmsg", fd, 合, 合长);
    }
    return 真sendmsg ? 真sendmsg(fd, msg, flags) : -1;
}
