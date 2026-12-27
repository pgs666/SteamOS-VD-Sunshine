#!/bin/bash
# Upgrade an existing Decky Sunshine slot and both installed copies of the SVD hook.
set -euo pipefail

homebrew=/home/deck/homebrew
backups=$homebrew/backups
plugin="$homebrew/plugins/Decky Sunshine"
hook=/root/.var/app/dev.lizardbyte.app.Sunshine/config/vd-connect.sh
payload=/home/deck/.local/share/svd/payload/vd-connect.sh
restore=""
archive="${1:-$(dirname "$0")/build/Decky Sunshine.zip}"

fail() { echo "$*" >&2; exit 1; }

if [[ $EUID -ne 0 ]]; then fail "Run with sudo on the SteamOS host."; fi
if [[ ${1:-} == --restore ]]; then
  [[ $# == 2 ]] || fail "Expected --restore BACKUP_DIRECTORY"
  restore=$(realpath -e "$2")
  [[ $restore == "$backups"/sunshine-panel-* && -d "$restore/Decky Sunshine" ]] ||
    fail "Select a backup created by this installer."
elif [[ $# -gt 1 || ! -f $archive ]]; then
  fail "Expected a built Decky Sunshine.zip archive."
fi
[[ -f "$plugin/plugin.json" && -f $hook && -f $payload ]] ||
  fail "Install Decky Sunshine and this fork of SVD first."
if pgrep -x sunshine >/dev/null && [[ $(systemctl show -p KillMode --value plugin_loader) != process ]]; then
  fail "This loader may terminate Sunshine on restart. Stop Sunshine before installing."
fi
exec 9>/run/lock/svd-panel.lock
flock -n 9 || fail "Another installation is in progress."
mkdir -p "$backups"
umask 077
backup=$(mktemp -d "$backups/sunshine-panel-$(date +%Y%m%d-%H%M%S).XXXXXXXX")
candidate="$backup/Decky Sunshine"
swapped=0
committed=0

replace_hook() {
  local source=$1 target=$2 pending
  pending=$(mktemp "${target%/*}/.vd-connect.XXXXXXXX")
  if ! cp --preserve=mode,ownership "$target" "$pending" ||
     ! cat "$source" > "$pending" || ! mv -fT "$pending" "$target"; then
    rm -f "$pending"
    return 1
  fi
}

# Invoked by the EXIT trap, including failed health checks.
# shellcheck disable=SC2329
finish() {
  if ((committed)); then return; fi
  if ((swapped)); then
    echo "Restoring previous plugin and hooks after an incomplete install." >&2
    mv -T --exchange "$candidate" "$plugin" || return 1
    replace_hook "$backup/payload.sh" "$payload"
    replace_hook "$backup/flatpak.sh" "$hook"
    systemctl restart plugin_loader
  fi
  rm -rf -- "$backup"
}
trap 'finish' EXIT
trap 'exit 1' HUP INT TERM

if [[ -n $restore ]]; then
  cp -a "$restore/Decky Sunshine" "$candidate"
  next_payload="$restore/payload.sh"
  next_hook="$restore/flatpak.sh"
else
  # Extract outside the plugin search path so Decky never sees a duplicate slot.
  (umask 022; python3 -I -m zipfile -e "$archive" "$backup")
  cp "$candidate/assets/vd-connect.sh" "$backup/new-hook.sh"
  next_payload="$backup/new-hook.sh"
  next_hook="$next_payload"
fi
[[ -s "$candidate/main.py" && -s "$candidate/dist/index.js" && -s "$candidate/py_modules/sunshine.py" &&
   -s "$next_payload" && -s "$next_hook" ]] || fail "Incomplete plugin or hook."
python3 -I -B - "$candidate" <<'PY'
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
if json.loads((root / "plugin.json").read_text())["name"] != "Decky Sunshine":
    sys.exit("Incorrect plugin slot")
for source in root.rglob("*.py"):
    compile(source.read_bytes(), str(source), "exec")
PY
sh -n "$next_payload"
sh -n "$next_hook"
install -m 0700 -- "${BASH_SOURCE[0]}" "$backup/install.sh"
cp -p "$payload" "$backup/payload.sh"
cp -p "$hook" "$backup/flatpak.sh"
echo "Backup: $backup"
mv -T --exchange "$candidate" "$plugin"
swapped=1
replace_hook "$next_payload" "$payload"
replace_hook "$next_hook" "$hook"
rm -f "$backup/new-hook.sh"
systemctl restart plugin_loader
invocation=$(systemctl show --value -p InvocationID plugin_loader)
[[ -n $invocation ]] || fail "Decky did not start."
ready="Decky Sunshine loaded"
if [[ -f "$plugin/py_modules/panel_host.py" ]]; then ready="Sunshine control panel ready"; fi
for _ in {1..95}; do
  # journalctl returns 1 while the new backend has yet to log its first event.
  message=$(journalctl -q --no-pager "_SYSTEMD_INVOCATION_ID=$invocation" -o cat \
    -g "$ready|Failed to start Decky Sunshine" -n 1) || message=""
  [[ $message != *"Failed to start Decky Sunshine"* ]] || fail "Decky failed to load the plugin."
  if [[ $message == *"$ready"* ]]; then
    systemctl is-active --quiet plugin_loader
    committed=1
    echo "$ready"
    exit 0
  fi
  sleep 1
done
fail "Decky did not confirm startup. Check journalctl -b -u plugin_loader."
