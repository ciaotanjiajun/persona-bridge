/*
 * 管道.c —— 帧编解码 + unix socket 双通道
 *
 * 帧布局（小端，40 字节头）：
 *   0 u32 magic | 4 u16 version | 6 u16 op | 8 u32 requestId
 *  12 i32 status| 16 u32 flags  | 20 u32 cmdLen | 24 u32 msgLen
 *  28 u32 bodyLen| 32 u64 value0
 * 载荷顺序：cmd(UTF-8) → msg(UTF-8) → body(裸字节)
 */
#include "公共.h"

#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

struct qh_conn {
  qh_handle fd;
  int recv_pipe;
  char pipe_name[256];
  pthread_mutex_t wlock;
};

/* ---------- 连接对象 ---------- */

qh_conn *qh_conn_new(qh_handle fd, const char *pipe_name, int recv_pipe) {
  qh_conn *c = calloc(1, sizeof(*c));
  if (!c) return NULL;
  c->fd = fd;
  c->recv_pipe = recv_pipe ? 1 : 0;
  /* 写超时：对端不读时宁可失败也不要永久阻塞（否则会拖死广播/读循环） */
  qh_通道设写超时(fd, 2);
  snprintf(c->pipe_name, sizeof(c->pipe_name), "%s", pipe_name ? pipe_name : "");
  if (pthread_mutex_init(&c->wlock, NULL) != 0) {
    free(c);
    return NULL;
  }
  return c;
}

void qh_conn_free(qh_conn *c) {
  if (!c) return;
  pthread_mutex_destroy(&c->wlock);
  free(c);
}

qh_handle qh_conn_fd(const qh_conn *c) { return c ? c->fd : QH_句柄无效; }
int qh_conn_is_recv(const qh_conn *c) { return c ? c->recv_pipe : 0; }

/* ---------- 读 ---------- */

static int read_exact(qh_handle fd, void *buf, size_t need) {
  uint8_t *p = (uint8_t *)buf;
  size_t got = 0;
  while (got < need) {
    ssize_t n = qh_通道读(fd, p + got, need - got);
    if (n == 0) return 1; /* EOF */
    if (n < 0) {
      if (errno == EINTR) continue;
      return -1;
    }
    got += (size_t)n;
  }
  return 0;
}

static uint32_t rd_u32(const uint8_t *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint16_t rd_u16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint64_t rd_u64(const uint8_t *p) {
  return (uint64_t)rd_u32(p) | ((uint64_t)rd_u32(p + 4) << 32);
}

int qh_conn_read_frame(qh_conn *c, qh_frame *out) {
  if (!c || !out) return -1;
  memset(out, 0, sizeof(*out));

  uint8_t hdr[QH_HEADER];
  int rc = read_exact(c->fd, hdr, sizeof(hdr));
  if (rc != 0) return rc;

  if (rd_u32(hdr) != QH_MAGIC) return -1;
  if (rd_u16(hdr + 4) != QH_VERSION) return -1;

  out->op = rd_u16(hdr + 6);
  out->request_id = rd_u32(hdr + 8);
  out->status = (int32_t)rd_u32(hdr + 12);
  out->flags = rd_u32(hdr + 16);
  uint32_t cmd_len = rd_u32(hdr + 20);
  uint32_t msg_len = rd_u32(hdr + 24);
  uint32_t body_len = rd_u32(hdr + 28);
  out->value0 = rd_u64(hdr + 32);

  if (cmd_len > QH_MAX_CMD || msg_len > QH_MAX_MSG || body_len > QH_MAX_BODY) return -1;

  if (cmd_len) {
    out->cmd = malloc((size_t)cmd_len + 1);
    if (!out->cmd) return -1;
    if ((rc = read_exact(c->fd, out->cmd, cmd_len)) != 0) goto fail;
    out->cmd[cmd_len] = '\0';
    out->cmd_len = cmd_len;
  }
  if (msg_len) {
    out->msg = malloc((size_t)msg_len + 1);
    if (!out->msg) goto fail;
    if ((rc = read_exact(c->fd, out->msg, msg_len)) != 0) goto fail;
    out->msg[msg_len] = '\0';
    out->msg_len = msg_len;
  }
  if (body_len) {
    out->body = malloc(body_len);
    if (!out->body) goto fail;
    if ((rc = read_exact(c->fd, out->body, body_len)) != 0) goto fail;
    out->body_len = body_len;
  }
  return 0;

fail:
  qh_frame_free(out);
  return rc == 1 ? 1 : -1;
}

void qh_frame_free(qh_frame *f) {
  if (!f) return;
  free(f->cmd);
  free(f->msg);
  free(f->body);
  memset(f, 0, sizeof(*f));
}

/* ---------- 写 ---------- */

static void wr_u32(uint8_t *p, uint32_t v) {
  p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}
static void wr_u16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void wr_u64(uint8_t *p, uint64_t v) {
  wr_u32(p, (uint32_t)v);
  wr_u32(p + 4, (uint32_t)(v >> 32));
}

static int write_all(qh_handle fd, const uint8_t *p, size_t len) {
  while (len) {
    ssize_t n = qh_通道写(fd, p, len);
    if (n < 0) {
      if (errno == EINTR) continue;
      return -1;
    }
    p += n;
    len -= (size_t)n;
  }
  return 0;
}

int qh_conn_send(qh_conn *c, const qh_frame *f) {
  if (!c || !f) return -1;

  size_t cmd_len = f->cmd ? (f->cmd_len ? f->cmd_len : strlen(f->cmd)) : 0;
  size_t msg_len = f->msg ? (f->msg_len ? f->msg_len : strlen(f->msg)) : 0;
  size_t body_len = f->body_len;
  size_t total = QH_HEADER + cmd_len + msg_len + body_len;

  uint8_t *buf = malloc(total);
  if (!buf) return -1;

  wr_u32(buf, QH_MAGIC);
  wr_u16(buf + 4, QH_VERSION);
  wr_u16(buf + 6, f->op);
  wr_u32(buf + 8, f->request_id);
  wr_u32(buf + 12, (uint32_t)f->status);
  wr_u32(buf + 16, f->flags);
  wr_u32(buf + 20, (uint32_t)cmd_len);
  wr_u32(buf + 24, (uint32_t)msg_len);
  wr_u32(buf + 28, (uint32_t)body_len);
  wr_u64(buf + 32, f->value0);

  size_t off = QH_HEADER;
  if (cmd_len) { memcpy(buf + off, f->cmd, cmd_len); off += cmd_len; }
  if (msg_len) { memcpy(buf + off, f->msg, msg_len); off += msg_len; }
  if (body_len) { memcpy(buf + off, f->body, body_len); off += body_len; }

  pthread_mutex_lock(&c->wlock);
  int rc = write_all(c->fd, buf, total);
  pthread_mutex_unlock(&c->wlock);

  free(buf);
  return rc;
}

/* ---------- 监听 ----------
 * 挪到 平台.c 了：POSIX 是 unix socket 文件，Windows 换成命名管道，
 * 上层（入口.c）只认 qh_通道监听 / qh_通道接受，不再写 accept4。 */

