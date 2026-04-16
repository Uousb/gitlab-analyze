#!/bin/bash
# GitLab 统计服务启动脚本

# # 检查 .env 文件是否存在
# if [ ! -f ".env" ]; then
#     echo "❌ 错误: .env 文件不存在"
#     echo "请先复制配置模板并填写配置:"
#     echo "  cp .env.example .env"
#     echo "  vim .env"
#     exit 1
# fi

# # 加载环境变量
# echo "📝 加载环境变量..."
# set -a
# source .env
# set +a

# 检查必要的环境变量
required_vars=("GITLAB_URL" "GITLAB_TOKEN" "OSS_ACCESS_KEY_ID" "OSS_ACCESS_KEY_SECRET" "OSS_BUCKET_NAME")
missing_vars=()

for var in "${required_vars[@]}"; do
    if [ -z "${!var}" ]; then
        missing_vars+=("$var")
    fi
done

if [ ${#missing_vars[@]} -gt 0 ]; then
    echo "❌ 错误: 缺少必要的环境变量:"
    for var in "${missing_vars[@]}"; do
        echo "  - $var"
    done
    exit 1
fi

echo "✅ 环境变量检查通过"
echo ""
echo "🚀 启动 GitLab 统计 HTTP 服务..."
echo "端口: ${PORT:-5000}"
echo ""

# 启动服务
python gitlab_stats_service.py
