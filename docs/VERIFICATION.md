# On-Device Verification (per release)

Use a host with Decky Loader, Decky Sunshine and sudo access for `deck`.
Keep a local terminal or SSH session available for recovery.

## A. Fresh install
1. In Desktop Mode run `sudo ./svd probe` from the checkout. Record the
   physical output and the candidate ports. Record
   `flatpak info --system --show-commit dev.lizardbyte.app.Sunshine` and
   `flatpak mask --system` before setup.
2. Run `./svd install --dry-run`, then `bash install-virtual-display-stack.sh`.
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

3. Look for `3840x2160@60 Hz, active` on the `display` line of `svd status`.
   Compare the connector ID on that line with the **post-switch**
   `Found connector ID` in `sudo journalctl -b _COMM=sunshine`. Check
   Moonlight's incoming video size and frame rate. A correct modeset plus a
   black picture requires checking the KMS framebuffer and encoder logs.
4. Quit the application from Moonlight. Verify the physical output returns,
   `svd status` shows `idle` under sudo and `/run/svd/display.json` disappears.
   Repeat the connection, then test
   HDR with a compatible client and check Sunshine's color and encoder logs.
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
