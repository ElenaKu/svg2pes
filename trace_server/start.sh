#!/bin/sh
# Installs lineart (private repo) with the Space secret GITHUB_TOKEN, then starts the server.
# The version is the tag below: change only the tag to update (lineart main is not used for svg2pes).
set -e
LINEART_TAG=svg2pes-v1
if [ -z "$GITHUB_TOKEN" ]; then
  echo "Space secret GITHUB_TOKEN is missing: add it in the Space settings (read access to ElenaKu/lineart)" >&2
  exit 1
fi
if ! pip install --user --no-deps --no-cache-dir --quiet \
     "lineart @ git+https://x-access-token:${GITHUB_TOKEN}@github.com/ElenaKu/lineart@${LINEART_TAG}" > /tmp/pip.log 2>&1; then
  sed "s/${GITHUB_TOKEN}/***/g" /tmp/pip.log >&2
  echo "lineart could not be installed: check that GITHUB_TOKEN can read ElenaKu/lineart" >&2
  exit 1
fi
rm -f /tmp/pip.log
exec uvicorn app:app --host 0.0.0.0 --port 7860
