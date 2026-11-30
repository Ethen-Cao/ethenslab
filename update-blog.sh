#!/usr/bin/env bash
set -euo pipefail

hugo --minify --noBuildLock -d docs
git add .
git commit -m "update post"
git push origin master
