#!/bin/sh
# Tests in a throwaway container: no network after the install step is needed, no media, no GPU (so the CPU fallback is exercised).
cd "$(dirname "$0")/.." && docker run --rm --user 0 --cpus 6 --memory 2g -v "$PWD/app:/app:ro" -v "$PWD/tests:/tests:ro" tellynest:latest \
  sh -c 'pip install -q --root-user-action=ignore --disable-pip-version-check "pytest==8.*" "pytest-xdist==3.*" && cd /tmp && PYTHONPATH=/app python3 -m pytest -q -n 4 -p no:cacheprovider /tests "$@"' sh "$@"
