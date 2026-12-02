/*
 * 平台.c —— 平台层的唯一实现文件
 *
 * 上层（管道.c / 入口.c / 内核.c）只调这里的函数，不写 #ifdef。
 * 想移植到别的系统，改这一个文件就够（外加锚点.c 的指令集差异）。
 */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE /* Dl_info / accept4 要它，且必须在任何头文件之前 */
#endif

#include "平台.h"

#include <errno.h>
#include <stdio.h>
#include <string.h>

#if defined(QH_WINDOWS)

/* ============================ Windows ============================ */

const char *qh_平台名(void) { return "win32"; }

/* Windows 一支还没跑过：槽位先空实现（命名管道本身就会挡住第二份，
 * 真上 Windows 时照 Linux 这套用 CreateMutexW 补上）。 */
int qh_槽位占用(void) { return 0; }
void qh_槽位释放(void) { (void)0; }

static void _管道名(const char *地址, char *出, size_t 容量) {
  const char *base = 地址;
  for (const char *p = 地址; p && *p; p++)
    if (*p == '/' || *p == '\\') base = p + 1;
  /* "control.sock" → "qqhook-control" */
  char 名[128];
  snprintf(名, sizeof(名), "%s", base);
  char *dot = strrchr(名, '.');
  if (dot) *dot = '\0';
  snprintf(出, 容量, "\\\\.\\pipe\\qqhook-%s", 名);
}

qh_handle qh_通道监听(const char *地址, int backlog) {
  (void)backlog; /* 命名管道没有 backlog 概念，实例数走 PIPE_UNLIMITED_INSTANCES */
  if (!地址 || !*地址) return QH_句柄无效;
  char 全名[512];
  _管道名(地址, 全名, sizeof(全名));
  HANDLE h = CreateNamedPipeA(
      全名, PIPE_ACCESS_DUPLEX,
      PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
      PIPE_UNLIMITED_INSTANCES, 1u << 20, 1u << 20, 0, NULL);
  return (h == INVALID_HANDLE_VALUE) ? QH_句柄无效 : (qh_handle)h;
}

qh_handle qh_通道接受(qh_handle 监听) {
  if (监听 == QH_句柄无效) return QH_句柄无效;
  HANDLE h = (HANDLE)监听;
  if (!ConnectNamedPipe(h, NULL) && GetLastError() != ERROR_PIPE_CONNECTED)
    return QH_句柄无效;
  /* 一个实例只能接一个客户端；接完立刻重建一个同名实例给下一个连。 */
  return (qh_handle)h;
}

int qh_通道关闭(qh_handle h) {
  if (h == QH_句柄无效) return -1;
  return CloseHandle((HANDLE)h) ? 0 : -1;
}

int qh_通道设写超时(qh_handle h, int 秒) {
  (void)h;
  (void)秒;
  return 0; /* 命名管道同步写没有细粒度超时，交给上层重试策略 */
}

ssize_t qh_通道读(qh_handle h, void *buf, size_t n) {
  DWORD 读 = 0;
  if (h == QH_句柄无效) return -1;
  if (!ReadFile((HANDLE)h, buf, (DWORD)n, &读, NULL)) {
    DWORD e = GetLastError();
    if (e == ERROR_BROKEN_PIPE || e == ERROR_PIPE_NOT_CONNECTED) return 0;
    return -1;
  }
  return (ssize_t)读;
}

ssize_t qh_通道写(qh_handle h, const void *buf, size_t n) {
  DWORD 写 = 0;
  if (h == QH_句柄无效) return -1;
  if (!WriteFile((HANDLE)h, buf, (DWORD)n, &写, NULL)) return -1;
  return (ssize_t)写;
}

int qh_自身模块(char *路径, size_t 容量, uintptr_t *基址) {
  HMODULE h = NULL;
  if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                              GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                          (LPCSTR)&qh_平台名, &h))
    return -1;
  if (路径 && 容量) {
    DWORD n = GetModuleFileNameA(h, 路径, (DWORD)容量);
    if (!n || n >= 容量) 路径[0] = '\0';
  }
  if (基址) *基址 = (uintptr_t)h;
  return 0;
}

#else

/* ============================= POSIX ============================= */

#include <dlfcn.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

const char *qh_平台名(void) { return "linux"; }

/* ---------------- 槽位：一个进程只认一份载荷 ----------------
 *
 * 为什么要有：上一份载荷还没走干净（半卸载、镜像还映射着、socket 还开着），
 * 新一份就 bind 同一个路径 —— 老代码里是先 unlink 再 bind，等于**抢**；
 * 而老那份收尾时又会 unlink 同一个路径，把新份刚建好的 socket 从文件系统里删掉
 * （fd 在、路径没了）。协议端随后连不上，表现就是「卸载后再注入就崩/哑」。
 *
 * SnowNative 的办法是 "another payload owns this slot" —— 认这个槽位，抢不到就不启动。
 * 我们用 flock：锁跟着这份载荷的 fd 走，stop 时释放，进程退出/镜像卸载时内核自动放，
 * 不会像 pid 文件那样留下假占位。flock 按 open file description 计，
 * 所以同一个进程里两份载荷（不同 fd）也会真的互斥。 */
static int g_槽位fd = -1;
static char g_槽位路[sizeof(((struct sockaddr_un *)0)->sun_path) + 8];

static int qh_槽位路径(const char *地址, char *出, size_t 容量) {
  const char *斜 = strrchr(地址, '/');
  if (!斜) return -1;
  size_t 目录长 = (size_t)(斜 - 地址);
  if (目录长 + 16 >= 容量) return -1;
  memcpy(出, 地址, 目录长);
  出[目录长] = '\0';
  strncat(出, "/qqhook.slot", 容量 - strlen(出) - 1);
  return 0;
}

int qh_槽位占用(void) {
  if (g_槽位fd >= 0) return 0;                     /* 本份已经拿过了 */
  if (!g_槽位路[0]) return -1;
  int fd = open(g_槽位路, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
  if (fd < 0) return -1;
  if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
    close(fd);
    return 1;                                      /* 别人占着 */
  }
  g_槽位fd = fd;
  return 0;
}

void qh_槽位释放(void) {
  if (g_槽位fd < 0) return;
  flock(g_槽位fd, LOCK_UN);
  close(g_槽位fd);
  g_槽位fd = -1;
}

qh_handle qh_通道监听(const char *地址, int backlog) {
  if (!地址 || !*地址) return QH_句柄无效;

  /* 第一次监听时先把槽位认下来：认不到就别碰任何 socket 文件 */
  if (!g_槽位路[0]) {
    if (qh_槽位路径(地址, g_槽位路, sizeof(g_槽位路)) != 0) return QH_句柄无效;
  }
  {
    int 占 = qh_槽位占用();
    if (占 != 0) { errno = EADDRINUSE; return QH_句柄无效; }
  }

  struct sockaddr_un addr;
  memset(&addr, 0, sizeof(addr));
  addr.sun_family = AF_UNIX;
  if (strlen(地址) >= sizeof(addr.sun_path)) return QH_句柄无效;
  snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", 地址);

  qh_handle fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
  if (fd < 0) return QH_句柄无效;

  /* 残留 socket 会挡住 bind；只有我们自己的运行时目录才敢删 */
  unlink(地址);
  if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
    close(fd);
    return QH_句柄无效;
  }
  chmod(地址, 0600);
  if (listen(fd, backlog) != 0) {
    close(fd);
    unlink(地址);
    return QH_句柄无效;
  }
  return fd;
}

qh_handle qh_通道接受(qh_handle 监听) {
  if (监听 < 0) return QH_句柄无效;
  return accept4(监听, NULL, NULL, SOCK_CLOEXEC);
}

int qh_通道关闭(qh_handle h) {
  if (h < 0) return -1;
  return close(h);
}

int qh_通道设写超时(qh_handle h, int 秒) {
  if (h < 0) return -1;
  struct timeval tv;
  tv.tv_sec = 秒;
  tv.tv_usec = 0;
  return setsockopt(h, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
}

ssize_t qh_通道读(qh_handle h, void *buf, size_t n) {
  for (;;) {
    ssize_t r = read(h, buf, n);
    if (r < 0 && errno == EINTR) continue;
    return r;
  }
}

ssize_t qh_通道写(qh_handle h, const void *buf, size_t n) {
  for (;;) {
    ssize_t r = write(h, buf, n);
    if (r < 0 && errno == EINTR) continue;
    return r;
  }
}

int qh_自身模块(char *路径, size_t 容量, uintptr_t *基址) {
  Dl_info info;
  if (!dladdr((void *)&qh_平台名, &info)) return -1;
  if (路径 && 容量) {
    if (!info.dli_fname) {
      路径[0] = '\0';
    } else {
      snprintf(路径, 容量, "%s", info.dli_fname);
    }
  }
  if (基址) *基址 = (uintptr_t)info.dli_fbase;
  return 0;
}

#endif
