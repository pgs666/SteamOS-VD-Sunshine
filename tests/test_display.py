"""Exercise the output transitions without modifying host display hardware."""
import sys
from types import SimpleNamespace

import pytest

from payload import svd_display as vd


@pytest.mark.parametrize("hdr", [True, False])
def test_hdmi_color_and_checksums(monkeypatch, hdr):
    """EDID 1.3 treats the 1.4 digital RGB flag as a monochrome display."""
    base = bytearray(256)
    base[19] = 4
    base[20] = 0xB5 if hdr else 0xA5
    base[54:72] = bytes(range(18))
    base[128:130] = b"\x02\x03"
    if hdr:
        base[132:143] = bytes.fromhex("e3 05 e0 00 e6 06 07 01 78 5a 32")
    source = SimpleNamespace(
        create_edid=lambda *args, **kwargs: bytes(base),
        get_pixel_clock_info=lambda *args: (550.88, 655.35, False),
    )
    monkeypatch.setitem(sys.modules, "src.edid", source)
    hdmi = vd.make_edid(3840, 2160, 60, hdr, hdmi=True)
    assert hdmi[19:21] == b"\x03\x80"
    assert hdmi[24] & 0x18 == 0x08
    assert hdmi[54:72] == base[54:72]
    assert (b"\xe6\x06" in hdmi[132:]) == hdr
    assert sum(hdmi[:128]) % 256 == sum(hdmi[128:]) % 256 == 0
    dp = vd.make_edid(3840, 2160, 60, hdr, hdmi=False)
    assert dp[19:21] == base[19:21]
    assert dp[24] & 0x18 == 0
    assert b"\x67\x03\x0c\x00" not in dp[132:]


@pytest.fixture
def device(tmp_path, monkeypatch):
    sysfs = tmp_path / "drm"
    debug = tmp_path / "debug"
    for key, value in {
        "DRM": sysfs, "DEBUG": debug, "RUNTIME": tmp_path, "STATE": tmp_path / "display.json",
    }.items():
        monkeypatch.setattr(vd, key, value)
    monkeypatch.delenv("SVD_CARD", raising=False)
    monkeypatch.delenv("SVD_PORT", raising=False)
    monkeypatch.setattr(vd, "hotplug", lambda: None)
    monkeypatch.setattr(vd, "make_edid", lambda *args: b"test EDID")
    (sysfs / "card0/device/xe").mkdir(parents=True)
    (sysfs / "card0/device/driver").symlink_to("xe")
    (sysfs / "card0/dev").write_text("226:0\n")
    for name in ("DP-1", "DP-3", "HDMI-A-1", "HDMI-A-2"):
        port = sysfs / f"card0-{name}"
        port.mkdir()
        connected = name == "DP-3"
        (port / "status").write_text("connected" if connected else "disconnected")
        (port / "enabled").write_text("enabled" if connected else "disabled")
        (port / "modes").write_text("3840x2160\n")
        controls = debug / "0" / name
        controls.mkdir(parents=True)
        (controls / "force").write_text("unspecified")
        (controls / "edid_override").touch()
    return sysfs / "card0-DP-3"


def test_probe_prefers_free_hdmi_on_xe_and_preserves_overrides(device, monkeypatch, capsys):
    (vd.DEBUG / "0/HDMI-A-1/edid_override").write_bytes(b"reserved")
    (vd.DRM / "card1").mkdir()
    vd.probe()
    assert "candidates in order: HDMI-A-2, DP-1" in capsys.readouterr().out
    assert device.joinpath("status").read_text() == "connected"
    monkeypatch.setenv("SVD_PORT", "DP-3")
    assert vd.available_ports("card0") == []
    monkeypatch.setenv("SVD_CARD", "card3")
    with pytest.raises(ValueError, match="Unknown DRM card"):
        vd.select_card()


def test_explicit_port_and_amd_preference(device, monkeypatch):
    monkeypatch.setattr(vd, "driver", lambda card: "amdgpu")
    assert vd.available_ports("card0")[0] == "DP-1"
    monkeypatch.setenv("SVD_PORT", "HDMI-A-2")
    assert vd.available_ports("card0") == ["HDMI-A-2"]


def test_rejected_mode_leaves_physical_screen_alone(device, monkeypatch):
    monkeypatch.setenv("SVD_PORT", "HDMI-A-1")
    (vd.DRM / "card0-HDMI-A-1/modes").write_text("1920x1080\n")
    with pytest.raises(ValueError, match="No free connector"):
        vd.connect("card0", 3840, 2160, 60, False)
    assert (device / "status").read_text() == "connected"
    assert (vd.DEBUG / "0/HDMI-A-1/edid_override").read_bytes() == b"reset"
    assert not vd.STATE.exists()


def test_rejected_first_port_is_reset_before_the_next_attempt(device, monkeypatch):
    first = vd.DRM / "card0-HDMI-A-1"
    (first / "modes").write_text("1920x1080\n")
    events = []

    def check_reset():
        assert (device / "status").read_text() == "connected"
        assert (first / "status").read_text() == "detect"
        assert (vd.DEBUG / "0/HDMI-A-1/edid_override").read_bytes() == b"reset"
        events.append("reset")

    monkeypatch.setattr(vd, "hotplug", check_reset)
    monkeypatch.setattr(vd, "wait_for_mode", lambda output, *args: events.append(output.name))
    assert vd.connect("card0", 3840, 2160, 60, False)
    assert events == ["reset", "card0-HDMI-A-2"]


def test_connect_and_restore(device, monkeypatch):
    def check(output, mode, physical):
        assert output.name == "card0-HDMI-A-1"
        assert mode == (3840, 2160, 60)
        assert physical == [device]
        assert (device / "status").read_text() == "off"
        assert vd.STATE.exists()
        assert not (vd.RUNTIME / "active").exists()

    monkeypatch.setattr(vd, "wait_for_mode", check)
    assert vd.connect("card0", 3840, 2160, 60, True)
    assert (vd.RUNTIME / "active").exists()
    assert vd.restore()
    assert (device / "status").read_text() == "detect"
    assert (vd.DRM / "card0-HDMI-A-1/status").read_text() == "detect"
    assert not (vd.RUNTIME / "active").exists()
    assert not vd.STATE.exists()
    assert vd.restore()


@pytest.mark.parametrize("force", ["digital", "on-digital"])
def test_restore_digital_force(device, monkeypatch, force):
    (vd.DEBUG / "0/DP-3/force").write_text(force)
    monkeypatch.setattr(vd, "wait_for_mode", lambda *args: None)
    vd.connect("card0", 3840, 2160, 60, False)
    vd.restore()
    assert (device / "status").read_text() == "on-digital"


def test_status_reads_current_scanout_even_after_mode_change(device, monkeypatch, capsys):
    vd.stream_status()
    assert "idle" in capsys.readouterr().out
    (vd.DRM / "card0-HDMI-A-1/connector_id").write_text("123\n")
    monkeypatch.setattr(vd, "wait_for_mode", lambda *args: None)
    vd.connect("card0", 3840, 2160, 60, False)
    monkeypatch.setattr(vd, "active_mode", lambda output: (1920, 1080, 50))
    vd.stream_status()
    assert "card0-HDMI-A-1 (ID 123), 1920x1080@50 Hz, active" in capsys.readouterr().out
    monkeypatch.setattr(vd, "active_mode", lambda output: None)
    vd.stream_status()
    assert "no active CRTC" in capsys.readouterr().out


def test_wrong_live_mode_rolls_back(device, monkeypatch):
    monkeypatch.setattr(vd, "active_mode", lambda output: (2560, 1440, 60))
    clock = iter([0, 1, 14, 15])
    monkeypatch.setattr(vd.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(vd.time, "sleep", lambda _: None)
    (device / "enabled").write_text("disabled")
    with pytest.raises(TimeoutError, match="did not become the active output"):
        vd.connect("card0", 3840, 2160, 60, False)
    assert (device / "status").read_text() == "detect"
    assert not vd.STATE.exists()


def test_partial_restore_is_retryable(device, monkeypatch):
    monkeypatch.setattr(vd, "wait_for_mode", lambda *args: None)
    vd.connect("card0", 3840, 2160, 60, False)
    status = device / "status"
    status.unlink()
    status.mkdir()
    with pytest.raises(OSError, match="Could not fully restore"):
        vd.restore()
    assert vd.STATE.exists()
    assert not (vd.RUNTIME / "active").exists()
    status.rmdir()
    assert vd.restore()
    assert not vd.STATE.exists()
