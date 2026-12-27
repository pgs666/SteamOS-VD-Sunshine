#!/usr/bin/env python3
"""svd launcher for the sunshine_virt_display v2 daemon, gamescope-safe.

Upstream takes DRM master away from the compositor to release CRTCs (connect
step 5, disconnect step 3) and to force a dumb framebuffer onto the virtual
connector when the compositor is slow (connect step 7, disconnect step 2).
gamescope SIGABRTs when its master is stolen, restarting Game Mode and killing
the running game. Here those helpers only poke udev: gamescope re-reads the
connectors on the change event and moves to whichever output is connected
(the physical display is already forced "off" via sysfs), without anyone else
touching its KMS state.

Upstream also tears the virtual display down before suspend and re-creates it
on wake. The teardown outlives its 5 s logind delay lock, so it finishes after
wake and the display flips HDMI -> DP-1 within ~2 s, which SIGSEGVs Sunshine's
still-open capture. The virtual display (forced connector + EDID override) is
kernel state that survives s2idle, so sleep handling is disabled: no teardown,
no reconnect, no inhibitor; on wake we only poke udev so gamescope re-reads
connectors. The switch itself is handled by svd_display so we can roll it
back before reporting a failed request to Sunshine.
"""
import importlib.util
import os
import subprocess
import sys
import threading
import time

import svd_display

VD_DIR = os.environ.get("SVD_VD_DIR", "/home/deck/sunshine_virt_display")
WAKE_POKES = 3
WAKE_POKE_INTERVAL = 2.0

sys.path.insert(0, VD_DIR)
from src import display  # noqa: E402  (after sys.path setup)


def _notify_gamescope(card_name, port):
    svd_display.hotplug()
    return True


display.release_crtc = _notify_gamescope
display.force_crtc_assignment = _notify_gamescope

spec = importlib.util.spec_from_file_location(
    "sunshine_vd_daemon", os.path.join(VD_DIR, "src", "daemon", "daemon.py"))
daemon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daemon)
daemon.SOCKET_FILE = str(svd_display.RUNTIME / "sunshineVD.sock")
_switch_lock = threading.RLock()
_upstream_command = daemon._handle_command
_upstream_watch = daemon._watch_sunshine_pid
_watched_pids = set()
_request = threading.local()


def _composite(state):
    try:
        subprocess.run([os.path.join(VD_DIR, "gamescope-composite.sh"), state],
                       check=True, timeout=2)
    except (OSError, subprocess.SubprocessError) as exc:
        daemon.log.warning("Could not switch Gamescope composition %s: %s", state, exc)


def _connect(width, height, refresh_rate, device=None):
    with _switch_lock:
        _disconnect()
        card = svd_display.select_card(device)
        ready = svd_display.connect(card, width, height, refresh_rate, _request.hdr)
        if ready:
            _composite("on")
        return ready


def _disconnect():
    with _switch_lock:
        # Sunshine crashes bypass the FIFO undo hook and reach this path via pidfd.
        if svd_display.STATE.exists():
            _composite("off")
        return svd_display.restore()


def _command(args):
    # The v2 daemon processes one socket at a time. Its own parser handles
    # dimensions and its process watcher handles a Sunshine exit.
    _request.hdr = "--hdr" in args
    if _request.hdr:
        args.remove("--hdr")
    _upstream_command(args)


def _watch_once(pid):
    # The same Sunshine process survives many launches. Upstream starts a
    # thread per launch and keeps each pidfd open until the server exits.
    with _switch_lock:
        if pid in _watched_pids:
            return
        _watched_pids.add(pid)
    try:
        _upstream_watch(pid)
    finally:
        with _switch_lock:
            _watched_pids.remove(pid)


display.connect = _connect
display.disconnect = _disconnect
daemon._handle_command = _command
daemon._watch_sunshine_pid = _watch_once


def _on_sleep(going_to_sleep):
    if going_to_sleep:
        daemon.log.info("System going to sleep; keeping virtual display (svd)")
        return
    daemon.log.info("System woke up; poking udev (svd)")

    def pokes():
        for _ in range(WAKE_POKES):
            svd_display.hotplug()
            time.sleep(WAKE_POKE_INTERVAL)
    threading.Thread(target=pokes, daemon=True).start()


daemon._on_sleep = _on_sleep
daemon._acquire_inhibitor = lambda: None

sys.argv = [sys.argv[0]]
_disconnect()
daemon.main()
