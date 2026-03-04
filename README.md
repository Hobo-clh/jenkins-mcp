# Jenkins MCP Server / Jenkins MCP 服务

A local MCP server that wraps Jenkins REST APIs for release automation.  
一个本地 MCP 服务，封装 Jenkins REST API，用于发布自动化与构建编排。

## Features / 功能
- List jobs / 列出任务: `jenkins_list_jobs`
- Trigger build / 触发构建: `jenkins_build`
- Get build result / 查询构建结果: `jenkins_get_build`
- Wait until completion / 等待构建完成: `jenkins_wait_build`
- Read console log / 读取控制台日志: `jenkins_get_console`

## Requirements / 依赖
- Python 3.9+
- Python packages / Python 包: `mcp`, `httpx`
- Jenkins API token account (Build + Read permissions on target jobs)  
  Jenkins API Token 账号（对目标任务至少有 Build + Read 权限）

## Environment Variables / 环境变量
Copy `.env.example` and set values.  
复制 `.env.example` 后按需设置：

- `JENKINS_URL`: Jenkins 地址，例如 `https://jenkins.company.com`
- `JENKINS_USER`: Jenkins 用户名
- `JENKINS_TOKEN`: Jenkins API Token
- `JENKINS_VERIFY_SSL`: `true`/`false`，默认 `true`
- `JENKINS_JOB_WHITELIST`: 允许访问的 job 白名单（逗号分隔），`*` 表示全部
- `JENKINS_REQUEST_TIMEOUT`: 请求超时秒数，默认 `30`
- `JENKINS_DEFAULT_BRANCH`: 默认构建分支（当调用未传 branch 参数时自动注入），例如 `origin/develop`
- `JENKINS_DEFAULT_BRANCH_PARAM`: 分支参数名（可选，默认 `branch`）

## Run Locally / 本地运行
```powershell
$env:JENKINS_URL = "https://jenkins.company.com"
$env:JENKINS_USER = "robot_release"
$env:JENKINS_TOKEN = "***"
$env:JENKINS_JOB_WHITELIST = "release-test,folder1/release-job"
$env:JENKINS_DEFAULT_BRANCH = "origin/develop"
python tools/jenkins-mcp/server.py
```

## Register In Codex (`~/.codex/config.toml`) / 在 Codex 中注册
```toml
[mcp_servers.jenkins-mcp]
command = "python"
args = ["C:/Users/HP/mmt/finance/tools/jenkins-mcp/server.py"]

[mcp_servers.jenkins-mcp.env]
JENKINS_URL = "https://jenkins.company.com"
JENKINS_USER = "robot_release"
JENKINS_TOKEN = "your_token"
JENKINS_VERIFY_SSL = "true"
JENKINS_JOB_WHITELIST = "release-test,folder1/release-job"
JENKINS_REQUEST_TIMEOUT = "30"
JENKINS_DEFAULT_BRANCH = "origin/develop"
```

## Typical One-Click Release Flow / 典型一键发布流程
1. Call / 调用 `jenkins_build(job_name="release-test", parameters={"branch":"main","env":"test"})`
2. Use returned / 使用返回的 `build_number`（或 `queue_id`）
3. Call / 调用 `jenkins_wait_build(...)`
4. If failed, call / 失败时调用 `jenkins_get_console(...)`

## Security Recommendations / 安全建议
- Use a dedicated Jenkins robot account. / 使用专用 Jenkins 机器人账号
- Restrict permissions to required jobs only. / 仅授予必要任务权限
- Keep `JENKINS_JOB_WHITELIST` enabled in MCP. / 建议始终开启 job 白名单
- Store token only in environment variables/secrets. / Token 仅存放在环境变量或密钥系统中
