#!/usr/bin/env bash
# Linux ARM GCC + clangd entry point. See --help and SETUP.md for arguments.
set -euo pipefail
setup_script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3.8+ is required; install python3 first." >&2
    exit 1
fi
exec python3 "$setup_script_dir/setup_betaflight.py" "$@"
