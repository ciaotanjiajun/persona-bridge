/*
 * 公共.h —— 协议原生层内部定义
 * 帧格式与 TS 侧 qq-hook-client.ts 逐字节对齐，见 ABI契约.md 第三节。
 */
#ifndef QH_PUBLIC_H
#define QH_PUBLIC_H

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

#include "平台.h"   /* 平台差异只在这一层：通道（socket/命名管道）、模块定位、导出宏 */

#define QH_MAGIC 0x31504851u /* "QHP1" */
#define QH_VERSION 1
#define QH_HEADER 40

/* op 枚举，与 PipeOp 一一对应 */
enum {
  QH_OP_HELLO = 1,
  QH_OP_SEND_REQUEST = 2,
  QH_OP_SEND_ACK = 3,
  QH_OP_SEND_REPLY = 4,
  QH_OP_ERROR = 5,
  QH_OP_RECV_PACKET = 6,
  QH_OP_LOGIN_STATE = 7
};

#define QH_FLAG_WANT_REPLY 1u
#define QH_FLAG_LOGGED_IN (1u << 2)

/* 单帧上限，防止恶意长度把进程打爆 */
#define QH_MAX_CMD (1u << 16)
#define QH_MAX_MSG (1u << 20)
#define QH_MAX_BODY (64u << 20)

typedef struct {
  uint16_t op;
  uint32_t request_id;
  int32_t status;
  uint32_t flags;
  uint64_t value0;
  char *cmd;
  size_t cmd_len;
  char *msg;
  size_t msg_len;
  uint8_t *body;
  size_t body_len;
} qh_frame;

/* ---------- 管道.c ---------- */

typedef struct qh_conn qh_conn;

/* 建立连接对象；pipe_name 用于 hello 帧的 msg 字段 */
qh_conn *qh_conn_new(qh_handle fd, const char *pipe_name, int recv_pipe);
void qh_conn_free(qh_conn *c);
qh_handle qh_conn_fd(const qh_conn *c);
int qh_conn_is_recv(const qh_conn *c);

/* 线程安全发送：整帧一次写出 */
int qh_conn_send(qh_conn *c, const qh_frame *f);

/* 阻塞读一帧；返回 0 成功，1 对端关闭，-1 错误 */
int qh_conn_read_frame(qh_conn *c, qh_frame *out);
void qh_frame_free(qh_frame *f);

/* 创建监听 unix socket（自动删除残留文件）；失败返回 -1 */

/* 日志（实现在 入口.c，全模块共用） */
void qh_logf(const char *fmt, ...);
const char *qh_runtime_dir(void);
void qh_kernel_report_state(void);
int qh_kernel_text(uint64_t *lo, uint64_t *hi);   /* 模块可执行段 [lo,hi) */
int qh_kernel_mod(uint64_t *lo, uint64_t *hi);    /* 模块整体（含虚表所在的 .data.rel.ro） */
int qh_hook_restore(void);
int qh_hook_install_ecdh(uint64_t 目标, char *err, size_t 容量);
extern uint64_t g_qh_tramp2;
extern int g_qh_ecdh_响;
int qh_hook_install_send(uint64_t 目标, char *err, size_t 容量);
extern uint64_t g_qh_tramp3;
extern int g_qh_send_响;
extern uint64_t g_qh_服务;
extern uint64_t g_qh_发上下文;   /* 选举出来的 service 指针 */
extern int g_qh_选中;
extern uint64_t g_qh_tramp;   /* 原函数入口（跳过我们的跳转） */   /* 卸载时把入口原字节写回去 */

/* ---------- 挂钩.c ---------- */
/* 在函数入口装内联跳转钩子；成功返回 0。会先校验序言，不符则拒绝。 */
int qh_hook_install(uint64_t 目标, char *err, size_t 容量);
int qh_hook_active(void);
uint64_t qh_hook_target(void);
uint64_t qh_hook_calls(void);   /* 被调了几次 */
uint64_t qh_hook_this(void);    /* 最近一次调用的 RDI（就是实例指针） */

/* 收包侧：OnMSFResponse */
int qh_hook_install_resp(uint64_t 目标, char *err, size_t 容量);
/* 收包总入口（靠 QQ 自己打的 "MSF recv seq:..." 日志定位），序言 17 字节 */
int qh_hook_install_recv(uint64_t 目标, char *err, size_t 容量);
/* 收包钩从 packet 头部读到的账号（QQ 自己填的，比 MSFSDK 那条死路靠谱） */
const char *qh_hook_resp_uin(void);
/* 挂钩里解析出包后交给内核，再由内核转给协议端（QH_OP_RECV_PACKET） */
void qh_kernel_emit_packet(uint64_t seq, int32_t error, const char *cmd,
                           const uint8_t *body, size_t n);
int qh_hook_resp_active(void);
uint64_t qh_hook_resp_calls(void);
extern volatile uint64_t g_qh_发包序号;
extern uint64_t g_qh_r_this, g_qh_r_a1, g_qh_r_a2, g_qh_r_a3, g_qh_r_a4;
extern volatile int g_qh_r_诊断;
extern uint8_t  g_qh_r_上下文[];
extern uint8_t  g_qh_包体[];     /* 最近一次抓到的包体 */
extern volatile size_t   g_qh_包体长;
extern volatile uint64_t g_qh_包序号;
extern char     g_qh_命令[];     /* 最近一次的命令串（按 {指针,长度} 解出的） */
extern uint8_t  g_qh_a1原始[];
extern uint64_t g_qh_头1[];
extern uint8_t  g_qh_上下文[];
extern uint64_t g_qh_头2[];
extern volatile int g_qh_诊断;

/* ---------- 挂钩.c 通用 ---------- */
int qh_hook_generic(uint64_t 目标, const uint8_t *期望, size_t 序言长, void *桩,
                    uint64_t *跳板槽, char *err, size_t 容量);

/* ---------- 桥接.c ---------- */
/* 在 QQ 主进程里钩 napi_create_string_utf8 拿到 napi_env，
 * 然后在 JS 线程上执行内嵌的 JS 桥。成功返回 0。 */
int qh_bridge_start(char *err, size_t 容量);
int qh_bridge_ran(void);
unsigned long qh_napi_calls(void);
void qh_bridge_log(const char *fmt, ...);

/* ---------- 内核.c ---------- */

/* 启动内核：解析锚点、找会话、装 hook。返回 0 表示已就绪。 */
int qh_kernel_start(void);
void qh_kernel_stop(void);

/* 查询登录态：1=已登录，0=未登录。uin_out 可为 NULL。 */
int qh_kernel_login_state(char *uin_out, size_t cap, uint64_t *uin_num);

/*
 * 发包：cmd 为 serviceCmd，body 为业务包体。
 * 同步返回；out 由调用方 free。成功返回 0。
 */
int qh_kernel_send(const char *cmd, const uint8_t *body, size_t body_len,
                   uint8_t **out, size_t *out_len, int32_t *err,
                   char *msg, size_t msg_cap);

/* 收到 QQ 上行包时的回调（由内核层在 hook 里调用） */
typedef void (*qh_packet_cb)(uint16_t seq, int32_t error, const char *cmd,
                             const char *uin, const uint8_t *body,
                             size_t body_len);
void qh_kernel_set_packet_cb(qh_packet_cb cb);
/* 进程内 HTTP 出站嗅探（嗅探.c）：给 libc 的 send/write 一族下同签名替身 */
void qh_嗅探起(void);

#endif /* QH_PUBLIC_H */
