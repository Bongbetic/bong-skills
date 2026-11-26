#!/usr/bin/env sh
# Fails when docs/principles.md differs from the checksum recorded by the template.
# The template repository refreshes the checksum with: scripts/check-principles.sh --update
set -eu
cd "$(dirname "$0")/.."

if command -v sha256sum >/dev/null 2>&1; then
  digest() { sha256sum docs/principles.md | cut -d ' ' -f 1; }
elif command -v shasum >/dev/null 2>&1; then
  digest() { shasum -a 256 docs/principles.md | cut -d ' ' -f 1; }
else
  echo "Install sha256sum or shasum to check docs/principles.md." >&2
  exit 2
fi

if [ ! -f docs/principles.md ]; then
  echo "docs/principles.md is missing; restore it from the template repository." >&2
  exit 1
fi

case "${1:-}" in
  "") ;;
  --update)
    printf '%s  docs/principles.md\n' "$(digest)" > docs/principles.md.sha256
    echo "Updated docs/principles.md.sha256"
    exit 0
    ;;
  *)
    echo "Usage: $0 [--update]" >&2
    exit 2
    ;;
esac

if [ ! -f docs/principles.md.sha256 ]; then
  echo "docs/principles.md.sha256 is missing; restore it from the template repository." >&2
  exit 1
fi

if [ "$(digest)" != "$(cut -d ' ' -f 1 docs/principles.md.sha256)" ]; then
  echo "docs/principles.md was changed. It is shared by every project made from the template;" >&2
  echo "change it in the template repository, and put project-specific rules in docs/rules.md." >&2
  exit 1
fi
echo "docs/principles.md matches the template."
