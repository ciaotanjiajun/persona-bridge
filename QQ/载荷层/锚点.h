#ifndef QH_ANCHOR_H
#define QH_ANCHOR_H

#include <stddef.h>
#include <stdint.h>

/* 命中方式，同时也是「降级到了第几级」的证据 */
enum {
  QH_METHOD_MISS = 0,
  QH_METHOD_SYM_EXACT = 1,   /* 导出符号全名精确命中 */
  QH_METHOD_SYM_IDENTS = 2,  /* 导出符号按标识符子序列命中 */
  QH_METHOD_SYM_FUZZY = 3,   /* 导出符号按单片段模糊命中 */
  QH_METHOD_STR_EXACT = 4,   /* 字符串全串精确 + 交叉引用 */
  QH_METHOD_STR_PART = 5,    /* 字符串片段包含 + 交叉引用 */
  QH_METHOD_RTTI = 6         /* RTTI typeinfo 对象 */
};

typedef struct {
  const char *name;    /* 锚点名 */
  int type;            /* 1=符号 2=字符串 3=RTTI */
  /* 符号类：标识符子序列阶梯，由严到宽。空串结尾。 */
  const char *idents[5];
  /* 字符串类：.rodata 片段阶梯，由严到宽。NULL 结尾。 */
  const char *needles[5];
} qh_rule;

typedef struct {
  const char *name;
  int method;          /* QH_METHOD_* */
  int rung;            /* 用的是第几级阶梯，0=最严 */
  uint64_t vaddr;      /* 文件内虚拟地址 */
  uint64_t size;       /* 符号类才有 */
  uint64_t str_vaddr;  /* 字符串类：命中的字符串地址 */
  int cand_symbols;    /* 候选符号数，>1 说明有歧义 */
  int cand_strings;    /* 候选字符串数 */
  int xref_count;      /* 交叉引用数 */
  int ambiguous;       /* >0 表示该档位有歧义，未采信 */
  uint64_t guess_vaddr;/* 歧义时的首选猜测，仅供参考，不参与能力判定 */
  char detail[96];     /* 命中的片段 / 字符串内容摘要 */
} qh_hit;

/* 规则表 */
int qh_rule_count(void);
const qh_rule *qh_rules(void);

/* 对给定 wrapper.node 跑发现引擎，结果写入 out[nrules]。成功返回 0。 */
int qh_discover(const char *wrapper_path, qh_hit *out, int nrules, char *err, size_t err_cap);

/* 符号指纹：对 .dynsym + .dynstr 做 FNV-1a，用于识别「这是哪一版 QQ 的 wrapper」 */
int qh_fingerprint(const char *wrapper_path, uint64_t *out);

/* 锚点没找到时的候选建议：在 .rodata 里找「纯标识符且包含 frag」的字符串，
 * 连同它的交叉引用地址一并列出，供人工确认后写进规则表。
 * 返回建议条数，文本写入 buf。 */
int qh_suggest(const char *wrapper_path, const char *frag, char *buf, size_t cap, int max);

/* 把一批 .text 内的地址解析成所在函数的入口地址。
 * 优先走 .eh_frame_hdr 的二分查找表（等同调试器做法），
 * 表不可用时退回「向前回溯函数序言」的启发式。
 * 返回成功解析的条数。out 与 pcs 等长。 */
int qh_resolve_func_starts(const char *wrapper_path, const uint64_t *pcs,
                           uint64_t *out, int n);

/* 从 /proc/self/maps 求模块加载基址；找不到返回 0 */
uint64_t qh_module_base(const char *basename_hint);

#endif /* QH_ANCHOR_H */
