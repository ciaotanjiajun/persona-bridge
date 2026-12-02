/*
 * 锚点.c —— QQ 版本自适应的锚点发现引擎
 *
 * 设计目标：QQ 换版本不用改代码也能把协议端跑起来。
 * 做法不是「记住一种写法」，而是给每个锚点准备一条**由严到宽的阶梯**，
 * 逐级降级尝试，并把「降到了第几级」如实报出来。
 *
 * 三条通道：
 *   甲 导出符号  wrapper.node 有 885 个 .dynsym 导出，Itanium 改编名里
 *                标识符是原样保留的，所以按「标识符子序列」匹配就足够稳，
 *                连命名空间/类名变更都不怕。
 *   乙 字符串反查 方法名/日志模板在 .rodata，先定位字符串，再在 .text 里
 *                扫 48 8d/8b 的 RIP 相对寻址，谁引用它就是目标函数。
 *   丙 RTTI      typeinfo 的 __name 指针靠 .rela.dyn 的 R_X86_64_RELATIVE
 *                在加载时填写，所以要在重定位表里按 r_addend 反查。
 */
#include "公共.h"
#include "锚点.h"

#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define MAX_SECT 64
#define MAX_STR_CAND 256
#define MAX_TARGETS 1024
#define MAX_XREFS 8192
#define MAX_FDE 400000

/* ---------------- 轻量 ELF64 ---------------- */

typedef struct {
  char name[24];
  uint32_t type;
  uint64_t addr, off, size;
} qh_sect;

typedef struct {
  const uint8_t *map;
  size_t size;
  qh_sect sec[MAX_SECT];
  int nsec;
  const qh_sect *text, *rodata, *dynsym, *dynstr, *datarelro, *reladyn, *ehframehdr;
} qh_elf;

static int elf_load(qh_elf *e, const char *path) {
  memset(e, 0, sizeof(*e));
  int fd = open(path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return -1;
  struct stat st;
  if (fstat(fd, &st) != 0 || st.st_size <= 0) { close(fd); return -1; }
  uint8_t *m = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
  close(fd);
  if (m == MAP_FAILED) return -1;
  e->map = m;
  e->size = (size_t)st.st_size;

  if (e->size < 64 || memcmp(m, "\177ELF", 4) != 0 || m[4] != 2) goto bad;

  uint64_t shoff;
  uint16_t shentsize, shnum, shstrndx;
  memcpy(&shoff, m + 0x28, 8);
  memcpy(&shentsize, m + 0x3a, 2);
  memcpy(&shnum, m + 0x3c, 2);
  memcpy(&shstrndx, m + 0x3e, 2);
  if (shnum > MAX_SECT || shoff + (uint64_t)shnum * shentsize > e->size) goto bad;

  uint64_t stroff = 0, strsize = 0;
  {
    uint64_t o = shoff + (uint64_t)shstrndx * shentsize;
    memcpy(&stroff, m + o + 24, 8);
    memcpy(&strsize, m + o + 32, 8);
  }
  if (stroff + strsize > e->size) goto bad;

  for (int i = 0; i < shnum && e->nsec < MAX_SECT; i++) {
    uint64_t o = shoff + (uint64_t)i * shentsize;
    uint32_t name_off, type;
    uint64_t addr, off, size;
    memcpy(&name_off, m + o, 4);
    memcpy(&type, m + o + 4, 4);
    memcpy(&addr, m + o + 16, 8);
    memcpy(&off, m + o + 24, 8);
    memcpy(&size, m + o + 32, 8);

    qh_sect *s = &e->sec[e->nsec];
    memset(s, 0, sizeof(*s));
    if (name_off < strsize) {
      const char *nm = (const char *)m + stroff + name_off;
      size_t len = strnlen(nm, strsize - name_off);
      if (len >= sizeof(s->name)) len = sizeof(s->name) - 1;
      memcpy(s->name, nm, len);
    }
    s->type = type; s->addr = addr; s->off = off; s->size = size;
    e->nsec++;
  }

  for (int i = 0; i < e->nsec; i++) {
    qh_sect *s = &e->sec[i];
    if (s->type == 8 /*NOBITS*/) continue;
    if (!strcmp(s->name, ".text")) e->text = s;
    else if (!strcmp(s->name, ".rodata")) e->rodata = s;
    else if (!strcmp(s->name, ".dynsym")) e->dynsym = s;
    else if (!strcmp(s->name, ".dynstr")) e->dynstr = s;
    else if (!strcmp(s->name, ".data.rel.ro")) e->datarelro = s;
    else if (!strcmp(s->name, ".rela.dyn")) e->reladyn = s;
    else if (!strcmp(s->name, ".eh_frame_hdr")) e->ehframehdr = s;
  }
  return (e->text && e->rodata && e->dynsym && e->dynstr) ? 0 : -1;

bad:
  munmap(m, e->size);
  memset(e, 0, sizeof(*e));
  return -1;
}

static void elf_unload(qh_elf *e) {
  if (e->map) munmap((void *)e->map, e->size);
  memset(e, 0, sizeof(*e));
}

static int va_in_text(const qh_elf *e, uint64_t va) {
  return e->text && va >= e->text->addr && va < e->text->addr + e->text->size;
}

/* ---------------- 甲：导出符号匹配 ---------------- */

/* 顺序子串匹配："MSFSDK|sharedInstance" 要求两者按序出现 */
static int match_idents(const char *sym, const char *pattern) {
  const char *p = sym;
  const char *seg = pattern;
  while (*seg) {
    const char *bar = strchr(seg, '|');
    size_t n = bar ? (size_t)(bar - seg) : strlen(seg);
    if (n == 0) break;
    char buf[96];
    if (n >= sizeof(buf)) return 0;
    memcpy(buf, seg, n);
    buf[n] = '\0';
    const char *hit = strstr(p, buf);
    if (!hit) return 0;
    p = hit + n;
    if (!bar) break;
    seg = bar + 1;
  }
  return 1;
}

/* 在整个 .dynsym 里找函数符号，返回命中数，最佳写入 best_* */
static int match_symbol(const qh_elf *e, const char *pattern, uint64_t *best_vaddr,
                        uint64_t *best_size, char *detail, size_t detail_cap) {
  size_t n = (size_t)(e->dynsym->size / 24);
  int hits = 0;
  for (size_t i = 0; i < n; i++) {
    uint64_t o = e->dynsym->off + i * 24;
    if (o + 24 > e->size) break;
    uint32_t name_off;
    uint16_t shndx;
    uint64_t val, sz;
    memcpy(&name_off, e->map + o, 4);
    memcpy(&shndx, e->map + o + 6, 2);
    memcpy(&val, e->map + o + 8, 8);
    memcpy(&sz, e->map + o + 16, 8);
    if (!name_off || name_off >= e->dynstr->size || shndx == 0) continue;
    if (!va_in_text(e, val)) continue;      /* 只认函数，滤掉数据/RTTI */
    if (sz == 0) continue;
    const char *nm = (const char *)e->map + e->dynstr->off + name_off;
    size_t max = (size_t)(e->dynstr->size - name_off);
    if (strnlen(nm, max) >= max) continue;
    if (!match_idents(nm, pattern)) continue;
    if (hits == 0) {
      if (best_vaddr) *best_vaddr = val;
      if (best_size) *best_size = sz;
      if (detail && detail_cap) snprintf(detail, detail_cap, "%s", nm);
    }
    hits++;
  }
  return hits;
}

/* ---------------- 乙：.rodata 字符串 + 交叉引用 ---------------- */

typedef struct {
  uint64_t vaddr;
  int rule;
  int exact;
} qh_str_cand;

/* 只认「纯标识符」形态的字符串。
 * .rodata 里混着大量改编类型名（...NSt2Cr10__funcIZN2nt10MSFService22SendSSORequestInternalE...），
 * 它们和真锚点共享同一段子串，不滤掉就会造成串档歧义。
 * 判据：全部字符属于 [A-Za-z0-9_.:-]，且不含改编名特征的片段。 */
static int looks_like_anchor_string(const uint8_t *s, size_t len) {
  if (len < 4 || len > 128) return 0;
  for (size_t i = 0; i < len; i++) {
    uint8_t c = s[i];
    int okc = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
              (c >= '0' && c <= '9') || c == '_' || c == '.' || c == ':' || c == '-' ||
              c == ' ' || c == '{' || c == '}' || c == '/' || c == ',';
    if (!okc) return 0;
  }
  /* 改编名特征：长度前缀 + N/Z 开头、St2Cr、__func、allocator、basic_string 等 */
  const char *bad[] = {"NSt", "St2Cr", "__func", "allocator", "basic_string",
                       "char_traits", "shared_ptr", "__impl", "ZN", "N2nt", NULL};
  char buf[129];
  memcpy(buf, s, len);
  buf[len] = '\0';
  for (int i = 0; bad[i]; i++)
    if (strstr(buf, bad[i])) return 0;
  /* 不能以数字开头（改编名里 10MSFService 这种） */
  if (s[0] >= '0' && s[0] <= '9') return 0;
  return 1;
}

/* 锚定匹配：只有这三种形态算命中。
 *   1 整串相等
 *   2 忽略大小写整串相等
 *   3 前缀相等且余下不超过 6 个字母数字（版本尾缀，如 V2 / _1）
 * 绝对不做「任意位置子串包含」——那会把 DecryptBodyFromMSFResponse
 * 当成 OnMSFResponse，静默绑错目标，比报缺失危险得多。
 * 返回 0 表示不命中。 */
static int str_match_mode(const uint8_t *s, size_t len, const char *needle) {
  size_t n = strlen(needle);
  if (n == 0) return 0;
  if (len == n && memcmp(s, needle, n) == 0) return 1;
  if (len == n && strncasecmp((const char *)s, needle, n) == 0) return 2;
  if (len > n && len - n <= 6 && memcmp(s, needle, n) == 0) {
    for (size_t i = n; i < len; i++) {
      uint8_t c = s[i];
      if (!((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') ||
            (c >= 'a' && c <= 'z') || c == '_'))
        return 0;
    }
    return 3;
  }
  return 0;
}

/* 在 .rodata 里枚举锚定命中 frag 的完整 C 字符串 */
static int find_str_cands(const qh_elf *e, const char *frag, int rule, int exact_only,
                          int strict_ident, qh_str_cand *out, int cap, int *total_strings) {
  int n = 0, total = 0;
  size_t flen = strlen(frag);
  if (!e->rodata || !flen) { if (total_strings) *total_strings = 0; return 0; }
  const uint8_t *b = e->map + e->rodata->off;
  size_t sz = (size_t)e->rodata->size;

  size_t i = 0;
  while (i < sz) {
    /* 跳到一个字符串起点 */
    while (i < sz && b[i] == 0) i++;
    size_t start = i;
    while (i < sz && b[i] != 0) i++;
    size_t len = i - start;
    if (len == 0 || len > 1024) continue;

    if (len < flen) continue;
    int mode = str_match_mode(b + start, len, frag);
    if (!mode) continue;
    if (strict_ident && !looks_like_anchor_string(b + start, len)) continue;

    total++;
    int exact = (mode == 1);
    if (exact_only && !exact) continue;
    if (n < cap) {
      out[n].vaddr = e->rodata->addr + start;
      out[n].rule = rule;
      out[n].exact = exact;
      n++;
    }
  }
  if (total_strings) *total_strings = total;
  return n;
}

/* 单趟扫 .text，收集引用任一目标字符串的指令地址 */
static int scan_xrefs(const qh_elf *e, const qh_str_cand *targets, int ntarget,
                      uint64_t *xref_va, int *xref_owner, int cap) {
  if (!e->text || ntarget <= 0) return 0;
  const uint8_t *t = e->map + e->text->off;
  size_t len = (size_t)e->text->size;
  uint64_t base = e->text->addr;
  int found = 0;

  for (size_t i = 0; i + 7 <= len && found < cap; i++) {
    uint8_t b0 = t[i];
    if (b0 != 0x48 && b0 != 0x4c) continue;
    uint8_t op = t[i + 1];
    if (op != 0x8d && op != 0x8b) continue;
    if ((t[i + 2] & 0xC7) != 0x05) continue;
    int32_t disp;
    memcpy(&disp, t + i + 3, 4);
    uint64_t insn = base + i;
    uint64_t target = insn + 7 + (int64_t)disp;
    for (int k = 0; k < ntarget; k++) {
      if (targets[k].vaddr != target) continue;
      xref_va[found] = insn;
      xref_owner[found] = k;
      found++;
      break;
    }
  }
  return found;
}

/* ---------------- 丙：RTTI typeinfo ---------------- */

static uint64_t find_typeinfo(const qh_elf *e, uint64_t name_va) {
  if (!e->reladyn || !e->datarelro) return 0;
  size_t n = (size_t)(e->reladyn->size / 24);
  for (size_t i = 0; i < n; i++) {
    uint64_t o = e->reladyn->off + i * 24;
    if (o + 24 > e->size) break;
    uint64_t r_off, r_info;
    int64_t r_add;
    memcpy(&r_off, e->map + o, 8);
    memcpy(&r_info, e->map + o + 8, 8);
    memcpy(&r_add, e->map + o + 16, 8);
    if ((uint32_t)(r_info & 0xffffffffu) != 8) continue; /* R_X86_64_RELATIVE */
    if ((uint64_t)r_add != name_va) continue;
    uint64_t ti = r_off - 8;
    if (ti >= e->datarelro->addr && ti < e->datarelro->addr + e->datarelro->size)
      return ti;
  }
  return 0;
}

/* ---------------- 规则表 ---------------- */

#define SYM 1
#define STR 2
#define RTTI 3

static const qh_rule g_rules[] = {
  /* 建会话 */
  {"CreateNTSessionShell", SYM,
   {"INTSessionShell|CreateNTSessionShell", "CreateNTSessionShell", "CreateNTSession", ""}, {NULL}},
  {"CreateGProSessionShell", SYM,
   {"IGProSessionShell|CreateGProSessionShell", "CreateGProSessionShell", "CreateGProSession", ""}, {NULL}},
  /* MSF 底座 */
  {"MSFSDK_sharedInstance", SYM,
   {"MSFSDK|sharedInstance", "sharedInstance", "sharedInst", ""}, {NULL}},
  {"MSFSDK_sendPacket", SYM,
   {"MSFSDK|sendPacket", "sendPacket", "sendPack", ""}, {NULL}},
  {"MSFSDK_isConnected", SYM,
   {"MSFSDK|isConnected", "isConnected", "isConnect", ""}, {NULL}},
  /* 发包 */
  {"SendSSORequestInternal", STR, {"", NULL},
   {"SendSSORequestInternal", "SendSSORequestIntern", "SSORequestInternal", NULL}},
  {"SendSSORequestWithECDH", STR, {"", NULL},
   {"SendSSORequestWithECDH", "SSORequestWithECDH", "WithECDH", NULL}},
  /* 收包 */
  {"OnMSFResponse", STR, {"", NULL},
   {"OnMSFResponse", "MSFResponse", "MSFResp", NULL}},
  {"registerMSFPushCmd", STR, {"", NULL},
   {"registerMSFPushCmd", "MSFPushCmd", "PushCmd", NULL}},
  /* 登录态 */
  {"LoginSuccessLog", STR, {"", NULL},
   {"LoginRequest OnLoginSuccess uin: {}", "OnLoginSuccess uin", "OnLoginSuccess", NULL}},
  /* 收包 / 发包入口 —— 来源：SnowNative 文档（GPL-3.0，方法参考，代码自写）
   * QQ 会自己打这两行日志，用它们定位比猜函数体稳得多：
   *   "MSF recv seq:{} cmd:{} data_size:{}, error_code:{}"  ← 收包总入口
   *     签名 f(this, packet_slot, error_code, seq)，rsi 指向 packet 指针
   *     packet +0x18 seq / +0x20 std::string 命令名 / +0x38 std::vector<u8>* 包体
   *   "msf.SendMsfRequest"  ← 发包路径 */
  {"MSFRecvDispatch", STR, {"", NULL},
   {"MSF recv seq:{} cmd:{} data_size:{}, error_code:{}",
    "MSF recv seq:{} cmd:{}", "MSF recv seq:", NULL}},
  {"MSFSendRequest", STR, {"", NULL},
   {"msf.SendMsfRequest", "SendMsfRequest", "SendMsfReq", NULL}},
  /* RTTI */
  {"MSFServiceRTTI", RTTI, {"", NULL},
   {"N2nt10MSFServiceE", "10MSFService", "MSFService", NULL}},
};

int qh_rule_count(void) { return (int)(sizeof(g_rules) / sizeof(g_rules[0])); }
const qh_rule *qh_rules(void) { return g_rules; }

/* ---------------- 发现引擎主体 ---------------- */

int qh_discover(const char *wrapper_path, qh_hit *out, int nrules, char *err, size_t err_cap) {
  qh_elf elf;
  if (elf_load(&elf, wrapper_path) != 0) {
    if (err) snprintf(err, err_cap, "无法解析 ELF：%s", wrapper_path);
    return -1;
  }
  if (nrules > qh_rule_count()) nrules = qh_rule_count();

  /* 先把所有字符串阶梯的候选收齐 —— 只收「最严一级能命中的」，逐级展开 */
  static qh_str_cand cands[MAX_STR_CAND];
  static int cand_rule[MAX_STR_CAND];
  int ncand = 0;
  int rule_rung[MAX_STR_CAND];   /* 该候选来自哪一级阶梯 */

  for (int r = 0; r < nrules && ncand < MAX_STR_CAND; r++) {
    if (g_rules[r].type == SYM) continue;
    for (int rung = 0; g_rules[r].needles[rung] && ncand < MAX_STR_CAND; rung++) {
      qh_str_cand tmp[MAX_STR_CAND];
      int tot = 0;
      /* 第 0 级要求整串相等；后续级别允许串内包含 */
      int n = find_str_cands(&elf, g_rules[r].needles[rung], r, rung == 0,
                             g_rules[r].type != RTTI, tmp, MAX_STR_CAND, &tot);
      if (n == 0) continue;
      for (int k = 0; k < n && ncand < MAX_STR_CAND; k++) {
        /* 同一地址不同档位只留最严的那次 */
        int dup = 0;
        for (int q = 0; q < ncand; q++)
          if (cands[q].vaddr == tmp[k].vaddr) { dup = 1; break; }
        if (dup) continue;
        cands[ncand] = tmp[k];
        cand_rule[ncand] = r;
        rule_rung[ncand] = rung;
        ncand++;
      }
    }
  }

  static uint64_t xref_va[MAX_XREFS];
  static int xref_owner[MAX_XREFS];
  int nxref = scan_xrefs(&elf, cands, ncand, xref_va, xref_owner, MAX_XREFS);

  /* 逐条锚点定夺 */
  for (int r = 0; r < nrules; r++) {
    qh_hit *h = &out[r];
    memset(h, 0, sizeof(*h));
    h->name = g_rules[r].name;

    if (g_rules[r].type == SYM) {
      for (int rung = 0; g_rules[r].idents[rung][0] && rung < 5; rung++) {
        char detail[128] = {0};
        uint64_t v = 0, sz = 0;
        int hits = match_symbol(&elf, g_rules[r].idents[rung], &v, &sz, detail, sizeof(detail));
        if (hits <= 0) continue;
        if (hits > 1) { /* 多候选不采信，继续往宽了试 */
          h->ambiguous = hits;
          h->guess_vaddr = v;
          continue;
        }
        h->method = rung == 0 ? QH_METHOD_SYM_IDENTS : QH_METHOD_SYM_IDENTS;
        h->rung = rung;
        h->vaddr = v;
        h->size = sz;
        h->cand_symbols = hits;
        snprintf(h->detail, sizeof(h->detail), "%s", detail);
        break;
      }
      continue;
    }

    if (g_rules[r].type == RTTI) {
      /* 同样按档位由严到宽，且该档位必须唯一命中一个能解出 typeinfo 的串 */
      for (int rung = 0; g_rules[r].needles[rung] && rung < 5; rung++) {
        int cnt = 0;
        uint64_t only_ti = 0, only_str = 0;
        for (int k = 0; k < ncand; k++) {
          if (cand_rule[k] != r || rule_rung[k] != rung) continue;
          uint64_t ti = find_typeinfo(&elf, cands[k].vaddr);
          if (!ti) continue;
          cnt++;
          only_ti = ti;
          only_str = cands[k].vaddr;
        }
        if (cnt == 1) {
          h->method = QH_METHOD_RTTI;
          h->rung = rung;
          h->vaddr = only_ti;
          h->str_vaddr = only_str;
          h->cand_strings = 1;
          snprintf(h->detail, sizeof(h->detail), "typeinfo@0x%lx", (unsigned long)only_ti);
          break;
        }
        if (cnt > 1) { h->ambiguous = cnt; h->guess_vaddr = only_ti; }
      }
      continue;
    }

    /* 字符串类：按档位由严到宽逐级尝试。
     * 采信条件（必须同时满足，宁可报缺失也不猜）：
     *   该档位在 .rodata 里**唯一**命中一个纯标识符字符串，且它至少有 1 处交叉引用。
     * 命中多个 → 记歧义，继续往宽了试；一个都没有 → 也继续。
     */
    {
      int accepted = 0, saw_ambig = 0, saw_zero = 0;
      uint64_t guess = 0;
      int guess_xrefs = 0;

      for (int rung = 0; g_rules[r].needles[rung] && rung < 5 && !accepted; rung++) {
        int idx[MAX_STR_CAND];
        int cnt = 0;
        for (int k = 0; k < ncand && cnt < MAX_STR_CAND; k++)
          if (cand_rule[k] == r && rule_rung[k] == rung) idx[cnt++] = k;
        if (cnt == 0) continue;

        /* 该档位下各候选的交叉引用数 */
        int withref = 0, only = -1, only_cnt = 0;
        for (int t = 0; t < cnt; t++) {
          int c = 0;
          for (int j = 0; j < nxref; j++) if (xref_owner[j] == idx[t]) c++;
          if (c > 0) { withref++; if (only < 0) only = idx[t]; only_cnt = c; }
          if (c > guess_xrefs) {
            guess_xrefs = c;
            for (int j = 0; j < nxref; j++)
              if (xref_owner[j] == idx[t]) { guess = xref_va[j]; break; }
          }
        }

        if (cnt == 1 && withref == 1) {
          uint64_t fn = 0;
          for (int j = 0; j < nxref; j++)
            if (xref_owner[j] == only) { fn = xref_va[j]; break; }
          if (fn) {
            h->method = cands[only].exact ? QH_METHOD_STR_EXACT : QH_METHOD_STR_PART;
            h->rung = rung;
            h->vaddr = fn;
            h->str_vaddr = cands[only].vaddr;
            h->cand_strings = 1;
            h->xref_count = only_cnt;
            snprintf(h->detail, sizeof(h->detail), "%s", g_rules[r].needles[rung]);
            accepted = 1;
          }
        } else if (cnt > 1) {
          saw_ambig = cnt;
        } else {
          saw_zero = 1;
        }
      }

      if (!accepted) {
        h->ambiguous = saw_ambig;
        h->guess_vaddr = guess;
        h->cand_strings = saw_ambig ? saw_ambig : 0;
        if (saw_ambig) snprintf(h->detail, sizeof(h->detail), "歧义%d", saw_ambig);
        else if (saw_zero) snprintf(h->detail, sizeof(h->detail), "有串无引用");
      }
    }
  }

  elf_unload(&elf);
  return 0;
}

/* ---------------- 符号指纹 ---------------- */

int qh_fingerprint(const char *wrapper_path, uint64_t *out) {
  qh_elf e;
  if (elf_load(&e, wrapper_path) != 0) return -1;
  uint64_t h = 1469598103934665603ULL; /* FNV-1a 64 */
  const qh_sect *parts[2] = {e.dynstr, e.dynsym};
  for (int p = 0; p < 2; p++) {
    const qh_sect *s = parts[p];
    if (!s) continue;
    const uint8_t *b = e.map + s->off;
    for (uint64_t i = 0; i < s->size; i++) {
      h ^= b[i];
      h *= 1099511628211ULL;
    }
  }
  elf_unload(&e);
  if (out) *out = h;
  return 0;
}

/* ---------------- 函数入口回溯 ---------------- */

/* DWARF 编码值解码：返回 0 成功 */
static int enc_read(const uint8_t *p, const uint8_t *end, uint8_t enc,
                    uint64_t *val, const uint8_t **next) {
  uint8_t fmt = enc & 0x0f;
  int64_t v = 0;
  if (fmt == 0x01) { /* uleb128 */
    uint64_t r = 0; int sh = 0;
    while (p < end) { uint8_t b = *p++; r |= (uint64_t)(b & 0x7f) << sh; if (!(b & 0x80)) break; sh += 7; }
    v = (int64_t)r;
  } else if (fmt == 0x09) { /* sleb128 */
    int64_t r = 0; int sh = 0; uint8_t b;
    do { if (p >= end) return -1; b = *p++; r |= (int64_t)(b & 0x7f) << sh; sh += 7; } while (b & 0x80);
    if (sh < 64 && (b & 0x40)) r |= -((int64_t)1 << sh);
    v = r;
  } else if (fmt == 0x02) { if (p + 2 > end) return -1; uint16_t x; memcpy(&x, p, 2); p += 2; v = (int64_t)x; }
  else if (fmt == 0x0a) { if (p + 2 > end) return -1; int16_t x; memcpy(&x, p, 2); p += 2; v = x; }
  else if (fmt == 0x03) { if (p + 4 > end) return -1; uint32_t x; memcpy(&x, p, 4); p += 4; v = (int64_t)(uint64_t)x; }
  else if (fmt == 0x0b) { if (p + 4 > end) return -1; int32_t x; memcpy(&x, p, 4); p += 4; v = x; }
  else if (fmt == 0x04) { if (p + 8 > end) return -1; uint64_t x; memcpy(&x, p, 8); p += 8; v = (int64_t)x; }
  else if (fmt == 0x0c) { if (p + 8 > end) return -1; int64_t x; memcpy(&x, p, 8); p += 8; v = x; }
  else return -1;
  *val = (uint64_t)v;
  if (next) *next = p;
  return 0;
}

static void enc_apply(uint8_t enc, uint64_t base, uint64_t *val) {
  uint8_t app = enc & 0x70;
  if (app == 0x10) *val += base;                       /* pcrel */
  else if (app == 0x30) *val += base;                  /* datarel */
  /* 0x00 = abs，不做处理 */
}

/* 构建 .eh_frame_hdr 二分查找表 */
typedef struct { uint64_t start; uint64_t fde; } qh_fde;

static int build_fde_table(const qh_elf *e, qh_fde *tab, int cap) {
  if (!e->ehframehdr) return 0;
  const uint8_t *b = e->map + e->ehframehdr->off;
  const uint8_t *end = b + e->ehframehdr->size;
  if (e->ehframehdr->size < 4) return 0;
  if (b[0] != 1) return 0;
  uint8_t eh_ptr_enc = b[1], cnt_enc = b[2], tab_enc = b[3];
  const uint8_t *p = b + 4;

  /* 跳过 .eh_frame 指针 */
  uint64_t dummy;
  if (eh_ptr_enc != 0xff) {
    if (enc_read(p, end, eh_ptr_enc, &dummy, &p) != 0) return 0;
  }
  uint64_t count = 0;
  if (enc_read(p, end, cnt_enc, &count, &p) != 0) return 0;
  if (count == 0 || count > MAX_FDE) return 0;

  /* datarel 的基准是 .eh_frame_hdr 起始地址 */
  uint64_t base = e->ehframehdr->addr;
  uint8_t fmt = tab_enc & 0x0f;
  int esz = (fmt == 0x03 || fmt == 0x0b) ? 4 : (fmt == 0x04 || fmt == 0x0c) ? 8 : 0;
  if (esz == 0) return 0;
  if ((uint64_t)(end - p) < count * (uint64_t)esz * 2) return 0;

  int n = 0;
  const uint8_t *q = p;
  for (uint64_t i = 0; i < count && n < cap; i++) {
    uint64_t s = 0, f = 0;
    if (enc_read(q, end, tab_enc, &s, &q) != 0) break;
    if (enc_read(q, end, tab_enc, &f, &q) != 0) break;
    enc_apply(tab_enc, base, &s);
    enc_apply(tab_enc, base, &f);
    tab[n].start = s;
    tab[n].fde = f;
    n++;
  }

  /* 自检：条目必须落在 .text 内，否则说明基准算错了 */
  int inside = 0;
  for (int i = 0; i < n; i++) if (va_in_text(e, tab[i].start)) inside++;
  if (n > 0 && inside * 2 < n) { /* 换基准再试一次 */
    uint64_t alt = e->ehframehdr->addr + (uint64_t)(p - b);
    q = p; n = 0;
    for (uint64_t i = 0; i < count && n < cap; i++) {
      uint64_t s = 0, f = 0;
      if (enc_read(q, end, tab_enc, &s, &q) != 0) break;
      if (enc_read(q, end, tab_enc, &f, &q) != 0) break;
      enc_apply(tab_enc, alt, &s);
      enc_apply(tab_enc, alt, &f);
      tab[n].start = s; tab[n].fde = f; n++;
    }
  }
  return n;
}

static uint64_t lookup_entry(const qh_fde *tab, int n, uint64_t pc) {
  int lo = 0, hi = n - 1, best = -1;
  while (lo <= hi) {
    int mid = (lo + hi) / 2;
    if (tab[mid].start <= pc) { best = mid; lo = mid + 1; }
    else hi = mid - 1;
  }
  if (best < 0) return 0;
  return tab[best].start;
}

/* 兜底：向前回溯函数序言。endbr64( f3 0f 1e fa ) 或 push rbp（前面是填充） */
static uint64_t scan_prologue(const qh_elf *e, uint64_t pc) {
  if (!va_in_text(e, pc)) return 0;
  uint64_t base = e->text->addr;
  size_t off = (size_t)(pc - base);
  const uint8_t *t = e->map + e->text->off;
  size_t lim = off > 8192 ? off - 8192 : 0;
  for (size_t i = off; i > lim; i--) {
    if (i >= 4 && t[i - 4] == 0xf3 && t[i - 3] == 0x0f && t[i - 2] == 0x1e && t[i - 1] == 0xfa)
      return base + (i - 4);
    if (t[i] == 0x55 && i + 3 < (size_t)e->text->size &&
        t[i + 1] == 0x48 && t[i + 2] == 0x89 && t[i + 3] == 0xe5) {
      if (i == 0 || t[i - 1] == 0xcc || t[i - 1] == 0x90 || t[i - 1] == 0xc3)
        return base + i;
    }
  }
  return 0;
}

int qh_resolve_func_starts(const char *wrapper_path, const uint64_t *pcs,
                           uint64_t *out, int n) {
  if (n <= 0) return 0;
  qh_elf e;
  if (elf_load(&e, wrapper_path) != 0) return 0;

  static qh_fde tab[MAX_FDE];
  int ntab = build_fde_table(&e, tab, MAX_FDE);
  if (getenv("QH_DEBUG")) {
    fprintf(stderr, "[dbg] eh_frame_hdr=%p text=0x%lx ntab=%d\n",
            (const void *)e.ehframehdr, (unsigned long)(e.text ? e.text->addr : 0), ntab);
    for (int i = 0; i < 3 && i < ntab; i++)
      fprintf(stderr, "[dbg]  entry[%d] start=0x%lx fde=0x%lx\n", i,
              (unsigned long)tab[i].start, (unsigned long)tab[i].fde);
  }

  int ok = 0;
  for (int i = 0; i < n; i++) {
    out[i] = 0;
    if (!va_in_text(&e, pcs[i])) continue;
    if (ntab > 0) out[i] = lookup_entry(tab, ntab, pcs[i]);
    if (!out[i]) out[i] = scan_prologue(&e, pcs[i]);
    if (out[i]) ok++;
  }
  elf_unload(&e);
  return ok;
}

/* ---------------- 候选建议 ---------------- */

int qh_suggest(const char *wrapper_path, const char *frag, char *buf, size_t cap, int max) {
  if (buf && cap) buf[0] = '\0';
  qh_elf e;
  if (elf_load(&e, wrapper_path) != 0) return 0;
  if (!frag || !*frag) { elf_unload(&e); return 0; }

  /* 用包含关系宽扫（仅用于建议，绝不参与自动采信） */
  static qh_str_cand cands[MAX_STR_CAND];
  int ncand = 0;
  {
    const uint8_t *b = e.map + e.rodata->off;
    size_t sz = (size_t)e.rodata->size, flen = strlen(frag);
    size_t i = 0;
    while (i < sz && ncand < MAX_STR_CAND) {
      while (i < sz && b[i] == 0) i++;
      size_t st = i;
      while (i < sz && b[i] != 0) i++;
      size_t len = i - st;
      if (len < 4 || len > 128) continue;
      if (!looks_like_anchor_string(b + st, len)) continue;
      int found = 0;
      for (size_t k = 0; k + flen <= len; k++)
        if (b[st + k] == (uint8_t)frag[0] && !memcmp(b + st + k, frag, flen)) { found = 1; break; }
      if (!found) continue;
      cands[ncand].vaddr = e.rodata->addr + st;
      cands[ncand].rule = 0;
      cands[ncand].exact = (len == flen);
      ncand++;
    }
  }
  if (ncand == 0) { elf_unload(&e); return 0; }

  static uint64_t xv[MAX_XREFS];
  static int xo[MAX_XREFS];
  int nx = scan_xrefs(&e, cands, ncand, xv, xo, MAX_XREFS);

  int n = 0;
  size_t used = 0;
  for (int k = 0; k < ncand && n < max; k++) {
    int cnt = 0;
    uint64_t fn = 0;
    for (int j = 0; j < nx; j++)
      if (xo[j] == k) { cnt++; if (!fn) fn = xv[j]; }
    if (cnt == 0) continue;

    /* 取出字符串原文 */
    const uint8_t *b = e.map + e.rodata->off;
    size_t off = (size_t)(cands[k].vaddr - e.rodata->addr);
    char text[80] = {0};
    size_t l = strnlen((const char *)b + off, sizeof(text) - 1);
    memcpy(text, b + off, l);

    int w = snprintf(buf + used, cap > used ? cap - used : 0,
                     "    候选：%-40s 引用%d处  函数0x%lx\n", text, cnt, (unsigned long)fn);
    if (w <= 0) break;
    used += (size_t)w;
    if (used >= cap) break;
    n++;
  }
  elf_unload(&e);
  return n;
}

/* ---------------- 运行时基址 ---------------- */

uint64_t qh_module_base(const char *basename_hint) {
  FILE *f = fopen("/proc/self/maps", "r");
  if (!f) return 0;
  char line[4096];
  uint64_t best = 0;
  while (fgets(line, sizeof(line), f)) {
    if (!strstr(line, basename_hint)) continue;
    if (!strstr(line, "r--p") && !strstr(line, "r-xp")) continue;
    uint64_t start = strtoull(line, NULL, 16);
    if (start && (best == 0 || start < best)) best = start;
  }
  fclose(f);
  return best;
}

/* ---------------- 探针 CLI ---------------- */

#ifdef QH_ANCHOR_PROBE

static const char *method_name(int m) {
  switch (m) {
    case QH_METHOD_SYM_IDENTS: return "符号";
    case QH_METHOD_STR_EXACT: return "字符串";
    case QH_METHOD_STR_PART: return "字符串宽";
    case QH_METHOD_RTTI: return "RTTI";
    default: return "缺失";
  }
}

int main(int argc, char **argv) {
  const char *path = argc > 1 ? argv[1]
      : "/opt/apps/linux.qq.com/files/resources/app/wrapper.node";
  int n = qh_rule_count();
  qh_hit *hit = calloc((size_t)n, sizeof(*hit));
  char err[256] = {0};
  uint64_t fp = 0;

  if (qh_discover(path, hit, n, err, sizeof(err)) != 0) {
    fprintf(stderr, "%s\n", err);
    return 1;
  }
  qh_fingerprint(path, &fp);

  printf("模块：%s\n", path);
  printf("符号指纹：%016lx\n\n", (unsigned long)fp);
  printf("%-24s %-8s %-4s %-13s %s\n", "锚点", "方式", "档位", "文件内地址", "备注");
  printf("--------------------------------------------------------------------------------\n");

  int ok = 0, strict = 0;
  for (int i = 0; i < n; i++) {
    char note[128] = {0};
    if (hit[i].method == QH_METHOD_SYM_IDENTS)
      snprintf(note, sizeof(note), "%lu 字节  候选%d", (unsigned long)hit[i].size, hit[i].cand_symbols);
    else if (hit[i].method == QH_METHOD_RTTI)
      snprintf(note, sizeof(note), "typeinfo 已定位");
    else if (hit[i].method)
      snprintf(note, sizeof(note), "串%d 引用%d  %s", hit[i].cand_strings, hit[i].xref_count,
               hit[i].rung ? "(降级)" : "");
    if (hit[i].method) { ok++; if (hit[i].rung == 0) strict++; }

    printf("%-24s %-8s %-4d 0x%-11lx %s\n", hit[i].name, method_name(hit[i].method),
           hit[i].rung, (unsigned long)hit[i].vaddr, note);
  }

  printf("\n结果：%d/%d 命中，其中 %d 个走最严档\n", ok, n, strict);

  /* ---- 函数入口回溯自检 ----
   * 导出符号锚点的值是编译期已知的真实函数入口，
   * 拿它们当标尺：.eh_frame_hdr 反查必须得回同一个地址。
   * 字符串反查锚点只有 xref 指令地址，这里顺带把入口算出来。 */
  {
    uint64_t pcs[32], starts[32];
    int m = 0, sym_idx[32];
    for (int i = 0; i < n && m < 32; i++) {
      if (hit[i].method == QH_METHOD_SYM_IDENTS) { pcs[m] = hit[i].vaddr; sym_idx[m] = i; m++; }
    }
    int got = qh_resolve_func_starts(path, pcs, starts, m);
    printf("\n函数入口回溯（.eh_frame_hdr 标尺自检）：解析 %d/%d\n", got, m);
    int good = 0;
    for (int k = 0; k < m; k++) {
      int same = starts[k] == pcs[k];
      if (same) good++;
      printf("  %s %-24s 入口 0x%-10lx 反查 0x%-10lx %s\n",
             same ? "✓" : "✗", hit[sym_idx[k]].name,
             (unsigned long)pcs[k], (unsigned long)starts[k],
             same ? "" : "不一致");
    }
    printf("  标尺结果：%d/%d 一致%s\n", good, m, good == m ? "（回溯可信）" : "（需排查）");

    /* 字符串锚点：把 xref 地址修正成函数入口 */
    uint64_t xs[32], xf[32];
    int mx = 0, xi[32];
    for (int i = 0; i < n && mx < 32; i++) {
      if (hit[i].method == QH_METHOD_STR_EXACT || hit[i].method == QH_METHOD_STR_PART) {
        xs[mx] = hit[i].vaddr; xi[mx] = i; mx++;
      }
    }
    if (mx) {
      qh_resolve_func_starts(path, xs, xf, mx);
      printf("\n字符串锚点的 xref → 函数入口：\n");
      for (int k = 0; k < mx; k++)
        printf("  %-24s xref 0x%-10lx → 入口 0x%-10lx (%+ld)\n",
               hit[xi[k]].name, (unsigned long)xs[k], (unsigned long)xf[k],
               (long)(xs[k] - xf[k]));
    }
  }

  /* 未命中或歧义的，给出候选建议 */
  int suggested = 0;
  for (int i = 0; i < n; i++) {
    if (hit[i].method) continue;
    const qh_rule *r = &qh_rules()[i];
    const char *frag = NULL;
    for (int k = 0; r->needles[k] && k < 5; k++) frag = r->needles[k];
    if (!frag) continue;
    char buf[2048] = {0};
    int got = qh_suggest(path, frag, buf, sizeof(buf), 5);
    if (got <= 0) continue;
    if (!suggested) printf("\n以下锚点未确定，候选建议（人工确认后写进规则表）：\n");
    suggested = 1;
    printf("  [%s] %s\n", hit[i].name, hit[i].ambiguous ? "歧义" : "未命中");
    fputs(buf, stdout);
  }

  /* 能力门：缺哪个锚点就等于哪个功能不可用 */
  printf("能力评估：");
  struct { const char *need[3]; const char *label; } caps[] = {
    {{"MSFSDK_sharedInstance", "SendSSORequestInternal", "MSFSDK_sendPacket"}, "发包"},
    {{"OnMSFResponse", "registerMSFPushCmd", NULL}, "收包"},
    {{"LoginSuccessLog", "MSFServiceRTTI", NULL}, "登录态"},
  };
  for (size_t c = 0; c < sizeof(caps) / sizeof(caps[0]); c++) {
    int all = 1;
    for (int k = 0; k < 3 && caps[c].need[k]; k++) {
      int found = 0;
      for (int i = 0; i < n; i++)
        if (!strcmp(hit[i].name, caps[c].need[k]) && hit[i].method) found = 1;
      if (!found) all = 0;
    }
    printf(" %s=%s", caps[c].label, all ? "可用" : "不全");
  }
  printf("\n");
  free(hit);
  return ok == n ? 0 : 1;
}
#endif
