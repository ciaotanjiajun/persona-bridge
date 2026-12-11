# persona-bridge（连接）—— Linux 容器化
#
# 构建：
#   docker build -t persona-bridge .
#
# 跑（一个人格一个容器，需要 QQ 客户端在**同主机**已登录才能注入）：
#   docker run -d --name persona-bridge-qq \
#     --network host \
#     -v $PWD/账号:/app/账号 \
#     -v $PWD/日志:/app/日志 \
#     -v /tmp/.X11-unix:/tmp/.X11-unix \
#     -v /run/user/1000:/run/user/1000 \
#     persona-bridge --平台 QQ --账号 1508472365
#
# 也可以用 docker-compose.yml（见同目录）。
#
# 注意：注入要往 QQ 主进程里挂 .so，**必须 --network host + 挂 /run/user/1000**
# 才找得到 unix socket。Windows 没验证过。
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

VOLUME ["/app/账号", "/app/日志"]

# OneBot 3000（QQ 协议端）
EXPOSE 3000

# 启动：按平台 + 账号起对应协议端
ENTRYPOINT ["python3", "启动入口.py"]
CMD ["--平台", "QQ", "--账号", "1508472365"]
