#!/usr/bin/env bash
# Publishes the replay demo to a free (Static) Hugging Face Space:
#   deploy/huggingface/deploy.sh <your-username>/<space-name> [source-url]
#
# The replay demo is plain files: the web UI playing back real diagnoses recorded by
# deploy/record_replay.py. Only the built files and the Space's README are uploaded. The optional
# source URL (say, the GitHub repo) is linked from the demo. Log in once first:
#   uvx --from huggingface_hub hf auth login
set -euo pipefail

space=${1:?usage: deploy/huggingface/deploy.sh <your-username>/<space-name> [source-url]}
root=$(git rev-parse --show-toplevel)
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT

cd "$root/web"
pnpm exec tsc -b
VITE_REPLAY=1 VITE_SOURCE_URL=${2:-} pnpm exec vite build --outDir "$staging" --emptyOutDir
cp "$root/deploy/huggingface/README.md" "$staging/README.md"
uvx --from huggingface_hub hf upload "$space" "$staging" . --repo-type=space \
  --commit-message="Deploy the replay demo"
