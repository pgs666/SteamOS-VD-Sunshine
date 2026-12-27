# SteamOS VD + Sunshine for Intel Arc

This fork of [SteamOS-VD-Sunshine](https://github.com/joonashamunen/SteamOS-VD-Sunshine)
targets **3840×2160 at 60 Hz** on SteamOS Game Mode with Intel Arc and Decky
Sunshine. It keeps the system Sunshine Flatpak and its update policy during
installation, repair and automatic recovery. A fresh installation uses Flathub.

When Moonlight starts an app, `svd` advertises the requested mode on an unused
connector. It withdraws the physical display signal so the monitor can enter
standby. Quitting the app in Moonlight restores the previous connector settings.

## Validation status

**Experimental.** On an Intel Arc B580 running SteamOS 3.10.3 and Gamescope
3.17.2, Decky Sunshine 2026.914.233613 captured a 3840×2160 virtual HDMI
output at 60 Hz. A Moonlight HDR session used 10-bit HEVC via VAAPI.
The physical DisplayPort output reported DPMS off during streaming. Monitor
standby and power savings depend on the attached display.
See [the verification guide](docs/VERIFICATION.md).

## Requirements

- SteamOS with Gamescope, a DRM GPU and a spare HDMI or DP connector supporting
  debugfs EDID overrides. Intel `xe` tries HDMI first. Other drivers try DP first.
- [Decky Loader](https://decky.xyz) and the **Decky Sunshine** plugin
  (Decky store → "Sunshine"); the installer checks for both
- A sudo password set for the `deck` user (`passwd` in Konsole)

## Install

In Desktop Mode, run the read-only checks from a local checkout as `deck`.

    git clone https://github.com/pgs666/SteamOS-VD-Sunshine.git
    cd SteamOS-VD-Sunshine
    sudo ./svd probe
    ./svd install --dry-run

Quit the running app in Moonlight before installing or repairing the stack.
Install from the checkout.

    bash install-virtual-display-stack.sh

Alternatively, bootstrap the current fork directly.

    curl -fsSL https://raw.githubusercontent.com/pgs666/SteamOS-VD-Sunshine/main/bootstrap.sh | bash

The installer saves the original `sunshine.conf` as `sunshine.conf.before-svd`
on the first edit of an existing configuration. A previous Flatpak mask requires
manual review with `flatpak mask --system`.

In Game Mode, start Sunshine in Decky or toggle it off and on to reload the
configuration. Pair Moonlight if needed. Start with 3840×2160 at 60 Hz in SDR
and automatic KMS output selection.

### Game Mode control panel

The optional [Decky control panel](decky/README.md) upgrades the existing
**Decky Sunshine** entry. It includes a per-launch virtual display switch,
fixed and client-selected display modes, video, network, audio and input
settings, Moonlight pairing, application shortcuts and diagnostics. Its
interface is in Simplified Chinese.

Build the panel on a development machine with Node 22, npm and Python 3.

    npm ci --prefix decky
    npm run build --prefix decky

Copy `decky/install.sh` and `decky/build/Decky Sunshine.zip` to the SteamOS
host. In the folder containing both files, run the installer between streams.

    sudo bash install.sh "Decky Sunshine.zip"

The installer backs up the original plugin and both hook files outside the
plugin directory, installs the panel and restarts Decky Loader. In Game Mode,
open **Quick Access → Decky → Decky Sunshine**. The virtual display switch
applies when a Moonlight application starts. To use the new setting after
a disconnect, quit the running app before launching it again.

To restore the previous plugin and hooks, use the directory printed by
the installer as `backup`. It contains a copy of the restore script.

    backup=/home/deck/homebrew/backups/sunshine-panel-YYYYMMDD-HHMMSS.XXXXXXXX
    sudo bash "$backup/install.sh" --restore "$backup"

### Check the Steam and game resolutions

While connected, run `sudo ~/.local/bin/svd status`. Steam can choose a 1080p
interface even when the virtual display is already at 4K. If `Xwayland :0`
shows 1920×1080, open **Steam → Settings → Display**, turn off
**Automatically Set Resolution** for the external display and select
**3840×2160 at 60 Hz**. Gamescope saves the choice for the virtual monitor.

Set **Maximum Game Resolution** in Steam to **Native** and launch the game
after connecting. Check the resolution in the game too. The Xwayland lines
describe the sizes available to applications. The game controls its internal
rendering resolution.

### Optional connector selection

To restrict the daemon to a particular unused port, put values from the probe
in `/etc/svd.conf` and restart `sunshineVD` between sessions. For example,

    SVD_CARD=card0
    SVD_PORT=HDMI-A-1

The probe also accepts these variables on the command line, e.g.
`sudo env SVD_CARD=card0 SVD_PORT=HDMI-A-1 ./svd probe`.

## Usage

```
svd <command> [--dry-run]
```

| Command | What it does |
|---|---|
| `install` | First-time setup: prerequisites → stack → Sunshine config → auto-heal |
| `repair` | Re-apply the stack and restart the services between streams |
| `status` | Check services, Sunshine and available Gamescope Xwayland modes. Run `sudo ~/.local/bin/svd status` for the virtual connector ID and live scanout timing |
| `probe` | Show the DRM card, physical outputs and eligible virtual ports (read-only) |
| `check-prereqs` | Check for Decky Loader + Decky Sunshine |
| `disable` | Switch everything off without uninstalling: virtual display, watchdog, auto-heal, and Sunshine's connect/disconnect commands. Sunshine then streams the physical display |
| `enable` | Switch it back on (runs `repair`) |
| `uninstall` | Remove the stack (`--purge` also removes the Sunshine flatpak) |
| `heal`, `heal-check` | Used by the auto-heal units; not needed by hand |

`--dry-run` prints what `install`/`repair` would change without changing anything.

`install`, `repair`, `disable`, `enable` and `uninstall` need root. `sudo` doesn't
search `~/.local/bin`, so use `sudo ~/.local/bin/svd <command>`.

## How it works

- **Sunshine** is the root flatpak `dev.lizardbyte.app.Sunshine`, started by the
  Decky Sunshine plugin. `svd` writes its `global_prep_cmd`, so each stream's
  connect command asks for a virtual display and the undo command releases it.
- **`sunshineVD`** runs the
  [frostplexx/sunshine_virt_display](https://github.com/frostplexx/sunshine_virt_display)
  v2.0.0 daemon through `vd-daemon.py`. The display backend saves a recovery
  record in `/run/svd`, checks the advertised mode and uses hotplug events to
  let Gamescope perform the switch. The live CRTC timing and the state of the
  previous outputs determine readiness. The daemon sets Gamescope's
  `GAMESCOPE_COMPOSITE_FORCE` atom for the stream so KMS capture includes
  colour conversion. It restores the physical outputs on a failed switch,
  application quit, Sunshine process exit or service stop.
- **`vd-watcher`** bridges the sandboxed Sunshine to the daemon through a FIFO.
  Each launch waits for its own result before Sunshine begins streaming.
- **`svd-watchdog`** restarts Sunshine (through Decky, so the plugin stays in
  charge) if it crashes while the plugin's toggle is on.
- **`svd-heal`** runs at boot as root. When the SteamOS build changed, it re-runs
  `repair`. A user unit in `/home` warns if the root unit ever goes missing.

## Known limitations

- Upstream reported a black stream with Sunshine 2026.914 on AMD. Check the
  Sunshine KMS logs separately from the virtual output state. The first
  encoder probe can run before Sunshine launches the preparation command.
  Keep an active physical display for the initial connection.
- Switching connectors during capture can cause repeated `Couldn't get drm fb`
  warnings. Quit the app in Moonlight and relaunch it so the preparation hook
  finishes before capture starts. If the errors persist, restart Sunshine
  in Decky between sessions.
- The EDID timing limit excludes 4K120. The hook rejects unsupported modes.
  HDR requests include HDR metadata in the EDID. Check the stream's colour
  depth separately, as 4K60 RGB at 10 bits per channel exceeds the virtual
  HDMI output's 600 MHz TMDS limit.
- Moonlight's **Disconnect** can leave the app running for resume. Use **Quit**
  to trigger Sunshine's undo hook. Standby behavior depends on the monitor.
- **A game that is already running keeps its old resolution** when the display
  switches (partial image plus garbage). Start games after connecting, or toggle
  the game's display mode. No tool can make a running game re-read its screen.
- **No pop-up notification** after an automatic repair; it's logged
  (`journalctl -u svd-heal`).
- One stream at a time.

## Uninstall

    sudo ~/.local/bin/svd uninstall          # keep the Sunshine flatpak
    sudo ~/.local/bin/svd uninstall --purge  # also remove it

Decky Loader and the Decky Sunshine plugin are left in place.

## Security note

`svd` installs no sudoers rules. Its root pieces are systemd system units
(`svd-heal`, `sunshineVD`, `vd-watcher`, `svd-watchdog`) that execute code under
`/home/deck` (`~/.local/share/svd`, `~/sunshine_virt_display`). That code is owned
and writable by `deck`, so `deck` can get root by editing it and rebooting. On a
single-user SteamOS machine where `deck` already has full sudo access this grants
nothing new, but it is not a privilege boundary between `deck` and root.

## Development

- Tests need [`bats-core`](https://github.com/bats-core/bats-core), `python3` and `pytest`.
- `bats tests/*.bats` and `python3 -m pytest -q`
- `shellcheck -x svd lib/*.sh payload/*.sh bootstrap.sh decky/install.sh`

CI runs the tests and shellcheck on every push and pull request.

## Credits

- [Sunshine](https://github.com/LizardByte/Sunshine) and [Moonlight](https://moonlight-stream.org)
- [frostplexx/sunshine_virt_display](https://github.com/frostplexx/sunshine_virt_display) (MIT)
- [Decky Sunshine](https://github.com/s0t7x/decky-sunshine) and [Decky Loader](https://decky.xyz)

## License

[MIT](LICENSE)
