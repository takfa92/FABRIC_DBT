# MCP to Power BI Bridge

This folder exposes MCP data as an HTTP JSON endpoint that Power BI can refresh.

## 1) Prerequisites
- Install Python 3.10+
- Open terminal in `mcp-powerbi-bridge`

## 2) Install dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 3) Configure MCP command
Copy `.env.example` to `.env` and set `MCP_COMMAND` to your real command.

Example command with query passthrough:
```text
MCP_COMMAND=powershell -NoProfile -ExecutionPolicy Bypass -Command "& { .\my-mcp-fetch.ps1 -Query '{query}' }"
```

Rules:
- Command must print valid JSON to stdout.
- JSON can be a list of records, or an object containing `rows`, `data`, `result`, or `items`.

## 4) Run bridge
```powershell
$envVars = Get-Content .env | Where-Object { $_ -and -not $_.StartsWith('#') }
foreach ($line in $envVars) {
  $parts = $line -split '=', 2
  [Environment]::SetEnvironmentVariable($parts[0], $parts[1], 'Process')
}

uvicorn app:app --host 127.0.0.1 --port 8000
```

## 5) Test endpoint
- Health: `http://127.0.0.1:8000/health`
- Data: `http://127.0.0.1:8000/data?query=sales&limit=1000`

## 6) Connect Power BI
- Power BI Desktop -> Get Data -> Web
- URL: `http://127.0.0.1:8000/data?query=sales&limit=1000`
- Use Advanced Editor with `powerbi_query.md` snippet for robust table expansion.

## Notes for Power BI Service refresh
- If bridge is local/private, install and configure On-premises data gateway.
- Keep bridge reachable from the gateway machine.
