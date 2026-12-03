#!/usr/bin/env bash

# mise runs this on every environment load. A bare `python3` is the mise shim, which
# loads this environment again and re-runs this file: unbounded fork recursion that hit
# the 151k task limit and froze the host on 2026-09-30. Use the system interpreter.
[[ -n "${HEYMA_CODEX_ENV_ACTIVE:-}" ]] && exit 0

# The projection must never take mise down with it. Exiting nonzero here fails EVERY
# mise load in the repo (`mise run wax:test`, every task, every shim), which is how an
# unavailable pinned Codex model (2026-12-03) became "mise is broken in HeyMa" and an
# agent deleted this hook and CODEX_HOME outright. Codex itself still fails closed: it
# reads the project home's provider, never a native fallback. The installer's own
# message goes to stderr so the drift stays visible on every load.
HEYMA_CODEX_ENV_ACTIVE=1 /usr/bin/python3 -B "$(dirname "${BASH_SOURCE[0]}")/codex-gateway.py" --quiet \
  || echo "HeyMa AutomaticAI: Codex projection not verified; mise env continues (run .mise/scripts/codex-gateway.py)" >&2
exit 0
