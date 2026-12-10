//! HTTP 动作服务 - OneBot 11 HTTP API

use crate::protocol::协议端;
use crate::actions::接口表;
use std::sync::Arc;
use std::net::SocketAddr;

/// OneBot 11 HTTP 动作服务
pub struct 动作服务 {
    #[allow(dead_code)]
    端: Arc<协议端>,
    主机: String,
    端口: u16,
    #[allow(dead_code)]
    token: String,
}

impl 动作服务 {
    pub fn new(端: Arc<协议端>, 主机: &str, 端口: u16, token: &str) -> Self {
        Self {
            端,
            主机: 主机.to_string(),
            端口,
            token: token.to_string(),
        }
    }

    /// 启动 HTTP 服务
    pub async fn 启动(&self) -> anyhow::Result<()> {
        let addr: SocketAddr = format!("{}:{}", self.主机, self.端口).parse()?;
        
        let 端 = self.端.clone();
        let token = self.token.clone();
        
        let make_svc = hyper::service::make_service_fn(move |_conn| {
            let 端 = 端.clone();
            let token = token.clone();
            async move {
                Ok::<_, anyhow::Error>(hyper::service::service_fn(move |req| {
                    let 端 = 端.clone();
                    let token = token.clone();
                    async move {
                        处理请求(端, token, req).await
                    }
                }))
            }
        });

        let server = hyper::Server::bind(&addr).serve(make_svc);
        log::info!("动作服务启动: http://{}", addr);
        
        server.await?;
        Ok(())
    }

    /// 停止服务
    pub fn 停(&self) {
        log::info!("动作服务停止");
    }
}

async fn 处理请求(
    端: Arc<协议端>,
    #[allow(dead_code)]
    token: String,
    req: hyper::Request<hyper::Body>,
) -> anyhow::Result<hyper::Response<hyper::Body>> {
    use hyper::{Body, Method, Response, StatusCode};

    // 验证 token
    if !token.is_empty() {
        let auth = req.headers()
            .get("Authorization")
            .and_then(|v| v.to_str().ok())
            .unwrap_or("");
        
        let expected = format!("Bearer {}", token);
        if auth != expected {
            return Ok(Response::builder()
                .status(StatusCode::UNAUTHORIZED)
                .body(Body::from(r#"{"status":"failed","retcode":1403,"message":"token 错误","data":null}"#))?);
        }
    }

    match (req.method(), req.uri().path()) {
        (&Method::POST, "/") | (&Method::POST, "/onebot") => {
            let body_bytes = hyper::body::to_bytes(req.into_body()).await?;
            let action_req: serde_json::Value = serde_json::from_slice(&body_bytes)?;
            
            let action = action_req.get("action")
                .and_then(|v| v.as_str())
                .unwrap_or("");
            let params = action_req.get("params")
                .cloned()
                .unwrap_or(serde_json::json!({}));
            
            let result = 处理动作(&端, action, params);
            let json = serde_json::to_string(&result)?;
            
            Ok(Response::builder()
                .status(StatusCode::OK)
                .header("Content-Type", "application/json")
                .body(Body::from(json))?)
        }
        _ => {
            Ok(Response::builder()
                .status(StatusCode::NOT_FOUND)
                .body(Body::from("Not Found"))?)
        }
    }
}

pub fn 处理动作(端: &协议端, action: &str, params: serde_json::Value) -> serde_json::Value {
    let 表 = 接口表.read();
    
    if let Some(处理者) = 表.拿(action) {
        处理者(端, &params)
    } else {
        serde_json::json!({
            "status": "failed",
            "retcode": 1404,
            "message": format!("未知动作：{}", action),
            "data": null
        })
    }
}
