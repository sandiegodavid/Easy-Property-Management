#!/usr/bin/env bash
# Backwards-compatible wrapper for epm-hosted-add-operator.sh --target candidate.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/epm-hosted-add-operator.sh" --target candidate "$@"
