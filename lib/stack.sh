#!/bin/bash
# lib/stack.sh — install flatpak, daemon, jeepney, systemd units, FIFO. Idempotent.

VD_DIR=/home/deck/sunshine_virt_display
APPCFG=/root/.var/app/dev.lizardbyte.app.Sunshine/config
VD_REF=v2.0.0
SUNSHINE_APP=dev.lizardbyte.app.Sunshine
FIFO=$APPCFG/trigger.fifo

ensure_sunshine() {
  if flatpak info --system "$SUNSHINE_APP" >/dev/null 2>&1; then
    log "  using the installed system Sunshine Flatpak"
    return 0
  fi
  run flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
  run flatpak install --system -y flathub "$SUNSHINE_APP"
}

stack_apply() {
  local here="$1"
  require_root

  log "[1/6] Sunshine flatpak (root/system)"
  ensure_sunshine
  run mkdir -p "$APPCFG"

  log "[2/6] sunshine_virt_display daemon"
  if [ ! -d "$VD_DIR/.git" ]; then
    run sudo -u deck git clone --branch "$VD_REF" --depth 1 https://github.com/frostplexx/sunshine_virt_display "$VD_DIR"
  fi
  if [ "$DRY_RUN" != "1" ] && [ ! -f "$VD_DIR/src/daemon/daemon.py" ]; then
    die "Missing daemon source. Check $VD_DIR before running repair."
  fi

  log "[3/6] Vendor jeepney into $VD_DIR/deps"
  if ! PYTHONPATH="$VD_DIR/deps" python3 -c "import jeepney" 2>/dev/null; then
    if [ "$DRY_RUN" = "1" ]; then
      echo "DRY-RUN would download+extract jeepney wheel into $VD_DIR/deps"
    else
      ( cd "$VD_DIR" || exit 1
        URL=$(curl -sL https://pypi.org/pypi/jeepney/json | python3 -c \
          "import sys,json;print([u['url'] for u in json.load(sys.stdin)['urls'] if u['filename'].endswith('.whl')][0])")
        curl -sLO "$URL"
        python3 -c "import zipfile,glob;zipfile.ZipFile(glob.glob('jeepney-*.whl')[0]).extractall('deps')"
        chown -R deck:deck "$VD_DIR" )
    fi
  fi

  log "[4/6] Deploy payload scripts (vdctl, vd-watcher, vd-daemon, watchdog, composite)"
  run install -m 0755 -o deck -g deck "$here/payload/vdctl.sh" "$VD_DIR/vdctl.sh"
  run install -m 0755 -o deck -g deck "$here/payload/vd-watcher.sh" "$VD_DIR/vd-watcher.sh"
  run install -m 0755 -o deck -g deck "$here/payload/vd-daemon.py" "$VD_DIR/vd-daemon.py"
  run install -m 0644 -o deck -g deck "$here/payload/svd_display.py" "$VD_DIR/svd_display.py"
  run install -m 0755 -o deck -g deck "$here/payload/sunshine-watchdog.sh" "$VD_DIR/sunshine-watchdog.sh"
  run install -m 0755 -o deck -g deck "$here/payload/gamescope-composite.sh" "$VD_DIR/gamescope-composite.sh"

  log "[5/6] systemd units + FIFO"
  [ -p "$FIFO" ] || run mkfifo -m 600 "$FIFO"
  _write_units
  log "[6/6] Enable services"
  run systemctl daemon-reload
  run systemctl enable sunshineVD vd-watcher svd-watchdog
  # restart, not just start: repair must pick up changed units/payload
  run systemctl restart sunshineVD vd-watcher svd-watchdog
  if [ "$DRY_RUN" != "1" ]; then
    for _ in {1..50}; do
      if [ -S /run/svd/sunshineVD.sock ] && systemctl is-active --quiet sunshineVD; then
        return 0
      fi
      sleep 0.2
    done
    die "Virtual display daemon failed to start. See journalctl -u sunshineVD -b."
  fi
}

_write_units() {
  if [ "$DRY_RUN" = "1" ]; then echo "DRY-RUN would write sunshineVD.service + vd-watcher.service + svd-watchdog.service"; return; fi
  cat > /etc/systemd/system/sunshineVD.service <<EOF
[Unit]
Description=Sunshine Virtual Display Daemon
After=display-manager.service dbus.service
Requires=dbus.service

[Service]
Type=simple
User=root
Group=root
RuntimeDirectory=svd
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
EnvironmentFile=-/etc/svd.conf
Environment=PYTHONPATH=$VD_DIR/deps
Environment=PYTHONUNBUFFERED=1
# vd-daemon.py runs upstream's daemon with its DRM-master theft neutralised
# (gamescope aborts when its master is stolen); see payload/vd-daemon.py.
ExecStart=/usr/bin/python3 $VD_DIR/vd-daemon.py
ExecStopPost=/usr/bin/python3 $VD_DIR/svd_display.py --restore
ExecStopPost=-$VD_DIR/gamescope-composite.sh off
Restart=always
RestartSec=3
TimeoutStopSec=25

[Install]
WantedBy=multi-user.target
EOF
  cat > /etc/systemd/system/vd-watcher.service <<EOF
[Unit]
Description=Virtual Display Watcher (Sunshine FIFO trigger)
After=sunshineVD.service
Wants=sunshineVD.service

[Service]
Type=simple
ExecStartPre=/bin/sh -c 'test -p $FIFO || mkfifo -m 600 $FIFO'
ExecStart=$VD_DIR/vd-watcher.sh
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
  cat > /etc/systemd/system/svd-watchdog.service <<EOF
[Unit]
Description=Restart Sunshine via Decky when it crashes (svd)
After=plugin_loader.service

[Service]
Type=simple
ExecStart=$VD_DIR/sunshine-watchdog.sh
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
}
