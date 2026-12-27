"""payload/vd-daemon.py must neutralise the upstream daemon's DRM-master theft.

A fake upstream tree stands in for sunshine_virt_display: its CRTC helpers
record calls, so the test fails if the real (master-stealing) code would run.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parent.parent / "payload" / "vd-daemon.py"


def _fake_upstream(root: Path) -> None:
    (root / "src" / "daemon").mkdir(parents=True)
    (root / "src" / "__init__.py").write_text("")
    (root / "src" / "display.py").write_text(textwrap.dedent("""
        CALLS = []
        def release_crtc(card, port):
            CALLS.append(("release_crtc", card, port)); return True
        def force_crtc_assignment(card, port):
            CALLS.append(("force_crtc_assignment", card, port)); return True
        def wait_for_output_ready(card, port, w, h, timeout=5.0):
            CALLS.append(("wait", card, port)); return True, "1920x1080"
    """))
    (root / "src" / "daemon" / "daemon.py").write_text(textwrap.dedent("""
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).parent.parent.parent))
        from src import display
        import svd_display
        import logging
        log = logging.getLogger("fake")
        EVENTS = []
        def _watch_sunshine_pid(pid):
            pass
        def _handle_command(args):
            assert args == ["--connect"]
            display.connect(3840, 2160, 60)
        def _acquire_inhibitor():
            EVENTS.append("upstream_inhibitor"); return 3
        def _on_sleep(going_to_sleep):
            EVENTS.append("upstream_sleep")
        def main():
            _acquire_inhibitor()
            _on_sleep(True)
            _on_sleep(False)
            print("EVENTS=" + ",".join(EVENTS))
            display.release_crtc("card0", "HDMI-A-1")
            display.force_crtc_assignment("card0", "DP-1")
            ok, mode = display.wait_for_output_ready("card0", "DP-1", 0, 0, timeout=1.0)
            print("REAL_CALLS=" + ",".join(c[0] for c in display.CALLS))
            print("READY=%s %s" % (ok, mode))
            if (svd_display.RUNTIME / "gamescope-composite.sh").exists():
                def connect(card, w, h, hz, hdr):
                    assert (card, w, h, hz, hdr) == ("card0", 3840, 2160, 60, True)
                    svd_display.STATE.touch()
                    return True
                svd_display.select_card = lambda device: "card0"
                svd_display.connect = connect
                svd_display.restore = lambda: svd_display.STATE.unlink(missing_ok=True)
                _handle_command(["--connect", "--hdr"])
                display.disconnect()  # Sunshine PID exited without a FIFO undo
    """))


def _run(tmp_path: Path) -> str:
    _fake_upstream(tmp_path)
    pokes = tmp_path / "pokes"
    env = dict(os.environ, SVD_VD_DIR=str(tmp_path), RUNTIME_DIRECTORY=str(tmp_path),
               SVD_POKE_CMD=f"sh -c 'echo x >> {pokes}'")
    out = subprocess.run([sys.executable, str(LAUNCHER)], env=env,
                         capture_output=True, text=True, check=True).stdout
    return out + "POKES=%d" % (len(pokes.read_text().splitlines()) if pokes.exists() else 0)


def test_crtc_helpers_never_reach_upstream(tmp_path):
    out = _run(tmp_path)
    real = out.split("REAL_CALLS=")[1].splitlines()[0].split(",")
    assert "release_crtc" not in real
    assert "force_crtc_assignment" not in real


def test_replacements_poke_udev_and_wait_still_works(tmp_path):
    out = _run(tmp_path)
    assert "READY=True 1920x1080" in out
    assert int(out.split("POKES=")[1]) >= 2  # one per neutralised helper


def test_sleep_handling_and_inhibitor_are_disabled(tmp_path):
    out = _run(tmp_path)
    events = out.split("EVENTS=")[1].splitlines()[0]
    assert "upstream_sleep" not in events
    assert "upstream_inhibitor" not in events


def test_daemon_releases_composition_on_sunshine_exit(tmp_path):
    script = tmp_path / "gamescope-composite.sh"
    script.write_text('#!/bin/sh\necho "$1" >> "$RUNTIME_DIRECTORY/composite"\n')
    script.chmod(0o755)
    _run(tmp_path)
    assert (tmp_path / "composite").read_text().splitlines() == ["on", "off"]
    assert not (tmp_path / "display.json").exists()
