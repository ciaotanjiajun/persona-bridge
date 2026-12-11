/* SILK_V3 → PCM 解码包装（照 pilk 的 silk_decode.c 算法，改成内存进内存出）。
 * SDK 用的是 Skype SILK 参考实现（SKP_SILK_SRC）。QQ 语音 24000Hz 单声道。 */
#include "silk_decode.h"
#include <stdlib.h>
#include <string.h>
#include "SKP_Silk_SigProc_FIX.h"
#include "SKP_Silk_SDK_API.h"

#define DECODE_MAX_BYTES_PER_FRAME 1024
#define MAX_INPUT_FRAMES 5
#define MAX_FRAME_LENGTH 480
#define FRAME_LENGTH_MS 20
#define MAX_API_FS_KHZ 48
#define MAX_LBRR_DELAY 2

static const char *SILK_MAGIC = "#!SILK_V3";

/* SDK 的 typedef.h 把 SKP_assert 声明成函数但没定义，这里给空实现（release 里不校验） */
void SKP_assert(int cond) { (void)cond; }

/* 在数据里找 "#!SILK_V3" 的偏移，找不到返回 -1 */
static long find_magic(const uint8_t *d, size_t n) {
    size_t mlen = strlen(SILK_MAGIC);
    if (n < mlen) return -1;
    for (size_t i = 0; i + mlen <= n; i++) {
        if (memcmp(d + i, SILK_MAGIC, mlen) == 0) return (long)i;
    }
    return -1;
}

int16_t *silk_decode_mem(const uint8_t *silk, size_t silk_len, int API_rate, size_t *out_samples) {
    *out_samples = 0;
    if (!silk || silk_len == 0) return NULL;

    long off = find_magic(silk, silk_len);
    if (off < 0) return NULL;
    /* 数据从魔数之后开始 */
    const uint8_t *p = silk + off + strlen(SILK_MAGIC);
    size_t remaining = silk_len - (size_t)(off + strlen(SILK_MAGIC));
    /* QQ 的 SILK_V3 魔数后可能还有一个 0x00/0x02 之类的填充；实测魔数后直接是帧。
       不额外跳字节，按帧读自适应。 */

    if (API_rate <= 0) API_rate = 24000;

    SKP_SILK_SDK_DecControlStruct DecControl;
    DecControl.API_sampleRate = API_rate;
    DecControl.framesPerPacket = 1;

    SKP_int32 decSizeBytes = 0;
    if (SKP_Silk_SDK_Get_Decoder_Size(&decSizeBytes) != 0 || decSizeBytes <= 0) return NULL;
    void *psDec = malloc((size_t)decSizeBytes);
    if (!psDec) return NULL;
    SKP_Silk_SDK_InitDecoder(psDec);

    /* 输出缓冲（动态增长） */
    size_t cap = 4096, total = 0;
    int16_t *outBuf = (int16_t *)malloc(cap * sizeof(int16_t));
    if (!outBuf) { free(psDec); return NULL; }

    /* 逐帧：每帧先读 2 字节小端 nBytes，再读 nBytes 负载，解成 PCM */
    size_t pos = 0;
    SKP_int16 out[((FRAME_LENGTH_MS * MAX_API_FS_KHZ) << 1) * MAX_INPUT_FRAMES];
    while (pos + 2 <= remaining) {
        SKP_int16 nBytes = (SKP_int16)(p[pos] | (p[pos + 1] << 8));
        pos += 2;
        if (nBytes <= 0 || pos + (size_t)nBytes > remaining) break;
        const uint8_t *payload = p + pos;
        pos += (size_t)nBytes;

        SKP_int16 len = 0;
        SKP_int16 *outPtr = out;
        SKP_int32 tot_len = 0;
        /* 解该包的所有内部帧 */
        do {
            SKP_Silk_SDK_Decode(psDec, &DecControl, 0, payload, nBytes, outPtr, &len);
            outPtr += len;
            tot_len += len;
            if (tot_len > (SKP_int32)(sizeof(out) / sizeof(out[0]))) break;
        } while (DecControl.moreInternalDecoderFrames);

        if (tot_len > 0) {
            if (total + (size_t)tot_len > cap) {
                while (total + (size_t)tot_len > cap) cap *= 2;
                int16_t *nb = (int16_t *)realloc(outBuf, cap * sizeof(int16_t));
                if (!nb) { free(outBuf); free(psDec); return NULL; }
                outBuf = nb;
            }
            memcpy(outBuf + total, out, (size_t)tot_len * sizeof(int16_t));
            total += (size_t)tot_len;
        }
    }

    free(psDec);
    *out_samples = total;
    return outBuf;
}
