/*
 * 联调台 —— 在普通进程里 dlopen 载荷，验证管道协议与官方 TS 客户端互通。
 * 不属于交付产物，只用于本地验证。
 *
 *   ./联调台 <秒数>      启动服务并保活
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef const char *(*str_fn)(void);
typedef int (*int_fn)(void);

int main(int argc, char **argv) {
  int seconds = argc > 1 ? atoi(argv[1]) : 20;

  const char *so = getenv("QQHOOK_SO");
  if (!so) so = "../产物/native/libqqhook.so";

  void *h = dlopen(so, RTLD_NOW);
  if (!h) {
    fprintf(stderr, "dlopen 失败：%s\n", dlerror());
    return 1;
  }

  int_fn start = (int_fn)dlsym(h, "qqhook_start_dynamic");
  str_fn ctl = (str_fn)dlsym(h, "qqhook_control_socket");
  str_fn rcv = (str_fn)dlsym(h, "qqhook_recv_socket");
  str_fn ver = (str_fn)dlsym(h, "qqhook_backend_version");
  int_fn loaded = (int_fn)dlsym(h, "qqhook_is_loaded");
  if (!start || !ctl || !rcv) {
    fprintf(stderr, "符号缺失\n");
    return 1;
  }

  printf("版本：%s\n", ver ? ver() : "?");
  int ok = start();
  printf("start_dynamic=%d is_loaded=%d\n", ok, loaded ? loaded() : -1);
  printf("PID=%d\n", (int)getpid());
  printf("CONTROL=%s\n", ctl());
  printf("RECV=%s\n", rcv());
  fflush(stdout);

  for (int i = 0; i < seconds; i++) sleep(1);
  printf("退出\n");
  return 0;
}
