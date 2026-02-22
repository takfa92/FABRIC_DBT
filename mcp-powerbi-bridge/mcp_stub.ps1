param(
  [string]$Query = ""
)

# Demo payload that mimics MCP output.
$rows = @(
  @{ id = 1; category = "A"; amount = 120; query = $Query }
  @{ id = 2; category = "B"; amount = 75; query = $Query }
  @{ id = 3; category = "A"; amount = 215; query = $Query }
)

$rows | ConvertTo-Json -Depth 5 -Compress
