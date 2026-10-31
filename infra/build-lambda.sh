#!/usr/bin/env bash
# Builds the backend Lambda package (Linux ARM64, Python 3.12) without Docker:
# uv downloads manylinux_2_28 wheels (the Lambda Python 3.12 runtime is Amazon Linux 2023).
set -euo pipefail
cd "$(dirname "$0")/.."
out=infra/build/lambda
rm -rf "$out" && mkdir -p "$out"
(cd backend && uv export --frozen --no-dev --no-hashes --no-emit-project -o ../infra/build/requirements.txt)
uv pip install --quiet --target "$out" --python-platform aarch64-manylinux_2_28 --python-version 3.12 \
  --only-binary :all: -r infra/build/requirements.txt
cp -r backend/src/investing_agent "$out/"
# Not needed in Lambda (limit: 250 MB unzipped): boto3 ships with the runtime; the local
# Postgres driver and dev server aren't used; test suites inside packages are dead weight.
rm -rf "$out"/psycopg* "$out"/boto3* "$out"/botocore* "$out"/s3transfer* "$out"/uvicorn* \
  "$out"/pandas/tests "$out"/numpy/*/tests "$out"/numpy/tests
find "$out" -name __pycache__ -type d -prune -exec rm -rf {} +
du -sh "$out"
