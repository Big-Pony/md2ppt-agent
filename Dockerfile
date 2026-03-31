FROM python:3.11-slim

WORKDIR /app

# 安装系统依赖
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    gnupg \
    ca-certificates \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# 安装 Node.js 20（官方二进制包，不依赖 NodeSource）
RUN ARCH=$(dpkg --print-architecture) \
    && if [ "$ARCH" = "amd64" ]; then NARCH=x64; elif [ "$ARCH" = "arm64" ]; then NARCH=arm64; else NARCH=$ARCH; fi \
    && curl -fsSL https://nodejs.org/dist/v20.18.0/node-v20.18.0-linux-${NARCH}.tar.gz | tar -xz -C /usr/local --strip-components=1 \
    && node --version && npm --version

# 安装 Python 依赖
COPY requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

# 安装 html2pptx Node 依赖（仅复制必要文件，不含 node_modules）
COPY html2pptx/package.json html2pptx/
COPY html2pptx/*.js html2pptx/
RUN cd html2pptx && npm config set registry https://registry.npmmirror.com && npm install --production

# Playwright 1.43.0：Chromium build v1112
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# 安装 Chromium 运行所需的系统依赖（手动列出，绕过 playwright install-deps 的字体包兼容问题）
RUN apt-get update && apt-get install -y --no-install-recommends \
    libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 \
    libcairo2 libcups2t64 libdbus-1-3 libdrm2 libexpat1 libgbm1 \
    libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libx11-6 libxcb1 \
    libxcomposite1 libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2 \
    fonts-liberation fonts-freefont-ttf fonts-ipafont-gothic fonts-unifont \
    xvfb \
    && rm -rf /var/lib/apt/lists/*

# 安装预下载的 Chromium（本地已下载，避免容器内翻墙）
COPY browsers/chromium-linux.zip /tmp/chromium-linux.zip
RUN mkdir -p /ms-playwright/chromium-1112 \
    && cd /ms-playwright/chromium-1112 && unzip -q /tmp/chromium-linux.zip && rm /tmp/chromium-linux.zip \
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
