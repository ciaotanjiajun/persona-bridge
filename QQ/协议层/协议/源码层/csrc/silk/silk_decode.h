#ifndef SILK_DECODE_H
#define SILK_DECODE_H
#include <stddef.h>
#include <stdint.h>

/* 把一段 NT SILK_V3 字节解成 PCM s16le，输出采样率 API_rate（QQ 语音是 24000 单声道）。
 * silk: 输入字节（含 "#!SILK_V3" 魔数，前面可能有 1 个 0x02 填充字节，内部自己找魔数）
 * silk_len: 输入长度
 * API_rate: 输出采样率（0 或负 → 24000）
 * out_samples: 出参，解出的采样点数（每点 2 字节 s16）
 * 返回: malloc 出的 PCM 缓冲（调用方 free），失败返回 NULL
 */
int16_t *silk_decode_mem(const uint8_t *silk, size_t silk_len, int API_rate, size_t *out_samples);

#endif
