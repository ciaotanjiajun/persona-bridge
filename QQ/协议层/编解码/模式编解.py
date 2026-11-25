"""模式编解 —— 按 schema 从线格式里取字段 / 往线格式里写字段。

对应上游 `packages/core/src/protobuf/decode.ts`。

schema 就是一个普通 dict，长得像这样：

    _群消息 = {
        "群号":   {"field": 1, "type": "uint32"},
        "发送者": {"field": 2, "type": "message", "schema": {...}},
        "元素":   {"field": 3, "type": "repeated_message", "schema": 元素模式},
    }

支持的类型：
    bool int32 uint32 int64 uint64 string bytes message
    repeated_varint repeated_uint32 repeated_string repeated_bytes repeated_message

注意：编码重复字段时**不复用 packed**，每个值都单独写一份键（照抄上游）。
"""

from .线格式层 import (WireType_LengthDelimited, WireType_Varint, 线消息,
                      _有符号32, _MASK32)

支持类型 = {
    "bool", "int32", "uint32", "int64", "uint64", "string", "bytes", "message",
    "repeated_varint", "repeated_uint32", "repeated_string",
    "repeated_bytes", "repeated_message",
}

_重复类型 = ("repeated_varint", "repeated_uint32", "repeated_string",
            "repeated_bytes", "repeated_message")


def 解模式(数据, schema):
    """数据可以是 bytes 或 线消息；解不出来返回 None。"""
    wire = 数据 if isinstance(数据, 线消息) else 线消息.decode(数据)
    if wire is None:
        return None

    结果 = {}
    for 键, 定义 in schema.items():
        类型 = 定义.get("type")
        号 = 定义.get("field")
        if 类型 not in 支持类型:
            raise ValueError("schema 里有不认识的类型：%r（字段 %s）" % (类型, 键))

        if 类型 == "bool":
            v = wire.取变长(号)
            if v is not None:
                结果[键] = v != 0
        elif 类型 == "int32":
            v = wire.取整32(号)
            if v is not None:
                结果[键] = v
        elif 类型 == "uint32":
            v = wire.取无符32(号)
            if v is not None:
                结果[键] = v
        elif 类型 == "int64":
            v = wire.取整64(号)
            if v is not None:
                结果[键] = v
        elif 类型 == "uint64":
            v = wire.取无符64(号)
            if v is not None:
                结果[键] = v
        elif 类型 == "string":
            v = wire.取字符串(号)
            if v is not None:
                结果[键] = v
        elif 类型 == "bytes":
            v = wire.取字节(号)
            if v is not None:
                结果[键] = v
        elif 类型 == "message":
            sub = wire.取子消息(号)
            if sub is not None and 定义.get("schema"):
                结果[键] = 解模式(sub, 定义["schema"])
        elif 类型 == "repeated_varint":
            结果[键] = [_有符号32(v) for v in wire.取重复变长(号)]
        elif 类型 == "repeated_uint32":
            结果[键] = [(v & _MASK32) for v in wire.取重复变长(号)]
        elif 类型 == "repeated_string":
            结果[键] = wire.取重复字符串(号)
        elif 类型 == "repeated_bytes":
            结果[键] = wire.取重复字节(号)
        elif 类型 == "repeated_message":
            if not 定义.get("schema"):
                结果[键] = []
            else:
                结果[键] = [m for m in (解模式(s, 定义["schema"])
                                      for s in wire.取重复子消息(号)) if m is not None]

    return 结果


def 编模式(对象, schema):
    """按 schema 编码，返回 bytes。None / 缺省 的字段跳过（和上游一致）。"""
    输出 = []
    for 键, 定义 in schema.items():
        值 = 对象.get(键) if isinstance(对象, dict) else getattr(对象, 键, None)
        if 值 is None:
            continue
        类型 = 定义.get("type")
        号 = 定义.get("field")

        if 类型 == "bool":
            _写键(号, WireType_Varint, 输出)
            _写变长32(1 if 值 else 0, 输出)
        elif 类型 in ("int32", "uint32"):
            # 上游这里传的是 JS number，encodeVarint 内部会 `>>> 0`
            _写键(号, WireType_Varint, 输出)
            _写变长32(值, 输出)
        elif 类型 in ("int64", "uint64"):
            # 上游这里传的是 BigInt，保持 64 位口径（负数走补码）
            _写键(号, WireType_Varint, 输出)
            _写变长64(值, 输出)
        elif 类型 == "string":
            b = 值.encode("utf-8") if isinstance(值, str) else bytes(值)
            _写键(号, WireType_LengthDelimited, 输出)
            _写变长(len(b), 输出)
            输出.extend(b)
        elif 类型 == "bytes":
            b = bytes(值)
            _写键(号, WireType_LengthDelimited, 输出)
            _写变长(len(b), 输出)
            输出.extend(b)
        elif 类型 == "message":
            if not 定义.get("schema"):
                continue
            内 = 编模式(值, 定义["schema"])
            _写键(号, WireType_LengthDelimited, 输出)
            _写变长(len(内), 输出)
            输出.extend(内)
        elif 类型 in ("repeated_varint", "repeated_uint32"):
            for v in (值 or []):
                _写键(号, WireType_Varint, 输出)
                _写变长32(v, 输出)
        elif 类型 == "repeated_string":
            for s in (值 or []):
                b = s.encode("utf-8") if isinstance(s, str) else bytes(s)
                _写键(号, WireType_LengthDelimited, 输出)
                _写变长(len(b), 输出)
                输出.extend(b)
        elif 类型 == "repeated_bytes":
            for buf in (值 or []):
                b = bytes(buf)
                _写键(号, WireType_LengthDelimited, 输出)
                _写变长(len(b), 输出)
                输出.extend(b)
        elif 类型 == "repeated_message":
            if not 定义.get("schema"):
                continue
            for 项 in (值 or []):
                内 = 编模式(项, 定义["schema"])
                _写键(号, WireType_LengthDelimited, 输出)
                _写变长(len(内), 输出)
                输出.extend(内)

    return bytes(输出)


# 内部小工具（避免与线格式层重名导出）
def _写变长(值, 输出):
    from .线格式层 import 编变长整数32
    编变长整数32(值, 输出)


def _写变长32(值, 输出):
    from .线格式层 import 编变长整数32
    编变长整数32(值, 输出)


def _写变长64(值, 输出):
    from .线格式层 import 编变长整数64
    编变长整数64(值, 输出)


def _写键(号, 类型, 输出):
    from .线格式层 import 编字段键
    编字段键(号, 类型, 输出)
