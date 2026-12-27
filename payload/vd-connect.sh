#!/bin/sh
# Runs in Sunshine's Flatpak. Send a bounded request to the host watcher.
set -eu
cd "$(dirname "$0")"

send() {
    [ -p trigger.fifo ] || return 1
    timeout 4 sh -c 'printf "%s\n" "$1" > trigger.fifo' sh "$1"
}

# Always release an existing virtual output, even if the user changed the
# next launch to physical while streaming. Disconnect is idempotent.
if [ "${1:-}" = "--disconnect" ]; then
    send disconnect
    exit
fi

width=${SUNSHINE_CLIENT_WIDTH:-}
height=${SUNSHINE_CLIENT_HEIGHT:-}
fps=${SUNSHINE_CLIENT_FPS:-}
hdr=${SUNSHINE_CLIENT_HDR:-false}

# Decky replaces this file atomically. Treat its contents as data, never shell.
if [ -f svd-stream.conf ]; then
    while IFS='=' read -r key value; do
        case "$key=$value" in
            virtual=disabled) exit 0 ;;
            timing=client) ;;
            timing=*x*@*)
                width=${value%%x*}
                rest=${value#*x}
                height=${rest%@*}
                fps=${rest##*@} ;;
            hdr=sdr) hdr=false ;;
            hdr=hdr) hdr=true ;;
        esac
    done < svd-stream.conf
fi

[ -p trigger.fifo ] || exit 1
for field in "$width" "$height" "$fps"; do
    case "$field" in
        ''|0|*[!0-9]*) exit 1 ;;
    esac
done

request=$(mktemp -d vd.XXXXXXXX)
trap 'rm -rf "$request"' EXIT
trap 'exit 1' HUP INT TERM
case "$hdr" in
    true|false) ;;
    *) exit 1 ;;
esac
send "connect,$width,$height,$fps,$hdr,$request"
for _ in $(seq 1 25); do
    [ ! -f "$request/ready" ] || exit 0
    [ ! -f "$request/failed" ] || exit 1
    sleep 1
done
echo "Timed out waiting for the virtual display" >&2
send disconnect
exit 1
