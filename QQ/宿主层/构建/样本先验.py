#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""样本先验.py —— 跨平台 wrapper.node 锚点存活体检（离线，不注入、不跑 QQ）

用途：拿到任意平台的 QQ 安装包，取出 wrapper.node / QQNT.dll，
      直接跑一遍，看 11 条锚点在那个平台上还剩几条，再决定值不值得移植。

自动识别格式：
    ELF64  → .dynsym/.dynstr/.rodata/.text（Linux，与 载荷层/锚点.c 等价）
    PE32+  → 导出表/导入表/可执行段/数据段（Windows）

规则检查三档，与 载荷层/锚点.c 的 g_rules 一一对应：
    SYM   符号表函数名匹配（阶梯：越靠前越严）      —— ELF 上有效
    STR   .rodata/.rdata 里完整 C 字符串 + .text 交叉引用 —— 双平台都有效
    RTTI  类型名匹配                              —— ELF 有效；MSVC 需另写

重要预期：PE 的导出表通常不含内部 C++ 符号，所以 5 条 SYM 规则在 Windows
          上大概率落空，必须改用「字符串交叉引用」或「机器码特征」定位。
          这本身就是本工具要回答的问题。

用法：
    python3 样本先验.py /path/to/wrapper.node
    python3 样本先验.py a.node b.dll --json
"""

import json
import os
import re
import struct
import sys

SYM, STR, RTTI = 1, 2, 3

# 与 载荷层/锚点.c 的 g_rules 同步；needles 按「严→宽」排列
RULES = [
    ("CreateNTSessionShell", SYM,
     ["INTSessionShell|CreateNTSessionShell", "CreateNTSessionShell", "CreateNTSession"]),
    ("CreateGProSessionShell", SYM,
     ["IGProSessionShell|CreateGProSessionShell", "CreateGProSessionShell", "CreateGProSession"]),
    ("MSFSDK_sharedInstance", SYM, ["MSFSDK|sharedInstance", "sharedInstance", "sharedInst"]),
    ("MSFSDK_sendPacket", SYM, ["MSFSDK|sendPacket", "sendPacket", "sendPack"]),
    ("MSFSDK_isConnected", SYM, ["MSFSDK|isConnected", "isConnected", "isConnect"]),
    ("SendSSORequestInternal", STR,
     ["SendSSORequestInternal", "SendSSORequestIntern", "SSORequestInternal"]),
    ("SendSSORequestWithECDH", STR,
     ["SendSSORequestWithECDH", "SSORequestWithECDH", "WithECDH"]),
    ("OnMSFResponse", STR, ["OnMSFResponse", "MSFResponse", "MSFResp"]),
    ("registerMSFPushCmd", STR, ["registerMSFPushCmd", "MSFPushCmd", "PushCmd"]),
    ("LoginSuccessLog", STR,
     ["LoginRequest OnLoginSuccess uin: {}", "OnLoginSuccess uin", "OnLoginSuccess"]),
    ("MSFServiceRTTI", RTTI, ["N2nt10MSFServiceE", "10MSFService", "MSFService"]),
]

CRITICAL_SYMBOL = "qq_magic_napi_register"

BAD_SUBSTR = ("NSt", "St2Cr", "__func", "allocator", "basic_string",
              "char_traits", "shared_ptr", "__impl", "ZN", "N2nt")


# ---------------------------------------------------------------- 通用

def match_idents(sym, pattern):
    """与 锚点.c match_idents 同义：'A|B' 表示先 A 后 B 的按序子串。"""
    pos = 0
    for seg in pattern.split("|"):
        if not seg:
            return False
        hit = sym.find(seg, pos)
        if hit < 0:
            return False
        pos = hit + len(seg)
    return True


def looks_like_anchor_string(s):
    if not 4 <= len(s) <= 128:
        return False
    for ch in s:
        o = ord(ch)
        if not ((65 <= o <= 90) or (97 <= o <= 122) or (48 <= o <= 57) or
                ch in "_.:- {}/,"):
            return False
    for bad in BAD_SUBSTR:
        if bad in s:
            return False
    return not s[0].isdigit()


def str_match_mode(s, needle):
    """1 整串相等 / 2 忽略大小写整串相等 / 3 前缀+≤6 个字母数字 / 0 不中。"""
    n = len(needle)
    if not n:
        return 0
    if len(s) == n and s == needle:
        return 1
    if len(s) == n and s.lower() == needle.lower():
        return 2
    if len(s) > n and len(s) - n <= 6 and s.startswith(needle):
        tail = s[n:]
        if all(c.isalnum() or c == "_" for c in tail):
            return 3
    return 0


def split_cstrings(blob):
    """把段当作 C 字符串序列切分，返回 [(段内偏移, 字符串须为 bytes)]。"""
    out = []
    i = 0
    size = len(blob)
    while i < size:
        while i < size and blob[i] == 0:
            i += 1
        start = i
        while i < size and blob[i] != 0:
            i += 1
        if i > start:
            out.append((start, blob[start:i]))
    return out


class Image:
    """平台无关的最小镜像视图：符号名、数据段、代码段、关键符号位置。"""

    fmt = "?"
    path = ""
    size = 0
    symbols = ()          # 函数符号名（仅 ELF 有）
    data_seg = b""        # .rodata / .rdata
    data_va = 0
    code_seg = b""        # .text
    code_va = 0
    exports = ()          # 导出名
    imports = ()          # 导入名（DLL 名:符号名）
    notes = []
    _cs = None            # 数据段字符串缓存（145MB 的 wrapper.node 不允许多趟切分）

    def cstrings(self):
        if self._cs is None:
            self._cs = split_cstrings(self.data_seg)
        return self._cs


# ---------------------------------------------------------------- ELF

class ElfImage(Image):
    fmt = "ELF64"

    def __init__(self, path, b):
        self.path, self.size = path, len(b)
        (self.data_seg, self.data_va, self.code_seg, self.code_va,
         sh_text_va, sh_text_sz) = b"", 0, b"", 0, 0, 0
        if b[:4] != b"\x7fELF" or b[4] != 2:
            raise ValueError("不是 ELF64")
        e_shoff, = struct.unpack_from("<Q", b, 0x28)
        e_shentsize, e_shnum = struct.unpack_from("<HH", b, 0x3A)
        shstrndx, = struct.unpack_from("<H", b, 0x3E)
        secs = {}
        for i in range(e_shnum):
            off = e_shoff + i * e_shentsize
            if off + 64 > len(b):
                break
            name, stype = struct.unpack_from("<II", b, off)
            addr, soff, ssize = struct.unpack_from("<QQQ", b, off + 16)
            link, = struct.unpack_from("<I", b, off + 40)
            ent, = struct.unpack_from("<Q", b, off + 56)
            secs[i] = dict(name_off=name, type=stype, addr=addr, off=soff,
                           size=ssize, link=link, entsize=ent)
        if not secs:
            raise ValueError("无节表")
        strtab = secs.get(shstrndx) or secs[0]
        names = {}
        for i, s in secs.items():
            e = b.find(b"\0", strtab["off"] + s["name_off"])
            names[i] = b[strtab["off"] + s["name_off"]:e].decode("utf-8", "replace")
        by_name = {v: k for k, v in names.items()}
        for nm in (".rodata", ".rdata"):
            if nm in by_name:
                s = secs[by_name[nm]]
                self.data_seg, self.data_va = b[s["off"]:s["off"] + s["size"]], s["addr"]
                break
        if ".text" in by_name:
            s = secs[by_name[".text"]]
            self.code_seg, self.code_va = b[s["off"]:s["off"] + s["size"]], s["addr"]
            sh_text_va, sh_text_sz = s["addr"], s["size"]
        syms, exps, imps = [], [], []
        if ".dynsym" in by_name:
            ds = secs[by_name[".dynsym"]]
            dstr = secs.get(ds["link"])
            if dstr:
                n = ds["size"] // 24
                for i in range(n):
                    o = ds["off"] + i * 24
                    if o + 24 > len(b):
                        break
                    name_off, = struct.unpack_from("<I", b, o)
                    shndx, = struct.unpack_from("<H", b, o + 6)
                    val, sz = struct.unpack_from("<QQ", b, o + 8)
                    if not name_off:
                        continue
                    e = b.find(b"\0", dstr["off"] + name_off)
                    nm = b[dstr["off"] + name_off:e].decode("utf-8", "replace")
                    if shndx == 0:
                        imps.append(nm)            # 未定义 → 就是导入项
                        continue
                    exps.append(nm)                # 已定义 → 就是导出项
                    if sz == 0 or not (sh_text_va <= val < sh_text_va + sh_text_sz):
                        continue
                    syms.append(nm)
        self.symbols = tuple(syms)
        self.exports = tuple(exps)
        self.imports = tuple(imps)


# ---------------------------------------------------------------- PE

class PeImage(Image):
    fmt = "PE32+"

    def __init__(self, path, b):
        self.path, self.size = path, len(b)
        self.data_seg, self.data_va, self.code_seg, self.code_va = b"", 0, b"", 0
        if b[:2] != b"MZ":
            raise ValueError("不是 PE")
        e_lfanew, = struct.unpack_from("<I", b, 0x3C)
        if b[e_lfanew:e_lfanew + 4] != b"PE\0\0":
            raise ValueError("PE 签名不对")
        coff = e_lfanew + 4
        _machine, nsec = struct.unpack_from("<HH", b, coff)
        size_opt, = struct.unpack_from("<H", b, coff + 16)
        opt = coff + 20
        magic, = struct.unpack_from("<H", b, opt)
        if magic == 0x20B:
            image_base, = struct.unpack_from("<Q", b, opt + 24)
            dd = opt + 112
        elif magic == 0x10B:
            image_base, = struct.unpack_from("<I", b, opt + 28)
            dd = opt + 96
            self.notes.append("这是 PE32（32 位），QQ NT 应为 x64")
        else:
            raise ValueError("未知 optional header magic")
        secs = []
        st = opt + size_opt
        for i in range(nsec):
            o = st + i * 40
            nm = b[o:o + 8].rstrip(b"\0").decode("latin1")
            vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", b, o + 8)
            chars, = struct.unpack_from("<I", b, o + 36)
            secs.append(dict(name=nm, va=vaddr, vsize=vsize, raw=rawsize,
                             ptr=rawptr, chars=chars))
        self.sections = secs

        def rva2off(rva):
            for s in secs:
                span = max(s["vsize"], s["raw"])
                if s["va"] <= rva < s["va"] + span:
                    d = rva - s["va"]
                    if d < s["raw"]:
                        return s["ptr"] + d
                    return None
            return None

        def sec_bytes(s):
            return b[s["ptr"]:s["ptr"] + min(s["raw"], s["vsize"] or s["raw"])]

        execs = [s for s in secs if s["chars"] & 0x20000000]
        datas = [s for s in secs if (s["chars"] & 0x40000000) and not (s["chars"] & 0x20000000)]
        if execs:
            s = max(execs, key=lambda x: x["raw"])
            self.code_seg, self.code_va = sec_bytes(s), image_base + s["va"]
        if datas:
            s = max(datas, key=lambda x: x["raw"])
            self.data_seg, self.data_va = sec_bytes(s), image_base + s["va"]
            self.notes.append("数据段取 .rdata 类（%s，%d 字节）" % (s["name"], s["raw"]))

        # 导出表
        exp_rva, exp_size = struct.unpack_from("<II", b, dd)
        exp = []
        if exp_rva and exp_size:
            off = rva2off(exp_rva)
            if off and off + 40 <= len(b):
                nnames, = struct.unpack_from("<I", b, off + 24)
                names_rva, = struct.unpack_from("<I", b, off + 32)
                noff = rva2off(names_rva)
                if noff:
                    for i in range(min(nnames, 60000)):
                        p = noff + i * 4
                        if p + 4 > len(b):
                            break
                        nrv, = struct.unpack_from("<I", b, p)
                        so = rva2off(nrv)
                        if so is None:
                            continue
                        e = b.find(b"\0", so, so + 512)
                        if e > so:
                            exp.append(b[so:e].decode("latin1"))
        self.exports = tuple(exp)

        # 导入表
        imp_rva, imp_size = struct.unpack_from("<II", b, dd + 8)
        self.import_dlls = []
        imps = []
        off = rva2off(imp_rva) if imp_rva else None
        if off:
            while off and off + 20 <= len(b):
                oft, _ts, _fc, name_rva, ft = struct.unpack_from("<IIIII", b, off)
                if not name_rva:
                    break
                no = rva2off(name_rva)
                dll = ""
                if no:
                    e = b.find(b"\0", no, no + 256)
                    dll = b[no:e].decode("latin1") if e > no else ""
                self.import_dlls.append(dll)
                thunk = oft or ft
                to = rva2off(thunk)
                step = 8 if magic == 0x20B else 4
                if to:
                    j = 0
                    while j < 100000:
                        p = to + j * step
                        if p + step > len(b):
                            break
                        val = int.from_bytes(b[p:p + step], "little")
                        if not val:
                            break
                        if not (val >> (step * 8 - 1)):
                            hn = rva2off(val & 0x7FFFFFFF)
                            if hn and hn + 2 < len(b):
                                e = b.find(b"\0", hn + 2, hn + 512)
                                if e > hn + 2:
                                    imps.append("%s!%s" % (dll, b[hn + 2:e].decode("latin1")))
                        j += 1
                off += 20
        self.imports = tuple(imps)


# ---------------------------------------------------------------- 检查

RIPREL = re.compile(rb"[\x48\x4c][\x8d\x8b][\x05\x0d\x15\x1d\x25\x2d\x35\x3d]")


def scan_xrefs(img, targets_va):
    """在代码段里找 lea/mov reg,[rip+disp] 指向目标字符串的次数（与 C 同法）。"""
    blob, base = img.code_seg, img.code_va
    hits = {}
    want = set(targets_va)
    unpack = struct.unpack_from
    for m in RIPREL.finditer(blob):
        i = m.start()
        tgt = base + i + 7 + unpack("<i", blob, i + 3)[0]
        if tgt in want:
            hits[tgt] = hits.get(tgt, 0) + 1
    return hits


def check_rule(img, name, kind, needles):
    res = dict(rule=name, kind={SYM: "SYM", STR: "STR", RTTI: "RTTI"}[kind],
               hit=False, rung=None, detail="", xrefs=0)
    if kind == SYM:
        for rung, pat in enumerate(needles):
            got = [s for s in img.symbols if match_idents(s, pat)]
            if got:
                res.update(hit=True, rung=rung, detail="%s（%d 个）" % (got[0], len(got)))
                return res
        res["detail"] = ("PE 无函数符号表" if img.fmt.startswith("PE")
                         else "符号未命中")
        return res

    strict = kind != RTTI
    strings = img.cstrings()
    for rung, needle in enumerate(needles):
        nb = needle.encode()
        cands = []
        for off, s in strings:
            if len(s) < len(nb):
                continue
            mode = str_match_mode(s.decode("latin1"), needle)
            if not mode:
                continue
            if strict and not looks_like_anchor_string(s.decode("latin1")):
                continue
            if rung == 0 and mode != 1:
                continue
            cands.append((off, s, mode))
        if not cands:
            continue
        exact = sum(1 for c in cands if c[2] == 1)
        vas = [img.data_va + c[0] for c in cands]
        xr = scan_xrefs(img, vas) if img.code_seg else {}
        res.update(hit=True, rung=rung, xrefs=sum(xr.values()),
                   detail="%d 个串（整串相等 %d）· 交叉引用 %d 处"
                          % (len(cands), exact, sum(xr.values())))
        return res
    res["detail"] = "数据段里没有这条字符串"
    return res


def report(path):
    with open(path, "rb") as f:
        b = f.read()
    img = ElfImage(path, b) if b[:4] == b"\x7fELF" else PeImage(path, b)
    out = dict(path=path, size=len(b), fmt=img.fmt,
               data_bytes=len(img.data_seg), code_bytes=len(img.code_seg),
               symbols=len(img.symbols), exports=len(img.exports),
               imports=len(img.imports), notes=img.notes, rules=[],
               critical_symbol=dict(name=CRITICAL_SYMBOL, where=None))
    for nm, kind, needles in RULES:
        out["rules"].append(check_rule(img, nm, kind, needles))
    if CRITICAL_SYMBOL in img.exports:
        out["critical_symbol"]["where"] = "导出表（本文件是注册方）"
    else:
        owner = sorted({i.split("!")[0] for i in img.imports
                        if i.split("!")[-1] == CRITICAL_SYMBOL and "!" in i})
        if any(i.split("!")[-1] == CRITICAL_SYMBOL for i in img.imports):
            out["critical_symbol"]["where"] = "导入表（本文件是使用方）" + (
                " ← " + ",".join(owner) if owner else "")
    return out


def main(argv):
    as_json = "--json" in argv
    files = [a for a in argv[1:] if not a.startswith("-")]
    if not files:
        print(__doc__.strip())
        return 2
    allrep = []
    rc = 0
    for p in files:
        if not os.path.isfile(p):
            print("跳过（不存在）:", p)
            continue
        try:
            r = report(p)
        except Exception as e:  # 解析失败要说人话，不吞掉
            print("解析失败 %s: %s" % (p, e))
            rc = 1
            continue
        allrep.append(r)
        if as_json:
            continue
        print("=" * 68)
        print("%s  [%s]  %.2f MB  数据段 %d KB / 代码段 %d KB"
              % (os.path.basename(p), r["fmt"], r["size"] / 1048576.0,
                 r["data_bytes"] // 1024, r["code_bytes"] // 1024))
        print("符号 %d · 导出 %d · 导入 %d" % (r["symbols"], r["exports"], r["imports"]))
        for note in r["notes"]:
            print("  备注:", note)
        cs = r["critical_symbol"]
        print("关键符号 %s: %s" % (cs["name"], cs["where"] or "❌ 未找到（这个文件用不上）"))
        print("-" * 68)
        hit = 0
        for x in r["rules"]:
            mark = "✅" if x["hit"] else "❌"
            hit += 1 if x["hit"] else 0
            rung = "" if x["rung"] is None else " [第%d档]" % (x["rung"] + 1)
            print("%s %-4s %-24s %s%s" % (mark, x["kind"], x["rule"], x["detail"], rung))
        print("-" * 68)
        print("锚点存活 %d/%d" % (hit, len(r["rules"])))
        sym_total = sum(1 for x in r["rules"] if x["kind"] == "SYM")
        sym_hit = sum(1 for x in r["rules"] if x["kind"] == "SYM" and x["hit"])
        if sym_hit < sym_total:
            print("注意：%d 条 SYM 规则未命中（%d/%d）。PE 上这是预期行为——"
                  "内部 C++ 符号不导出，需改用字符串交叉引用或机器码特征定位。"
                  % (sym_total - sym_hit, sym_hit, sym_total))
        if r["fmt"].startswith("PE") and r["rules"][-1]["kind"] == "RTTI" \
                and not r["rules"][-1]["hit"]:
            print("注意：RTTI 规则是按 Itanium ABI（GCC 风格 N2nt10MSFServiceE）写的，"
                  "MSVC 的类型名是 .?AV... 形态，PE 上要另写一条。")
    if as_json:
        print(json.dumps(allrep, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
