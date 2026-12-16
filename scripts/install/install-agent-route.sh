#!/usr/bin/env sh
# install-agent-route.sh - puts `agent-route` (the agent model router) on PATH for every repo (Linux, macOS).
# Run from the main checkout, not a worktree: sh scripts/install/install-agent-route.sh
# Remove: rm ~/.local/bin/agent-route
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -f "$ROOT/.git" ]; then echo "Run this from the main checkout, not a worktree: $ROOT" >&2; exit 1; fi
command -v uv >/dev/null || { echo "uv is required and not on PATH (https://docs.astral.sh/uv/)" >&2; exit 1; }

BIN="$HOME/.local/bin"
mkdir -p "$BIN"
cat >"$BIN/agent-route" <<EOF
#!/usr/bin/env sh
exec uv run --quiet "$ROOT/scripts/tools/agent_route.py" "\$@"
EOF
chmod +x "$BIN/agent-route"

case ":$PATH:" in
  *":$BIN:"*) ;;
  *) echo "Add $BIN to PATH." ;;
esac
echo "agent-route -> $ROOT"
"$BIN/agent-route" escalate --from default/medium
