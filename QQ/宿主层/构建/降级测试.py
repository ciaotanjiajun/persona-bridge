#!/usr/bin/env python3
"""降级阶梯验证 —— 造一个「模拟新版 QQ」的 wrapper.node，看发现引擎扛不扛得住。

做法：把 .dynstr / .rodata 里的名字字节原地改掉（等长替换，不动 ELF 布局），
模拟腾讯改命名空间、改类名、改方法名、改常量串这四种真实会发生的版本漂移。
"""
import os, re, sys, shutil, subprocess

W = os.environ.get('QQHOOK_WRAPPER') or next(
    (p for p in ('/opt/apps/linux.qq.com/files/resources/app/wrapper.node',
                 '/opt/QQ/resources/app/wrapper.node') if os.path.isfile(p)), '')
if not W:
    sys.exit('找不到 wrapper.node，用 QQHOOK_WRAPPER=<路径> 指定')
PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '产物', '锚点探针')

def mutate(src, dst, edits):
    print(f'生成变异体：{os.path.basename(dst)}')
    shutil.copyfile(src, dst)
    data = bytearray(open(dst, 'rb').read())
    for old, new in edits:
        assert len(old) == len(new), f'长度不等：{old} vs {new}'
        n = data.count(old)
        if n == 0:
            print(f'  ! 未找到 {old!r}（跳过）')
            continue
        idx = data.find(old)
        while idx >= 0:
            data[idx:idx + len(old)] = new
            idx = data.find(old, idx + len(old))
        print(f'  {old.decode():<26} → {new.decode():<26} 替换 {n} 处')
    open(dst, 'wb').write(data)

def run(path):
    r = subprocess.run([PROBE, path], capture_output=True, text=True)
    return r.stdout, r.returncode

A_EDITS = [
    # 1) 改类名 → 应降到第 1 档
    (b'INTSessionShell', b'INTSessionShXll'),
    # 2) 改方法名尾 → 应降到第 2 档
    (b'CreateGProSessionShell', b'CreateGProSessionShelX'),
    # 3) 改符号方法名 → 应降到第 2 档
    (b'sharedInstance', b'sharedInstancx'),
    # 4) 改常量串 → 应降到字符串第 1 档
    (b'SendSSORequestInternal', b'SendSSORequestInternax'),
]

B_EDITS = [
    # 把一个收包锚点彻底废掉，验证「能力门」会诚实报不可用
    (b'OnMSFResponse', b'OnZZZResponse'),
]

def main():
    ok = True
    print('=' * 78)
    print('用例 A：模拟版本漂移（改类名 / 改方法名 / 改常量串）')
    print('=' * 78)
    mutate(W, '/tmp/mutant_A.node', A_EDITS)
    out, rc = run('/tmp/mutant_A.node')
    print(out)
    expect = {
        'CreateNTSessionShell': 1,      # 类名变了 → 降 1 档
        'CreateGProSessionShell': 2,    # 方法名变了 → 降 2 档
        'MSFSDK_sharedInstance': 2,     # 方法名变了 → 降 2 档
        'SendSSORequestInternal': 1,    # 常量串变了 → 降 1 档
    }
    lines = {l.split()[0]: l for l in out.splitlines() if l and not l.startswith(' ') and len(l.split()) >= 4}
    for name, want in expect.items():
        line = lines.get(name, '')
        parts = line.split()
        got = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else -1
        hit = got >= want
        print(f'  {"✓" if hit else "✗"} {name:<24} 期望档位>={want}  实际={got}')
        ok &= hit
    m = re.search(r'结果：(\d+)/(\d+) 命中', out)
    if not m or m.group(1) != m.group(2):
        print('  ✗ 变异体没有全部命中（%s）' % (m.group(0) if m else '未解析到结果'))
        ok = False
    else:
        print('  ✓ 变异体仍然 %s 全部命中（靠降级阶梯救回来）' % m.group(0).replace('结果：', ''))

    print()
    print('=' * 78)
    print('用例 B：把一个收包锚点彻底废掉，验证能力门诚实报告')
    print('=' * 78)
    mutate(W, '/tmp/mutant_B.node', B_EDITS)
    out, rc = run('/tmp/mutant_B.node')
    print(out)
    m = re.search(r'结果：(\d+)/(\d+) 命中', out)
    if m and int(m.group(2)) - int(m.group(1)) == 1:
        print('  ✓ 命中数如实少了一个（%s/%s）' % (m.group(1), m.group(2)))
    else:
        print('  ✗ 命中数没有如实反映（%s）' % (m.group(0) if m else '未解析到'))
        ok = False
    if '收包=不全' in out:
        print('  ✓ 能力门把「收包」判为不全')
    else:
        print('  ✗ 能力门没有识别出收包不可用')
        ok = False
    if rc != 0:
        print('  ✓ 退出码非 0（可被上层脚本捕获）')
    else:
        print('  ✗ 退出码应为非 0')
        ok = False

    for f in ('/tmp/mutant_A.node', '/tmp/mutant_B.node'):
        if os.path.exists(f):
            os.remove(f)

    print()
    print('总结：' + ('降级阶梯与能力门均按预期工作' if ok else '存在不符合预期的行为'))
    return 0 if ok else 1

if __name__ == '__main__':
    sys.exit(main())
