/*
 * 平台.h —— 载荷里**唯一**允许出现平台差异的地方
 *
 * 目标（照参照物的形状抄的）：把"平台相关"压成很小的几个函数，
 * 上面的 管道.c / 入口.c / 内核.c 一行 #ifdef 都不写。
 * 参照物是 `injector-snownative.ts` 里只有三个文件名按平台分叉，
 * 载荷对外永远提供同一套 `control|recv` 通道 + QHP1 帧。
 *
 *   Linux   ：unix socket（运行时目录里 control.sock / recv.sock）
 *   Windows ：命名管道（\\.\pipe\qqhook-control / qqhook-recv）
 *
 * 注意：Windows 那一支是照 API 写的，**还没在 Windows 上跑过**
 * （本仓库只有 Linux x86_64 机器）。缺的部分在 跨平台方案.md 第九节记着。
 */
#ifndef QH_PLATFORM_H
#define QH_PLATFORM_H

#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

#if defined(_WIN32)
#  define QH_WINDOWS 1
#  ifndef WIN32_LEAN_AND_MEAN
#    define WIN32_LEAN_AND_MEAN
#  endif
#  include <windows.h>
#  define QH_EXPORT __declspec(dllexport)
typedef intptr_t qh_handle;
#  define QH_句柄无效 ((qh_handle)-1)
#else
#  define QH_POSIX 1
#  define QH_EXPORT __attribute__((visibility("default")))
typedef int qh_handle;
#  define QH_句柄无效 ((qh_handle)-1)
#endif

/* 平台名，日志里用（"linux" / "win32"） */
const char *qh_平台名(void);

/* ---------- 通道 ---------- */

/* 建监听。地址：POSIX 是 socket 文件路径；Windows 只取最后一段当管道名。 */
qh_handle qh_通道监听(const char *地址, int backlog);

/* 接受一个连接，返回新的通道句柄（失败返回 QH_句柄无效）。 */
qh_handle qh_通道接受(qh_handle 监听);

/* 关闭通道 / 监听（两者都能传）。 */
int qh_通道关闭(qh_handle h);

/* 写超时（秒）。对端不读时宁可失败也别永久阻塞。 */
int qh_通道设写超时(qh_handle h, int 秒);

/* 读 / 写，语义与 read(2)/write(2) 对齐：>0 实际字节数，0 = 对端关闭，-1 = 出错。 */
ssize_t qh_通道读(qh_handle h, void *buf, size_t n);
ssize_t qh_通道写(qh_handle h, const void *buf, size_t n);

/* ---------- 槽位：一个进程只认一份载荷 ---------- */

/* 认槽位。返回 0＝拿到；1＝别人占着（本份应当直接放弃启动）；-1＝认不了（无伤大雅，照旧启动）。
 * POSIX 用 flock，锁跟着这份载荷活着，stop 时释放、镜像卸载时内核自动放。 */
int qh_槽位占用(void);
void qh_槽位释放(void);

/* ---------- 进程内定位 ---------- */

/* 载荷自己所在的模块（.so / .dll）的路径与加载基址。
 * 内核.c 现在是读 /proc/self/maps 找 wrapper.node，Windows 要换成
 * EnumProcessModules；先把"自己是谁"这层抽出来，宿主那块按同一形状补。 */
int qh_自身模块(char *路径, size_t 容量, uintptr_t *基址);

#endif /* QH_PLATFORM_H */
