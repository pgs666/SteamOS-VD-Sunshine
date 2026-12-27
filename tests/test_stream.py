import os
from pathlib import Path
import shutil
import subprocess

import pytest

PAYLOAD = Path(__file__).resolve().parents[1] / "payload"


def test_missing_watcher_aborts_and_cleans_up_request(tmp_path):
    hook = tmp_path / "vd-connect.sh"
    shutil.copy(PAYLOAD / hook.name, hook)
    os.mkfifo(tmp_path / "trigger.fifo")
    env = dict(os.environ, SUNSHINE_CLIENT_WIDTH="3840", SUNSHINE_CLIENT_HEIGHT="2160",
               SUNSHINE_CLIENT_FPS="60", SUNSHINE_CLIENT_HDR="false")
    result = subprocess.run(["sh", hook], env=env, timeout=8)
    assert result.returncode == 124
    assert not list(tmp_path.glob("vd.*"))


def test_physical_launch_bypasses_the_virtual_stack(tmp_path):
    hook = tmp_path / "vd-connect.sh"
    shutil.copy(PAYLOAD / hook.name, hook)
    (tmp_path / "svd-stream.conf").write_text("virtual=disabled\n")
    subprocess.run(["sh", hook], check=True, timeout=2)
    assert not list(tmp_path.glob("vd.*"))


@pytest.mark.parametrize("hdr,fail", [("true", False), ("false", False), ("false", True)])
def test_sunshine_handshake(tmp_path, hdr, fail):
    """Use the real hook and watcher with a controllable display command."""
    hook = tmp_path / "vd-connect.sh"
    shutil.copy(PAYLOAD / hook.name, hook)
    os.mkfifo(tmp_path / "trigger.fifo")
    script = tmp_path / "vdctl.sh"
    script.write_text('#!/bin/sh\necho "$*" >> events\nif [ "$1" = --connect ]; then exit "$FAIL"; fi\n')
    script.chmod(0o755)
    env = dict(os.environ, SVD_CONFIG_DIR=str(tmp_path), SVD_VD_DIR=str(tmp_path),
               SUNSHINE_CLIENT_WIDTH="3840", SUNSHINE_CLIENT_HEIGHT="2160",
               SUNSHINE_CLIENT_FPS="60", SUNSHINE_CLIENT_HDR=hdr, FAIL=str(int(fail)))
    watcher = subprocess.Popen(["bash", PAYLOAD / "vd-watcher.sh"], env=env)
    try:
        result = subprocess.run(["sh", hook], env=env, timeout=8)
        assert result.returncode == int(fail)
        events = (tmp_path / "events").read_text().splitlines()
        command = "--connect --width 3840 --height 2160 --refresh-rate 60"
        assert events[0] == command + (" --hdr" if hdr == "true" else "")
        if fail:
            assert events[1:] == ["--disconnect"]
        else:
            assert len(events) == 1
            subprocess.run(["sh", hook, "--disconnect"], env=env, timeout=6, check=True)
            # A second request proves that the watcher consumed the undo first.
            subprocess.run(["sh", hook], env=env, timeout=8, check=True)
            assert (tmp_path / "events").read_text().splitlines() == [
                events[0], "--disconnect", events[0],
            ]
            # The switch affects the next launch, never the pending undo.
            preferences = tmp_path / "svd-stream.conf"
            preferences.write_text("virtual=disabled\n")
            subprocess.run(["sh", hook, "--disconnect"], env=env, timeout=6, check=True)
            subprocess.run(["sh", hook], env=env, timeout=2, check=True)
            preferences.write_text("virtual=enabled\ntiming=2560x1440@120\nhdr=hdr\n")
            subprocess.run(["sh", hook], env=env, timeout=6, check=True)
            assert (tmp_path / "events").read_text().splitlines()[3:] == [
                "--disconnect", "--connect --width 2560 --height 1440 --refresh-rate 120 --hdr",
            ]
        assert not list(tmp_path.glob("vd.*"))
    finally:
        watcher.terminate()
        watcher.wait(timeout=3)
