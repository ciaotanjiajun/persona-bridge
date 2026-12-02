/* 需要 Dl_info（dladdr）—— 全量卸载要用 */
#define _GNU_SOURCE
/*
 * 入口.c —— 载荷入口
 *
 * 注入方式：LD_PRELOAD（由 qqbot-qq.service 注入到 QQ 主进程）
 * 对外契约：七个 C 导出，均零参数，名字统一用本项目前缀 qqhook_。
 * 注入器与联调台按名字 dlsym，改名字要同步改 构建/注入器.c、构建/联调台.c。
 *
 * 关键点：
 *   1. LD_PRELOAD 会把我们带进 zygote / renderer / gpu 等所有子进程，
 *      必须靠 cmdline 的 --type= 过滤，只让主进程起服务。
 *   2. hello 帧必须由我们在客户端连上后主动推，否则 TS 侧 waitForHello 挂死。
 *   3. 未登录也要推 loginState(false)，否则 TS 状态卡在 loaded。
 */
#include "公共.h"
#include <dlfcn.h>

#include <errno.h>
#include <limits.h>
#include <strings.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#define QH_MAX_CONNS 8
#define QH_WORKERS 4
#define QH_VERSION_STR "qqhook-native/0.1.0"

/* ---------------- 状态 ---------------- */

static volatile int g_loaded = 0;
static volatile int g_shutdown = 0;
/* 线程登记：卸载时要能 join，不能像以前那样 detach 完就当它没了 ——
   僵尸线程还跑着上一份镜像的代码，是"卸载后一发就崩"的来源之一。 */
#define QH_最多线程 24
static pthread_t g_线程[QH_最多线程];
static int g_线程数 = 0;

static void 登记线程(pthread_t t) {
  if (g_线程数 < QH_最多线程) g_线程[g_线程数++] = t;
  else pthread_detach(t);
}
/* 世代：每次 start_service 递增。
 * 上一代遗留的线程（join 不掉被 detach 的那些）看到世代变了就自己退，
 * 不会拿着旧镜像半死的状态继续跑 —— 这就是 stop 之后还能 start 的前提。
 * 照 SnowLuma 的 snowluma_linux_hook_start_dynamic（那边每次 attach 做一次 lock xadd）。 */
static volatile uint64_t g_世代 = 0;
static char g_control_path[PATH_MAX + 64];
static char g_recv_path[PATH_MAX + 64];
static char g_runtime_dir[PATH_MAX];

/* 给内核侧落盘用：抓到的包要写进当前这份运行时目录，别写死路径 */
const char *qh_runtime_dir(void) { return g_runtime_dir; }
static qh_handle g_control_fd = QH_句柄无效;
static qh_handle g_recv_fd = QH_句柄无效;
static FILE *g_log = NULL;
static pthread_mutex_t g_log_lock = PTHREAD_MUTEX_INITIALIZER;

/* ---------------- 日志 ---------------- */

void qh_logf(const char *fmt, ...);
static void qlog(const char *fmt, ...) {
  va_list ap;
  pthread_mutex_lock(&g_log_lock);
  FILE *f = g_log;
  if (!f) {
    pthread_mutex_unlock(&g_log_lock);
    return;
  }
  fprintf(f, "[%d] ", (int)getpid());
  va_start(ap, fmt);
  vfprintf(f, fmt, ap);
  va_end(ap);
  fputc('\n', f);
  fflush(f);
  pthread_mutex_unlock(&g_log_lock);
}

/* 对外的日志入口，内核/锚点模块共用同一把锁和同一个文件 */
void qh_logf(const char *fmt, ...) {
  va_list ap;
  pthread_mutex_lock(&g_log_lock);
  if (!g_log) { pthread_mutex_unlock(&g_log_lock); return; }
  fprintf(g_log, "[%d] ", (int)getpid());
  va_start(ap, fmt);
  vfprintf(g_log, fmt, ap);
  va_end(ap);
  fputc('\n', g_log);
  fflush(g_log);
  pthread_mutex_unlock(&g_log_lock);
}

static void open_log(void) {
  char path[PATH_MAX + 32];
  const char *explicit_path = getenv("QQHOOK_LOG");
  if (explicit_path && *explicit_path) {
    snprintf(path, sizeof(path), "%s", explicit_path);
  } else {
    snprintf(path, sizeof(path), "%s/qqhook.log", g_runtime_dir);
  }
  g_log = fopen(path, "a");
}

/* ---------------- 连接注册表 ---------------- */

static qh_conn *g_conns[QH_MAX_CONNS];
static pthread_mutex_t g_conns_lock = PTHREAD_MUTEX_INITIALIZER;
static volatile uint64_t g_login_generation = 0;

static int reg_add(qh_conn *c) {
  int slot = -1;
  pthread_mutex_lock(&g_conns_lock);
  for (int i = 0; i < QH_MAX_CONNS; i++) {
    if (!g_conns[i]) { g_conns[i] = c; slot = i; break; }
  }
  pthread_mutex_unlock(&g_conns_lock);
  return slot;
}

static void reg_remove(qh_conn *c) {
  pthread_mutex_lock(&g_conns_lock);
  for (int i = 0; i < QH_MAX_CONNS; i++) {
    if (g_conns[i] == c) g_conns[i] = NULL;
  }
  pthread_mutex_unlock(&g_conns_lock);
}

/* 仅当连接仍在注册表内才发送，避免对已释放连接写 */
static int reg_send(qh_conn *c, const qh_frame *f) {
  int rc = -1;
  pthread_mutex_lock(&g_conns_lock);
  for (int i = 0; i < QH_MAX_CONNS; i++) {
    if (g_conns[i] == c) { rc = qh_conn_send(c, f); break; }
  }
  pthread_mutex_unlock(&g_conns_lock);
  return rc;
}

static void reg_broadcast(const qh_frame *f, int recv_only) {
  /* 先快照连接、放锁，再逐个写。
   * 之前是持锁写：一个对端不读的连接就能把全局锁堵住，
   * 于是读循环再也处理不了 SEND_REQUEST —— 发消息卡死的根因之一。 */
  qh_conn *快照[QH_MAX_CONNS];
  int n = 0;
  pthread_mutex_lock(&g_conns_lock);
  for (int i = 0; i < QH_MAX_CONNS; i++) {
    if (!g_conns[i]) continue;
    if (recv_only && !qh_conn_is_recv(g_conns[i])) continue;
    快照[n++] = g_conns[i];
  }
  pthread_mutex_unlock(&g_conns_lock);
  for (int i = 0; i < n; i++) qh_conn_send(快照[i], f);
}

/* ---------------- 发送任务队列 ---------------- */

typedef struct qh_job {
  struct qh_job *next;
  qh_conn *conn;
  uint32_t request_id;
  int want_reply;
  char *cmd;
  uint8_t *body;
  size_t body_len;
} qh_job;

static qh_job *g_job_head = NULL;
static qh_job *g_job_tail = NULL;
static pthread_mutex_t g_job_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_job_cond = PTHREAD_COND_INITIALIZER;

static void job_push(qh_job *j) {
  pthread_mutex_lock(&g_job_lock);
  j->next = NULL;
  if (g_job_tail) g_job_tail->next = j;
  else g_job_head = j;
  g_job_tail = j;
  qh_logf("[队列] push cmd=\"%s\" %zu 字节", j->cmd ? j->cmd : "", j->body_len);
  pthread_cond_signal(&g_job_cond);
  pthread_mutex_unlock(&g_job_lock);
}

static qh_job *job_pop(void) {
  pthread_mutex_lock(&g_job_lock);
  while (!g_job_head && !g_shutdown) pthread_cond_wait(&g_job_cond, &g_job_lock);
  qh_job *j = g_job_head;
  if (j) {
    g_job_head = j->next;
    if (!g_job_head) g_job_tail = NULL;
  }
  pthread_mutex_unlock(&g_job_lock);
  return j;
}

/* ---------------- 帧构造辅助 ---------------- */

static void send_reply(qh_conn *c, uint32_t request_id, int32_t err, const char *msg,
                       const uint8_t *body, size_t body_len) {
  qh_frame f;
  memset(&f, 0, sizeof(f));
  f.op = QH_OP_SEND_REPLY;
  f.request_id = request_id;
  f.status = err;
  f.msg = (char *)msg;
  f.body = (uint8_t *)body;
  f.body_len = body_len;
  reg_send(c, &f);
}

static void send_ack(qh_conn *c, uint32_t request_id) {
  qh_frame f;
  memset(&f, 0, sizeof(f));
  f.op = QH_OP_SEND_ACK;
  f.request_id = request_id;
  f.status = 0;
  reg_send(c, &f);
}

static void __attribute__((unused)) send_error(qh_conn *c, uint32_t request_id, int32_t err, const char *msg) {
  qh_frame f;
  memset(&f, 0, sizeof(f));
  f.op = QH_OP_ERROR;
  f.request_id = request_id;
  f.status = err;
  f.msg = (char *)msg;
  reg_send(c, &f);
}

/* ---------------- 工作线程 ---------------- */

static void *worker_main(void *arg) {
  const uint64_t 我 = (uint64_t)(uintptr_t)arg;
  while (!g_shutdown && 我 == g_世代) {
    qh_job *j = job_pop();
    if (!j) continue;
    qh_logf("[队列] pop cmd=\"%s\"", j->cmd ? j->cmd : "");

    if (j->want_reply) {
      uint8_t *out = NULL;
      size_t out_len = 0;
      int32_t err = -1;
      char msg[256];
      msg[0] = '\0';

      int rc = qh_kernel_send(j->cmd ? j->cmd : "", j->body, j->body_len,
                              &out, &out_len, &err, msg, sizeof(msg));
      if (rc != 0) {
        if (!msg[0]) snprintf(msg, sizeof(msg), "kernel send failed (rc=%d)", rc);
        send_reply(j->conn, j->request_id, err ? err : -1, msg, NULL, 0);
      } else {
        send_reply(j->conn, j->request_id, 0, "", out, out_len);
      }
      free(out);
    } else {
      qh_kernel_send(j->cmd ? j->cmd : "", j->body, j->body_len, NULL, NULL, NULL, NULL, 0);
    }

    free(j->cmd);
    free(j->body);
    free(j);
  }
  return NULL;
}

/* ---------------- 客户端线程 ---------------- */

static void *client_main(void *arg) {
  qh_conn *c = (qh_conn *)arg;
  int recv_pipe = qh_conn_is_recv(c);

  /* 1) 主动推 hello */
  char pipe_name[300];
  if (recv_pipe) snprintf(pipe_name, sizeof(pipe_name), "mojo.%d.recv", (int)getpid());
  else snprintf(pipe_name, sizeof(pipe_name), "mojo.%d.control", (int)getpid());

  qh_frame hello;
  memset(&hello, 0, sizeof(hello));
  hello.op = QH_OP_HELLO;
  hello.msg = pipe_name;
  hello.value0 = (uint64_t)getpid();
  if (qh_conn_send(c, &hello) != 0) {
    qlog("hello 发送失败（%s 通道）", recv_pipe ? "recv" : "control");
    goto done;
  }
  qlog("客户端已连接：%s 通道", recv_pipe ? "recv" : "control");

  /* 2) 立刻推一次当前登录态 */
  {
    char uin[32];
    uint64_t uin_num = 0;
    uin[0] = '\0';
    int logged = qh_kernel_login_state(uin, sizeof(uin), &uin_num);
    qh_frame st;
    memset(&st, 0, sizeof(st));
    st.op = QH_OP_LOGIN_STATE;
    st.status = logged ? 1 : 0;
    st.flags = logged ? QH_FLAG_LOGGED_IN : 0;
    st.msg = logged ? uin : NULL;
    st.value0 = logged ? uin_num : 0;
    qh_conn_send(c, &st);
  }

  /* 3) 读循环 */
  for (;;) {
    qh_frame f;
    int rc = qh_conn_read_frame(c, &f);
    if (rc != 0) {
      qlog("客户端断开（%s 通道）", recv_pipe ? "recv" : "control");
      break;
    }

    if (f.op == QH_OP_SEND_REQUEST) {
      qh_logf("[控制] 收到 SEND_REQUEST cmd=\"%s\" %zu 字节 want_reply=%d",
              f.cmd ? f.cmd : "", f.body_len, (f.flags & QH_FLAG_WANT_REPLY) ? 1 : 0);
      qh_job *j = calloc(1, sizeof(*j));
      if (!j) { qh_frame_free(&f); break; }
      j->conn = c;
      j->request_id = f.request_id;
      j->want_reply = (f.flags & QH_FLAG_WANT_REPLY) ? 1 : 0;
      j->cmd = f.cmd;      /* 移交所有权 */
      j->body = f.body;
      j->body_len = f.body_len;
      f.cmd = NULL;
      f.body = NULL;

      send_ack(c, f.request_id); /* ack 先回，避免阻塞读循环 */
      job_push(j);
      qh_frame_free(&f);
      continue;
    }

    qh_frame_free(&f);
  }

done:
  reg_remove(c);
  shutdown(qh_conn_fd(c), SHUT_RDWR);
  close(qh_conn_fd(c));
  qh_conn_free(c);
  return NULL;
}

/* ---------------- 监听线程 ---------------- */

typedef struct {
  qh_handle fd;
  char path[PATH_MAX + 64];
  int recv_pipe;
  uint64_t 世代;
} listener;

static void *accept_main(void *arg) {
  listener *l = (listener *)arg;
  for (;;) {
    if (g_shutdown || l->世代 != g_世代) break;
    qh_handle fd = qh_通道接受(l->fd);
    if (fd == QH_句柄无效) {
      if (g_shutdown || l->世代 != g_世代) break;
      if (errno == EINTR) continue;
      qlog("accept 失败：%s", strerror(errno));
      usleep(100 * 1000);
      continue;
    }
    qh_conn *c = qh_conn_new(fd, l->path, l->recv_pipe);
    if (!c) { qh_通道关闭(fd); continue; }
    if (reg_add(c) < 0) {
      qlog("连接数已满，拒绝新连接");
      qh_通道关闭(fd);
      qh_conn_free(c);
      continue;
    }
    pthread_t t;
    if (pthread_create(&t, NULL, client_main, c) != 0) {
      reg_remove(c);
      qh_通道关闭(fd);
      qh_conn_free(c);
      continue;
    }
    pthread_detach(t);
  }
  return NULL;
}

/* ---------------- 上行包回调 ---------------- */

static void on_packet(uint16_t seq, int32_t error, const char *cmd, const char *uin,
                      const uint8_t *body, size_t body_len) {
  qh_frame f;
  memset(&f, 0, sizeof(f));
  f.op = QH_OP_RECV_PACKET;
  f.value0 = seq;
  f.status = error;
  f.cmd = (char *)cmd;
  f.msg = (char *)uin;
  f.body = (uint8_t *)body;
  f.body_len = body_len;
  reg_broadcast(&f, 1);
}

/* ---------------- 解析线程 ---------------- */

static void *resolver_main(void *arg) {
  const uint64_t 我 = (uint64_t)(uintptr_t)arg;
  int last_logged = -1;
  char last_uin[32] = {0};

  while (!g_shutdown && 我 == g_世代) {
    if (!qh_kernel_start()) {
      char uin[32];
      uint64_t uin_num = 0;
      uin[0] = '\0';
      int logged = qh_kernel_login_state(uin, sizeof(uin), &uin_num);

      if (logged != last_logged || strcmp(uin, last_uin) != 0) {
        qh_frame st;
        memset(&st, 0, sizeof(st));
        st.op = QH_OP_LOGIN_STATE;
        st.status = logged ? 1 : 0;
        st.flags = logged ? QH_FLAG_LOGGED_IN : 0;
        st.msg = logged ? uin : NULL;
        st.value0 = logged ? uin_num : 0;
        reg_broadcast(&st, 0);
        qlog("登录态变化：logged=%d uin=%s", logged, logged ? uin : "-");
        last_logged = logged;
        snprintf(last_uin, sizeof(last_uin), "%s", uin);
      }
    }
    qh_kernel_report_state();   /* 在等什么、等谁、不是故障 —— 同一状态 30 秒一次 */
    sleep(1);
  }
  return NULL;
}

/* ---------------- 我是谁 ----------------
 *
 * 注入器要远程调「把钩子还原 / 再启动」这些导出，它得先知道**哪一份镜像**在服务。
 * 一个进程里可能同时有好几份 qqhook 映射（半卸载放不掉的那些 + 现役这一份），
 * 而各份 .so 的符号偏移不一样 —— 猜错基址就会跳到别人的地址上（实测：把「卸载」
 * 打在旧镜像上，现役那份纹丝不动，看着像"卸载没生效"）。
 * 所以载荷自己把「哪个路径、第几代」写下来，外面照着调，不再猜。 */
static int 自己的路径(char *出, size_t 容量) {
  /* 判据不能只是"这一行里有 qqhook" —— 同一个进程里可能映射着好几份
     （半卸载放不掉的那些），那样会认到别人的路径上，卸载/标记就都打偏了。
     真正可靠的判据是：**这段代码自己的地址**落在哪一段映射里。 */
  const uintptr_t 我 = (uintptr_t)(void *)&自己的路径;
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return -1;
  char 行[1024];
  int 成 = -1;
  出[0] = '\0';
  while (fgets(行, sizeof 行, f)) {
    unsigned long 起 = 0, 止 = 0;
    if (sscanf(行, "%lx-%lx", &起, &止) != 2) continue;
    if (我 < 起 || 我 >= 止) continue;
    if (!strstr(行, "qqhook") || !strstr(行, ".so")) continue;
    char *p = strchr(行, '/');
    if (!p) continue;
    size_t n = strlen(p);
    while (n && (p[n-1] == '\n' || p[n-1] == ' ')) p[--n] = 0;
    /* maps 给被覆盖/删掉的映射加了个 " (deleted)" 后缀，直接拿去 dlopen 会 ENOENT */
    const char *尾 = " (deleted)";
    size_t 尾长 = strlen(尾);
    if (n > 尾长 && strcmp(p + n - 尾长, 尾) == 0) { n -= 尾长; p[n] = 0; }
    snprintf(出, 容量, "%s", p);
    成 = 0;
    break;
  }
  fclose(f);
  return 成;
}

static void 写现役标记(void) {
  if (!g_runtime_dir[0]) return;
  char 我[512];
  if (自己的路径(我, sizeof 我) != 0) return;
  char 路[PATH_MAX + 32];
  snprintf(路, sizeof 路, "%s/qqhook.current", g_runtime_dir);
  FILE *f = fopen(路, "w");
  if (!f) return;
  fprintf(f, "%d\t%llu\t%s\n", (int)getpid(), (unsigned long long)g_世代, 我);
  fclose(f);
}

/* ---------------- 服务生命周期 ---------------- */

static void runtime_dir(char *out, size_t cap) {
  /* QQHOOK_RUNTIME_DIR 优先：用于「旁路验证」——
   * 把自研载荷跑在独立目录里，不碰官方协议端用的标准 socket 路径，
   * 这样可以在真实 QQ 进程里验证而不影响现役机器人。 */
  const char *o = getenv("QQHOOK_RUNTIME_DIR");
  if (o && *o) { snprintf(out, cap, "%s", o); return; }
  const char *v = getenv("XDG_RUNTIME_DIR");
  /* 注入到**已经在跑**的进程时没有环境变量可用（env 是启动时定死的），
     退一步读一个指针文件：$XDG_RUNTIME_DIR/qqhook.runtime（一行路径）。
     注入器在 dlopen 之前把它写好 —— 两边都不用改 ABI。 */
  if (v && *v) {
    char 指针[PATH_MAX];
    snprintf(指针, sizeof(指针), "%s/qqhook.runtime", v);
    FILE *f = fopen(指针, "r");
    if (f) {
      if (fgets(out, (int)cap, f)) {
        size_t n = strlen(out);
        while (n && (out[n - 1] == '\n' || out[n - 1] == '\r')) out[--n] = '\0';
        if (*out) { fclose(f); return; }
      }
      fclose(f);
    }
    snprintf(out, cap, "%s", v);
    return;
  }
  snprintf(out, cap, "/tmp/qqhook-%u", (unsigned)geteuid());
}

/* 判定当前进程是否为 QQ 主进程：exe 在 QQ 目录下，且 cmdline 无 --type= */
static int is_qq_main_process(void) {
  char buf[4096];
  ssize_t n;
  FILE *f;

  f = fopen("/proc/self/cmdline", "rb");
  if (!f) return 0;
  n = (ssize_t)fread(buf, 1, sizeof(buf) - 1, f);
  fclose(f);
  if (n <= 0) return 0;
  {
    ssize_t i = 0;
    while (i < n) {
      const char *arg = buf + i;
      size_t alen = strlen(arg);
      if (strncmp(arg, "--type=", 7) == 0) return 0;
      i += (ssize_t)alen + 1;
    }
  }

  n = readlink("/proc/self/exe", buf, sizeof(buf) - 1);
  if (n <= 0) return 0;
  buf[n] = '\0';
  if (!strstr(buf, "linux.qq.com") && !strstr(buf, "/opt/QQ") && !strstr(buf, "/qq")) return 0;

  /* 父进程也是 qq → 这是 QQ 自己 fork 出来的子进程，不是主进程 */
  {
    FILE *st = fopen("/proc/self/status", "r");
    if (st) {
      char line[256];
      long ppid = 0;
      while (fgets(line, sizeof(line), st))
        if (!strncmp(line, "PPid:", 5)) { ppid = strtol(line + 5, NULL, 10); break; }
      fclose(st);
      if (ppid > 0) {
        char pcomm[64] = {0};
        char pp[64];
        snprintf(pp, sizeof(pp), "/proc/%ld/comm", ppid);
        FILE *cf = fopen(pp, "r");
        if (cf) {
          if (fgets(pcomm, sizeof(pcomm), cf)) {
            size_t l = strlen(pcomm);
            while (l && (pcomm[l - 1] == '\n' || pcomm[l - 1] == '\r')) pcomm[--l] = '\0';
          }
          fclose(cf);
          if (!strcasecmp(pcomm, "qq")) return 0;
        }
      }
    }
  }
  return 1;
}

static int start_service(void) {
  if (g_loaded) return 1;

  /* 停过还能再起（2026-11-22 改）。
   * 以前这里是「停止过就不再热启动」—— 那是在躲避"还原 + 重装把同一个入口改乱"
   * 的问题，代价是把复活这条路彻底封了，只能再注一份新镜像，而旧镜像还映射着
   * （见 平台.c 槽位那段）。现在改成：**每次启动都当第一次启动**——
   *   1. 先把上一代残留的钩子原字节写回去（序言校验才不会看到我们自己的 jmp）；
   *   2. 世代 +1，上一代没 join 掉的线程看到换代就退；
   *   3. 队列清空、连接全部断开，别让旧 conn 指针流进新一轮。
   * 对齐 SnowLuma 的 start/stop（幂等 + 世代），和 SnowNative 的 "a load resumes it"。 */
  g_世代++;
  g_shutdown = 0;
  {
    int 残留 = qh_hook_restore();
    if (残留) qlog("启动前先还原了 %d 个残留钩子", 残留);
  }

  snprintf(g_runtime_dir, sizeof(g_runtime_dir), "%s", "");
  runtime_dir(g_runtime_dir, sizeof(g_runtime_dir));
  open_log();

  /* 运行时目录必须存在 */
  {
    char cmd[PATH_MAX + 16];
    snprintf(cmd, sizeof(cmd), "%s", g_runtime_dir);
    /* 用 mkdir 而非 shell，避免注入 */
    extern int mkdir(const char *, unsigned int);
    mkdir(g_runtime_dir, 0700);
  }

  snprintf(g_control_path, sizeof(g_control_path), "%s/mojo.%d.control.sock",
           g_runtime_dir, (int)getpid());
  snprintf(g_recv_path, sizeof(g_recv_path), "%s/mojo.%d.recv.sock",
           g_runtime_dir, (int)getpid());

  g_control_fd = qh_通道监听(g_control_path, 8);
  if (g_control_fd == QH_句柄无效) {
    if (errno == EADDRINUSE)
      qlog("槽位被另一份载荷占着（control socket 还在有人听）· 本份不启动：%s",
           g_control_path);
    else
      qlog("control socket 监听失败：%s（%s）", g_control_path, strerror(errno));
    return 0;
  }
  g_recv_fd = qh_通道监听(g_recv_path, 8);
  if (g_recv_fd == QH_句柄无效) {
    qlog("recv socket 监听失败：%s（%s）", g_recv_path, strerror(errno));
    qh_通道关闭(g_control_fd);
    g_control_fd = QH_句柄无效;
    unlink(g_control_path);
    return 0;
  }

  qlog("服务启动：%s", g_runtime_dir);
  qh_kernel_set_packet_cb(on_packet);

  static listener lc, lr;
  const uint64_t 本代 = g_世代;
  lc.fd = g_control_fd; lc.recv_pipe = 0; lc.世代 = 本代;
  snprintf(lc.path, sizeof(lc.path), "%s", g_control_path);
  lr.fd = g_recv_fd; lr.recv_pipe = 1; lr.世代 = 本代;
  snprintf(lr.path, sizeof(lr.path), "%s", g_recv_path);

  pthread_t t;
  void *世代参 = (void *)(uintptr_t)本代;
  if (pthread_create(&t, NULL, accept_main, &lc) != 0) { qlog("control 监听线程起不来"); return 0; }
  登记线程(t);
  if (pthread_create(&t, NULL, accept_main, &lr) != 0) { qlog("recv 监听线程起不来"); return 0; }
  登记线程(t);

  for (int i = 0; i < QH_WORKERS; i++) {
    if (pthread_create(&t, NULL, worker_main, 世代参) == 0) 登记线程(t);
  }
  if (pthread_create(&t, NULL, resolver_main, 世代参) == 0) 登记线程(t);

  g_loaded = 1;
  写现役标记();
  qlog("服务已就位 · 世代 %llu", (unsigned long long)本代);
  return 1;
}

static void stop_service(void) {
  if (!g_loaded) return;
  g_shutdown = 1;
  pthread_cond_broadcast(&g_job_cond);

  /* 监听 fd 这里**只能 shutdown，不能直接 close** —— 2026-11-21 的坑：
   * close 掉一个正在 accept4 的监听 fd，那条 accept 不会醒，于是「等线程退出」
   * 永远等不到，全卸载把调用它的线程（QQ 主线程）一起挂死在 pthread_join 里。
   * shutdown 才会让阻塞中的 accept 立刻返回 EINVAL，accept_main 看到 g_shutdown
   * 就 break。fd 留到 join 之后再 close。 */
  if (g_control_fd != QH_句柄无效) shutdown(g_control_fd, SHUT_RDWR);
  if (g_recv_fd != QH_句柄无效) shutdown(g_recv_fd, SHUT_RDWR);
  unlink(g_control_path);
  unlink(g_recv_path);

  /* 客户端连接也得一起叫醒。
   * 它们没登记在 g_线程 里（accept_main 是 detach），阻塞在读上；
   * 不 shutdown 的话那些线程会拿着 qh_conn* 一直活着，等到下一轮
   * 还往已经不属于自己的连接上写 —— "卸载后再启动，一发就乱" 的一条路。
   * 这里只 shutdown 不 close：真正的 close 由各自的 client_main 收尾，免得同一 fd 关两次。 */
  {
    int 断了 = 0;
    pthread_mutex_lock(&g_conns_lock);
    for (int i = 0; i < QH_MAX_CONNS; i++) {
      if (!g_conns[i]) continue;
      shutdown(qh_conn_fd(g_conns[i]), SHUT_RDWR);
      断了++;
    }
    pthread_mutex_unlock(&g_conns_lock);
    if (断了) qlog("已叫醒 %d 条客户端连接", 断了);
  }

  /* 队列里的活要么没发、要么发到一半：整条丢掉。
   * 留着的话，下一轮的 worker 会拿着上一轮的 conn 指针去回包。 */
  {
    pthread_mutex_lock(&g_job_lock);
    qh_job *j = g_job_head;
    g_job_head = g_job_tail = NULL;
    pthread_mutex_unlock(&g_job_lock);
    int 丢 = 0;
    while (j) {
      qh_job *下一个 = j->next;
      free(j->cmd);
      free(j->body);
      free(j);
      j = 下一个;
      丢++;
    }
    if (丢) qlog("队列丢弃 %d 个未完成的任务", 丢);
  }

  /* 等线程真的退出去，再宣告停完 —— 这一步以前没有，僵尸线程还在跑上一份镜像的代码 */
  {
    pthread_t 自己 = pthread_self();
    int 活 = 0;
    for (int i = 0; i < g_线程数; i++) {
      if (pthread_equal(g_线程[i], 自己)) continue;
      if (pthread_join(g_线程[i], NULL) == 0) 活++;
      else pthread_detach(g_线程[i]);
    }
    g_线程数 = 0;
    qlog("线程已收尾 %d 个", 活);
  }

  /* join 完了再放 fd：兜住上面 shutdown 之后还没醒的边界情况 */
  if (g_control_fd != QH_句柄无效) { qh_通道关闭(g_control_fd); g_control_fd = QH_句柄无效; }
  if (g_recv_fd != QH_句柄无效) { qh_通道关闭(g_recv_fd); g_recv_fd = QH_句柄无效; }

  qh_kernel_stop();
  /* 标记**故意不删**：镜像还在，随时可以热启动；删了外面就不知道要调哪一份 .so 了。
     载荷真的被卸载掉（路径从 maps 里没了）时，外面读标记会先核对 maps，自然作废。 */
  qh_槽位释放();          /* 槽位让出来，下一次 start（或新一份载荷）才认得下 */
  g_loaded = 0;
  qlog("服务停止 · 钩子已还原、通道已关、槽位已让出（可以再次启动）");
}

/* ---------------- 官方契约的六个导出（全部零参数） ---------------- */

__attribute__((visibility("default"))) const char *qqhook_backend_version(void) {
  return QH_VERSION_STR;
}

__attribute__((visibility("default"))) int qqhook_is_loaded(void) {
  return g_loaded ? 1 : 0;
}

__attribute__((visibility("default"))) const char *qqhook_control_socket(void) {
  return g_control_path;
}

__attribute__((visibility("default"))) const char *qqhook_recv_socket(void) {
  return g_recv_path;
}

__attribute__((visibility("default"))) int qqhook_start_dynamic(void) {
  return start_service() ? 1 : 0;
}

__attribute__((visibility("default"))) int qqhook_stop_dynamic(void) {
  stop_service();
  return 1;
}

/* ---------------- 全量卸载：连镜像一起放掉 ---------------- */
/* 关键难点：不能"在自己的代码里调 dlclose，然后返回"——返回那一刻这条指令所在的页
   已经被 unmap 了。SnowNative 的解法是"朴素 pthread + 等基址消失"，我们也一样，
   但把调用点搬到 libc：直接拿 dlclose 当线程入口函数，
   这样 dlclose 返回后执行流在 libc 的 start_thread 里，永远不会再回到本镜像。 */
__attribute__((visibility("default"))) int qqhook_unload_dynamic(void) {
  stop_service();                      /* 钩子还原 + socket 关闭 + 线程 join 都在里面 */

  /* 拿自己的路径：从 /proc/self/maps 里找映射了 qqhook 的那一行，
     比 dladdr 省事（Dl_info 要 _GNU_SOURCE，跟现有头文件顺序打架）。 */
  static char 路径[512] = {0};
  if (自己的路径(路径, sizeof 路径) != 0 || !路径[0]) {
    qlog("[全卸载] maps 里没找到自己的映射");
    return 0;
  }
  void *句柄 = dlopen(路径, RTLD_LAZY | RTLD_NOLOAD);
  if (!句柄) {
    /* 半卸载：钩子已还原、socket 已关、线程已收尾，就是镜像放不掉
     * （载入之后那个 .so 被重新编译覆盖过，路径对不上）。
     * 这不算失败 —— 新载荷按内容哈希取名、路径不同，照样能挂。 */
    qlog("[全卸载] 镜像放不掉：%s", dlerror());
    qlog("[全卸载] 已还原钩子并断开通道 · 镜像留着不影响挂新载荷");
    return 1;
  }
  void *(*dlclose_fn)(void *) = (void *(*)(void *))dlsym(RTLD_DEFAULT, "dlclose");
  if (!dlclose_fn) {
    qlog("[全卸载] 找不到 dlclose");
    return 0;
  }
  pthread_t t;
  if (pthread_create(&t, NULL, dlclose_fn, 句柄) != 0) {
    qlog("[全卸载] 起不来释放线程，退化成半卸载");
    return 0;
  }
  pthread_detach(t);
  qlog("[全卸载] 已交给 libc 线程释放镜像 %s", 路径);
  return 1;
}

/* ---------------- LD_PRELOAD 构造函数 ---------------- */

static void *bootstrap_main(void *arg) {
  (void)arg;
  if (start_service()) qlog("载荷已就位（pid=%d）", (int)getpid());
  return NULL;
}

__attribute__((constructor)) static void qh_on_load(void) {
  const char *off = getenv("QQHOOK_DISABLE");
  if (off && *off && strcmp(off, "0") != 0) return;
  if (!is_qq_main_process()) return;

  /* 不再初始化桥接 —— 一条 JS 线程都不碰。
   * 原因：桥接要改 napi_wrap 的 GOT 槽、在 QQ 的 JS 线程上执行脚本，
   * 事后注入时属于"初始化已过还硬塞"，实测会把 QQ 带崩（SEGV）。
   * SnowNative 的做法是纯原生、完全不进 JS 上下文，我们照它来。
   * 需要 JS 那套（只有 LD_PRELOAD 提前挂载的场景）就单独编一个版本，别混在这个里。 */

  pthread_t t;
  if (pthread_create(&t, NULL, bootstrap_main, NULL) == 0) pthread_detach(t);
}
