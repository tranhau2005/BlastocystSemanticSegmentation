#!/usr/bin/env bash
# Point git at the versioned hooks that enforce commit and branch naming.
set -euo pipefail
repo_root="$(git rev-parse --show-toplevel)"
chmod +x "$repo_root"/.githooks/*
git -C "$repo_root" config core.hooksPath .githooks
echo "core.hooksPath set to .githooks"
