#!/usr/bin/env sh
# Fails when docs/principles.md differs from the checksum recorded by the template.
# The template repository refreshes the checksum with: scripts/check-principles.sh --update
set -eu
cd "$(dirname "$0")/.."
if [ "${1:-}" = "--update" ]; then
  sha256sum docs/principles.md > docs/principles.md.sha256
  echo "Updated docs/principles.md.sha256"
  exit 0
fi
if ! sha256sum -c --quiet docs/principles.md.sha256; then
  echo "docs/principles.md was changed. It is shared by every project made from the template;" >&2
  echo "change it in the template repository, and put project-specific rules in docs/rules.md." >&2
  exit 1
fi
echo "docs/principles.md matches the template."
