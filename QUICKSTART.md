# 快速使用指南

## 问题解决

### 导入错误已修复

之前的错误 `ModuleNotFoundError: No module named 'gitlab_stats'` 已经修复。

现在使用动态导入方式,直接从 `gitlab-stats.py` 文件导入 `GitLabStatsCollector` 类。

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
# 复制配置模板
cp .env.example .env

# 编辑配置文件,填入实际值
vim .env
```

配置内容示例:
```bash
# GitLab 配置
GITLAB_URL=https://gitlab.example.com
GITLAB_TOKEN=your_personal_access_token

# 阿里云 OSS 配置
OSS_ACCESS_KEY_ID=your_access_key_id
OSS_ACCESS_KEY_SECRET=your_access_key_secret
OSS_ENDPOINT=oss-cn-hangzhou.aliyuncs.com
OSS_BUCKET_NAME=your_bucket_name

# HTTP 服务配置
PORT=5000
```

### 3. 测试导入

```bash
python test_import.py
```

如果看到 `✅ 导入成功!`,说明导入正常。

### 4. 启动服务

**方式1: 使用启动脚本 (推荐)**
```bash
chmod +x start_service.sh
./start_service.sh
```

**方式2: 手动启动**
```bash
source .env
python gitlab_stats_service.py
```

### 5. 测试接口

**健康检查:**
```bash
curl http://localhost:5000/health
```

**执行统计任务:**
```bash
curl -X POST http://localhost:5000/stats/execute \
  -H "Content-Type: application/json" \
  -d '{
    "month": "2024-03",
    "compare_previous": true,
    "html": true
  }'
```

**查询任务状态:**
```bash
curl http://localhost:5000/stats/status/<task_id>
```

## 文件说明

- `gitlab-stats.py` - 核心统计脚本
- `gitlab_stats_service.py` - HTTP 服务
- `start_service.sh` - 启动脚本
- `test_import.py` - 导入测试脚本
- `.env.example` - 配置模板
- `requirements.txt` - 依赖包列表

## 常见问题

### Q: 为什么不用 `from gitlab_stats import ...`?

A: 因为 `gitlab-stats.py` 文件名包含连字符 `-`,不符合 Python 模块命名规范。我们使用动态导入方式解决这个问题。

### Q: 如何验证配置是否正确?

A: 运行 `python test_import.py` 测试导入,然后检查环境变量:
```bash
echo $GITLAB_URL
echo $OSS_ACCESS_KEY_ID
```

### Q: 服务启动后如何访问?

A: 服务默认在 `http://0.0.0.0:5000` 启动,可以通过以下方式访问:
- 本地: `http://localhost:5000`
- 局域网: `http://<your-ip>:5000`

## 下一步

1. 配置定时任务自动执行
2. 部署到生产环境
3. 添加监控和告警

详细文档请参考 `README_SERVICE.md` (如果存在)。
