FROM python:3.11-slim

WORKDIR /app

# 系统依赖：curl 供容器 healthcheck 使用
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖（A4 引擎用纯 Python 转换器，含 python-pptx）
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

# 复制应用代码 + A4 引擎与 vendored 转换器
COPY *.py ./
COPY *.yaml ./
COPY entrypoint.sh ./
COPY engine_a4/ ./engine_a4/
COPY vendor/ ./vendor/
RUN chmod +x entrypoint.sh

# 创建非 root 用户
RUN useradd -m -u 1001 appuser \
    && chown -R appuser:appuser /app \
    && mkdir -p /app/workspaces && chown appuser:appuser /app/workspaces

USER appuser

EXPOSE 8000

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
