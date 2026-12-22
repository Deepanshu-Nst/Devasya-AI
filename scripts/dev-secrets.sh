#!/usr/bin/env bash
# Generate LOCAL DEVELOPMENT secrets into the git-ignored .env files (M9).
#
# * COLLAB_INTERNAL_SECRET: shared by apps/api/.env and apps/collab/.env (document service).
# * MCP_ENCRYPTION_KEYS:    apps/api/.env (credentials of external MCP servers).
#
# Never overwrites a value that is already set, never prints a secret, never touches
# .env.example files. Re-running is a no-op once both values exist.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_ENV="$ROOT/apps/api/.env"
COLLAB_ENV="$ROOT/apps/collab/.env"

for f in "$API_ENV" "$COLLAB_ENV"; do
  if [[ ! -f "$f" ]]; then
    echo "Missing $f. Run 'make setup' first (it copies the .env.example templates)." >&2
    exit 1
  fi
done

# Value of KEY in FILE ('' when absent or commented out).
current() { grep -E "^$2=" "$1" | tail -n1 | cut -d= -f2- || true; }

# Set KEY=VALUE in FILE: replace an empty "KEY=" line, else append. Never replaces a value.
put() {
  local file=$1 key=$2 value=$3
  if grep -qE "^$key=$" "$file"; then
    local tmp
    tmp="$(mktemp)"
    awk -v k="$key" -v v="$value" 'BEGIN{done=0} { if (!done && $0 == k"=") { print k"="v; done=1 } else print }' "$file" >"$tmp"
    cat "$tmp" >"$file" && rm -f "$tmp"
  else
    printf '\n%s=%s\n' "$key" "$value" >>"$file"
  fi
}

api_secret="$(current "$API_ENV" COLLAB_INTERNAL_SECRET)"
collab_secret="$(current "$COLLAB_ENV" COLLAB_INTERNAL_SECRET)"
if [[ -n "$api_secret" && -n "$collab_secret" ]]; then
  if [[ "$api_secret" == "$collab_secret" ]]; then
    echo "COLLAB_INTERNAL_SECRET: already set (same value in both files)."
  else
    echo "COLLAB_INTERNAL_SECRET differs between apps/api/.env and apps/collab/.env." >&2
    echo "Make them identical by hand; this script never overwrites a secret." >&2
    exit 1
  fi
else
  secret="${api_secret:-${collab_secret:-$(openssl rand -hex 32)}}"
  [[ -z "$api_secret" ]] && put "$API_ENV" COLLAB_INTERNAL_SECRET "$secret"
  [[ -z "$collab_secret" ]] && put "$COLLAB_ENV" COLLAB_INTERNAL_SECRET "$secret"
  echo "COLLAB_INTERNAL_SECRET: set in the file(s) where it was missing."
fi

if [[ -n "$(current "$API_ENV" MCP_ENCRYPTION_KEYS)" ]]; then
  echo "MCP_ENCRYPTION_KEYS: already set."
else
  key="$(cd "$ROOT/apps/api" && uv run --quiet python -c \
    'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
  put "$API_ENV" MCP_ENCRYPTION_KEYS "$key"
  echo "MCP_ENCRYPTION_KEYS: generated."
fi
echo "Done. Restart the API, the agent worker and the collab server to pick up the values."
