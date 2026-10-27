#!/usr/bin/env bash
# Runs agentic-harness-gate (the owner gates in .claude/plan-guard.config.json
# before a tool call, the change review when the agent stops) wherever it is
# installed.
#
# WHY A WRAPPER: settings.json used to call the bare `agentic-harness-gate`.
# When it isn't on the session's PATH (not installed, or installed after the
# editor started: `uv tool install` puts it in ~/.local/bin, which an already
# running VS Code never sees), bash exits 127 and Claude Code treats any exit
# other than 2 as a non-blocking error: the gate silently never ran. Found
# 2026-10-27, after a whole session of agent merges the gate reserves for a
# human.
#
#   pre:  a missing gate BLOCKS (exit 2). A guardrail that may be off is worse
#         than one that says it is missing.
#   stop: a missing gate only warns; the review must never trap a session.
#
# Install: uv tool install "git+https://github.com/PavanSiddapuram/Agentic-Harness@53550197f33ec70aa0bbe331b94cc8ec4210c4e4"
# (the commit .github/workflows/harness-review.yml pins).

event="${1:-pre}"

gate=""
if command -v agentic-harness-gate >/dev/null 2>&1; then
  gate="agentic-harness-gate"
else
  for candidate in \
    "$HOME/.local/bin/agentic-harness-gate" \
    "$HOME/.local/bin/agentic-harness-gate.exe" \
    "${USERPROFILE:-}/.local/bin/agentic-harness-gate.exe"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
      gate="$candidate"
      break
    fi
  done
fi

if [ -n "$gate" ]; then
  exec "$gate" --host claude "$event"
fi

if [ "$event" = "pre" ]; then
  echo "BLOCKED: agentic-harness-gate is not installed, so the owner gates can't be checked. Install it (see .claude/hooks/harness-gate.sh) or ask the user to; do not work around this." >&2
  exit 2
fi
echo "agentic-harness review skipped: agentic-harness-gate is not installed (see .claude/hooks/harness-gate.sh)." >&2
exit 0
