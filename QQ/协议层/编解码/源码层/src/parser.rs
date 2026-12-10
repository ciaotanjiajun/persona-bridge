//! 消息解析器

use serde_json::{json, Value};
use thiserror::Error;

#[derive(Debug, Error)]
pub enum ParseError {
    #[error("invalid data")]
    InvalidData,
    #[error("insufficient data")]
    InsufficientData,
}

pub struct MessageParser;

impl MessageParser {
    pub fn new() -> Self {
        Self
    }
    
    pub fn parse(&self, data: &[u8]) -> Result<Value, ParseError> {
        if data.is_empty() {
            return Err(ParseError::InsufficientData);
        }
        
        let elements = self.parse_elements(data)?;
        
        Ok(json!({
            "elements": elements
        }))
    }
    
    fn parse_elements(&self, data: &[u8]) -> Result<Vec<Value>, ParseError> {
        let mut result = Vec::new();
        let mut pos = 0;
        
        while pos < data.len() {
            let elem_type = data[pos];
            pos += 1;
            
            let (len, new_pos) = self.read_varint(data, pos)?;
            pos = new_pos;
            
            if pos + len > data.len() {
                break;
            }
            
            let body = &data[pos..pos + len];
            pos += len;
            
            if elem_type == 10 {
                if let Ok(text) = std::str::from_utf8(body) {
                    result.push(json!({"type": "text", "text": text}));
                } else {
                    result.push(json!({"type": elem_type, "data": body}));
                }
            } else {
                result.push(json!({"type": elem_type, "data": body}));
            }
        }
        
        Ok(result)
    }
    
    fn read_varint(&self, data: &[u8], mut pos: usize) -> Result<(usize, usize), ParseError> {
        let mut value = 0usize;
        let mut shift = 0;
        
        for _ in 0..10 {
            if pos >= data.len() {
                return Err(ParseError::InsufficientData);
            }
            
            let b = data[pos];
            pos += 1;
            value |= ((b & 0x7F) as usize) << shift;
            
            if (b & 0x80) == 0 {
                return Ok((value, pos));
            }
            shift += 7;
        }
        
        Err(ParseError::InvalidData)
    }
}
