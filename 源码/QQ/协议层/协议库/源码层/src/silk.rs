//! SILK_V3 → WAV 解码（QQ 语音）。
//!
//! QQ 语音不是 AMR，是 SILK_V3（文件名写 .amr 但内容是 `#!SILK_V3`），ffmpeg 解不了。
//! 这里内嵌 Skype SILK SDK（csrc/silk/SKP_SILK_SRC，cc 编译），照 Python 编解码/语音解码.py + NRM 的 silk.rs。
//!
//! 链路：本地 <md5>.amr → 找 `#!SILK_V3` 魔数（QQ 前面塞 1 字节 0x02）→ SDK 解成 PCM s16le → WAV 封装（24k 单声道）。

/// C 包装层（csrc/silk/silk_decode.c）：SILK 字节 → PCM s16le。
unsafe extern "C" {
    fn silk_decode_mem(
        silk: *const u8,
        silk_len: usize,
        api_rate: i32,
        out_samples: *mut usize,
    ) -> *mut i16;
}

const 采样率: u32 = 24000;
pub const SILK魔数: &[u8] = b"#!SILK_V3";

/// 找 SILK_V3 魔数偏移（QQ 在前面塞 1 字节 0x02）。找不到返回 None。
pub fn 找魔数(数据: &[u8]) -> Option<usize> {
    数据.windows(SILK魔数.len()).position(|w| w == SILK魔数)
}

/// SILK 字节 → PCM s16le（24k 单声道）。失败返回 Err。
pub fn 解pcm(数据: &[u8]) -> Result<Vec<u8>, String> {
    if 数据.len() >= 4 && &数据[..4] == b"RIFF" {
        return Err("已经是 WAV（RIFF），无需解 SILK".into());
    }
    let off = 找魔数(数据).ok_or_else(|| format!("不是 SILK_V3（前 16 字节：{}）", hex::encode(&数据[..数据.len().min(16)])))?;
    // 从魔数开始喂（SDK 内部也自己找魔数，但从魔数处喂最稳）
    let 喂 = &数据[off..];
    let mut n: usize = 0;
    let ptr = unsafe { silk_decode_mem(喂.as_ptr(), 喂.len(), 采样率 as i32, &mut n) };
    if ptr.is_null() {
        return Err("SILK 解码失败（SDK 返回空）".into());
    }
    let 字节 = n * 2; // s16 = 2 字节/采样
    let mut out = vec![0u8; 字节];
    unsafe {
        std::ptr::copy_nonoverlapping(ptr as *const u8, out.as_mut_ptr(), 字节);
        // 释放 C 分配的缓冲
        let _ = Vec::from_raw_parts(ptr as *mut i16, n, n);
    }
    Ok(out)
}

/// SILK → WAV（24k 单声道 s16le）。已是 WAV 则原样返回。
pub fn 转wav(数据: &[u8]) -> Result<Vec<u8>, String> {
    if 数据.len() >= 4 && &数据[..4] == b"RIFF" {
        return Ok(数据.to_vec()); // 幂等
    }
    let pcm = 解pcm(数据)?;
    Ok(组wav(&pcm))
}

/// 组 WAV（RIFF 头 + PCM s16le 24k 单声道）。
fn 组wav(pcm: &[u8]) -> Vec<u8> {
    let 采样数 = (pcm.len() / 2) as u32;
    let 数据率 = 采样率 * 2; // 单声道 s16
    let mut w = Vec::with_capacity(44 + pcm.len());
    w.extend(b"RIFF");
    w.extend(&(36 + pcm.len() as u32).to_le_bytes());
    w.extend(b"WAVE");
    w.extend(b"fmt ");
    w.extend(&16u32.to_le_bytes());          // fmt 块长
    w.extend(&1u16.to_le_bytes());           // PCM
    w.extend(&1u16.to_le_bytes());           // 单声道
    w.extend(&采样率.to_le_bytes());
    w.extend(&数据率.to_le_bytes());
    w.extend(&2u16.to_le_bytes());           // 块对齐
    w.extend(&16u16.to_le_bytes());          // 位深
    w.extend(b"data");
    w.extend(&(pcm.len() as u32).to_le_bytes());
    w.extend(pcm);
    let _ = 采样数;
    w
}

/// 时长（秒），按 PCM 长度反算。解不了返回 None。
pub fn 时长(数据: &[u8]) -> Option<f64> {
    let pcm = 解pcm(数据).ok()?;
    let 采样点 = (pcm.len() / 2) as f64;
    Some(((采样点 / 采样率 as f64) * 100.0).round() / 100.0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn 测试魔数定位() {
        let mut d = vec![0x02u8];
        d.extend(b"#!SILK_V3");
        d.extend(&[0u8; 10]);
        assert_eq!(找魔数(&d), Some(1));
        assert_eq!(找魔数(b"RIFF...."), None);
    }

    #[test]
    fn 测试组wav头() {
        let pcm = vec![0u8; 480]; // 240 采样
        let w = 组wav(&pcm);
        assert_eq!(&w[..4], b"RIFF");
        assert_eq!(&w[8..12], b"WAVE");
        assert_eq!(&w[36..40], b"data");
        // 采样率 24000 小端在偏移 24
        assert_eq!(&w[24..28], &24000u32.to_le_bytes());
    }

    #[test]
    fn 测试转wav幂等() {
        let mut wav = 组wav(&[0u8; 4]);
        let r = 转wav(&wav).unwrap();
        assert_eq!(r, wav); // 已是 wav 原样返回
    }
}

#[cfg(test)]
mod 真机对拍 {
    use super::*;

    /// 真实 QQ 语音样本对拍：解出 PCM、时长合理、WAV 头对。
    /// 样本在 QQ Ptt 缓存里，找到才跑（不同机器路径不同）。
    #[test]
    fn 测试真实语音解码() {
        let glob_paths = [
            "/home/Rinagi/.config/QQ/nt_qq_*/nt_data/Ptt/*/Ori/*.amr",
        ];
        let mut 样本: Option<std::path::PathBuf> = None;
        for g in glob_paths {
            for e in glob::glob(g).unwrap().flatten() {
                if e.metadata().map(|m| m.len() > 100).unwrap_or(false) {
                    样本 = Some(e);
                    break;
                }
            }
            if 样本.is_some() { break; }
        }
        let 路 = match 样本 { Some(p) => p, None => { eprintln!("没找到真实语音样本，跳过"); return; } };
        let 数据 = std::fs::read(&路).unwrap();
        // 找到魔数
        assert!(找魔数(&数据).is_some(), "样本里应有 SILK_V3 魔数");
        // 解 PCM
        let pcm = 解pcm(&数据).expect("SILK 解码应成功");
        assert!(!pcm.is_empty(), "解出的 PCM 不该为空");
        assert_eq!(pcm.len() % 2, 0, "s16 采样应是偶数字节");
        // 时长合理（> 0.1 秒，< 1 小时）
        let 秒 = 时长(&数据).unwrap();
        assert!(秒 > 0.1 && 秒 < 3600.0, "时长应在合理区间，实得 {}", 秒);
        // WAV 封装
        let wav = 转wav(&数据).unwrap();
        assert_eq!(&wav[..4], b"RIFF");
        assert_eq!(&wav[24..28], &24000u32.to_le_bytes());
        assert_eq!(&wav[..4], b"RIFF");
        // PCM 数据量 ≈ 时长 * 24000 * 2
        let 期望字节 = (秒 * 24000.0 * 2.0) as usize;
        let 差 = (pcm.len() as i64 - 期望字节 as i64).abs();
        assert!(差 < 24000 * 2, "PCM 长度应≈时长*采样率*2，pcm={} 期望≈{}", pcm.len(), 期望字节);
    }
}
