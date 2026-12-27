#!/bin/bash
# The v2 daemon closes each socket only after its synchronous command returns.
exec python3 - "$@" <<'PYEOF'
from pathlib import Path
import os
import socket
import sys

runtime = Path(os.environ.get("RUNTIME_DIRECTORY", "/run/svd"))
args = sys.argv[1:]
with socket.socket(socket.AF_UNIX) as sock:
    sock.settimeout(20)
    sock.connect(str(runtime / "sunshineVD.sock"))
    sock.sendall((",".join(args) + "\n").encode())
    sock.shutdown(socket.SHUT_WR)
    while sock.recv(256):
        pass

if "--connect" in args:
    if not (runtime / "display.json").exists() or not (runtime / "active").exists():
        sys.exit("Virtual output failed to become active")
elif (runtime / "display.json").exists():
    sys.exit("Physical output restoration is pending")
PYEOF
