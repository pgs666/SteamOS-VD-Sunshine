"""Regression cases for the Decky panel's host-side settings and probes."""

import asyncio
import importlib.util
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from helpers import config_merge

PLUGIN = Path(__file__).resolve().parents[1] / "decky"


@pytest.fixture
def panel(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(PLUGIN / "py_modules"))
    monkeypatch.setitem(sys.modules, "svd_merge", config_merge)
    monkeypatch.setitem(sys.modules, "decky", SimpleNamespace(
        logger=logging.getLogger("decky"), DECKY_PLUGIN_VERSION="test"))
    monkeypatch.setitem(sys.modules, "decky_sunshine", SimpleNamespace(Plugin=object))
    monkeypatch.setitem(sys.modules, "sunshine", SimpleNamespace(SunshineController=object))
    spec = importlib.util.spec_from_file_location("svd_panel", PLUGIN / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for root in (module.settings, module.host):
        for name in ("CONFIG", "PANEL_BACKUP", "PREFERENCES", "PORT_CONFIG", "HOOK", "LOG"):
            if hasattr(root, name):
                monkeypatch.setattr(root, name, tmp_path / name)
        monkeypatch.setattr(root, "RUNTIME", tmp_path)
    return module


def test_settings_round_trip_preserves_hooks_and_rejects_stale_writes(panel):
    config = panel.settings
    text = ('# user comment\nencoder = vaapi # keep\nfec_percentage = 0\n'
            'global_prep_cmd = [\n {"do": "example = value", "undo": "other"}\n]\n')
    config.CONFIG.write_text(text)
    rev = config.get_settings("video", {})["revision"]
    assert config.save_settings("video", {"encoder": "", "av1_mode": "3"}, rev, {})
    assert config.PANEL_BACKUP.read_text() == text
    updated = config.CONFIG.read_text()
    assert "encoder =" not in updated and "# keep" in updated
    assert 'av1_mode = 3' in updated and 'fec_percentage = 0' in updated
    assert config_merge.split_prep_cmd(updated)[1] == config_merge.split_prep_cmd(text)[1]
    with pytest.raises(config.PanelError):
        config.save_settings("video", {"av1_mode": "2"}, rev, {})
    config.CONFIG.write_text(updated + "custom_key = later\n")
    assert config.restore_settings()
    assert config.values(config.CONFIG.read_text())["encoder"] == "vaapi"
    assert "custom_key = later" in config.CONFIG.read_text()


@pytest.mark.parametrize("group,patch", [
    ("display", {"virtual": "on\nother=true"}),
    ("display", {"timing": "0x1080@60"}),
    ("display", {"timing": "3840x2160@60;echo"}),
    ("audio", {"audio_sink": "/unexpected/path"}),
    ("network", {"sunshine_name": "name\nport = 50000"}),
    ("network", {"fec_percentage": "256"}),
    ("network", {"packetsize": "99"}),
    ("video", {"global_prep_cmd": "[]"}),
    ("video", {"encoder": "anything"}),
    ("video", {"max_bitrate": "1000"}),
])
def test_reject_invalid_settings_before_any_write(panel, group, patch):
    config = panel.settings
    with pytest.raises(config.PanelError):
        config.save_settings(group, patch, config.version(""), {})
    assert not config.CONFIG.exists() and not config.PREFERENCES.exists()


def test_live_toggle_only_changes_future_launches(panel, monkeypatch):
    config, host = panel.settings, panel.host
    config.CONFIG.write_text("system_tray = disabled\n")
    monkeypatch.setattr(host, "hook_state", lambda: True)
    monkeypatch.setattr(host, "session", lambda: "streaming")
    (host.RUNTIME / "active").touch()
    plugin = panel.Plugin()
    plugin._ready.set()
    for enabled in (False, True):
        reply = asyncio.run(plugin.panel("virtual", {"enabled": enabled}))
        assert reply["ok"]
        expected = "enabled" if enabled else "disabled"
        assert config.values(config.read(config.PREFERENCES))["virtual"] == expected
        assert config.CONFIG.read_text() == "system_tray = disabled\n"
        assert (host.RUNTIME / "active").exists()
    for call in ("repair", "recover", "restart_display", "test_encoder", "port"):
        reply = asyncio.run(plugin.panel(call, {"name": "", "codec": "hevc"}))
        assert not reply["ok"]


def test_panel_preferences_drive_flatpak_hook(panel, tmp_path):
    cfg = panel.settings
    cfg.PREFERENCES = tmp_path / "svd-stream.conf"
    hook = tmp_path / "vd-connect.sh"
    shutil.copy(PLUGIN.parent / "payload" / hook.name, hook)

    def save(**changes):
        revision = cfg.get_settings("display", {})["revision"]
        cfg.save_settings("display", changes, revision, {})

    save(virtual="disabled")
    subprocess.run(["sh", hook], check=True, timeout=2)
    save(virtual="enabled", timing="2560x1440@120", hdr="sdr")
    os.mkfifo(tmp_path / "trigger.fifo")
    control = tmp_path / "vdctl.sh"
    control.write_text('#!/bin/sh\necho "$*" >> events\n')
    control.chmod(0o755)
    env = dict(os.environ, SVD_CONFIG_DIR=str(tmp_path), SVD_VD_DIR=str(tmp_path),
               SUNSHINE_CLIENT_WIDTH="3840", SUNSHINE_CLIENT_HEIGHT="2160",
               SUNSHINE_CLIENT_FPS="60", SUNSHINE_CLIENT_HDR="true")
    watcher = subprocess.Popen(["bash", PLUGIN.parent / "payload/vd-watcher.sh"], env=env)
    try:
        subprocess.run(["sh", hook], env=env, check=True, timeout=6)
        save(virtual="disabled")
        subprocess.run(["sh", hook, "--disconnect"], check=True, timeout=6)
        save(virtual="", timing="client", hdr="")
        subprocess.run(["sh", hook], env=env, check=True, timeout=6)
        assert (tmp_path / "events").read_text().splitlines() == [
            "--connect --width 2560 --height 1440 --refresh-rate 120",
            "--disconnect",
            "--connect --width 3840 --height 2160 --refresh-rate 60 --hdr",
        ]
    finally:
        watcher.terminate()
        watcher.wait(timeout=3)


def test_port_file_keeps_systemd_environment_syntax(panel, monkeypatch):
    host = panel.host
    monkeypatch.setattr(host, "session", lambda: "idle")
    monkeypatch.setattr(host, "outputs", lambda: [{"available": True, "port": "HDMI-A-1"}])
    monkeypatch.setattr(host, "command", lambda *args, **kwargs: "")
    host.PORT_CONFIG.write_text("SVD_CARD=card0\nSVD_PORT=DP-1\n")
    host.set_port("HDMI-A-1")
    assert host.PORT_CONFIG.read_text() == "SVD_CARD=card0\nSVD_PORT=HDMI-A-1\n"
    host.set_port("")
    assert host.PORT_CONFIG.read_text() == "SVD_CARD=card0\n"


def test_scanout_and_encoder_probe_are_not_stream_metrics(panel):
    host = panel.host
    modes = host.drm_modes('crtc[5]: pipe A\n active=1\n mode: "3840x2160": 60 550880\n'
                           'crtc[6]: pipe B\n active=0\n mode: "1920x1080": 60\n'
                           'connector[690]: HDMI-A-1\n crtc=pipe A\nconnector[712]: DP-3\n crtc=pipe B\n')
    assert modes == {"HDMI-A-1": "3840x2160@60"}
    log = 'Found connector ID [712]\nCreating encoder [av1_vaapi]\n'
    assert host.get_stream(log) == {}
    log += ('CLIENT CONNECTED\nFound connector ID [690]\nCreating encoder [hevc_vaapi]\n'
            'Color coding: HDR (Rec. 2020)\nColor depth: 10-bit\nStreaming bitrate is 45000000\n')
    stats = host.get_stream(log)
    assert (stats["connector"], stats["bits"], stats["encoder"]) == ("690", "10", "hevc_vaapi")
    assert host.get_stream(log + "CLIENT DISCONNECTED") == {}


@pytest.mark.parametrize("body,video,expected", [
    (b"<state>SUNSHINE_SERVER_FREE</state><currentgame>0</currentgame>", False, "idle"),
    (b"<state>SUNSHINE_SERVER_FREE</state><currentgame>5</currentgame>", False, "unknown"),
    (b"<state>SUNSHINE_SERVER_BUSY</state>", False, "paused"),
    (b"<state>SUNSHINE_SERVER_BUSY</state>", True, "streaming"),
    (b"<state>SUNSHINE_SERVER_FREE", False, "unknown"),
])
def test_decky_serverinfo_without_xml_modules(panel, monkeypatch, body, video, expected):
    host = panel.host
    connection = SimpleNamespace(
        request=lambda *args: None, close=lambda: None,
        getresponse=lambda: SimpleNamespace(status=200, read=lambda n: body[:n]))
    monkeypatch.setattr(host.http.client, "HTTPConnection", lambda *args, **kwargs: connection)
    monkeypatch.setattr(host, "read", lambda path: "header\n 0: 00000000:BB7E 0" if video else "")
    assert host.session() == expected


def test_operational_log_filters_configuration_and_credentials(panel):
    panel.host.LOG.write_text(
        'Creating encoder [hevc_vaapi]\n'
        'AUTHORIZATION token: CLIENT CONNECTED\n'
        'Executing Do Cmd: [secret]\n'
        'Pairing PIN 1234 / Error: Unable to find monitor\n'
        'Found connector ID [690]\n'
    )
    assert panel.host.logs("sunshine") == ["Found connector ID [690]", "Creating encoder [hevc_vaapi]"]


def test_web_qr_prefers_wired_lan_over_tunnel(panel, tmp_path, monkeypatch):
    host = panel.host
    monkeypatch.setattr(host, "NETWORK", tmp_path)
    for link in ("wlan0", "eth0"):
        (tmp_path / link / "device").mkdir(parents=True)
    addresses = [{"ifname": name, "addr_info": [{"scope": "global", "local": ip}]} for name, ip in
                 (("tun0", "198.18.0.0"), ("wlan0", "192.0.2.10"), ("eth0", "192.0.2.11"))]
    routes = [{"dev": "tun0"}, {"dev": "wlan0", "metric": 500}, {"dev": "eth0", "metric": 100}]
    monkeypatch.setattr(host, "command", lambda *args: json.dumps(routes if "route" in args else addresses))
    assert panel.SteamOSController().getLanIp() == "192.0.2.11"


def test_app_changes_keep_existing_commands_off_the_wire(panel, monkeypatch):
    plugin = panel.Plugin()
    plugin._ready.set()
    monkeypatch.setattr(panel.host, "require_idle", lambda: None)
    app = {"name": "Steam", "cmd": "original", "prep-cmd": [{"do": "original"}]}
    saved = []

    async def api(path, data=None, method=None):
        assert path == "/api/apps"
        if data:
            saved.append(data)
        return {"apps": [app]}

    plugin._api = api
    info = asyncio.run(plugin.panel("apps", {}))["data"]
    assert "original" not in str(info)
    patch = {"action": "save", "index": 0, "hooks": False, "name": "Alias",
             "cmd": "injected", "revision": info["revision"]}
    assert asyncio.run(plugin.panel("app", patch))["ok"]
    assert saved[0]["cmd"] == "original" and saved[0]["exclude-global-prep-cmd"]
    app["name"] = "Changed externally"
    assert not asyncio.run(plugin.panel("app", patch))["ok"]
    assert len(saved) == 1
