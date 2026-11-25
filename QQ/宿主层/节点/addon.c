/*
 * qqhook-linux-x64.node —— 自研 N-API 宿主
 *
 * 与官方 injector.ts 的契约：
 *   getAllMainProcess()            -> number[]
 *   loadModuleManual(pid, path)    -> { base: bigint, entry: bigint, exceptionTable: bigint, size: number }
 *   unloadModuleManual(pid, handle)-> void
 *
 * 注入策略已从「ptrace 手工映射」改为「LD_PRELOAD 预载」：
 * 载荷由我们自己的 systemd 单元通过 LD_PRELOAD 注入 QQ，
 * 因此这里不再做远程映射，只负责进程枚举 + 载荷就位校验。
 */
#define _GNU_SOURCE
#include <node_api.h>

#include <sys/types.h>

#include <ctype.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

#define MAX_PIDS 64
#define MAX_TEXT 4096

/* ---------- 小工具 ---------- */

static ssize_t read_file(const char *path, char *buf, size_t cap) {
  if (cap == 0) return -1;
  FILE *f = fopen(path, "rb");
  if (!f) return -1;
  size_t n = fread(buf, 1, cap - 1, f);
  fclose(f);
  buf[n] = '\0';
  return (ssize_t)n;
}

/* 在 NUL 分隔的 cmdline 缓冲里找一个完整参数是否带前缀 */
static int has_arg_prefix(const char *buf, ssize_t len, const char *prefix) {
  size_t plen = strlen(prefix);
  ssize_t i = 0;
  while (i < len) {
    const char *arg = buf + i;
    size_t alen = strlen(arg);
    if (alen >= plen && strncmp(arg, prefix, plen) == 0) return 1;
    i += (ssize_t)alen + 1;
  }
  return 0;
}

/* QQ 主进程判定：
 *   1) exe 落在 QQ 安装目录下（含 /qq 或 comm 为 qq/QQ）
 *   2) cmdline 里没有 --type=（排除 zygote / renderer / gpu-process / utility）
 * 本机实测：主进程 comm=qq exe=/opt/apps/linux.qq.com/files/qq cmdline=/usr/bin/qq
 */
static int is_qq_main(pid_t pid) {
  char path[64];
  char buf[MAX_TEXT];
  char exe[MAX_TEXT];
  ssize_t n;

  snprintf(path, sizeof(path), "/proc/%d/cmdline", (int)pid);
  n = read_file(path, buf, sizeof(buf));
  if (n <= 0) return 0;
  if (has_arg_prefix(buf, n, "--type=")) return 0;

  snprintf(path, sizeof(path), "/proc/%d/comm", (int)pid);
  n = read_file(path, buf, sizeof(buf));
  if (n <= 0) return 0;
  while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r')) buf[--n] = '\0';

  int comm_ok = (strcasecmp(buf, "qq") == 0) || (strcasecmp(buf, "qq.exe") == 0);
  if (!comm_ok) {
    char low[MAX_TEXT];
    size_t i;
    for (i = 0; buf[i] && i < sizeof(low) - 1; i++) low[i] = (char)tolower((unsigned char)buf[i]);
    low[i] = '\0';
    if (!strstr(low, "ntqq") && !strstr(low, "qqnt") && !strstr(low, "linuxqq") && !strstr(low, "libqq"))
      return 0;
  }

  snprintf(path, sizeof(path), "/proc/%d/exe", (int)pid);
  ssize_t elen = readlink(path, exe, sizeof(exe) - 1);
  if (elen <= 0) return 0;
  exe[elen] = '\0';
  if (!strstr(exe, "linux.qq.com") && !strstr(exe, "/opt/QQ") && !strstr(exe, "qq")) return 0;

  return 1;
}

static int collect_pids(pid_t *out, int cap) {
  DIR *d = opendir("/proc");
  if (!d) return 0;
  int count = 0;
  struct dirent *ent;
  while ((ent = readdir(d)) != NULL && count < cap) {
    char *end = NULL;
    long v = strtol(ent->d_name, &end, 10);
    if (!end || *end != '\0' || v <= 0) continue;
    if (is_qq_main((pid_t)v)) out[count++] = (pid_t)v;
  }
  closedir(d);
  /* 稳定排序（进程数极小，插入排序足够） */
  for (int i = 1; i < count; i++) {
    pid_t key = out[i];
    int j = i - 1;
    while (j >= 0 && out[j] > key) { out[j + 1] = out[j]; j--; }
    out[j + 1] = key;
  }
  return count;
}

static void runtime_dir(char *out, size_t cap) {
  const char *v = getenv("XDG_RUNTIME_DIR");
  if (v && *v) { snprintf(out, cap, "%s", v); return; }
  snprintf(out, cap, "/tmp/qqhook-%u", (unsigned)geteuid());
}

/* 载荷已就位判据：控制通道 socket 文件存在 */
static int payload_present(int pid) {
  char dir[MAX_TEXT / 2], path[MAX_TEXT];
  runtime_dir(dir, sizeof(dir));
  snprintf(path, sizeof(path), "%s/mojo.%d.control.sock", dir, pid);
  return access(path, F_OK) == 0;
}

/* ---------- N-API ---------- */

static napi_value throw_error(napi_env env, const char *msg) {
  napi_throw_error(env, NULL, msg);
  return NULL;
}

static napi_value js_get_all_main_process(napi_env env, napi_callback_info info) {
  (void)info;
  pid_t pids[MAX_PIDS];
  int n = collect_pids(pids, MAX_PIDS);
  napi_value arr;
  if (napi_create_array_with_length(env, (size_t)n, &arr) != napi_ok)
    return throw_error(env, "create array failed");
  for (int i = 0; i < n; i++) {
    napi_value v;
    if (napi_create_int32(env, (int32_t)pids[i], &v) != napi_ok) continue;
    napi_set_element(env, arr, (uint32_t)i, v);
  }
  return arr;
}

static napi_value js_load_module_manual(napi_env env, napi_callback_info info) {
  size_t argc = 2;
  napi_value argv[2];
  if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok || argc < 1)
    return throw_error(env, "loadModuleManual(pid, path) requires 2 arguments");

  int32_t pid = 0;
  if (napi_get_value_int32(env, argv[0], &pid) != napi_ok || pid <= 0)
    return throw_error(env, "invalid pid");

  if (!payload_present(pid))
    return throw_error(env,
      "hook payload is not preloaded in this process; "
      "launch QQ with LD_PRELOAD=<dir>/libqqhook.so");

  /* 哑 handle：真实加载地址由载荷在目标进程内自查，宿主不再需要 */
  napi_value handle;
  if (napi_create_object(env, &handle) != napi_ok)
    return throw_error(env, "create handle failed");

  napi_value v;
  napi_create_bigint_uint64(env, 0, &v);   napi_set_named_property(env, handle, "base", v);
  napi_create_bigint_uint64(env, 0, &v);   napi_set_named_property(env, handle, "entry", v);
  napi_create_bigint_uint64(env, 0, &v);   napi_set_named_property(env, handle, "exceptionTable", v);
  napi_create_int32(env, 0, &v);           napi_set_named_property(env, handle, "size", v);
  return handle;
}

static napi_value js_unload_module_manual(napi_env env, napi_callback_info info) {
  (void)info;
  /* 载荷随 QQ 进程退出回收；这里保留符号以对齐官方契约 */
  napi_value undef;
  napi_get_undefined(env, &undef);
  return undef;
}

static napi_value js_payload_present(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1];
  if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL) != napi_ok || argc < 1)
    return throw_error(env, "payloadPresent(pid) requires 1 argument");
  int32_t pid = 0;
  if (napi_get_value_int32(env, argv[0], &pid) != napi_ok) return throw_error(env, "invalid pid");
  napi_value out;
  napi_get_boolean(env, payload_present(pid) ? true : false, &out);
  return out;
}

NAPI_MODULE_INIT() {
  napi_value fn;
  napi_create_function(env, "getAllMainProcess", NAPI_AUTO_LENGTH, js_get_all_main_process, NULL, &fn);
  napi_set_named_property(env, exports, "getAllMainProcess", fn);

  napi_create_function(env, "loadModuleManual", NAPI_AUTO_LENGTH, js_load_module_manual, NULL, &fn);
  napi_set_named_property(env, exports, "loadModuleManual", fn);

  napi_create_function(env, "unloadModuleManual", NAPI_AUTO_LENGTH, js_unload_module_manual, NULL, &fn);
  napi_set_named_property(env, exports, "unloadModuleManual", fn);

  napi_create_function(env, "payloadPresent", NAPI_AUTO_LENGTH, js_payload_present, NULL, &fn);
  napi_set_named_property(env, exports, "payloadPresent", fn);

  return exports;
}
