"""Exercise the output transitions without modifying host display hardware."""
import pytest

from payload import svd_display as vd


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
