#!/usr/bin/env python3
"""编解码对拍 —— 用上游 TS 实现当参照，逐字节校验我们的 Python 移植。

做法：
  1. 把上游 protobuf/wire.ts + decode.ts 编译成 JS；
  2. 用同一套 schema 和同一批样本，让 JS 和 Python 各跑一遍；
  3. 编码比 hex（逐字节），解码比归一化后的字段树。

上游源码不在时直接跳过（不静默当通过）。
"""
import json
import os
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
# 目录分了三层：构建/ 在 宿主层/ 下，ROOT 统一指「QQ根」（老脚本的假定）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from 编解码.模式编解 import 编模式, 解模式          # noqa: E402


SL_SRC = os.environ.get("SL_SRC", "/tmp/SnowLuma-main")

# ---------------------------------------------------------------- schema
_B = {"x": {"field": 1, "type": "uint64"},
      "y": {"field": 2, "type": "string"}}

_A = {
    "a": {"field": 1, "type": "uint32"},
    "b": {"field": 2, "type": "string"},
    "c": {"field": 3, "type": "bool"},
    "d": {"field": 4, "type": "int32"},
    "e": {"field": 5, "type": "bytes"},
    "f": {"field": 6, "type": "repeated_uint32"},
    "g": {"field": 7, "type": "repeated_string"},
    "h": {"field": 8, "type": "int64"},
    "i": {"field": 9, "type": "repeated_bytes"},
    "m": {"field": 10, "type": "message", "schema": _B},
    "n": {"field": 11, "type": "repeated_message", "schema": _B},
}

# ---------------------------------------------------------------- 样本
编码样本 = [
    ("空对象", {}),
    ("零值也要编", {"a": 0, "b": "", "c": False, "e": b"", "f": [], "g": []}),
    ("uint32 上限", {"a": 4294967295}),
    ("int32 -1 应按无符号32位编", {"d": -1}),
    ("int32 -2147483648", {"d": -2147483648}),
    ("中文", {"b": "伊蕾娜"}),
    ("uint64 上限", {"m": {"x": 18446744073709551615, "y": "hi"}}),
    ("int64 负数", {"h": -1}),
    ("重复值", {"f": [1, 2, 300], "g": ["a", "bb"]}),
    ("字节", {"e": bytes([0, 255, 127])}),
    ("重复字节", {"i": [bytes([1]), bytes([2, 3])]}),
    ("重复子消息", {"n": [{"x": 1, "y": "p"}, {"x": 2, "y": "qq"}]}),
    ("全家桶", {"a": 7, "b": "x", "c": True, "d": -5, "e": bytes([9, 8]),
               "f": [4], "g": ["y"], "h": 1234567890123,
               "m": {"x": 42, "y": "内"}, "n": [{"x": 9, "y": "z"}]}),
]

解码样本 = [
    ("packed 重复 varint", "320102ac02"),          # 字段6, 长度分隔, packed 1,2,300
    ("fixed64", "090102030405060708"),             # 字段1, 类型1
    ("fixed32", "1501020304"),                     # 字段2, 类型5
    ("截断的长度", "3205ff"),                       # 声明 5 字节但只给 1 字节
    ("不认识的类型", "0b00"),                       # 类型3（组，已废弃）
    ("长度缺失", "12"),                            # 字段2 长度分隔但没给长度
]

# ---------------------------------------------------------------- 归一化
def 归一(值, schema):
    """把 int64/uint64 统一成字符串，避免 JS bigint 与 Python int 比不了。"""
    if not isinstance(值, dict):
        return 值
    出 = {}
    for 键, 定义 in schema.items():
        if 键 not in 值:
            continue
        v = 值[键]
        t = 定义["type"]
        if t in ("int64", "uint64"):
            出[键] = str(v)
        elif t == "bytes":
            出[键] = list(v)
        elif t == "repeated_bytes":
            出[键] = [list(x) for x in v]
        elif t == "message":
            出[键] = 归一(v, 定义["schema"])
        elif t == "repeated_message":
            出[键] = [归一(x, 定义["schema"]) for x in v]
        else:
            出[键] = v
    return 出


# ---------------------------------------------------------------- 参照实现
驱动 = r"""
const { protoDecode, protoEncode } = require('./decode.js');
const B = { x:{field:1,type:'uint64'}, y:{field:2,type:'string'} };
const A = {
  a:{field:1,type:'uint32'}, b:{field:2,type:'string'}, c:{field:3,type:'bool'},
  d:{field:4,type:'int32'},  e:{field:5,type:'bytes'},  f:{field:6,type:'repeated_uint32'},
  g:{field:7,type:'repeated_string'}, h:{field:8,type:'int64'},
  i:{field:9,type:'repeated_bytes'}, m:{field:10,type:'message',schema:B},
  n:{field:11,type:'repeated_message',schema:B},
};
const hex = b => Buffer.from(b).toString('hex');

function norm(v, s) {
  if (v === null || typeof v !== 'object' || Array.isArray(v)) return v;
  const o = {};
  for (const [k, d] of Object.entries(s)) {
    if (!(k in v)) continue;
    const x = v[k], t = d.type;
    if (t === 'int64' || t === 'uint64') o[k] = String(x);
    else if (t === 'bytes') o[k] = Array.from(x);
    else if (t === 'repeated_bytes') o[k] = x.map(y => Array.from(y));
    else if (t === 'message') o[k] = norm(x, d.schema);
    else if (t === 'repeated_message') o[k] = x.map(y => norm(y, d.schema));
    else o[k] = x;
  }
  return o;
}

const 编码 = [
  ['空对象', {}],
  ['零值也要编', {a:0,b:'',c:false,e:new Uint8Array(0),f:[],g:[]}],
  ['uint32 上限', {a:4294967295}],
  ['int32 -1 应按无符号32位编', {d:-1}],
  ['int32 -2147483648', {d:-2147483648}],
  ['中文', {b:'伊蕾娜'}],
  ['uint64 上限', {m:{x:18446744073709551615n,y:'hi'}}],
  ['int64 负数', {h:-1n}],
  ['重复值', {f:[1,2,300],g:['a','bb']}],
  ['字节', {e:new Uint8Array([0,255,127])}],
  ['重复字节', {i:[new Uint8Array([1]),new Uint8Array([2,3])]}],
  ['重复子消息', {n:[{x:1n,y:'p'},{x:2n,y:'qq'}]}],
  ['全家桶', {a:7,b:'x',c:true,d:-5,e:new Uint8Array([9,8]),f:[4],g:['y'],
              h:1234567890123n,m:{x:42n,y:'内'},n:[{x:9n,y:'z'}]}],
];
const 解码 = [
  ['packed 重复 varint','320102ac02'],
  ['fixed64','090102030405060708'],
  ['fixed32','1501020304'],
  ['截断的长度','3205ff'],
  ['不认识的类型','0b00'],
  ['长度缺失','12'],
];

const out = { enc: [], dec: [] };
for (const [name, obj] of 编码) {
  out.enc.push({ name, hex: hex(protoEncode(obj, A)) });
}
for (const [name, h] of 解码) {
  const r = protoDecode(Buffer.from(h, 'hex'), A);
  out.dec.push({ name, json: r === null ? null : norm(r, A) });
}
console.log(JSON.stringify(out));
"""


def 跑参照():
    源码 = os.path.join(SL_SRC, "packages/core/src/protobuf")
    if not (os.path.exists(os.path.join(源码, "wire.ts"))):
        return None, "上游源码不在：%s" % 源码
    tsc = os.path.join(SL_SRC, "node_modules/.bin/tsc")
    if not os.path.exists(tsc):
        return None, "找不到 tsc：%s" % tsc
    目 = tempfile.mkdtemp(prefix="protochk-")
    r = subprocess.run([tsc, os.path.join(源码, "wire.ts"), os.path.join(源码, "decode.ts"),
                        "--outDir", 目, "--module", "commonjs", "--target", "es2022",
                        "--ignoreConfig", "--skipLibCheck"],
                       capture_output=True, text=True)
    if not os.path.exists(os.path.join(目, "decode.js")):
        return None, "编译失败：%s" % (r.stdout or r.stderr)[:300]
    with open(os.path.join(目, "driver.cjs"), "w", encoding="utf-8") as f:
        f.write(驱动)
    r = subprocess.run(["node", os.path.join(目, "driver.cjs")],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None, "参照实现跑挂了：%s" % (r.stderr or r.stdout)[:400]
    return json.loads(r.stdout), None


def main():
    通过 = 失败 = 0

    def 记(名, ok, 备注=""):
        nonlocal 通过, 失败
        print("%s %s%s" % ("✓" if ok else "✗", 名, ("  " + 备注) if 备注 else ""))
        if ok:
            通过 += 1
        else:
            失败 += 1

    参照, 错 = 跑参照()
    if 参照 is None:
        print("✗ 拿不到参照实现：%s" % 错)
        print("  （对拍依赖上游源码，但**不跳过当通过**——没有参照就是没验过）")
        return 1

    print("— 编码：逐字节比 hex —")
    我给 = {名: 编模式(对, _A).hex() for 名, 对 in 编码样本}
    参给 = {项["name"]: 项["hex"] for 项 in 参照["enc"]}
    for 名, _ in 编码样本:
        a, b = 我给[名], 参给.get(名)
        记(名, a == b, "" if a == b else "我=%s 参=%s" % (a, b))

    print("\n— 解码：比归一化后的字段树 —")
    for 名, h in 解码样本:
        raw = bytes.fromhex(h)
        try:
            我 = 解模式(raw, _A)
            我 = None if 我 is None else 归一(我, _A)
        except Exception as e:  # noqa: BLE001
            我 = "异常:%s" % e
        参 = next((项["json"] for 项 in 参照["dec"] if 项["name"] == 名), "<缺失>")
        记(名, 我 == 参, "" if 我 == 参 else "我=%r 参=%r" % (我, 参))

    def 去空(d):
        """protobuf 不保留空值：空列表/空串/空字节在往返后会缺或补，两边都清一遍。"""
        return {k: v for k, v in d.items() if v not in ([], b"", "", None)}

    print("\n— 往返：编码再解码应还原 —")
    for 名, 对 in 编码样本:
        if 名 == "空对象":
            continue
        回 = 解模式(编模式(对, _A), _A)
        原 = 去空(归一(对, _A))
        回 = 去空(归一(回, _A) if 回 else {})
        记("往返 " + 名, 回 == 原, "" if 回 == 原 else "回=%r 原=%r" % (回, 原))

    print("\n结果：通过 %d，失败 %d" % (通过, 失败))
    return 0 if 失败 == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
