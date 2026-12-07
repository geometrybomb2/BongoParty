#!/bin/sh
set -eu
runtime=$(mktemp -d)
export XDG_RUNTIME_DIR="$runtime" GDK_BACKEND=wayland WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1
export XDG_DATA_HOME="$runtime/data" WLR_HEADLESS_OUTPUTS=1
sway -c /src/linux/test-sway.conf >"$runtime/sway.log" 2>&1 &
compositor=$!
trap 'kill "$compositor" 2>/dev/null || true' EXIT
for i in $(seq 1 50); do
  for s in "$runtime"/wayland-*; do
    if [ -S "$s" ]; then export WAYLAND_DISPLAY="$(basename "$s")"; break 2; fi
  done
  sleep .1
done
if [ -z "${WAYLAND_DISPLAY:-}" ]; then cat "$runtime/sway.log"; exit 1; fi
"${BONGOPARTY_PYTHON:-/usr/bin/python3}" "/src/linux/${1:-test_wayland.py}"
