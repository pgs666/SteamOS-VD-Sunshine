#!/usr/bin/env bats

setup() { SVD="$BATS_TEST_DIRNAME/../svd"; }

@test "no command prints usage and exits non-zero" {
  run "$SVD"
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage:"* ]] || false
}

@test "unknown command errors" {
  run "$SVD" frobnicate
  [ "$status" -ne 0 ]
  [[ "$output" == *"Unknown command"* ]] || false
}

@test "help lists all commands" {
  run "$SVD" help
  [ "$status" -eq 0 ]
  for c in install repair status probe check-prereqs disable enable heal heal-check uninstall; do
    [[ "$output" == *"$c"* ]] || false
  done
}

@test "--dry-run is parsed and exposed" {
  run "$SVD" status --dry-run
  [ "$status" -eq 0 ]
  [[ "$output" == *"dry-run"* ]] || false
}

@test "status distinguishes the two Gamescope Xwayland modes" {
  cat > "$BATS_TEST_TMPDIR/xrandr" <<'EOF'
#!/bin/sh
case "$*" in
  "--display :0 --current") echo "gamescope connected 1920x1080+0+0" ;;
  "--display :1 --current") echo "gamescope connected 3840x2160+0+0" ;;
  *) exit 1 ;;
esac
EOF
  chmod +x "$BATS_TEST_TMPDIR/xrandr"
  PATH="$BATS_TEST_TMPDIR:$PATH" run "$SVD" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Xwayland :0  1920x1080"* ]]
  [[ "$output" == *"Xwayland :1  3840x2160"* ]]
}

@test "status skips desktop outputs and unavailable X servers" {
  cat > "$BATS_TEST_TMPDIR/xrandr" <<'EOF'
#!/bin/sh
[ "$2" = :0 ] || exit 1
echo "DP-3 connected 2560x1440+0+0"
EOF
  chmod +x "$BATS_TEST_TMPDIR/xrandr"
  PATH="$BATS_TEST_TMPDIR:$PATH" run "$SVD" status
  [ "$status" -eq 0 ]
  [[ "$output" != *"Xwayland"* ]]
}

@test "repair refuses while svd is disabled" {
  export SVD_ROOT="$BATS_TEST_TMPDIR/svd"; mkdir -p "$SVD_ROOT"; touch "$SVD_ROOT/disabled"
  run "$SVD" repair
  [ "$status" -ne 0 ]
  [[ "$output" == *"svd enable"* ]] || false
}
