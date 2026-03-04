# Jenkins MCP Server

A local MCP server that wraps Jenkins REST APIs for release automation.

## Features
- List jobs: `jenkins_list_jobs`
- Trigger build: `jenkins_build`
- Get build result: `jenkins_get_build`
- Wait until completion: `jenkins_wait_build`
- Read console log: `jenkins_get_console`

## Requirements
- Python 3.9+
- Python packages: `mcp`, `httpx`
- Jenkins API token account (Build + Read permissions on target jobs)

## Environment Variables
Copy `.env.example` and set values:

- `JENKINS_URL` Jenkins base URL, e.g. `https://jenkins.company.com`
- `JENKINS_USER` Jenkins username
- `JENKINS_TOKEN` Jenkins API token
- `JENKINS_VERIFY_SSL` `true`/`false`, default `true`
- `JENKINS_JOB_WHITELIST` comma-separated job path whitelist. Use `*` for all
- `JENKINS_REQUEST_TIMEOUT` request timeout seconds, default `30`

## Run Locally
```powershell
$env:JENKINS_URL = "https://jenkins.company.com"
$env:JENKINS_USER = "robot_release"
$env:JENKINS_TOKEN = "***"
$env:JENKINS_JOB_WHITELIST = "release-test,folder1/release-job"
python tools/jenkins-mcp/server.py
```

## Register In Codex (`~/.codex/config.toml`)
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
```

## Typical One-Click Release Flow
1. Call `jenkins_build(job_name="release-test", parameters={"branch":"main","env":"test"})`
2. Use returned `build_number` (or `queue_id`)
3. Call `jenkins_wait_build(...)`
4. If failed, call `jenkins_get_console(...)`

## Security Recommendations
- Use a dedicated Jenkins robot account.
- Restrict permissions to required jobs only.
- Keep `JENKINS_JOB_WHITELIST` enabled in MCP.
- Store token only in environment variables/secrets.
