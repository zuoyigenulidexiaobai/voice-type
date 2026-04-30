#!/bin/bash
set -e

# ============================================================
# Voice Type Relay Server - 一键部署脚本
# 用法: ssh root@YOUR_SERVER 'bash -s' < deploy.sh
# ============================================================

echo "========================================="
echo "  Voice Type Relay Server 部署脚本"
echo "========================================="

# --- 检查是否root ---
if [ "$EUID" -ne 0 ]; then
    echo "艹，请用root用户运行这个脚本！"
    exit 1
fi

# --- 安装Docker ---
if ! command -v docker &> /dev/null; then
    echo "[1/4] 安装Docker..."
    apt-get update
    apt-get install -y ca-certificates curl gnupg
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg
    echo \
      "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
      $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
      tee /etc/apt/sources.list.d/docker.list > /dev/null
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
    systemctl enable docker
    systemctl start docker
    echo "Docker安装完成！"
else
    echo "[1/4] Docker已安装，跳过"
fi

# --- 安装docker compose插件 ---
if ! docker compose version &> /dev/null; then
    echo "安装docker compose插件..."
    apt-get install -y docker-compose-plugin
fi

# --- 创建项目目录 ---
DEPLOY_DIR="/opt/voice-type"
echo "[2/4] 部署目录: $DEPLOY_DIR"
mkdir -p "$DEPLOY_DIR"

# --- 上传文件提示 ---
echo "[3/4] 需要上传项目文件到服务器..."
echo ""
echo "  请在本地执行以下命令上传项目文件："
echo ""
echo "  scp -r server/ shared/ Dockerfile docker-compose.yml .dockerignore root@YOUR_SERVER:$DEPLOY_DIR/"
echo ""
echo "  或者用rsync："
echo "  rsync -avz --exclude='client' --exclude='.git' --exclude='config.json' ./ root@YOUR_SERVER:$DEPLOY_DIR/"
echo ""

# --- 构建并启动 ---
echo "[4/4] 构建并启动容器..."
cd "$DEPLOY_DIR"
docker compose build
docker compose up -d

echo ""
echo "========================================="
echo "  部署完成！"
echo "========================================="
echo ""
echo "  Relay服务器地址: ws://YOUR_SERVER_IP:8766/relay"
echo ""
echo "  客户端启动命令:"
echo "  python client/main.py --server ws://YOUR_SERVER_IP:8766/relay"
echo ""
echo "  查看日志: docker compose -f $DEPLOY_DIR/docker-compose.yml logs -f"
echo "  停止服务: docker compose -f $DEPLOY_DIR/docker-compose.yml down"
echo "  重启服务: docker compose -f $DEPLOY_DIR/docker-compose.yml restart"
echo ""
echo "  注意: 使用ws://而非wss://，因为没有SSL证书"
echo "  如果需要wss://，请配置域名和SSL证书"
echo "========================================="
