#!/bin/bash
# Install the two RedPhone audio drivers. Usage: sudo install-drivers.sh <folder of build-drivers.sh>
# It restarts Core Audio, so all sound on the Mac stops for a moment.
set -euo pipefail

TARGET=/Library/Audio/Plug-Ins/HAL
for name in Microphone Speaker; do
  [ -d "$1/RedPhone$name.driver" ] || { echo "RedPhone$name.driver is not in $1." >&2; exit 1; }
done
for name in Microphone Speaker; do
  rm -rf "$TARGET/RedPhone$name.driver"
  cp -R "$1/RedPhone$name.driver" "$TARGET/"
  chown -R root:wheel "$TARGET/RedPhone$name.driver"
done
killall coreaudiod
