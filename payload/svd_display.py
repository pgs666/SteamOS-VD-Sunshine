"""Select a DRM output and switch it through Gamescope without taking DRM master."""

from contextlib import ExitStack
import json
import logging
import os
from pathlib import Path
import re
import shlex
import subprocess
import time

DRM = Path("/sys/class/drm")
DEBUG = Path("/sys/kernel/debug/dri")
RUNTIME = Path(os.environ.get("RUNTIME_DIRECTORY", "/run/svd"))
STATE = RUNTIME / "display.json"
LOG = logging.getLogger("svd")
PORT = re.compile(r"(DP|HDMI-A)-[0-9]+")
# debugfs reports "digital", while sysfs status takes "on-digital".
FORCE = {
    "unspecified": "detect",
    "on": "on",
    "digital": "on-digital",
    "on-digital": "on-digital",
    "off": "off",
}


def connectors(card):
    return sorted(p for p in DRM.glob(f"{card}-*") if (p / "status").exists())


def select_card(requested=None):
    cards = sorted(p.name for p in DRM.glob("card*") if re.fullmatch(r"card\d+", p.name))
    requested = requested or os.environ.get("SVD_CARD")
    if requested:
        if requested not in cards:
            raise ValueError(f"Unknown DRM card {requested!r}")
        return requested
    if not cards:
        raise ValueError("No DRM cards found")

    def rank(card):
        outputs = connectors(card)
        enabled = sum((p / "enabled").read_text().strip() == "enabled" for p in outputs)
        connected = sum((p / "status").read_text().strip() == "connected" for p in outputs)
        return enabled, connected, bool(outputs)

    return max(cards, key=rank)


def driver(card):
    return (DRM / card / "device/driver").resolve(strict=True).name


def debug_dir(card):
    # DRM minor numbers and PCI paths can change across boots.
    minor = (DRM / card / "dev").read_text().strip().split(":")[-1]
    path = DEBUG / minor
    if path.is_dir():
        return path
    return DEBUG / (DRM / card / "device").resolve(strict=True).name


def available_ports(card):
    debug = debug_dir(card)
    preferred = os.environ.get("SVD_PORT")
    candidates = []
    for output in connectors(card):
        name = output.name.removeprefix(card + "-")
        if not PORT.fullmatch(name) or (preferred and preferred != name):
            continue
        if (output / "status").read_text().strip() != "disconnected":
            continue
        if (output / "enabled").read_text().strip() != "disabled":
            continue
        override = debug / name / "edid_override"
        if not override.exists() or not os.access(override, os.W_OK):
            continue
        if (debug / name / "force").read_text().strip() != "unspecified" or override.read_bytes():
            continue
        candidates.append(name)
    # An empty DisplayPort may have no AUX peer for link training on Intel.
    first = "HDMI-A-" if driver(card) == "xe" else "DP-"
    return sorted(candidates, key=lambda name: (not name.startswith(first), name))


def probe():
    card = select_card()
    print(f"DRM device: {card} ({driver(card)})")
    for output in connectors(card):
        status = (output / "status").read_text().strip()
        enabled = (output / "enabled").read_text().strip()
        print(f"  {output.name}: {status}, {enabled}")
    ports = available_ports(card)
    if not ports:
        raise ValueError("No free DRM connector with writable EDID override. Run the probe with sudo.")
    print("Virtual output candidates in order:", ", ".join(ports))


def active_mode(output):
    """Read the live CRTC timing. sysfs modes only lists advertised resolutions."""
    from src.drm.bindings import load_libdrm

    drm = load_libdrm()
    if not drm:
        raise OSError("libdrm unavailable")
    card = output.name.split("-", 1)[0]
    connector_id = int((output / "connector_id").read_text())
    with ExitStack() as opened:
        fd = os.open(f"/dev/dri/{card}", os.O_RDONLY | os.O_CLOEXEC)
        opened.callback(os.close, fd)
        connector = drm.drmModeGetConnector(fd, connector_id)
        if not connector:
            return None
        opened.callback(drm.drmModeFreeConnector, connector)
        if not connector.contents.encoder_id:
            return None
        encoder = drm.drmModeGetEncoder(fd, connector.contents.encoder_id)
        if not encoder:
            return None
        opened.callback(drm.drmModeFreeEncoder, encoder)
        if not encoder.contents.crtc_id:
            return None
        crtc = drm.drmModeGetCrtc(fd, encoder.contents.crtc_id)
        if not crtc:
            return None
        opened.callback(drm.drmModeFreeCrtc, crtc)
        mode = crtc.contents.mode
        if not crtc.contents.mode_valid or not mode.htotal or not mode.vtotal:
            return None
        hz = round(mode.clock * 1000 / (mode.htotal * mode.vtotal))
        return mode.hdisplay, mode.vdisplay, hz


def stream_status():
    """Show the live scanout rather than the mode requested by the client."""
    try:
        state = json.loads(STATE.read_text())
    except FileNotFoundError:
        print("  display      idle")
        return
    output = DRM / f"{state['card']}-{state['port']}"
    connector_id = (output / "connector_id").read_text().strip()
    mode = active_mode(output)
    timing = "%dx%d@%d Hz" % mode if mode else "no active CRTC"
    phase = "active" if (RUNTIME / "active").exists() and mode else "switching or restoring"
    print(f"  display      {output.name} (ID {connector_id}), {timing}, {phase}")


def make_edid(width, height, hz, hdr, hdmi):
    """Keep the upstream detailed timing and describe the selected transport."""
    from src.edid import create_edid, get_pixel_clock_info

    if not (320 <= width <= 4095 and 200 <= height <= 4095 and 24 <= hz <= 235):
        raise ValueError(f"Unrepresentable EDID timing {width}x{height}@{hz}")
    clock, _, overflow = get_pixel_clock_info(width, height, hz)
    if overflow or (hdmi and clock > 600):
        raise ValueError(f"Pixel clock {clock:.2f} MHz exceeds the virtual output limit")
    data = bytearray(create_edid(width, height, hz, enable_hdr=hdr, display_name="SVD Gamescope"))
    if hdmi:
        # HDMI declares deep color in the vendor block and requires EDID 1.3.
        data[19] = 3
        data[20] = 0x80
    data[23] = 120  # EDID gamma is expressed as (gamma - 1) * 100.
    # EDID 1.3 uses bit 3 for RGB color. EDID 1.4 digital RGB uses zero.
    data[24] = 0x0E if hdmi else 0x06  # sRGB default, preferred timing
    data[35] |= 0x20  # Established timing 640x480@60
    data[95:101] = bytes((24, max(hz, 60), 10, 255, 60 if hdmi else 66, 0 if hdmi else 1))
    data[127] = -sum(data[:127]) & 0xFF

    # Keep upstream HDR metadata, then replace its orphan HDMI Forum block.
    blocks = bytearray(data[132:143]) if hdr else bytearray()
    blocks.extend((0xE2, 0, 0xCA))  # Selectable quantization and underscan
    if hdmi:
        blocks.extend((0x67, 0x03, 0x0C, 0x00, 0x10, 0, 0x10 if hdr else 0, 68))
        blocks.extend((0x67, 0xD8, 0x5D, 0xC4, 1, 120, 0x80, 0))  # 600 MHz, SCDC
    data[130] = 4 + len(blocks)
    data[131] = 0x80
    data[132:255] = blocks.ljust(123, b"\0")
    data[255] = -sum(data[128:255]) & 0xFF
    return bytes(data)


def hotplug():
    command = os.environ.get("SVD_POKE_CMD", "udevadm trigger --subsystem-match=drm --action=change")
    subprocess.run(shlex.split(command), check=True, timeout=3)


def restore():
    """Restore the saved force flags before releasing our temporary output."""
    if not STATE.exists():
        return True
    (RUNTIME / "active").unlink(missing_ok=True)
    state = json.loads(STATE.read_text())
    card, port = state["card"], state["port"]
    debug = debug_dir(card)
    errors = []
    for name, force in state["previous"].items():
        try:
            (DRM / f"{card}-{name}" / "status").write_text(FORCE[force])
        except OSError as exc:
            errors.append(exc)
    # These are independent writes. A failed reset must still release force-on.
    for path, value in ((debug / port / "edid_override", "reset"),
                        (DRM / f"{card}-{port}" / "status", "detect")):
        try:
            path.write_text(value)
        except OSError as exc:
            errors.append(exc)
    hotplug()
    if errors:
        raise OSError(f"Could not fully restore connectors: {errors}")
    # A monitor may be unplugged or powered off during the stream.
    outputs = [DRM / f"{card}-{name}" for name in state["previous"]]
    deadline = time.monotonic() + 6
    while any((p / "status").read_text().strip() == "connected" for p in outputs):
        if any((p / "enabled").read_text().strip() == "enabled" for p in outputs):
            break
        if time.monotonic() >= deadline:
            raise TimeoutError("Gamescope did not restore an active physical output")
        time.sleep(0.5)
        hotplug()
    STATE.unlink()
    LOG.info("Released %s-%s and restored %s", card, port, list(state["previous"]))
    return True


def wait_for_mode(output, mode, previous):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        hotplug()
        time.sleep(0.5)
        if active_mode(output) == mode and all(
            (p / "enabled").read_text().strip() == "disabled" for p in previous
        ):
            return
    raise TimeoutError(f"{output.name} did not become the active output at {mode}")


def save_state(card, port, previous):
    pending = STATE.with_suffix(".new")
    pending.write_text(json.dumps({"card": card, "port": port, "previous": previous}))
    pending.replace(STATE)


def connect(card, width, height, hz, hdr):
    debug = debug_dir(card)
    physical = [p for p in connectors(card) if (p / "status").read_text().strip() == "connected"]
    previous = {}
    for p in physical:
        name = p.name.removeprefix(card + "-")
        force = (debug / name / "force").read_text().strip()
        if force not in FORCE:
            raise ValueError(f"Unknown connector force state {force!r}")
        previous[name] = force

    for port in available_ports(card):
        output = DRM / f"{card}-{port}"
        try:
            edid = make_edid(width, height, hz, hdr, port.startswith("HDMI-"))
        except ValueError as exc:
            LOG.warning("%s: %s", port, exc)
            continue
        # Write the rollback record before the first kernel write.
        save_state(card, port, {})
        try:
            (debug / port / "edid_override").write_bytes(edid)
            (output / "status").write_text("on")
            if f"{width}x{height}" not in (output / "modes").read_text().splitlines():
                LOG.warning("%s rejected the requested mode", output.name)
                restore()
                continue
            save_state(card, port, previous)
            for p in physical:
                (p / "status").write_text("off")
            wait_for_mode(output, (width, height, hz), physical)
            (RUNTIME / "active").touch()
            LOG.info("Ready: %s %dx%d@%d HDR=%s", output.name, width, height, hz, hdr)
            return True
        except BaseException:
            restore()
            raise
    raise ValueError(f"No free connector on {card} accepted {width}x{height}@{hz}")


if __name__ == "__main__":
    import sys

    try:
        if sys.argv[1:] == ["--restore"]:
            restore()
        elif sys.argv[1:] == ["--status"]:
            stream_status()
        else:
            probe()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"svd: {exc}")
