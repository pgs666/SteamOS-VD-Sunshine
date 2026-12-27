# Sunshine control panel

This Game Mode panel extends Decky Sunshine in its existing **Decky Sunshine**
slot. It uses the existing controller, settings directory, Web login, client
pairings and crash watchdog. The UI is in Simplified Chinese.

Build from this directory with Node 22, npm and Python 3.

    npm ci
    npm run build

The archive is `build/Decky Sunshine.zip`. The build pins the upstream
[Decky Sunshine](https://github.com/s0t7x/decky-sunshine) controller and its
BSD license by SHA-256. Set `DECKY_SUNSHINE_SOURCE` to an existing checkout for
an offline build. The panel and SVD code use the repository's MIT license.

## Install and restore

Install the store version of Decky Sunshine and the current SVD stack first.
Copy `install.sh` and `build/Decky Sunshine.zip` to the SteamOS host and run
this command from the folder containing both files between streams.

    sudo bash install.sh "Decky Sunshine.zip"

The script uses GNU `mv --exchange` to replace the existing plugin directory.
It also updates the connect hook used by the running Flatpak and the copy
used by `svd repair`. It restarts Decky Loader and checks the plugin startup
message from that systemd invocation. A failed startup restores the previous
plugin and both hooks. The installer prints the backup location under
`/home/deck/homebrew/backups/`. To roll back, pass that path to the installer.

    sudo bash install.sh --restore /home/deck/homebrew/backups/sunshine-panel-YYYYMMDD-HHMMSS.XXXXXXXX

Use the installer for upgrades as well. Installing the store plugin again
replaces the custom panel. Decky settings, Sunshine application entries and
Moonlight pairings live outside the plugin slot.

## Controls

Open **Quick Access → Decky → Decky Sunshine** in Game Mode.

| Section | Controls |
|---|---|
| 显示与虚拟屏 | Virtual display timing, HDR advertisement, EDID validation, connector selection, Gamescope composition, output and monitor status |
| 画质与网络 | Capture, adapter, encoder, HEVC, AV1, VAAPI, software presets, bitrate limits, FEC, packet size, timeout and host name |
| 音频与输入 | Audio devices, controllers, touch, mouse, keyboard and repeat settings |
| 配对与应用 | Approve a PIN, enable or remove a client, manage desktop shortcuts and opt out of global preparation commands |
| 诊断与日志 | Health checks, live network and GPU counters, event filters, JSON export, 4K encoder tests, display recovery, SVD repair and settings rollback |
| 服务与维护 | Start, stop, restart, Flatpak updates, logging, Web UI language, QR code and saved Web login |

The virtual output switch and display preferences apply when Moonlight next
launches an application. Quit the running app to release an existing display.
The preference file is `svd-stream.conf` beside `vd-connect.sh` in the root
Flatpak configuration. With no preferences, the hook uses the client mode.
To keep two Moonlight entries, enable the virtual display globally and create
a desktop entry with **使用全局启动钩子** off. This entry skips all global
preparation commands. Use Sunshine's Web UI for command editing.

Sunshine settings apply on service start. Saving them keeps a backup of the
previous configuration in `sunshine.conf.before-panel`. The restore action
only restores keys managed by the panel. Display selection and maintenance
require an idle service.

Diagnostics use local DRM, Gamescope, systemd and Sunshine state. The home
card shows the current display timing and Sunshine's target encoder bitrate.
The performance tab samples the entire network interface and GPU sensors
every two seconds while open. GPU power covers the graphics card. Monitor
power state depends on DDC/CI support. Check actual video size, presentation
rate and dropped frames on the receiving Moonlight client.

Exported reports are written on request under the Decky plugin log directory.
They include filtered events, display state and service health. The hardware
test encodes 60 synthetic frames through the host FFmpeg and VAAPI driver.
It can be run between streams. This integration targets the system Sunshine
Flatpak launched as root by Decky on the default Sunshine ports and the
SteamOS `deck` session.
