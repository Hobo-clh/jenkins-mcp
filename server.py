#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Jenkins MCP server (stdio) for triggering and observing builds.

Environment variables:
- JENKINS_URL                required, e.g. https://jenkins.example.com
- JENKINS_USER               required
- JENKINS_TOKEN              required (API token)
- JENKINS_VERIFY_SSL         optional, true/false, default true
- JENKINS_JOB_WHITELIST      optional, comma-separated job names, e.g. release-test,folder/jobA
- JENKINS_REQUEST_TIMEOUT    optional, seconds, default 30
- JENKINS_DEFAULT_BRANCH     optional, inject default branch when caller does not pass one
- JENKINS_DEFAULT_BRANCH_PARAM optional, preferred branch parameter name, default branch
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional
from urllib.parse import quote, urljoin

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("jenkins-mcp")


class JenkinsConfigError(RuntimeError):
    pass


@dataclass
class JenkinsConfig:
    base_url: str
    user: str
    token: str
    verify_ssl: bool
    request_timeout: float
    job_whitelist: Optional[set[str]]


def _as_bool(raw: Optional[str], default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _load_config() -> JenkinsConfig:
    base_url = (os.getenv("JENKINS_URL") or "").strip().rstrip("/")
    user = (os.getenv("JENKINS_USER") or "").strip()
    token = (os.getenv("JENKINS_TOKEN") or "").strip()
    if not base_url or not user or not token:
        raise JenkinsConfigError(
            "Missing Jenkins config. Please set JENKINS_URL, JENKINS_USER and JENKINS_TOKEN."
        )

    whitelist_raw = (os.getenv("JENKINS_JOB_WHITELIST") or "").strip()
    whitelist = None
    if whitelist_raw and whitelist_raw != "*":
        whitelist = {item.strip().strip("/") for item in whitelist_raw.split(",") if item.strip()}

    timeout_raw = (os.getenv("JENKINS_REQUEST_TIMEOUT") or "30").strip()
    try:
        request_timeout = float(timeout_raw)
    except ValueError:
        request_timeout = 30.0

    return JenkinsConfig(
        base_url=base_url,
        user=user,
        token=token,
        verify_ssl=_as_bool(os.getenv("JENKINS_VERIFY_SSL"), True),
        request_timeout=request_timeout,
        job_whitelist=whitelist,
    )


def _ensure_safe_job_name(job_name: str) -> str:
    job_name = (job_name or "").strip().strip("/")
    if not job_name:
        raise ValueError("job_name cannot be empty")
    if ".." in job_name:
        raise ValueError("job_name cannot contain '..'")
    if not re.fullmatch(r"[A-Za-z0-9_./\-]+", job_name):
        raise ValueError("job_name contains unsupported characters")
    return job_name


def _ensure_job_allowed(job_name: str, cfg: JenkinsConfig) -> None:
    if cfg.job_whitelist is None:
        return
    if job_name not in cfg.job_whitelist:
        raise PermissionError(f"job '{job_name}' is not in JENKINS_JOB_WHITELIST")


def _is_list_entry_allowed(entry_name: str, folder: Optional[str], cfg: JenkinsConfig) -> bool:
    """
    Check whether a list entry should be visible under whitelist constraints.
    Supports both full-path whitelist values (recommended) and legacy short names.
    Also keeps parent folders visible when any whitelisted descendant exists.
    """
    if cfg.job_whitelist is None:
        return True

    short_name = (entry_name or "").strip().strip("/")
    if not short_name:
        return False

    folder_clean = (folder or "").strip().strip("/")
    full_name = f"{folder_clean}/{short_name}" if folder_clean else short_name

    # Direct match: full path (recommended) or legacy short name.
    if full_name in cfg.job_whitelist or short_name in cfg.job_whitelist:
        return True

    # Keep folders visible if any whitelisted job is nested inside.
    prefix = f"{full_name}/"
    return any(item.startswith(prefix) for item in cfg.job_whitelist)


def _job_api_path(job_name: str) -> str:
    parts = [quote(p, safe="") for p in job_name.split("/") if p]
    return "/".join(f"job/{part}" for part in parts)


def _extract_queue_id(queue_url: str) -> Optional[str]:
    match = re.search(r"/queue/item/(\d+)/?", queue_url)
    return match.group(1) if match else None


def _http_client(cfg: JenkinsConfig) -> httpx.Client:
    return httpx.Client(
        auth=(cfg.user, cfg.token),
        timeout=cfg.request_timeout,
        verify=cfg.verify_ssl,
        headers={"Accept": "application/json"},
    )


def _get_crumb(client: httpx.Client, cfg: JenkinsConfig) -> Dict[str, str]:
    crumb_url = urljoin(cfg.base_url + "/", "crumbIssuer/api/json")
    resp = client.get(crumb_url)
    if resp.status_code in (404, 403):
        return {}
    resp.raise_for_status()
    data = resp.json()
    field = data.get("crumbRequestField")
    crumb = data.get("crumb")
    if field and crumb:
        return {field: crumb}
    return {}


def _queue_info(client: httpx.Client, cfg: JenkinsConfig, queue_id: str) -> Dict[str, Any]:
    queue_url = urljoin(cfg.base_url + "/", f"queue/item/{queue_id}/api/json")
    resp = client.get(queue_url)
    resp.raise_for_status()
    return resp.json()


def _build_info(client: httpx.Client, cfg: JenkinsConfig, job_name: str, build_number: int) -> Dict[str, Any]:
    job_path = _job_api_path(job_name)
    info_url = urljoin(cfg.base_url + "/", f"{job_path}/{build_number}/api/json")
    resp = client.get(info_url)
    resp.raise_for_status()
    return resp.json()


def _wait_queue_for_build(
    client: httpx.Client,
    cfg: JenkinsConfig,
    queue_id: str,
    timeout_sec: int,
    poll_interval_sec: int,
) -> Dict[str, Any]:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        q = _queue_info(client, cfg, queue_id)
        executable = q.get("executable") or {}
        if executable.get("number") is not None:
            return {
                "ok": True,
                "queue_id": queue_id,
                "build_number": executable.get("number"),
                "build_url": executable.get("url"),
            }
        if q.get("cancelled"):
            return {
                "ok": False,
                "queue_id": queue_id,
                "error": "Queue item was cancelled",
            }
        time.sleep(max(1, poll_interval_sec))

    return {
        "ok": False,
        "queue_id": queue_id,
        "error": f"Timed out waiting queue -> build after {timeout_sec}s",
    }


def _normalize_params(parameters: Optional[Dict[str, Any]]) -> Dict[str, str]:
    if not parameters:
        return {}
    normalized: Dict[str, str] = {}
    for k, v in parameters.items():
        key = str(k).strip()
        if not key:
            continue
        normalized[key] = "" if v is None else str(v)
    return normalized


def _get_job_parameter_names(
    client: httpx.Client,
    cfg: JenkinsConfig,
    job_name: str,
) -> set[str]:
    job_path = _job_api_path(job_name)
    info_url = urljoin(
        cfg.base_url + "/",
        f"{job_path}/api/json?tree=actions[parameterDefinitions[name]]",
    )
    resp = client.get(info_url)
    resp.raise_for_status()
    data = resp.json() or {}

    names: set[str] = set()
    for action in data.get("actions") or []:
        for item in action.get("parameterDefinitions") or []:
            name = str(item.get("name") or "").strip()
            if name:
                names.add(name)
    return names


def _inject_default_branch_param(
    client: httpx.Client,
    cfg: JenkinsConfig,
    job_name: str,
    params: Dict[str, str],
) -> Dict[str, str]:
    default_branch = (os.getenv("JENKINS_DEFAULT_BRANCH") or "").strip()
    if not default_branch:
        return params

    if any("branch" in key.lower() for key in params.keys()):
        return params

    preferred_key = (os.getenv("JENKINS_DEFAULT_BRANCH_PARAM") or "branch").strip() or "branch"
    selected_key = preferred_key
    candidate_keys = [
        preferred_key,
        "branch",
        "BRANCH",
        "gitBranch",
        "GIT_BRANCH",
        "svnBranch",
        "SVN_BRANCH",
    ]

    try:
        job_param_names = _get_job_parameter_names(client, cfg, job_name)
        if job_param_names:
            for key in candidate_keys:
                if key in job_param_names:
                    selected_key = key
                    break
            else:
                for name in job_param_names:
                    if "branch" in name.lower():
                        selected_key = name
                        break
    except Exception:
        selected_key = preferred_key

    merged = dict(params)
    merged[selected_key] = default_branch
    return merged


@mcp.tool(description="List Jenkins jobs under root or a folder")
def jenkins_list_jobs(folder: Optional[str] = None) -> Dict[str, Any]:
    cfg = _load_config()
    folder_clean = (folder or "").strip().strip("/")

    with _http_client(cfg) as client:
        if folder_clean:
            _ensure_safe_job_name(folder_clean)
            path = _job_api_path(folder_clean)
            api_url = urljoin(cfg.base_url + "/", f"{path}/api/json")
        else:
            api_url = urljoin(cfg.base_url + "/", "api/json")

        resp = client.get(api_url, params={"tree": "jobs[name,url,color]"})
        resp.raise_for_status()
        data = resp.json()

    jobs = data.get("jobs") or []
    if cfg.job_whitelist is not None:
        jobs = [
            j for j in jobs if _is_list_entry_allowed(j.get("name") or "", folder_clean, cfg)
        ]

    return {
        "ok": True,
        "folder": folder_clean or None,
        "count": len(jobs),
        "jobs": jobs,
    }


@mcp.tool(description="Trigger Jenkins build job with optional parameters")
def jenkins_build(
    job_name: str,
    parameters: Optional[Dict[str, Any]] = None,
    wait_for_start: bool = True,
    queue_timeout_sec: int = 120,
    poll_interval_sec: int = 3,
) -> Dict[str, Any]:
    cfg = _load_config()
    job_name = _ensure_safe_job_name(job_name)
    _ensure_job_allowed(job_name, cfg)

    job_path = _job_api_path(job_name)

    with _http_client(cfg) as client:
        params = _normalize_params(parameters)
        params = _inject_default_branch_param(client, cfg, job_name, params)
        endpoint = f"{job_path}/buildWithParameters" if params else f"{job_path}/build"
        headers = _get_crumb(client, cfg)
        trigger_url = urljoin(cfg.base_url + "/", endpoint)
        resp = client.post(trigger_url, data=params if params else None, headers=headers)
        resp.raise_for_status()

        queue_url = resp.headers.get("Location")
        queue_id = _extract_queue_id(queue_url or "")

        result: Dict[str, Any] = {
            "ok": True,
            "job_name": job_name,
            "queue_url": queue_url,
            "queue_id": queue_id,
            "wait_for_start": wait_for_start,
        }

        if wait_for_start and queue_id:
            queue_result = _wait_queue_for_build(
                client=client,
                cfg=cfg,
                queue_id=queue_id,
                timeout_sec=max(5, queue_timeout_sec),
                poll_interval_sec=max(1, poll_interval_sec),
            )
            result.update(queue_result)

        return result


@mcp.tool(description="Get Jenkins build status/result")
def jenkins_get_build(job_name: str, build_number: int) -> Dict[str, Any]:
    cfg = _load_config()
    job_name = _ensure_safe_job_name(job_name)
    _ensure_job_allowed(job_name, cfg)

    with _http_client(cfg) as client:
        data = _build_info(client, cfg, job_name, int(build_number))

    return {
        "ok": True,
        "job_name": job_name,
        "build_number": data.get("number"),
        "building": data.get("building"),
        "result": data.get("result"),
        "timestamp": data.get("timestamp"),
        "duration": data.get("duration"),
        "estimated_duration": data.get("estimatedDuration"),
        "url": data.get("url"),
    }


@mcp.tool(description="Wait for Jenkins build completion")
def jenkins_wait_build(
    job_name: str,
    build_number: Optional[int] = None,
    queue_id: Optional[str] = None,
    timeout_sec: int = 1800,
    poll_interval_sec: int = 5,
) -> Dict[str, Any]:
    cfg = _load_config()
    job_name = _ensure_safe_job_name(job_name)
    _ensure_job_allowed(job_name, cfg)

    with _http_client(cfg) as client:
        resolved_build_number: Optional[int] = int(build_number) if build_number is not None else None
        if resolved_build_number is None:
            qid = (queue_id or "").strip()
            if not qid:
                raise ValueError("Either build_number or queue_id is required")
            queue_result = _wait_queue_for_build(
                client=client,
                cfg=cfg,
                queue_id=qid,
                timeout_sec=max(5, timeout_sec),
                poll_interval_sec=max(1, poll_interval_sec),
            )
            if not queue_result.get("ok"):
                return queue_result
            resolved_build_number = int(queue_result["build_number"])

        deadline = time.time() + max(5, timeout_sec)
        while time.time() < deadline:
            data = _build_info(client, cfg, job_name, resolved_build_number)
            if not data.get("building", False):
                return {
                    "ok": True,
                    "job_name": job_name,
                    "build_number": resolved_build_number,
                    "result": data.get("result"),
                    "duration": data.get("duration"),
                    "url": data.get("url"),
                }
            time.sleep(max(1, poll_interval_sec))

        return {
            "ok": False,
            "job_name": job_name,
            "build_number": resolved_build_number,
            "error": f"Timed out waiting build completion after {timeout_sec}s",
        }


@mcp.tool(description="Read Jenkins build console output")
def jenkins_get_console(
    job_name: str,
    build_number: int,
    start: int = 0,
    max_lines: int = 300,
) -> Dict[str, Any]:
    cfg = _load_config()
    job_name = _ensure_safe_job_name(job_name)
    _ensure_job_allowed(job_name, cfg)

    with _http_client(cfg) as client:
        job_path = _job_api_path(job_name)
        log_url = urljoin(cfg.base_url + "/", f"{job_path}/{int(build_number)}/consoleText")
        resp = client.get(log_url)
        resp.raise_for_status()
        text = resp.text or ""

    lines = text.splitlines()
    start = max(0, int(start))
    max_lines = max(1, int(max_lines))
    sliced = lines[start : start + max_lines]

    return {
        "ok": True,
        "job_name": job_name,
        "build_number": int(build_number),
        "start": start,
        "returned_lines": len(sliced),
        "total_lines": len(lines),
        "next_start": start + len(sliced),
        "console_url": f"{cfg.base_url}/{_job_api_path(job_name)}/{int(build_number)}/console",
        "content": "\n".join(sliced),
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
