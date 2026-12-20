
import json
import os
import threading
import uuid

from datetime import datetime, timezone
from pathlib import Path


# Project root: repolens-ai/
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Store usage records separately from application source code.
USAGE_LOG_PATH = Path(
    os.getenv(
        "REPOLENS_USAGE_LOG",
        str(PROJECT_ROOT / "data" / "usage.jsonl")
    )
)

_LOCK = threading.Lock()


def _timestamp():
    return datetime.now(timezone.utc).isoformat()


def _write_event(event):
    """Append one usage event to the JSONL log."""

    USAGE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    with _LOCK:
        with USAGE_LOG_PATH.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, default=str) + "\n")


def start_analysis(repo_url, generate_project=False):
    """Create a unique ID for one repository analysis."""

    analysis_id = str(uuid.uuid4())

    _write_event({
        "event": "analysis_started",
        "analysis_id": analysis_id,
        "timestamp": _timestamp(),
        "repository_url": repo_url,
        "generate_project": generate_project
    })

    return analysis_id


def record_llm_usage(
    analysis_id,
    agent_name,
    response,
    model_name
):
    """Record token consumption from a Gemini response."""

    usage = getattr(response, "usage_metadata", None)

    if usage is None:
        _write_event({
            "event": "llm_usage_unavailable",
            "analysis_id": analysis_id,
            "agent": agent_name,
            "model": model_name,
            "timestamp": _timestamp()
        })
        return

    event = {
        "event": "llm_usage",
        "analysis_id": analysis_id,
        "agent": agent_name,
        "model": model_name,
        "timestamp": _timestamp(),

        "input_tokens": getattr(
            usage, "prompt_token_count", 0
        ) or 0,

        "output_tokens": getattr(
            usage, "candidates_token_count", 0
        ) or 0,

        "total_tokens": getattr(
            usage, "total_token_count", 0
        ) or 0,

        "thought_tokens": getattr(
            usage, "thoughts_token_count", 0
        ) or 0,

        "cached_content_tokens": getattr(
            usage, "cached_content_token_count", 0
        ) or 0,

        "tool_use_prompt_tokens": getattr(
            usage, "tool_use_prompt_token_count", 0
        ) or 0
    }

    _write_event(event)


def record_llm_error(
    analysis_id,
    agent_name,
    model_name,
    error
):
    """Record a failed Gemini request."""

    _write_event({
        "event": "llm_error",
        "analysis_id": analysis_id,
        "agent": agent_name,
        "model": model_name,
        "timestamp": _timestamp(),
        "error": str(error)[:500]
    })


def record_mcp_call(
    analysis_id,
    tool_name,
    duration_ms,
    success,
    output_chars=0,
    error=None
):
    """Record MCP tool execution details."""

    _write_event({
        "event": "mcp_tool_call",
        "analysis_id": analysis_id,
        "tool_name": tool_name,
        "timestamp": _timestamp(),
        "duration_ms": round(duration_ms, 2),
        "success": success,
        "output_chars": output_chars,
        "error": str(error)[:500] if error else None
    })


def finish_analysis(
    analysis_id,
    duration_seconds,
    status="success"
):
    """Mark an analysis as completed or failed."""

    _write_event({
        "event": "analysis_completed",
        "analysis_id": analysis_id,
        "timestamp": _timestamp(),
        "duration_seconds": round(duration_seconds, 2),
        "status": status
    })


def record_agent_execution(
    analysis_id,
    agent_name,
    duration_seconds,
    status="success"
):
    """Record individual agent execution duration."""

    _write_event({
        "event": "agent_execution",
        "analysis_id": analysis_id,
        "agent": agent_name,
        "timestamp": _timestamp(),
        "duration_seconds": round(duration_seconds, 2),
        "status": status
    })