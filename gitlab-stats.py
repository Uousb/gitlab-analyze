#!/usr/bin/env python3
"""
GitLab 全项目代码提交量统计工具（含作者统计）
通过 GitLab API 获取所有可见项目的提交统计信息，包括每位作者的提交情况
"""

import csv
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
from typing import Dict, List, Optional, Tuple, Set

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class GitLabStatsCollector:
    """GitLab 统计信息收集器"""

    def __init__(
        self,
        gitlab_url: str,
        private_token: str,
        verify_ssl: bool = True,
        per_page: int = 100,
        rate_limit_delay: float = 0.1,
    ):
        """
        初始化收集器

        :param gitlab_url: GitLab 实例地址，如 https://gitlab.example.com
        :param private_token: 个人访问令牌 (Personal Access Token)
        :param verify_ssl: 是否验证 SSL 证书，自签名证书可设为 False
        :param per_page: API 每页返回数量，最大 100
        :param rate_limit_delay: 每次请求后的延时（秒），避免触发速率限制
        """
        self.gitlab_url = gitlab_url.rstrip("/")
        self.api_base = f"{self.gitlab_url}/api/v4"
        self.headers = {"PRIVATE-TOKEN": private_token}
        self.verify_ssl = verify_ssl
        self.per_page = min(per_page, 100)
        self.rate_limit_delay = rate_limit_delay

        # 配置带重试机制的 session
        self.session = requests.Session()
        retry_strategy = Retry(
            total=3,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

        # 禁用 SSL 警告（当 verify_ssl=False 时）
        if not verify_ssl:
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def _request(self, endpoint: str, params: Optional[Dict] = None) -> List[Dict]:
        """
        发送 GET 请求并处理分页，返回全部数据列表

        :param endpoint: API 端点路径，如 "/projects"
        :param params: 查询参数字典
        :return: 合并后的数据列表
        """
        all_data = []
        page = 1
        params = params or {}
        params["per_page"] = self.per_page

        while True:
            params["page"] = page
            url = f"{self.api_base}{endpoint}"
            try:
                response = self.session.get(
                    url,
                    headers=self.headers,
                    params=params,
                    verify=self.verify_ssl,
                    timeout=30,
                )
                response.raise_for_status()

                data = response.json()
                if not data:
                    break

                all_data.extend(data)

                # 检查是否还有下一页
                next_page = response.headers.get("X-Next-Page")
                if not next_page:
                    break

                page += 1
                time.sleep(self.rate_limit_delay)

            except requests.exceptions.RequestException as e:
                print(f"请求失败 (endpoint: {endpoint}, page: {page}): {e}", file=sys.stderr)
                raise

        return all_data

    def get_all_projects(self, include_statistics: bool = True) -> List[Dict]:
        """
        获取所有可见项目

        :param include_statistics: 是否在项目信息中包含 statistics（如提交数、仓库大小）
        :return: 项目列表
        """
        print("正在获取项目列表...")
        params = {
            "simple": False,  # 返回完整信息
            "statistics": include_statistics,
            "order_by": "id",
            "sort": "asc",
        }
        projects = self._request("/projects", params)
        print(f"获取到 {len(projects)} 个项目")
        return projects

    def get_project_branches(self, project_id: int) -> List[Dict]:
        """
        获取项目的所有分支列表

        :param project_id: 项目 ID
        :return: 分支列表
        """
        endpoint = f"/projects/{project_id}/repository/branches"
        try:
            branches = self._request(endpoint)
            return branches
        except requests.exceptions.RequestException as e:
            print(f"    获取项目 {project_id} 分支列表失败: {e}", file=sys.stderr)
            return []

    def get_project_commits_detailed_stats(
        self, 
        project_id: int,
        branch_name: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None
    ) -> Tuple[int, int, int, Dict[str, Dict], List[Dict]]:
        """
        获取单个项目的详细提交统计（提交数、新增行数、删除行数、作者统计）

        :param project_id: 项目 ID
        :param branch_name: 分支名称，如果为 None 则使用默认分支
        :param since: 开始时间 (ISO 8601格式，如 2024-01-01T00:00:00Z)
        :param until: 结束时间 (ISO 8601格式，如 2024-01-31T23:59:59Z)
        :return: (提交总数, 累计新增行数, 累计删除行数, 作者统计字典, 提交明细列表)
                 作者统计字典格式: {author_email: {"name": name, "commits": count, 
                                            "additions": total, "deletions": total}}
        """
        endpoint = f"/projects/{project_id}/repository/commits"
        params = {"with_stats": "true"}  # 返回每个提交的 stats 信息
        if branch_name:
            params["ref_name"] = branch_name
        if since:
            params["since"] = since
        if until:
            params["until"] = until

        total_commits = 0
        total_additions = 0
        total_deletions = 0
        author_stats = defaultdict(lambda: {"name": "", "commits": 0, "additions": 0, "deletions": 0})
        commit_details = []  # 保存每个提交的详细信息

        print(f"  正在统计项目 ID: {project_id} 的提交记录...")

        page = 1
        while True:
            params["page"] = page
            params["per_page"] = self.per_page
            url = f"{self.api_base}{endpoint}"

            try:
                response = self.session.get(
                    url,
                    headers=self.headers,
                    params=params,
                    verify=self.verify_ssl,
                    timeout=30,
                )
                response.raise_for_status()
                commits = response.json()

                if not commits:
                    break

                total_commits += len(commits)

                # 处理每个提交的详细信息
                for commit in commits:
                    # 获取作者信息
                    author_name = commit.get("author_name", "Unknown")
                    author_email = commit.get("author_email", "unknown@example.com")
                    
                    # 获取代码变更统计
                    stats = commit.get("stats", {})
                    additions = stats.get("additions", 0)
                    deletions = stats.get("deletions", 0)
                    
                    # 累加总体统计
                    total_additions += additions
                    total_deletions += deletions
                    
                    # 累加作者统计
                    author_stats[author_email]["name"] = author_name
                    author_stats[author_email]["commits"] += 1
                    author_stats[author_email]["additions"] += additions
                    author_stats[author_email]["deletions"] += deletions
                    
                    # 保存提交明细
                    commit_details.append({
                        "commit_id": commit.get("id", ""),
                        "short_id": commit.get("short_id", ""),
                        "title": commit.get("title", ""),
                        "author_name": author_name,
                        "author_email": author_email,
                        "committed_date": commit.get("committed_date", ""),
                        "additions": additions,
                        "deletions": deletions,
                        "web_url": commit.get("web_url", ""),
                    })

                # 检查是否还有下一页
                next_page = response.headers.get("X-Next-Page")
                if not next_page:
                    break

                page += 1
                time.sleep(self.rate_limit_delay)

            except requests.exceptions.RequestException as e:
                print(f"    项目 {project_id} 提交统计失败: {e}", file=sys.stderr)
                # 返回已统计的部分数据，并标记错误
                return total_commits, total_additions, total_deletions, dict(author_stats), commit_details

        # 按提交次数排序作者统计
        sorted_author_stats = dict(sorted(
            author_stats.items(), 
            key=lambda x: x[1]["commits"], 
            reverse=True
        ))
        
        print(f"    项目 ID {project_id}: {total_commits} 次提交, "
              f"新增 {total_additions} 行, 删除 {total_deletions} 行, "
              f"{len(sorted_author_stats)} 位贡献者")
        
        return total_commits, total_additions, total_deletions, sorted_author_stats, commit_details

    def collect_all_stats(
        self, 
        skip_empty_projects: bool = True,
        save_commit_details: bool = False,
        include_all_branches: bool = False,
        since: Optional[str] = None,
        until: Optional[str] = None
    ) -> Tuple[List[Dict], List[Dict], Dict[str, Dict]]:
        """
        收集所有项目的提交统计信息

        :param skip_empty_projects: 是否跳过空项目（无提交记录）
        :param save_commit_details: 是否保存每个提交的详细信息（数据量可能很大）
        :param include_all_branches: 是否统计所有分支（默认只统计默认分支）
        :param since: 开始时间 (ISO 8601格式)
        :param until: 结束时间 (ISO 8601格式)
        :return: (项目汇总统计列表, 作者统计列表, 全局作者统计字典)
        """
        projects = self.get_all_projects(include_statistics=False)
        project_results = []
        all_author_stats = []  # 每个项目的作者统计（展开格式）
        global_author_stats = defaultdict(lambda: {"name": "", "commits": 0, "additions": 0, "deletions": 0})
        all_commit_details = [] if save_commit_details else None

        for idx, project in enumerate(projects, 1):
            project_id = project["id"]
            project_name = project["name"]
            project_path = project["path_with_namespace"]
            default_branch = project.get("default_branch", "")

            print(f"\n[{idx}/{len(projects)}] 处理项目: {project_path}")

            # 跳过已归档的项目
            if project.get("archived", False):
                print(f"  项目已归档，跳过")
                continue

            # 确定要统计的分支列表
            if include_all_branches:
                print(f"  获取所有分支...")
                branches = self.get_project_branches(project_id)
                if not branches:
                    print(f"  项目无分支，跳过")
                    continue
                branch_names = [branch["name"] for branch in branches]
                print(f"  找到 {len(branch_names)} 个分支")
            else:
                if not default_branch:
                    print(f"  项目无默认分支，可能为空仓库，跳过")
                    continue
                branch_names = [default_branch]

            # 统计每个分支的提交
            project_total_commits = 0
            project_total_additions = 0
            project_total_deletions = 0
            project_contributors = set()
            
            for branch_name in branch_names:
                print(f"  统计分支: {branch_name}")
                commits, additions, deletions, author_stats, commit_details = \
                    self.get_project_commits_detailed_stats(project_id, branch_name, since, until)

                if skip_empty_projects and commits == 0:
                    continue

                project_total_commits += commits
                project_total_additions += additions
                project_total_deletions += deletions
                project_contributors.update(author_stats.keys())

                # 保存作者统计（每个项目-分支-作者一行）
                for author_email, stats in author_stats.items():
                    all_author_stats.append({
                        "project_id": project_id,
                        "project_path": project_path,
                        "branch_name": branch_name,
                        "author_name": stats["name"],
                        "author_email": author_email,
                        "commits": stats["commits"],
                        "additions": stats["additions"],
                        "deletions": stats["deletions"],
                    })
                    
                    # 更新全局作者统计
                    global_author_stats[author_email]["name"] = stats["name"]
                    global_author_stats[author_email]["commits"] += stats["commits"]
                    global_author_stats[author_email]["additions"] += stats["additions"]
                    global_author_stats[author_email]["deletions"] += stats["deletions"]
                
                # 保存提交明细（如果启用）
                if save_commit_details:
                    for detail in commit_details:
                        detail["project_id"] = project_id
                        detail["project_path"] = project_path
                        detail["branch_name"] = branch_name
                    all_commit_details.extend(commit_details)

            # 跳过空项目
            if skip_empty_projects and project_total_commits == 0:
                print(f"  项目无提交记录，跳过")
                continue

            # 保存项目汇总信息
            if project_total_commits > 0:
                project_results.append({
                    "project_id": project_id,
                    "project_name": project_name,
                    "project_path": project_path,
                    "default_branch": default_branch,
                    "branches_count": len(branch_names),
                    "web_url": project.get("web_url", ""),
                    "created_at": project.get("created_at", ""),
                    "last_activity_at": project.get("last_activity_at", ""),
                    "total_commits": project_total_commits,
                    "total_additions": project_total_additions,
                    "total_deletions": project_total_deletions,
                    "contributors_count": len(project_contributors),
                })

        # 按提交次数排序全局作者统计
        sorted_global_stats = dict(sorted(
            global_author_stats.items(), 
            key=lambda x: x[1]["commits"], 
            reverse=True
        ))

        return project_results, all_author_stats, sorted_global_stats, all_commit_details

    def export_to_csv(
        self, 
        project_stats: List[Dict], 
        author_stats: List[Dict],
        global_author_stats: Dict[str, Dict],
        commit_details: Optional[List[Dict]] = None,
        output_prefix: str = None
    ) -> Dict[str, str]:
        """
        将统计结果导出为多个 CSV 文件

        :param project_stats: 项目汇总统计
        :param author_stats: 项目-作者统计
        :param global_author_stats: 全局作者统计
        :param commit_details: 提交明细（可选）
        :param output_prefix: 输出文件前缀
        :return: 生成的文件名字典
        """
        if not output_prefix:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_prefix = f"gitlab_stats_{timestamp}"
        
        generated_files = {}

        # 1. 项目汇总统计
        project_filename = f"{output_prefix}_projects.csv"
        project_fieldnames = [
            "project_id", "project_name", "project_path", "default_branch",
            "branches_count", "web_url", "created_at", "last_activity_at", 
            "total_commits", "total_additions", "total_deletions", "contributors_count"
        ]
        with open(project_filename, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=project_fieldnames)
            writer.writeheader()
            writer.writerows(project_stats)
        generated_files["projects"] = project_filename
        print(f"项目汇总已保存至: {project_filename}")

        # 2. 项目-分支-作者统计（每个项目每个分支每位作者的贡献）
        author_filename = f"{output_prefix}_authors_by_project.csv"
        author_fieldnames = [
            "project_id", "project_path", "branch_name", "author_name", "author_email",
            "commits", "additions", "deletions"
        ]
        with open(author_filename, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=author_fieldnames)
            writer.writeheader()
            writer.writerows(author_stats)
        generated_files["authors_by_project"] = author_filename
        print(f"项目-分支-作者统计已保存至: {author_filename}")

        # 3. 全局作者统计（所有项目的汇总）
        global_filename = f"{output_prefix}_global_authors.csv"
        global_stats_list = []
        for email, stats in global_author_stats.items():
            global_stats_list.append({
                "author_name": stats["name"],
                "author_email": email,
                "total_commits": stats["commits"],
                "total_additions": stats["additions"],
                "total_deletions": stats["deletions"],
                "net_changes": stats["additions"] - stats["deletions"],
            })
        
        global_fieldnames = [
            "author_name", "author_email", "total_commits",
            "total_additions", "total_deletions", "net_changes"
        ]
        with open(global_filename, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=global_fieldnames)
            writer.writeheader()
            writer.writerows(global_stats_list)
        generated_files["global_authors"] = global_filename
        print(f"全局作者统计已保存至: {global_filename}")

        # 4. 提交明细（可选）
        if commit_details:
            details_filename = f"{output_prefix}_commit_details.csv"
            details_fieldnames = [
                "project_id", "project_path", "branch_name", "commit_id", "short_id", "title",
                "author_name", "author_email", "committed_date",
                "additions", "deletions", "web_url"
            ]
            with open(details_filename, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=details_fieldnames)
                writer.writeheader()
                writer.writerows(commit_details)
            generated_files["commit_details"] = details_filename
            print(f"提交明细已保存至: {details_filename}")

        return generated_files

    def export_to_html(
        self,
        project_stats: List[Dict],
        author_stats: List[Dict],
        global_author_stats: Dict[str, Dict],
        commit_details: Optional[List[Dict]] = None,
        output_prefix: str = None
    ) -> str:
        """
        将统计结果导出为HTML报告

        :param project_stats: 项目汇总统计
        :param author_stats: 项目-分支-作者统计
        :param global_author_stats: 全局作者统计
        :param commit_details: 提交明细（可选）
        :param output_prefix: 输出文件前缀
        :return: 生成的HTML文件名
        """
        if not output_prefix:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_prefix = f"gitlab_stats_{timestamp}"
        
        html_filename = f"{output_prefix}_report.html"
        
        # 按项目组织作者统计
        project_authors = {}
        for stat in author_stats:
            project_id = stat["project_id"]
            if project_id not in project_authors:
                project_authors[project_id] = []
            project_authors[project_id].append(stat)
        
        # 按项目组织提交明细
        project_commits = {}
        if commit_details:
            for detail in commit_details:
                project_id = detail["project_id"]
                if project_id not in project_commits:
                    project_commits[project_id] = []
                project_commits[project_id].append(detail)
        
        # 生成HTML
        html_content = self._generate_html_content(
            project_stats, 
            project_authors, 
            global_author_stats,
            project_commits
        )
        
        with open(html_filename, "w", encoding="utf-8") as f:
            f.write(html_content)
        
        print(f"HTML报告已保存至: {html_filename}")
        return html_filename

    def _generate_html_content(
        self,
        project_stats: List[Dict],
        project_authors: Dict[int, List[Dict]],
        global_author_stats: Dict[str, Dict],
        project_commits: Dict[int, List[Dict]]
    ) -> str:
        """生成HTML内容"""
        
        # 计算汇总数据
        total_projects = len(project_stats)
        total_commits = sum(p["total_commits"] for p in project_stats)
        total_additions = sum(p["total_additions"] for p in project_stats)
        total_deletions = sum(p["total_deletions"] for p in project_stats)
        total_contributors = len(global_author_stats)
        
        html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>GitLab 代码统计报告</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}
        body {{
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            padding: 20px;
            color: #333;
        }}
        .container {{
            max-width: 1400px;
            margin: 0 auto;
            background: white;
            border-radius: 10px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.2);
            overflow: hidden;
        }}
        .header {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 30px;
            text-align: center;
        }}
        .header h1 {{
            font-size: 2.5em;
            margin-bottom: 10px;
        }}
        .header p {{
            font-size: 1.1em;
            opacity: 0.9;
        }}
        .summary {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            padding: 30px;
            background: #f8f9fa;
        }}
        .summary-card {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            text-align: center;
            transition: transform 0.3s;
        }}
        .summary-card:hover {{
            transform: translateY(-5px);
        }}
        .summary-card .number {{
            font-size: 2.5em;
            font-weight: bold;
            color: #667eea;
            margin-bottom: 5px;
        }}
        .summary-card .label {{
            color: #666;
            font-size: 0.9em;
        }}
        .section {{
            padding: 30px;
            border-top: 1px solid #eee;
        }}
        .section h2 {{
            color: #667eea;
            margin-bottom: 20px;
            font-size: 1.8em;
        }}
        .project-card {{
            background: #f8f9fa;
            border-radius: 8px;
            padding: 20px;
            margin-bottom: 20px;
            border-left: 4px solid #667eea;
        }}
        .project-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 15px;
        }}
        .project-name {{
            font-size: 1.3em;
            font-weight: bold;
            color: #333;
        }}
        .project-url {{
            color: #667eea;
            text-decoration: none;
            font-size: 0.9em;
        }}
        .project-url:hover {{
            text-decoration: underline;
        }}
        .project-stats {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 10px;
            margin-bottom: 15px;
        }}
        .stat-item {{
            background: white;
            padding: 10px;
            border-radius: 5px;
            text-align: center;
        }}
        .stat-value {{
            font-size: 1.5em;
            font-weight: bold;
            color: #667eea;
        }}
        .stat-label {{
            font-size: 0.8em;
            color: #666;
        }}
        .contributors {{
            background: white;
            padding: 15px;
            border-radius: 5px;
        }}
        .contributors h3 {{
            color: #333;
            margin-bottom: 10px;
            font-size: 1.1em;
        }}
        .contributor-list {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
            gap: 10px;
        }}
        .contributor-item {{
            padding: 10px;
            background: #f8f9fa;
            border-radius: 5px;
            font-size: 0.9em;
        }}
        .contributor-name {{
            font-weight: bold;
            color: #333;
        }}
        .contributor-stats {{
            color: #666;
            font-size: 0.85em;
            margin-top: 3px;
        }}
        .top-contributors {{
            background: white;
            padding: 20px;
            border-radius: 8px;
            margin-top: 20px;
        }}
        .top-contributors h3 {{
            color: #333;
            margin-bottom: 15px;
        }}
        .top-contributor-item {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 10px;
            background: #f8f9fa;
            border-radius: 5px;
            margin-bottom: 10px;
        }}
        .rank {{
            background: #667eea;
            color: white;
            width: 30px;
            height: 30px;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-weight: bold;
            margin-right: 15px;
        }}
        .footer {{
            text-align: center;
            padding: 20px;
            background: #f8f9fa;
            color: #666;
            font-size: 0.9em;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>GitLab 代码统计报告</h1>
            <p>生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>
        </div>
        
        <div class="summary">
            <div class="summary-card">
                <div class="number">{total_projects}</div>
                <div class="label">项目总数</div>
            </div>
            <div class="summary-card">
                <div class="number">{total_commits:,}</div>
                <div class="label">提交总数</div>
            </div>
            <div class="summary-card">
                <div class="number">{total_additions:,}</div>
                <div class="label">新增行数</div>
            </div>
            <div class="summary-card">
                <div class="number">{total_deletions:,}</div>
                <div class="label">删除行数</div>
            </div>
            <div class="summary-card">
                <div class="number">{total_additions - total_deletions:,}</div>
                <div class="label">净增行数</div>
            </div>
            <div class="summary-card">
                <div class="number">{total_contributors}</div>
                <div class="label">贡献者总数</div>
            </div>
        </div>
        
        <div class="section">
            <h2>Top 10 贡献者</h2>
            <div class="top-contributors">
"""
        
        # Top 10 贡献者
        sorted_contributors = sorted(
            global_author_stats.items(),
            key=lambda x: x[1]["commits"],
            reverse=True
        )[:10]
        
        for idx, (email, stats) in enumerate(sorted_contributors, 1):
            html += f"""
                <div class="top-contributor-item">
                    <div style="display: flex; align-items: center;">
                        <div class="rank">{idx}</div>
                        <div>
                            <div style="font-weight: bold;">{stats['name']}</div>
                            <div style="color: #666; font-size: 0.85em;">{email}</div>
                        </div>
                    </div>
                    <div style="text-align: right;">
                        <div style="font-weight: bold; color: #667eea;">{stats['commits']} 次提交</div>
                        <div style="color: #666; font-size: 0.85em;">+{stats['additions']:,} / -{stats['deletions']:,}</div>
                    </div>
                </div>
"""
        
        html += """
            </div>
        </div>
        
        <div class="section">
            <h2>项目详情</h2>
"""
        
        # 项目详情
        for project in project_stats:
            project_id = project["project_id"]
            authors = project_authors.get(project_id, [])
            
            html += f"""
            <div class="project-card">
                <div class="project-header">
                    <div class="project-name">{project['project_name']}</div>
                    <a href="{project['web_url']}" target="_blank" class="project-url">查看项目 →</a>
                </div>
                <div style="color: #666; margin-bottom: 10px; font-size: 0.9em;">
                    {project['project_path']} | 默认分支: {project['default_branch']} | 分支数: {project.get('branches_count', 1)}
                </div>
                <div class="project-stats">
                    <div class="stat-item">
                        <div class="stat-value">{project['total_commits']:,}</div>
                        <div class="stat-label">提交数</div>
                    </div>
                    <div class="stat-item">
                        <div class="stat-value">{project['total_additions']:,}</div>
                        <div class="stat-label">新增行数</div>
                    </div>
                    <div class="stat-item">
                        <div class="stat-value">{project['total_deletions']:,}</div>
                        <div class="stat-label">删除行数</div>
                    </div>
                    <div class="stat-item">
                        <div class="stat-value">{project['contributors_count']}</div>
                        <div class="stat-label">贡献者</div>
                    </div>
                </div>
"""
            
            if authors:
                html += """
                <div class="contributors">
                    <h3>贡献者列表</h3>
                    <div class="contributor-list">
"""
                # 按提交数排序作者
                sorted_authors = sorted(authors, key=lambda x: x["commits"], reverse=True)
                for author in sorted_authors[:20]:  # 只显示前20个贡献者
                    html += f"""
                        <div class="contributor-item">
                            <div class="contributor-name">{author['author_name']}</div>
                            <div class="contributor-stats">
                                {author['commits']} 次提交 | +{author['additions']:,} / -{author['deletions']:,}
                            </div>
                        </div>
"""
                html += """
                    </div>
                </div>
"""
            
            html += """
            </div>
"""
        
        html += f"""
        </div>
        
        <div class="footer">
            <p>Generated by GitLab Stats Collector | {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>
        </div>
    </div>
</body>
</html>
"""
        
        return html


def main():
    """主函数"""
    import argparse

    parser = argparse.ArgumentParser(
        description="统计 GitLab 所有项目的代码提交量（含作者统计）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s --url https://gitlab.example.com --token your_token
  %(prog)s --url https://gitlab.example.com --token your_token --month 2024-01
  %(prog)s --url https://gitlab.example.com --token your_token --month 2024-01 --compare-previous
  %(prog)s --url https://gitlab.example.com --token your_token --all-branches --html
        """
    )
    parser.add_argument(
        "--url", "-u",
        required=True,
        help="GitLab 实例地址，如 https://gitlab.example.com"
    )
    parser.add_argument(
        "--token", "-t",
        required=True,
        help="GitLab 个人访问令牌 (Personal Access Token)"
    )
    parser.add_argument(
        "--output", "-o",
        default=None,
        help="输出文件前缀，默认自动生成"
    )
    parser.add_argument(
        "--no-verify-ssl",
        action="store_true",
        help="跳过 SSL 证书验证（用于自签名证书）"
    )
    parser.add_argument(
        "--per-page",
        type=int,
        default=100,
        help="API 每页数量，最大 100 (默认: 100)"
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.1,
        help="每次 API 请求后的延时秒数，避免触发速率限制 (默认: 0.1)"
    )
    parser.add_argument(
        "--include-empty",
        action="store_true",
        help="统计结果中包含空项目（无提交记录）"
    )
    parser.add_argument(
        "--save-commit-details",
        action="store_true",
        help="保存每个提交的详细信息（数据量可能很大，谨慎使用）"
    )
    parser.add_argument(
        "--all-branches",
        action="store_true",
        help="统计所有分支（默认只统计默认分支，注意：可能会有重复统计）"
    )
    parser.add_argument(
        "--html",
        action="store_true",
        help="生成HTML报告（以项目为核心的可视化报告）"
    )
    parser.add_argument(
        "--month",
        type=str,
        default=None,
        help="统计指定月份的数据，格式: YYYY-MM (如 2024-01)"
    )
    parser.add_argument(
        "--compare-previous",
        action="store_true",
        help="与上月数据进行环比对比（需要配合 --month 使用）"
    )
#    parser.add_argument(
#        "--delay",
#        type=float,
#        default=0.1,
#        help="每次 API 请求后的延时秒数，避免触发速率限制 (默认: 0.1)"
#    )
#    parser.add_argument(
#        "--include-empty",
#        action="store_true",
#        help="统计结果中包含空项目（无提交记录）"
#    )
#    parser.add_argument(
#        "--save-commit-details",
#        action="store_true",
#        help="保存每个提交的详细信息（数据量可能很大，谨慎使用）"
#    )
#    parser.add_argument(
#        "--all-branches",
#        action="store_true",
#        help="统计所有分支（默认只统计默认分支，注意：可能会有重复统计）"
#    )
    parser.add_argument(
        "--html",
        action="store_true",
        help="生成HTML报告（以项目为核心的可视化报告）"
    )

    args = parser.parse_args()

    # 创建收集器实例
    collector = GitLabStatsCollector(
        gitlab_url=args.url,
        private_token=args.token,
        verify_ssl=not args.no_verify_ssl,
        per_page=args.per_page,
        rate_limit_delay=args.delay,
    )

    try:
        print(f"开始统计 GitLab 实例: {args.url}")
        print("=" * 60)

        # 处理月份参数
        since = None
        until = None
        previous_since = None
        previous_until = None
        
        if args.month:
            try:
                # 解析月份参数
                year, month = map(int, args.month.split('-'))
                # 当前月份的开始和结束时间
                since = datetime(year, month, 1).isoformat() + "Z"
                if month == 12:
                    until = datetime(year + 1, 1, 1).isoformat() + "Z"
                else:
                    until = datetime(year, month + 1, 1).isoformat() + "Z"
                
                print(f"统计时间范围: {args.month}")
                
                # 如果需要环比，计算上个月的时间范围
                if args.compare_previous:
                    prev_month_date = datetime(year, month, 1) - relativedelta(months=1)
                    previous_since = prev_month_date.isoformat() + "Z"
                    if prev_month_date.month == 12:
                        previous_until = datetime(prev_month_date.year + 1, 1, 1).isoformat() + "Z"
                    else:
                        previous_until = datetime(prev_month_date.year, prev_month_date.month + 1, 1).isoformat() + "Z"
                    print(f"环比时间范围: {prev_month_date.year}-{prev_month_date.month:02d}")
            except Exception as e:
                print(f"月份参数格式错误: {e}", file=sys.stderr)
                sys.exit(1)

        # 收集当前时间段统计信息
        print("\n收集当前时间段数据...")
        project_stats, author_stats, global_stats, commit_details = collector.collect_all_stats(
            skip_empty_projects=not args.include_empty,
            save_commit_details=args.save_commit_details,
            include_all_branches=args.all_branches,
            since=since,
            until=until
        )

        # 如果需要环比，收集上个月数据
        previous_stats = None
        if args.compare_previous and previous_since:
            print("\n收集上月数据用于环比对比...")
            previous_stats, _, _, _ = collector.collect_all_stats(
                skip_empty_projects=not args.include_empty,
                save_commit_details=False,  # 环比不需要保存提交明细
                include_all_branches=args.all_branches,
                since=previous_since,
                until=previous_until
            )

        if not project_stats:
            print("\n未获取到任何有效的项目提交统计。")
            return

        # 输出汇总信息
        total_projects = len(project_stats)
        total_commits = sum(item["total_commits"] for item in project_stats)
        total_additions = sum(item["total_additions"] for item in project_stats)
        total_deletions = sum(item["total_deletions"] for item in project_stats)
        total_contributors = len(global_stats)

        print("\n" + "=" * 60)
        print("统计完成，汇总信息:")
        print(f"  有效项目数: {total_projects}")
        print(f"  累计提交次数: {total_commits}")
        print(f"  累计新增行数: {total_additions}")
        print(f"  累计删除行数: {total_deletions}")
        print(f"  净增代码行数: {total_additions - total_deletions}")
        print(f"  总贡献者人数: {total_contributors}")
        
        # 显示环比数据
        if previous_stats:
            prev_commits = sum(item["total_commits"] for item in previous_stats)
            prev_additions = sum(item["total_additions"] for item in previous_stats)
            prev_deletions = sum(item["total_deletions"] for item in previous_stats)
            
            print("\n环比对比:")
            if prev_commits > 0:
                commits_change = (total_commits - prev_commits) / prev_commits * 100
                print(f"  提交次数环比: {commits_change:+.2f}% ({prev_commits} → {total_commits})")
            if prev_additions > 0:
                additions_change = (total_additions - prev_additions) / prev_additions * 100
                print(f"  新增行数环比: {additions_change:+.2f}% ({prev_additions} → {total_additions})")
            if prev_deletions > 0:
                deletions_change = (total_deletions - prev_deletions) / prev_deletions * 100
                print(f"  删除行数环比: {deletions_change:+.2f}% ({prev_deletions} → {total_deletions})")
        
        # 显示 Top 5 贡献者
        print("\nTop 5 贡献者 (按提交次数):")
        for idx, (email, stats) in enumerate(list(global_stats.items())[:5], 1):
            print(f"  {idx}. {stats['name']} <{email}> - {stats['commits']} 次提交, "
                  f"+{stats['additions']}/-{stats['deletions']} 行")

        # 导出 CSV
        collector.export_to_csv(
            project_stats, 
            author_stats, 
            global_stats,
            commit_details if args.save_commit_details else None,
            args.output
        )
        
        # 导出 HTML 报告
        if args.html:
            collector.export_to_html(
                project_stats,
                author_stats,
                global_stats,
                commit_details if args.save_commit_details else None,
                args.output
            )

    except KeyboardInterrupt:
        print("\n\n用户中断操作。")
        sys.exit(1)
    except Exception as e:
        print(f"\n程序执行出错: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()