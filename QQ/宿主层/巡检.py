#!/usr/bin/env python3
"""协议端版本巡检 —— 检测 QQ 更新，自动体检 + 自动编译。

设计原则（重要）：
  · **自动体检、自动编译**：QQ 一升级，夜里自动把新版本的载荷层编出来备着。
  · **绝不盲切**：编译产物只放到 产物/ 里，不覆盖现役协议端。
    协议端是机器人唯一的生命线，一切自动切换必须先过自检，
    自检不过宁可保持现状并通知人 —— 静默换上一个坏的，比不换糟得多。

用法：
  巡检.py            正常巡检（有变化才动手）
  巡检.py --force    忽略指纹记录，强制体检并重编
  巡检.py --json     只输出 JSON，供上层调用
"""
import json
import os
import re
import subprocess
import sys
import time

# 三层之后：本脚本在 宿主层/，产物在 载荷层/产物，本机绑定在 宿主层/
ROOT = os.path.dirname(os.path.abspath(__file__))          # 宿主层/
TOP = os.path.dirname(ROOT)                                # QQ根
产 = os.path.join(TOP, "载荷层", "产物")
Bot根 = os.path.dirname(os.path.dirname(TOP))              # 顶层（…/Bot）
# 巡检状态归协议端自己带：以前写到 机器/数据/版本巡检.json，
# 等于协议端往机器人的数据目录里塞自己的状态。「样本、状态各归各家」，
# 2026-11-25 挪回自家目录（旧文件会在第一次巡检时自动迁移）。
STATE = os.path.join(ROOT, "巡检", "状态.json")
旧STATE = os.path.join(Bot根, "机器", "数据", "版本巡检.json")
LOG = os.path.join(ROOT, "巡检记录.log")

PROBE = os.path.join(产, "锚点探针")
BUILD = os.path.join(ROOT, "构建.sh")
ARTIFACTS = [
    os.path.join(产, "native", "qqhook-linux-x64.node"),
    os.path.join(产, "native", "libqqhook.so"),
]
QQ_APP = "/opt/apps/linux.qq.com/files"
WRAPPER = os.path.join(QQ_APP, "resources", "app", "wrapper.node")


def _log(msg):
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass
    if not ("--json" in sys.argv):
        print(msg)


def _load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        pass
    # 老位置（机器/数据/版本巡检.json）里还有一份就搬过来，别丢指纹记录
    try:
        if os.path.exists(旧STATE):
            with open(旧STATE, encoding="utf-8") as f:
                旧 = json.load(f)
            _save_state(旧)
            try:
                os.remove(旧STATE)
            except OSError:
                pass
            return 旧
    except Exception:  # noqa: BLE001
        pass
    return {}


def _save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def qq_version():
    """从 QQ 的 resources/app 里读版本号，读不到就退回 wrapper.node 的大小+mtime。"""
    for rel in ("resources/app/package.json", "resources/app/version"):
        p = os.path.join(QQ_APP, rel)
        if not os.path.exists(p):
            continue
        try:
            if p.endswith(".json"):
                with open(p, encoding="utf-8", errors="replace") as f:
                    d = json.load(f)
                v = d.get("version") or d.get("buildVersion") or ""
                if v:
                    return str(v)
            else:
                return open(p, encoding="utf-8", errors="replace").read().strip()[:40]
        except Exception:  # noqa: BLE001
            pass
    try:
        st = os.stat(WRAPPER)
        return "size=%d mtime=%d" % (st.st_size, int(st.st_mtime))
    except Exception:  # noqa: BLE001
        return "?"


def run_probe():
    """跑锚点探针，解析出指纹与命中情况。"""
    if not os.path.exists(PROBE):
        return {"ok": False, "reason": "探针不存在，先跑 ./构建.sh 探针"}
    try:
        r = subprocess.run([PROBE, WRAPPER], capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "探针超时"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": "探针运行失败：%s" % e}

    out = r.stdout or ""
    fp = re.search(r"符号指纹：([0-9a-f]+)", out)
    hit = re.search(r"结果：(\d+)/(\d+) 命中", out)
    cap = re.search(r"能力评估：(.*)", out)
    miss = re.findall(r"^(?!结果)(\S+)\s+(?:缺失)", out, re.M)

    res = {
        "ok": bool(hit) and hit.group(1) == hit.group(2),
        "fingerprint": fp.group(1) if fp else "",
        "hits": int(hit.group(1)) if hit else 0,
        "total": int(hit.group(2)) if hit else 0,
        "capability": cap.group(1).strip() if cap else "",
        "missing": miss,
        "exit": r.returncode,
    }
    if not res["ok"]:
        # 把未命中的建议段一并留下，方便人工确认
        idx = out.find("候选建议")
        res["suggest"] = out[idx:idx + 800] if idx >= 0 else ""
    return res


def run_build():
    try:
        r = subprocess.run(["/bin/sh", BUILD], capture_output=True, text=True, timeout=600)
        ok = r.returncode == 0 and all(os.path.exists(p) for p in ARTIFACTS)
        return ok, (r.stdout or "") + (r.stderr or "")
    except Exception as e:  # noqa: BLE001
        return False, "构建失败：%s" % e


def main():
    force = "--force" in sys.argv
    js = "--json" in sys.argv
    st = _load_state()

    ver = qq_version()
    probe = run_probe()

    report = {
        "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
        "QQ版本": ver,
        "指纹": probe.get("fingerprint", ""),
        "命中": "%d/%d" % (probe.get("hits", 0), probe.get("total", 0)),
        "能力": probe.get("capability", ""),
        "变化": False,
        "编译": "未执行",
        "可以切换": False,
        "缺失锚点": probe.get("missing", []),
    }

    changed = force or probe.get("fingerprint", "") != str(st.get("指纹") or "")
    report["变化"] = changed

    if not changed:
        report["编译"] = "无需（指纹未变）"
        _log("巡检：QQ=%s 指纹=%s 未变化，无需处理" % (ver, report["指纹"]))
    else:
        _log("巡检：检测到变化（QQ=%s 指纹=%s）" % (ver, report["指纹"]))
        if probe.get("ok"):
            ok, log_text = run_build()
            report["编译"] = "成功" if ok else "失败"
            report["可以切换"] = bool(ok)
            if ok:
                _log("巡检：锚点 %s 全命中，已自动编译出三个产物（未切换）" % report["命中"])
            else:
                _log("巡检：编译失败\n%s" % log_text[-1500:])
        else:
            report["编译"] = "跳过（锚点不全）"
            _log("巡检：锚点 %s，不全，跳过编译。缺失：%s"
                 % (report["命中"], "、".join(probe.get("missing") or ["未知"])))
            if probe.get("suggest"):
                _log(probe["suggest"])

    st["指纹"] = probe.get("fingerprint", "") or st.get("指纹", "")
    st["QQ版本"] = ver
    st["上次巡检"] = time.time()
    st["上次结果"] = report
    if report["编译"] == "成功":
        st["上次编译成功"] = time.time()
    _save_state(st)

    if js:
        print(json.dumps(report, ensure_ascii=False))
    return 0 if (not changed or probe.get("ok")) else 1


if __name__ == "__main__":
    sys.exit(main())
