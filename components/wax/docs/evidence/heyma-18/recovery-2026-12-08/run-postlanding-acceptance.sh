#!/usr/bin/env bash
# Synthetic-only HEYMA-18 acceptance; no production providers or host bus.
set -euo pipefail
R=$(git rev-parse --show-toplevel)
S=/home/delorenj/.hermes/profiles/heyma-pm/cache/scratch
P=/home/delorenj/.local/share/mise/installs/python/3.12/bin/python3
T=$(mktemp -d "$S/heyma18-acceptance.XXXXXXXX")
mkdir -p "$T"/{tmp,home,var-tmp}
printf 'Synthetic runtime: %s\n' "$T"
heavy bwrap --unshare-user --uid 0 --gid 0 --unshare-net --unshare-pid --die-with-parent \
  --ro-bind / / --bind "$T" /tmp --bind "$T" "$T" --bind "$T/var-tmp" /var/tmp \
  --tmpfs /run --dev /dev --proc /proc --chdir "$R" \
  /usr/bin/env -i HOME="$T/home" TMPDIR="$T/tmp" PATH=/usr/bin:/bin:/home/delorenj/.local/bin \
  LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 "$P" \
  "$R/components/wax/docs/evidence/heyma-18/integration-2026-11-17/run-acceptance.py"
