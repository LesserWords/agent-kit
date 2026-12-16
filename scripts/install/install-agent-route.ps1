# install-agent-route.ps1 - puts `agent-route` (the agent model router) on PATH for every repo on this machine.
# Run from the main checkout, not a worktree: powershell -ExecutionPolicy Bypass -File scripts\install\install-agent-route.ps1
# Remove: delete ~\.local\bin\agent-route.cmd and ~\.local\bin\agent-route, and the user variable AGENT_ROUTE_HOME.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (Test-Path (Join-Path $Root '.git') -PathType Leaf) { throw "Run this from the main checkout, not a worktree: $Root" }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'uv is required and not on PATH (winget install astral-sh.uv)' }

$bin = Join-Path $HOME '.local\bin'
New-Item -ItemType Directory -Force -Path $bin | Out-Null

# .cmd files mangle non-ASCII paths, so the shims read the checkout path from a user variable.
[Environment]::SetEnvironmentVariable('AGENT_ROUTE_HOME', $Root, 'User')
$env:AGENT_ROUTE_HOME = $Root

$cmd = @'
@echo off
if not defined AGENT_ROUTE_HOME (echo AGENT_ROUTE_HOME is not set; run scripts\install\install-agent-route.ps1 1>&2 & exit /b 1)
uv run --quiet "%AGENT_ROUTE_HOME%\scripts\tools\agent_route.py" %*
'@
Set-Content -Path (Join-Path $bin 'agent-route.cmd') -Value $cmd -Encoding ascii

# Git Bash and other POSIX shells on Windows run the extensionless script.
$sh = "#!/usr/bin/env sh`n" +
      ': "${AGENT_ROUTE_HOME:?run scripts/install/install-agent-route.ps1}"' + "`n" +
      'exec uv run --quiet "$AGENT_ROUTE_HOME/scripts/tools/agent_route.py" "$@"' + "`n"
[IO.File]::WriteAllText((Join-Path $bin 'agent-route'), $sh)

$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (($userPath -split ';') -notcontains $bin) {
  [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $bin), 'User')
  Write-Host "Added $bin to the user PATH (new terminals see it)."
}

Write-Host "agent-route -> $Root"
& (Join-Path $bin 'agent-route.cmd') escalate --from default/medium
if ($LASTEXITCODE -ne 0) { throw 'agent-route smoke test failed' }
Write-Host 'Installed. Restart open terminals and agent sessions to pick up AGENT_ROUTE_HOME and PATH.'
