//! QHP1 帧协议

use thiserror::Error;

pub const MAGIC: u32 = 0x31504851;

#[derive(Debug, Error)]
pub enum FrameError {
    #[error("invalid magic")]
    InvalidMagic,
    #[error("insufficient data")]
    InsufficientData,
}

#[derive(Debug, Clone)]
pub struct FrameHeader {
    pub magic: u32,
    pub version: u16,
    pub op: u16,
    pub request_id: u32,
    pub status: i32,
    pub flags: u32,
    pub cmd_len: u32,
    pub msg_len: u32,
    pub body_len: u32,
    pub value0: u64,
}

#[derive(Debug, Clone)]
pub struct Frame {
    pub header: FrameHeader,
    pub cmd: Vec<u8>,
    pub msg: Vec<u8>,
    pub body: Vec<u8>,
}

impl Frame {
    pub fn new(op: u16, request_id: u32) -> Self {
        Self {
            header: FrameHeader {
                magic: MAGIC, version: 1, op, request_id,
                status: 0, flags: 0, cmd_len: 0, msg_len: 0, body_len: 0, value0: 0,
            },
            cmd: Vec::new(), msg: Vec::new(), body: Vec::new(),
        }
    }
    
    pub fn encode(&self) -> Vec<u8> {
        let mut r = Vec::new();
        r.extend_from_slice(&self.header.magic.to_le_bytes());
        r.extend_from_slice(&self.header.version.to_le_bytes());
        r.extend_from_slice(&self.header.op.to_le_bytes());
        r.extend_from_slice(&self.header.request_id.to_le_bytes());
        r.extend_from_slice(&self.header.status.to_le_bytes());
        r.extend_from_slice(&self.header.flags.to_le_bytes());
        r.extend_from_slice(&self.header.cmd_len.to_le_bytes());
        r.extend_from_slice(&self.header.msg_len.to_le_bytes());
        r.extend_from_slice(&self.header.body_len.to_le_bytes());
        r.extend_from_slice(&self.header.value0.to_le_bytes());
        r.extend_from_slice(&self.cmd);
        r.extend_from_slice(&self.msg);
        r.extend_from_slice(&self.body);
        r
    }
    
    pub fn decode(data: &[u8]) -> Result<Self, FrameError> {
        if data.len() < 40 { return Err(FrameError::InsufficientData); }
        let magic = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
        if magic != MAGIC { return Err(FrameError::InvalidMagic); }
        
        let header = FrameHeader {
            magic,
            version: u16::from_le_bytes([data[4], data[5]]),
            op: u16::from_le_bytes([data[6], data[7]]),
            request_id: u32::from_le_bytes([data[8], data[9], data[10], data[11]]),
            status: i32::from_le_bytes([data[12], data[13], data[14], data[15]]),
            flags: u32::from_le_bytes([data[16], data[17], data[18], data[19]]),
            cmd_len: u32::from_le_bytes([data[20], data[21], data[22], data[23]]),
            msg_len: u32::from_le_bytes([data[24], data[25], data[26], data[27]]),
            body_len: u32::from_le_bytes([data[28], data[29], data[30], data[31]]),
            value0: u64::from_le_bytes([data[32], data[33], data[34], data[35], data[36], data[37], data[38], data[39]]),
        };
        
        let (c, m, b) = (header.cmd_len as usize, header.msg_len as usize, header.body_len as usize);
        if data.len() < 40 + c + m + b { return Err(FrameError::InsufficientData); }
        
        Ok(Self {
            header,
            cmd: data[40..40+c].to_vec(),
            msg: data[40+c..40+c+m].to_vec(),
            body: data[40+c+m..40+c+m+b].to_vec(),
        })
    }
}
