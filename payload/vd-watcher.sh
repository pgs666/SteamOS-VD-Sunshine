#!/bin/bash
set -u
cd "${SVD_CONFIG_DIR:-/root/.var/app/dev.lizardbyte.app.Sunshine/config}" || exit 1
VD_DIR=${SVD_VD_DIR:-/home/deck/sunshine_virt_display}
VD=$VD_DIR/vdctl.sh

# A persistent reader keeps disconnects sent during a modeset queued.
[[ -p trigger.fifo ]] || exit 1
exec 3<>trigger.fifo
while IFS=, read -r cmd w h fps hdr request <&3; do
  case "$cmd" in
    connect)
      [[ "$request" =~ ^vd\.[A-Za-z0-9]{8}$ && -d "$request" ]] || continue
      [[ "$w" =~ ^[1-9][0-9]{0,3}$ && "$h" =~ ^[1-9][0-9]{0,3}$ && "$fps" =~ ^[1-9][0-9]{0,2}$ ]] || {
        touch "$request/failed"
        continue
      }
      args=(--connect --width "$w" --height "$h" --refresh-rate "$fps")
      if [[ "$hdr" == true ]]; then args+=(--hdr); fi
      if "$VD" "${args[@]}"; then
        # Sunshine may have gone away during the modeset.
        touch "$request/ready" || "$VD" --disconnect
      else
        "$VD" --disconnect
        touch "$request/failed"
      fi ;;
    disconnect) "$VD" --disconnect ;;
  esac
done
