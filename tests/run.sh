#!/bin/bash
# Run the plugin's tests. Offline: no network, no API key, no Hermes. Needs Python 3.10 or newer.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m unittest discover --start-directory . --pattern 'test_*.py' "$@"
