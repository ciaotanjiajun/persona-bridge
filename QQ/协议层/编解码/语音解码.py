#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""语音解码 —— QQ 的语音是 SILK_V3，不是 AMR（虽然文件名写的 .amr）。

实测样本（2026-11-20，三条私聊语音）：

    d1 ff 5a 3c …   02 23 21 53 49 4c 4b 5f 56 33 …     ← 第 0 字节 02，然后 "#!SILK_V3"
    ffmpeg / ffprobe 全都不认（它没有 SILK 解码器）
    剥掉第 0 个字节后 pilk 能解：24000Hz 单声道，时报时长对得上

所以链路是：

    nt_data/Ptt/<月>/Ori/<md5>.amr
        → 去掉首字节 → 纯 SILK_V3
        → pilk.decode() → PCM s16le 24k 单声道
        → wave 封装 → <md5>.wav

为什么不用 ffmpeg：ffmpeg 6.1 没有 silk 解码器（`Invalid data found`），
它只能处理 PCM/WAV 之后的部分。

依赖：pilk（纯 Python，装在 `协议原生/依赖层/`，不动系统 Python）。
没装也不报错，返回 None 并说明原因 —— 语音本身仍然能当文件用。
"""

import os
import sys
import tempfile
import wave

依赖目录 = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "依赖")

采样率 = 24000
SILK魔数 = b"#!SILK_V3"


def _载入pilk():
    """先试项目内 依赖/，再试系统里装没装。"""
    for 路 in (依赖目录, None):
        if 路 and 路 not in sys.path:
            sys.path.insert(0, 路)
        try:
            import pilk            # noqa: F401
            return pilk
        except ImportError:
            continue
    return None


def 可用():
    return _载入pilk() is not None


def 找魔数(数据):
    """返回 SILK_V3 魔数在数据里的偏移（QQ 会在前面塞 1 个字节 0x02）。找不到返回 -1。"""
    return 数据.find(SILK魔数)


def 转wav(源路径, 出路径="", 时长毫秒=None):
    """SILK → WAV。成功返回出路径；失败抛异常（调用方自己决定要不要吞）。"""
    pilk = _载入pilk()
    if pilk is None:
        raise RuntimeError("没装 pilk（纯 Python 的 SILK 解码器）："
                           "pip3 install --target 依赖 pilk")
    数据 = open(源路径, "rb").read()
    if 数据[:4] == b"RIFF":
        return 源路径              # 已经是 wav，幂等返回
    偏移 = 找魔数(数据)
    if 偏移 < 0:
        raise RuntimeError("不是 SILK_V3（前 16 字节：%s）" % 数据[:16].hex())
    临时 = tempfile.NamedTemporaryFile(suffix=".silk", delete=False)
    try:
        临时.write(数据[偏移:])
        临时.close()
        出 = 出路径 or os.path.splitext(源路径)[0] + ".wav"
        pcm临时 = tempfile.NamedTemporaryFile(suffix=".pcm", delete=False)
        pcm临时.close()
        try:
            pilk.decode(临时.name, pcm临时.name)
            pcm = open(pcm临时.name, "rb").read()
        finally:
            try:
                os.unlink(pcm临时.name)
            except OSError:
                pass
        with wave.open(出, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(采样率)
            w.writeframes(pcm)
        return 出
    finally:
        try:
            os.unlink(临时.name)
        except OSError:
            pass


def 时长(源路径):
    """按 PCM 长度反算秒数（解出来才准；解不了返回 None）。"""
    pilk = _载入pilk()
    if pilk is None:
        return None
    数据 = open(源路径, "rb").read()
    if 数据[:4] == b"RIFF":
        return 源路径              # 已经是 wav，幂等返回
    偏移 = 找魔数(数据)
    if 偏移 < 0:
        return None
    临时 = tempfile.NamedTemporaryFile(suffix=".silk", delete=False)
    try:
        临时.write(数据[偏移:])
        临时.close()
        return round(pilk.get_duration(临时.name) / 1000.0, 2)
    except Exception:  # noqa: BLE001
        return None
    finally:
        try:
            os.unlink(临时.name)
        except OSError:
            pass
