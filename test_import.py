#!/usr/bin/env python3
"""测试导入是否正常"""

import os
import sys

# 将当前目录添加到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 动态导入 gitlab-stats.py 中的 GitLabStatsCollector 类
import importlib.util
spec = importlib.util.spec_from_file_location("gitlab_stats", os.path.join(os.path.dirname(__file__), "gitlab-stats.py"))
gitlab_stats_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gitlab_stats_module)
GitLabStatsCollector = gitlab_stats_module.GitLabStatsCollector

print("✅ 导入成功!")
print(f"GitLabStatsCollector 类: {GitLabStatsCollector}")
print(f"类方法: {[m for m in dir(GitLabStatsCollector) if not m.startswith('_')]}")
