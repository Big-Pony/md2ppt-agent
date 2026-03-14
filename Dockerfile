FROM python:3.11-slim

WORKDIR /app

# 安装系统依赖
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    gnupg \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 安装 Node.js 20
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# 安装 Python 依赖
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

# 安装 html2pptx Node 依赖（仅复制必要文件，不含 node_modules）
COPY html2pptx/package.json html2pptx/
COPY html2pptx/*.js html2pptx/
RUN cd html2pptx && npm install --production

# 安装 Playwright 系统依赖（root 权限）
RUN playwright install-deps chromium

# 下载 Chromium 到共享目录，Node.js playwright 也指向该目录
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN playwright install chromium \
    && cd html2pptx && PLAYWRIGHT_BROWSERS_PATH=/ms-playwright npx playwright install chromium \
    && chmod -R 755 /ms-playwright

# 复制应用代码
COPY *.py ./
COPY *.yaml ./
COPY entrypoint.sh ./
RUN chmod +x entrypoint.sh

# 创建非 root 用户
RUN useradd -m -u 1001 appuser \
    && chown -R appuser:appuser /app \
    && mkdir -p /app/workspaces && chown appuser:appuser /app/workspaces

USER appuser

EXPOSE 8000

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
