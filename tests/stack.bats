#!/usr/bin/env bats

setup() {
  export SVD_ROOT="$BATS_TEST_TMPDIR/svd"
  export CALLS="$BATS_TEST_TMPDIR/calls"
  mkdir "$SVD_ROOT"
  export PATH="$BATS_TEST_TMPDIR:$PATH"
  cat > "$BATS_TEST_TMPDIR/flatpak" <<'EOF'
#!/bin/sh
echo "$*" >> "$CALLS"
if [ "$1" = info ]; then exit "${MISSING:-0}"; fi
EOF
  chmod +x "$BATS_TEST_TMPDIR/flatpak"
}

@test "an existing system Sunshine is only queried, even on repeated setup" {
  run bash -c 'source "$1/lib/common.sh"; source "$1/lib/stack.sh"; ensure_sunshine; ensure_sunshine' _ "$BATS_TEST_DIRNAME/.."
  [ "$status" -eq 0 ]
  [ "$(wc -l < "$CALLS")" -eq 2 ]
  [ "$(grep -cx 'info --system dev.lizardbyte.app.Sunshine' "$CALLS")" -eq 2 ]
}

@test "a new system install uses the default Flathub version" {
  export MISSING=1
  run bash -c 'source "$1/lib/common.sh"; source "$1/lib/stack.sh"; ensure_sunshine' _ "$BATS_TEST_DIRNAME/.."
  [ "$status" -eq 0 ]
  grep -qx 'install --system -y flathub dev.lizardbyte.app.Sunshine' "$CALLS"
  [ "$(wc -l < "$CALLS")" -eq 3 ]
}

@test "dry-run repair keeps Sunshine and the filesystem intact" {
  run "$BATS_TEST_DIRNAME/../svd" repair --dry-run
  [ "$status" -eq 0 ]
  [[ "$output" == *"svd_display.py"* ]]
  [[ "$output" != *"flatpak update"* ]]
  [[ "$output" != *"flatpak mask"* ]]
  [ "$(wc -l < "$CALLS")" -eq 1 ]
  [ ! -e "$SVD_ROOT/svd.log" ]
}
