#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
if [ ! -x .venv/bin/python ]; then
  printf '%s\n' 'Create .venv and install requirements.txt first; see README.md.'
  exit 1
fi
if [ ! -f frontend/dist/index.html ]; then
  printf '%s\n' 'Build the frontend with npm ci && npm run build first.'
  exit 1
fi
exec .venv/bin/python -m backend.run "$@"
