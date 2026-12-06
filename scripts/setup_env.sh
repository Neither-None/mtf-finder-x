#!/bin/bash
# 一次性的环境准备（国内网络 / 无 apt 源时用）
# 作用：换 apt 源 → 装 Chromium 依赖 → 装 Playwright（Python）→ 下载浏览器
set -e

echo "== 1. apt 源换成阿里云（ubuntu-ports）=="
cp /etc/apt/sources.list /etc/apt/sources.list.bak 2>/dev/null || true
cat > /etc/apt/sources.list << 'SRC'
deb http://mirrors.aliyun.com/ubuntu-ports/ noble main universe multiverse restricted
deb http://mirrors.aliyun.com/ubuntu-ports/ noble-updates main universe multiverse restricted
deb http://mirrors.aliyun.com/ubuntu-ports/ noble-security main universe multiverse restricted
SRC
apt-get update -qq || true

echo "== 2. 安装 Chromium 运行依赖 =="
apt-get install -y -qq \
  libnss3 libnspr4 libatk1.0-0t64 libatk-bridge2.0-0t64 libcups2t64 \
  libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
  libgbm1 libasound2t64 libpango-1.0-0 libcairo2 libglib2.0-0t64 libdbus-1-3 \
  fonts-noto-cjk

echo "== 3. 安装 Python Playwright（阿里云 PyPI）=="
pip install --quiet -i https://mirrors.aliyun.com/pypi/simple/ \
  --trusted-host mirrors.aliyun.com "playwright==1.48.0"

echo "== 4. 下载 Chromium（npm 镜像）=="
if [ ! -d "$HOME/.cache/ms-playwright/chromium-1140" ]; then
  cd /tmp && npm install --prefix /tmp/pw playwright@1.48.0 >/dev/null 2>&1 || true
  cd /tmp/pw && PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright \
    npx playwright install chromium || true
fi

echo "== 5. 自检 =="
python3 - << 'PY'
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--no-sandbox"])
    print("Playwright OK, Chromium", b.version)
    b.close()
PY
echo "完成"
