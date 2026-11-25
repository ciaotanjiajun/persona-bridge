"""线格式层 —— protobuf 线格式（wire format）编解码。

对应上游 `packages/core/src/protobuf/wire.ts`，逐语义复刻。

特点：**不需要 .proto schema**。任意 protobuf 二进制都能解成一棵
「字段号 → 值」的树，再由上层的 schema 挑自己认识的字段。
这也是为什么我们能自己实现——QQ 的 NT 协议没有公开的 .proto，
上游也是靠这个通用解码器硬啃下来的。

三个必须照抄的语义细节（写错就会和 QQ 对不上）：
  1. 编码变长整数时，普通整数按**无符号 32 位**处理（上游是 `value >>> 0`）。
     所以 int32 的 -1 编出来是 4294967295，不是 10 字节的负数。
  2. int32 / uint32 解码分别是 32 位有符号 / 无符号截断。
  3. Fixed64 / Fixed32 解码是把原始字节当**小端整数**塞进 varint 字段。
"""

WireType_Varint = 0
WireType_Fixed64 = 1
WireType_LengthDelimited = 2
WireType_Fixed32 = 5

_MASK32 = 0xFFFFFFFF
_MASK64 = (1 << 64) - 1


class 线字段:
    __slots__ = ("字段号", "类型", "整数", "字节")

    def __init__(self, 字段号=0, 类型=WireType_Varint, 整数=0, 字节=b""):
        self.字段号 = 字段号
        self.类型 = 类型
        self.整数 = 整数
        self.字节 = 字节

    def __repr__(self):
        if self.类型 == WireType_LengthDelimited:
            return "<字段 %d: 长度分隔 %d 字节>" % (self.字段号, len(self.字节))
        return "<字段 %d: 类型%d 值%d>" % (self.字段号, self.类型, self.整数)


def 解变长整数(数据, 位置):
    """返回 (值, 用了几字节)；解不出来返回 None。最多 10 字节。"""
    结果 = 0
    n = len(数据)
    for i in range(10):
        if 位置 + i >= n:
            return None
        b = 数据[位置 + i]
        结果 |= (b & 0x7F) << (7 * i)
        if (b & 0x80) == 0:
            return 结果, i + 1
    return None


def 编变长整数(值, 输出):
    """值可以是 int / bool。普通整数按无符号 32 位处理（照抄上游 `>>> 0`）。"""
    if isinstance(值, bool):
        v = 1 if 值 else 0
    elif isinstance(值, int):
        v = (值 & _MASK32) if 值 >= 0 else (值 & _MASK64)
    else:
        v = int(值) & _MASK64
    if v < 0:
        v += 1 << 64
    if v > _MASK64:
        v &= _MASK64
    while v >= 0x80:
        输出.append((v & 0x7F) | 0x80)
        v >>= 7
    输出.append(v)


def 编变长整数32(值, 输出):
    """按无符号 32 位编。上游对「普通整数」就是这个口径（`value >>> 0`），
    int32 的 -1 编出来是 4294967295（5 字节），不是 10 字节的补码。"""
    v = int(值) & _MASK32
    while v >= 0x80:
        输出.append((v & 0x7F) | 0x80)
        v >>= 7
    输出.append(v)


def 编变长整数64(值, 输出):
    """按无符号 64 位编。上游对 BigInt 就是这个口径，负数走补码（10 字节）。"""
    v = int(值) & _MASK64
    while v >= 0x80:
        输出.append((v & 0x7F) | 0x80)
        v >>= 7
    输出.append(v)


def 编字段键(字段号, 类型, 输出):
    编变长整数((字段号 << 3) | 类型, 输出)


def _有符号32(v):
    v &= _MASK32
    return v - (1 << 32) if v & 0x80000000 else v


def _有符号64(v):
    v &= _MASK64
    return v - (1 << 64) if v & (1 << 63) else v


class 线消息:
    """解出来的字段集合。"""

    __slots__ = ("全部字段",)

    def __init__(self, 字段列表=None):
        self.全部字段 = 字段列表 or []

    @staticmethod
    def decode(数据):
        if not 数据:
            return None
        字段列表 = []
        位置 = 0
        n = len(数据)
        while 位置 < n:
            tag = 解变长整数(数据, 位置)
            if tag is None:
                break
            值, 用了 = tag
            位置 += 用了
            字段号 = 值 >> 3
            类型 = 值 & 0x07
            if 字段号 == 0:
                break
            f = 线字段(字段号, 类型)
            if 类型 == WireType_Varint:
                r = 解变长整数(数据, 位置)
                if r is None:
                    return None
                f.整数 = r[0]
                位置 += r[1]
            elif 类型 == WireType_Fixed64:
                if 位置 + 8 > n:
                    return None
                f.整数 = int.from_bytes(数据[位置:位置 + 8], "little")
                位置 += 8
            elif 类型 == WireType_Fixed32:
                if 位置 + 4 > n:
                    return None
                f.整数 = int.from_bytes(数据[位置:位置 + 4], "little")
                位置 += 4
            elif 类型 == WireType_LengthDelimited:
                r = 解变长整数(数据, 位置)
                if r is None:
                    return None
                长度 = r[0]
                位置 += r[1]
                if 位置 + 长度 > n:
                    return None
                f.字节 = bytes(数据[位置:位置 + 长度])
                位置 += 长度
            else:
                return None
            字段列表.append(f)
        return 线消息(字段列表)

    # ---- 单字段 ----
    def field(self, 号):
        for f in self.全部字段:
            if f.字段号 == 号:
                return f
        return None

    def has(self, 号):
        return self.field(号) is not None

    def 取变长(self, 号):
        f = self.field(号)
        return f.整数 if f is not None and f.类型 == WireType_Varint else None

    def 取整32(self, 号):
        v = self.取变长(号)
        return None if v is None else _有符号32(v)

    def 取无符32(self, 号):
        v = self.取变长(号)
        return None if v is None else (v & _MASK32)

    def 取整64(self, 号):
        v = self.取变长(号)
        return None if v is None else _有符号64(v)

    def 取无符64(self, 号):
        return self.取变长(号)

    def 取字符串(self, 号):
        f = self.field(号)
        if f is None or f.类型 != WireType_LengthDelimited:
            return None
        return f.字节.decode("utf-8", "replace")

    def 取字节(self, 号):
        f = self.field(号)
        return f.字节 if f is not None and f.类型 == WireType_LengthDelimited else None

    def 取子消息(self, 号):
        b = self.取字节(号)
        return None if b is None else 线消息.decode(b)

    # ---- 重复字段 ----
    def fields(self, 号):
        return [f for f in self.全部字段 if f.字段号 == 号]

    def 取重复变长(self, 号):
        结果 = []
        for f in self.全部字段:
            if f.字段号 != 号:
                continue
            if f.类型 == WireType_Varint:
                结果.append(f.整数)
            elif f.类型 == WireType_LengthDelimited:
                # packed 重复 varint
                位置 = 0
                while 位置 < len(f.字节):
                    r = 解变长整数(f.字节, 位置)
                    if r is None:
                        break
                    结果.append(r[0])
                    位置 += r[1]
        return 结果

    def 取重复字符串(self, 号):
        return [f.字节.decode("utf-8", "replace")
                for f in self.全部字段
                if f.字段号 == 号 and f.类型 == WireType_LengthDelimited]

    def 取重复字节(self, 号):
        return [f.字节 for f in self.fields(号) if f.类型 == WireType_LengthDelimited]

    def 取重复子消息(self, 号):
        结果 = []
        for f in self.全部字段:
            if f.字段号 == 号 and f.类型 == WireType_LengthDelimited:
                sub = 线消息.decode(f.字节)
                if sub is not None:
                    结果.append(sub)
        return 结果

    def __bool__(self):
        return bool(self.全部字段)
