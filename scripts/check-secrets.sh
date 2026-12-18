#!/usr/bin/env bash
# Fails if tracked files (outside legacy/) contain common credential patterns
# or if a real .env file is tracked. Prints file:line and pattern type only,
# never the matched value.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

status=0

tracked_env=$(git ls-files | grep -E '(^|/)\.env($|\.)' | grep -vE '\.example$' || true)
if [[ -n "${tracked_env}" ]]; then
  echo "Tracked environment files (must be untracked):"
  echo "${tracked_env}"
  status=1
fi

# name|regex pairs (bash 3 compatible, no associative arrays).
patterns=(
  'jwt|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.'
  'openai-key|sk-[A-Za-z0-9_-]{32,}'
  'groq-key|gsk_[A-Za-z0-9]{32,}'
  'aws-access-key|AKIA[0-9A-Z]{16}'
  'private-key|-----BEGIN [A-Z ]*PRIVATE KEY-----'
  'github-token|gh[pousr]_[A-Za-z0-9]{36,}'
  'hosted-db-url-with-password|postgres(ql)?(\+[a-z]+)?://[^:/@ ]+:[^@ ]{6,}@[a-z0-9.-]+\.(neon\.tech|supabase\.(co|com)|amazonaws\.com)'
)

files=$(git ls-files --cached --others --exclude-standard \
  | grep -vE 'pnpm-lock\.yaml$|uv\.lock$|^scripts/check-secrets\.sh$' || true)

if [[ -n "${files}" ]]; then
  for entry in "${patterns[@]}"; do
    name="${entry%%|*}"
    regex="${entry#*|}"
    hits=$(printf '%s\n' "${files}" | while IFS= read -r f; do
      [[ -f "$f" ]] && grep -nIE -- "${regex}" "$f" 2>/dev/null | cut -d: -f1 | sed "s|^|$f:|"
    done || true)
    if [[ -n "${hits}" ]]; then
      echo "Possible ${name} found at:"
      echo "${hits}"
      status=1
    fi
  done
fi

if [[ ${status} -eq 0 ]]; then
  echo "Secret scan passed."
fi
exit ${status}
