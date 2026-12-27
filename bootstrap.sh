#!/bin/bash
set -euo pipefail
REPO="${SVD_REPO:-pgs666/SteamOS-VD-Sunshine}"
REF="${SVD_REF:-main}"
DEST=/home/deck/.local/share/svd
BIN=/home/deck/.local/bin

if [ -n "${SVD_SOURCE:-}" ]; then
  src="$SVD_SOURCE"
else
  echo "==> Downloading svd ($REPO@$REF)"
  tmp="$(mktemp -d /home/deck/.svd-bootstrap.XXXXXXXX)"
  trap 'rm -rf "$tmp"' EXIT
  curl -fsSL "https://github.com/$REPO/archive/$REF.tar.gz" -o "$tmp/svd.tar.gz"
  mkdir "$tmp/src"
  tar -xzf "$tmp/svd.tar.gz" -C "$tmp/src" --strip-components=1
  src="$tmp/src"
fi
for arg in "$@"; do
  if [ "$arg" = --dry-run ]; then
    "$src/svd" install "$@"
    exit
  fi
done
mkdir -p "$DEST" "$BIN"
if [ ! "$src" -ef "$DEST" ]; then
  cp -a "$src"/{svd,lib,payload,helpers} "$DEST/"
fi
ln -sf "$DEST/svd" "$BIN/svd"
if [ "$(id -u)" = 0 ]; then chown -R deck:deck "$DEST" "$BIN/svd"; fi
case ":$PATH:" in *":$BIN:"*) ;; *) echo "NOTE: add $BIN to PATH";; esac

echo "==> Running installer (sudo)"
sudo "$DEST/svd" install "$@"
