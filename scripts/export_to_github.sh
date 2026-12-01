#!/usr/bin/env bash
set -euo pipefail

# Export gewu from cloud-synced storage to a clean local Git staging directory
# so cloud sync never churns .git/objects metadata.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SRC="$(cd "${SCRIPT_DIR}/.." && pwd)"
DEST_DIR="${1:-/tmp/gewu-git}"

echo "[1/3] Running pre-export unit tests and privacy scan..."
python3 -m unittest discover -s "${REPO_SRC}/tests" -v
python3 "${REPO_SRC}/scripts/gewu_cli.py" audit-privacy \
  --target-dir "${REPO_SRC}" \
  --output /tmp/gewu_export_privacy.json

echo "[2/3] Copying clean repository tree to ${DEST_DIR}..."
rm -rf "${DEST_DIR}"
mkdir -p "${DEST_DIR}"
rsync -a \
  --exclude '.DS_Store' \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  --exclude '.snapshots' \
  "${REPO_SRC}/" "${DEST_DIR}/"

echo "[3/3] Initializing clean Git repository at ${DEST_DIR}..."
cd "${DEST_DIR}"
git init -b main
git add .
git status --short
echo "Done. Inspect '${DEST_DIR}', commit, and push to your remote repository."
