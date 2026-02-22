from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query

app = FastAPI(title="MCP to Power BI Bridge", version="1.0.0")


def _extract_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [row if isinstance(row, dict) else {"value": row} for row in payload]

    if isinstance(payload, dict):
        for key in ("rows", "data", "result", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [row if isinstance(row, dict) else {"value": row} for row in value]
        return [payload]

    return [{"value": payload}]


def _run_mcp_command(query_text: str | None) -> list[dict[str, Any]]:
    command_template = os.getenv("MCP_COMMAND", "").strip()
    timeout_seconds = int(os.getenv("MCP_TIMEOUT_SECONDS", "30"))

    if not command_template:
        raise HTTPException(
            status_code=500,
            detail=(
                "MCP_COMMAND is not configured. Set it to a command that returns JSON. "
                "Example: powershell -File .\\mcp_stub.ps1"
            ),
        )

    safe_query = (query_text or "").replace('"', '\\"')
    command = command_template.replace("{query}", safe_query)

    try:
        completed = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="MCP command timed out")

    if completed.returncode != 0:
        raise HTTPException(
            status_code=502,
            detail={
                "message": "MCP command failed",
                "stderr": completed.stderr.strip(),
                "exit_code": completed.returncode,
            },
        )

    raw = completed.stdout.strip()
    if not raw:
        return []

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "message": "MCP command did not return valid JSON",
                "parse_error": str(exc),
                "stdout_preview": raw[:500],
            },
        )

    return _extract_rows(parsed)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/data")
def data(
    query: str | None = Query(default=None, description="Optional query sent to MCP command"),
    limit: int = Query(default=1000, ge=1, le=100000),
) -> dict[str, Any]:
    rows = _run_mcp_command(query)
    limited_rows = rows[:limit]

    return {
        "rows": limited_rows,
        "count": len(limited_rows),
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
    }
