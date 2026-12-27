# On-Device Verification (per release)

Use a host with Decky Loader, Decky Sunshine and sudo access for `deck`.
Keep a local terminal or SSH session available for recovery.

## Arc B580 results (2026-12-27)

SteamOS 3.10.3, Linux 7.3.9, Intel `xe`, Gamescope 3.17.2 and Decky Sunshine
2026.914.233613. The system Flatpak commit and mask list matched before and
after installation.

- A remote Moonlight launch requested 3840×2160 at 60 Hz in HDR. The virtual
  HDMI output became ready in 0.51 s. Sunshine mapped its KMS capture to
  the virtual connector and selected 10-bit HEVC VAAPI with BT.2020 and PQ.
  The 23-minute connection logged zero DRM framebuffer errors.
- Steam initially used a 1920×1080 interface on a 3840×2160 scanout. Selecting
  4K60 in Display settings and **Native** for maximum game resolution produced
  a 3840×2160 Steam UI and a 3840×2160 foreground game window.
- The physical DisplayPort connector reported disabled and DPMS off. The
  monitor replied to DDC/CI power queries with `0x01` (on) before and after
  the stream. It stopped responding during the stream. Confirm standby with
  the monitor indicator and energy use with a power meter.
- Disconnecting the client kept the desktop available for resume. Stopping
  the idle Sunshine process ran the undo command and restored the physical
  2560×1440 at 59.95 Hz output. Decky restarted Sunshine.
- A 4K120 request failed the pixel clock check with the
  physical screen still active.

Two more launches used an isolated instance of the installed Sunshine Flatpak
with the same display hooks and a Moonlight client on host loopback. Each
run started on the physical display, switched to 4K60 and ended with
Moonlight **Quit**. The saved 4K mode applied on both launches.

| Requested mode | Decoded HEVC video | Received frames in ~9 s | Mean arrival rate | Undo to physical output |
|---|---|---:|---:|---:|
| SDR | 3840×2160 Main, 8-bit, BT.709 | 539 | 60.18 fps | 0.66 s |
| HDR | 3840×2160 Main 10, 10-bit, BT.2020 / PQ | 538 | 60.09 fps | 0.65 s |

The arrival rate uses the first and last Moonlight receive timestamps.
FFmpeg decoded both streams via VAAPI. Every sixth frame was sampled for
luminance and frame differences, yielding 90 samples per run. Both showed
visible content and changes. Check network performance and presentation
timing on the remote client itself.

A 65-second HDR run received 3,893 frames at 59.88 fps. About ten seconds
after the switch, Gamescope saw a KMS change event. Sunshine reopened the
same HDMI connector and HEVC Main 10 encoder. The session continued with
zero DRM framebuffer warnings. On two returns from longer sessions the
kernel logged non-fatal PCIe `UnsupReq` events on the bridge to the GPU's
audio function. The physical screen came back both times. The kernel logged
no `xe` GPU timeout during streaming.

## Decky control panel (2026-12-27)

The Game Mode panel `2026.12.27-panel.1` replaced the existing Decky Sunshine
slot on Decky Loader `v4.0.1-pre1`. The original plugin and both SVD hooks
were backed up. A failed first load exercised automatic rollback. The loader's
embedded Python lacks `xml.etree`, so the panel reads only the two fixed
server status fields. The final package loaded with its frontend handshake
and all required Steam controls present.

- The installed files matched all 13 archive entries. The loader served the
  same JavaScript bundle as the build. Sunshine, Steam and Gamescope kept
  their process IDs. The final upgrade preserved the checksums of the
  Sunshine configuration, application list, pairing state and Decky settings.
- The running 4K60 session showed HEVC VAAPI, 10-bit HDR, KMS capture on
  the active HDMI connector, both Gamescope Xwayland displays at 3840×2160
  and physical DisplayPort DPMS off. The panel reported the existing
  out-of-range FEC setting. It enumerated 42 settings and five audio sinks.
- The installed backend read the live app list, client list, pairing queue,
  Web login status and physical LAN address with a tunnel active. Network
  byte counters, GPU temperatures, clocks, fan speed and energy counters
  were available. A JSON export was checked for permissions and filtering.
- All 17 fixed presets passed EDID checks in SDR and HDR on both HDMI and DP.
  The validator rejected 4K120. An isolated copy of the configuration and a
  separate FIFO exercised the installed panel writer, actual Flatpak shell,
  connect hook and host watcher. The display command was recorded so these
  tests could run during the live stream. The cases covered physical
  bypass, forced 4K60 HDR, undo after a preference change and following a
  1080p90 SDR client. Saving and restoring settings used a separate test file.
- A local 1280×800 browser harness exercised the packaged JavaScript with
  simulated Decky controls across all six sections. Real gamepad navigation,
  client revocation, service stops and hardware load tests require a separate
  interactive or idle session.

## A. Fresh install
1. In Desktop Mode run `sudo ./svd probe` from the checkout. Record the
   physical output and the candidate ports. Record
   `flatpak info --system --show-commit dev.lizardbyte.app.Sunshine` and
   `flatpak mask --system` before setup.
2. Quit any running app in Moonlight. Run `./svd install --dry-run`, then
   `bash install-virtual-display-stack.sh`.
3. Run `sudo ~/.local/bin/svd status`. Expect active services and a FIFO.
4. Check for a single preparation pair with
   `sudo grep global_prep_cmd /root/.var/app/dev.lizardbyte.app.Sunshine/config/sunshine/sunshine.conf`.
   Compare the Sunshine commit and mask list with step 1.

## B. Streaming connect
1. Start or restart Sunshine through Decky in Game Mode with the monitor on.
   Select automatic KMS output. Pair Moonlight if needed.
2. Request 3840×2160 at 60 Hz in SDR. Check the switch and the active mode
   using the commands below. The monitor should enter standby.

       sudo ~/.local/bin/svd status
       sudo journalctl -b -u sunshineVD -u vd-watcher -n 60

3. Check the scanout and application modes separately. For example,

       display      card0-HDMI-A-1 (ID 690), 3840x2160@60 Hz, active
       Xwayland :0  3840x2160
       Xwayland :1  3840x2160

   Compare the ID for your host with the **post-switch** `Found connector ID`
   in `sudo journalctl -b _COMM=sunshine`. Check Moonlight's incoming video
   size and frame rate. Look for repeated `Couldn't get drm fb` warnings if
   the video stays black.

   In Game Mode, if the Steam UI (`:0`) settles at 1080p, open **Settings →
   Display**, disable **Automatically Set Resolution** and choose 3840×2160
   at 60 Hz for the virtual monitor. Check the saved mode in
   `~/.config/gamescope/modes.cfg`. Set **Maximum Game Resolution** to
   **Native**. Start a game, then check its own settings. An idle game
   Xwayland server (`:1`) can still show the last game's mode.
4. Quit the application from Moonlight. Verify the physical output returns,
   `svd status` shows `idle` under sudo and `/run/svd/display.json` disappears.
   Repeat the connection to confirm that the virtual monitor's 4K mode was
   saved. Test HDR with a compatible client and check Sunshine's color and
   encoder logs.
5. To return to physical streaming after an unsuccessful test, run
   `sudo ~/.local/bin/svd disable`. Inspect the service log if restoration
   needs another attempt. Run `sudo ~/.local/bin/svd enable` to try again.

## C. Idempotency
1. Run `sudo ~/.local/bin/svd repair` between streams. Recheck the Sunshine
   commit, Flatpak masks, preparation pair and service status.

## D. Auto-heal update survival

On boot, the root system unit `/etc/systemd/system/svd-heal.service` runs
`svd heal`. `heal` compares the recorded BUILD_ID
(`~/.local/share/svd/last-build.stamp`) with the current one; if it changed
(or there is no stamp yet) it runs a full repair as root and writes the new
stamp. No sudo is involved: a real SteamOS update (20260922.1 -> 20260925.101)
reset `/etc/sudoers.d` but kept `/etc/systemd/system`. The user unit
`svd-heal.service` (in /home) only runs `svd heal-check`, which logs a warning
to run `sudo svd repair` if the root unit has gone missing.

1. After install: `systemctl is-enabled svd-heal` -> enabled;
   `sudo ~/.local/bin/svd status` lists `svd-heal enabled`.
2. Simulate an update: `echo 00000000.0 > ~/.local/share/svd/last-build.stamp`,
   then `sudo systemctl start svd-heal` (or reboot). `journalctl -u svd-heal -b`
   shows "SteamOS build changed" and the repair; the stamp holds the current
   BUILD_ID.
3. Healer-missing warning: `sudo mv /etc/systemd/system/svd-heal.service /etc/systemd/system/svd-heal.service.bak`,
   `systemctl --user start svd-heal`, and `journalctl --user -u svd-heal -b`
   shows the "Run: sudo svd repair" warning. Run `sudo ~/.local/bin/svd repair` to restore it.
4. TRUE update test (when a real SteamOS update lands): heal runs with no
   manual action and the stamp matches the new BUILD_ID. Verified 2026-09-27
   on a stable -> beta -> stable round trip (20260922.1 -> 20260925.101 ->
   20260922.1): the channel switch back downgrades, and heal repaired on boot.

## E. Uninstall
1. `sudo ~/.local/bin/svd uninstall` removes the units, healer and daemon.
2. `sudo ~/.local/bin/svd uninstall --purge` also removes the Sunshine Flatpak.
