#!/usr/bin/env python3
"""
GitLab 统计 HTTP 服务
提供 HTTP 接口供外部定时调用,异步执行统计任务
"""

import os
import sys
import json
import threading
import uuid
from datetime import datetime
from typing import Dict, Optional
from flask import Flask, request, jsonify
import oss2

# 导入统计收集器 (从 gitlab-stats.py 文件)
# 将当前目录添加到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 动态导入 gitlab-stats.py 中的 GitLabStatsCollector 类
import importlib.util
spec = importlib.util.spec_from_file_location("gitlab_stats", os.path.join(os.path.dirname(__file__), "gitlab-stats.py"))
gitlab_stats_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gitlab_stats_module)
GitLabStatsCollector = gitlab_stats_module.GitLabStatsCollector

app = Flask(__name__)

# 全局任务存储
tasks: Dict[str, Dict] = {}

# OSS 配置
OSS_ACCESS_KEY_ID = os.getenv('OSS_ACCESS_KEY_ID', '')
OSS_ACCESS_KEY_SECRET = os.getenv('OSS_ACCESS_KEY_SECRET', '')
OSS_ENDPOINT = os.getenv('OSS_ENDPOINT', 'oss-cn-hangzhou.aliyuncs.com')
OSS_BUCKET_NAME = os.getenv('OSS_BUCKET_NAME', '')

# GitLab 配置
GITLAB_URL = os.getenv('GITLAB_URL', '')
GITLAB_TOKEN = os.getenv('GITLAB_TOKEN', '')


class OSSUploader:
    """阿里云 OSS 上传器"""
    
    def __init__(self, access_key_id: str, access_key_secret: str, endpoint: str, bucket_name: str):
        self.auth = oss2.Auth(access_key_id, access_key_secret)
        self.bucket = oss2.Bucket(self.auth, endpoint, bucket_name)
        self.bucket_name = bucket_name
        self.endpoint = endpoint
        self.host_name = self._clean_endpoint(endpoint)
    
    def _clean_endpoint(self, endpoint: str) -> str:
        """去除 Endpoint 中的协议头 (http:// 或 https://)"""
        if endpoint.startswith("http://"):
            return endpoint[7:]
        elif endpoint.startswith("https://"):
            return endpoint[8:]
        else:
            return endpoint

    def upload_file(self, local_file: str, remote_path: str) -> str:
        """
        上传文件到 OSS
        
        :param local_file: 本地文件路径
        :param remote_path: OSS 远程路径
        :return: OSS 文件 URL
        """
        try:
            self.bucket.put_object_from_file(remote_path, local_file)
            #url = f"https://{self.bucket_name}.{self.endpoint.split('//')[-1]}/{remote_path}"
            url = f"https://{self.bucket_name}.{self.host_name}/{remote_path}"
            return url
        except Exception as e:
            print(f"上传文件到 OSS 失败: {e}", file=sys.stderr)
            raise


def save_execution_result(
    output_prefix: str,
    project_stats: list,
    author_stats: list,
    global_stats: dict,
    previous_stats: Optional[list] = None,
    month: Optional[str] = None
) -> str:
    """
    保存执行结果为 TXT 文件
    
    :return: TXT 文件路径
    """
    txt_filename = f"{output_prefix}_summary.txt"
    
    # 计算汇总数据
    total_projects = len(project_stats)
    total_commits = sum(p["total_commits"] for p in project_stats)
    total_additions = sum(p["total_additions"] for p in project_stats)
    total_deletions = sum(p["total_deletions"] for p in project_stats)
    total_contributors = len(global_stats)
    
    with open(txt_filename, "w", encoding="utf-8") as f:
        f.write("=" * 60 + "\n")
        f.write("GitLab 代码统计报告\n")
        f.write("=" * 60 + "\n\n")
        
        f.write(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        if month:
            f.write(f"统计月份: {month}\n")
        f.write("\n")
        
        f.write("汇总统计:\n")
        f.write("-" * 60 + "\n")
        f.write(f"项目总数: {total_projects}\n")
        f.write(f"提交总数: {total_commits:,}\n")
        f.write(f"新增行数: {total_additions:,}\n")
        f.write(f"删除行数: {total_deletions:,}\n")
        f.write(f"净增行数: {total_additions - total_deletions:,}\n")
        f.write(f"贡献者总数: {total_contributors}\n")
        f.write("\n")
        
        # 环比数据
        if previous_stats:
            prev_commits = sum(item["total_commits"] for item in previous_stats)
            prev_additions = sum(item["total_additions"] for item in previous_stats)
            prev_deletions = sum(item["total_deletions"] for item in previous_stats)
            
            f.write("环比对比:\n")
            f.write("-" * 60 + "\n")
            if prev_commits > 0:
                commits_change = (total_commits - prev_commits) / prev_commits * 100
                f.write(f"提交次数环比: {commits_change:+.2f}% ({prev_commits} → {total_commits})\n")
            if prev_additions > 0:
                additions_change = (total_additions - prev_additions) / prev_additions * 100
                f.write(f"新增行数环比: {additions_change:+.2f}% ({prev_additions} → {total_additions})\n")
            if prev_deletions > 0:
                deletions_change = (total_deletions - prev_deletions) / prev_deletions * 100
                f.write(f"删除行数环比: {deletions_change:+.2f}% ({prev_deletions} → {total_deletions})\n")
            f.write("\n")
        
        # Top 10 贡献者
        f.write("Top 10 贡献者:\n")
        f.write("-" * 60 + "\n")
        sorted_contributors = sorted(
            global_stats.items(),
            key=lambda x: x[1]["commits"],
            reverse=True
        )[:10]
        for idx, (email, stats) in enumerate(sorted_contributors, 1):
            f.write(f"{idx}. {stats['name']} <{email}>\n")
            f.write(f"   提交: {stats['commits']} | 新增: +{stats['additions']:,} | 删除: -{stats['deletions']:,}\n")
        f.write("\n")
        
        # 项目详情
        f.write("项目详情:\n")
        f.write("-" * 60 + "\n")
        for project in project_stats:
            f.write(f"\n项目: {project['project_name']}\n")
            f.write(f"路径: {project['project_path']}\n")
            f.write(f"提交数: {project['total_commits']:,}\n")
            f.write(f"新增行数: {project['total_additions']:,}\n")
            f.write(f"删除行数: {project['total_deletions']:,}\n")
            f.write(f"贡献者数: {project['contributors_count']}\n")
    
    return txt_filename


def upload_to_oss(output_prefix: str, uploader: OSSUploader, month: Optional[str] = None) -> Dict[str, str]:
    """
    上传所有生成的文件到 OSS
    
    :return: 文件 URL 字典
    """
    uploaded_files = {}
    
    # 定义要上传的文件
    files_to_upload = [
        f"{output_prefix}_summary.txt",
        f"{output_prefix}_projects.csv",
        f"{output_prefix}_authors_by_project.csv",
        f"{output_prefix}_global_authors.csv",
        f"{output_prefix}_report.html",
    ]
    
    # 可选文件
    commit_details_file = f"{output_prefix}_commit_details.csv"
    if os.path.exists(commit_details_file):
        files_to_upload.append(commit_details_file)
    
    # 上传到 OSS
    oss_path_prefix = f"gitlab-stats/{month}" if month else f"gitlab-stats/{datetime.now().strftime('%Y%m')}"
    
    for local_file in files_to_upload:
        if os.path.exists(local_file):
            remote_path = f"{oss_path_prefix}/{os.path.basename(local_file)}"
            try:
                url = uploader.upload_file(local_file, remote_path)
                uploaded_files[os.path.basename(local_file)] = url
                print(f"已上传: {local_file} -> {url}")
            except Exception as e:
                print(f"上传失败: {local_file} - {e}", file=sys.stderr)
    
    return uploaded_files


def execute_stats_task(task_id: str, params: dict):
    """
    异步执行统计任务
    
    :param task_id: 任务 ID
    :param params: 任务参数
    """
    try:
        tasks[task_id]["status"] = "running"
        tasks[task_id]["start_time"] = datetime.now().isoformat()
        
        # 创建收集器
        collector = GitLabStatsCollector(
            gitlab_url=params.get("gitlab_url", GITLAB_URL),
            private_token=params.get("gitlab_token", GITLAB_TOKEN),
            verify_ssl=params.get("verify_ssl", True),
            per_page=params.get("per_page", 100),
            rate_limit_delay=params.get("delay", 0.1),
        )
        
        # 处理月份参数
        month = params.get("month")
        since = None
        until = None
        previous_since = None
        previous_until = None
        
        if month:
            from dateutil.relativedelta import relativedelta
            year, m = map(int, month.split('-'))
            since = datetime(year, m, 1).isoformat() + "Z"
            if m == 12:
                until = datetime(year + 1, 1, 1).isoformat() + "Z"
            else:
                until = datetime(year, m + 1, 1).isoformat() + "Z"
            
            if params.get("compare_previous"):
                prev_month_date = datetime(year, m, 1) - relativedelta(months=1)
                previous_since = prev_month_date.isoformat() + "Z"
                if prev_month_date.month == 12:
                    previous_until = datetime(prev_month_date.year + 1, 1, 1).isoformat() + "Z"
                else:
                    previous_until = datetime(prev_month_date.year, prev_month_date.month + 1, 1).isoformat() + "Z"
        
        # 收集数据
        project_stats, author_stats, global_stats, commit_details = collector.collect_all_stats(
            skip_empty_projects=not params.get("include_empty", False),
            save_commit_details=params.get("save_commit_details", False),
            include_all_branches=params.get("all_branches", False),
            since=since,
            until=until
        )
        
        # 收集环比数据
        previous_stats = None
        if params.get("compare_previous") and previous_since:
            previous_stats, _, _, _ = collector.collect_all_stats(
                skip_empty_projects=not params.get("include_empty", False),
                save_commit_details=False,
                include_all_branches=params.get("all_branches", False),
                since=previous_since,
                until=previous_until
            )
        
        # 生成输出文件前缀
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_prefix = f"gitlab_stats_{timestamp}"
        
        # 导出 CSV
        collector.export_to_csv(
            project_stats,
            author_stats,
            global_stats,
            commit_details if params.get("save_commit_details") else None,
            output_prefix
        )
        
        # 导出 HTML
        if params.get("html", True):
            collector.export_to_html(
                project_stats,
                author_stats,
                global_stats,
                commit_details if params.get("save_commit_details") else None,
                output_prefix
            )
        
        # 保存执行结果
        txt_file = save_execution_result(
            output_prefix,
            project_stats,
            author_stats,
            global_stats,
            previous_stats,
            month
        )
        
        # 上传到 OSS
        uploader = OSSUploader(
            OSS_ACCESS_KEY_ID,
            OSS_ACCESS_KEY_SECRET,
            OSS_ENDPOINT,
            OSS_BUCKET_NAME
        )
        uploaded_files = upload_to_oss(output_prefix, uploader, month)
        
        # 更新任务状态
        tasks[task_id]["status"] = "completed"
        tasks[task_id]["end_time"] = datetime.now().isoformat()
        tasks[task_id]["result"] = {
            "total_projects": len(project_stats),
            "total_commits": sum(p["total_commits"] for p in project_stats),
            "total_additions": sum(p["total_additions"] for p in project_stats),
            "total_deletions": sum(p["total_deletions"] for p in project_stats),
            "total_contributors": len(global_stats),
            "files": uploaded_files,
            "txt_file": txt_file
        }
        
    except Exception as e:
        tasks[task_id]["status"] = "failed"
        tasks[task_id]["end_time"] = datetime.now().isoformat()
        tasks[task_id]["error"] = str(e)
        import traceback
        tasks[task_id]["traceback"] = traceback.format_exc()


@app.route('/health', methods=['GET'])
def health_check():
    """健康检查接口"""
    return jsonify({"status": "ok", "timestamp": datetime.now().isoformat()})


@app.route('/stats/execute', methods=['POST'])
def execute_stats():
    """
    执行统计任务接口
    
    请求参数:
    {
        "month": "2024-01",           // 可选,统计指定月份
        "compare_previous": true,     // 可选,是否环比
        "all_branches": false,        // 可选,是否统计所有分支
        "html": true,                 // 可选,是否生成HTML报告
        "save_commit_details": false, // 可选,是否保存提交明细
        "include_empty": false,       // 可选,是否包含空项目
        "gitlab_url": "...",          // 可选,覆盖默认GitLab URL
        "gitlab_token": "..."         // 可选,覆盖默认GitLab Token
    }
    
    返回:
    {
        "status": "ok",
        "task_id": "xxx",
        "message": "任务已开始执行"
    }
    """
    try:
        # 获取参数
        params = request.get_json() or {}
        
        # 生成任务 ID
        task_id = str(uuid.uuid4())
        
        # 初始化任务
        tasks[task_id] = {
            "status": "pending",
            "created_at": datetime.now().isoformat(),
            "params": params
        }
        
        # 启动异步任务
        thread = threading.Thread(
            target=execute_stats_task,
            args=(task_id, params)
        )
        thread.daemon = True
        thread.start()
        
        return jsonify({
            "status": "ok",
            "task_id": task_id,
            "message": "任务已开始执行"
        })
        
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


@app.route('/stats/status/<task_id>', methods=['GET'])
def get_task_status(task_id: str):
    """
    查询任务状态接口
    
    返回:
    {
        "task_id": "xxx",
        "status": "running|completed|failed",
        "start_time": "...",
        "end_time": "...",
        "result": {...},
        "error": "..."
    }
    """
    if task_id not in tasks:
        return jsonify({
            "status": "error",
            "message": "任务不存在"
        }), 404
    
    task = tasks[task_id]
    response = {
        "task_id": task_id,
        "status": task["status"],
        "created_at": task["created_at"]
    }
    
    if "start_time" in task:
        response["start_time"] = task["start_time"]
    
    if "end_time" in task:
        response["end_time"] = task["end_time"]
    
    if "result" in task:
        response["result"] = task["result"]
    
    if "error" in task:
        response["error"] = task["error"]
    
    if "traceback" in task:
        response["traceback"] = task["traceback"]
    
    return jsonify(response)


@app.route('/stats/tasks', methods=['GET'])
def list_tasks():
    """列出所有任务"""
    task_list = []
    for task_id, task in tasks.items():
        task_list.append({
            "task_id": task_id,
            "status": task["status"],
            "created_at": task["created_at"]
        })
    
    return jsonify({
        "total": len(task_list),
        "tasks": task_list
    })


if __name__ == '__main__':
    # 检查必要的环境变量
    required_vars = ['OSS_ACCESS_KEY_ID', 'OSS_ACCESS_KEY_SECRET', 'OSS_BUCKET_NAME', 'GITLAB_URL', 'GITLAB_TOKEN']
    missing_vars = [var for var in required_vars if not os.getenv(var)]
    
    if missing_vars:
        print(f"错误: 缺少必要的环境变量: {', '.join(missing_vars)}", file=sys.stderr)
        print("请设置以下环境变量:", file=sys.stderr)
        for var in required_vars:
            print(f"  export {var}='your_value'", file=sys.stderr)
        sys.exit(1)
    
    # 启动 HTTP 服务
    port = int(os.getenv('PORT', 5000))
    print(f"启动 GitLab 统计 HTTP 服务,端口: {port}")
    app.run(host='0.0.0.0', port=port, debug=False)
