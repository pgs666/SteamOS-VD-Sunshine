#!/bin/bash
# Keep local checkouts on the same payload as the network bootstrap.
set -euo pipefail
here=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
SVD_SOURCE="$here" exec bash "$here/bootstrap.sh" "$@"
