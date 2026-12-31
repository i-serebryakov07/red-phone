#!/bin/bash
# Build the two RedPhone audio drivers from BlackHole (GPL-3.0). Do not commit the source or the result.
# Usage: build-drivers.sh <output folder>
set -euo pipefail

COMMIT=fd80bb03a7e64de91f95698acff67168d28ab195  # v0.7.3
OUT=$(mkdir -p "$1" && cd "$1" && pwd)
export DEVELOPER_DIR=${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}

if [ ! -d "$OUT/source" ]; then
  git clone -q --depth 1 --branch v0.7.3 https://github.com/ExistentialAudio/BlackHole "$OUT/source"
fi
[ "$(git -C "$OUT/source" rev-parse HEAD)" = "$COMMIT" ] || { echo "The BlackHole source is not the pinned commit." >&2; exit 1; }

# build <name> <visible input> <visible output> <factory UUID>
# The hidden second device has the opposite direction. The Bridge uses it.
build() {
  local name=$1 input=$2 output=$3 factory=$4
  local bundle="com.redphone.audio.$name" work="$OUT/work-$name"
  rm -rf "$work" "$OUT/RedPhone$name.driver"
  cp -R "$OUT/source" "$work"
  # Each driver needs its own factory. Otherwise, Core Audio can load the same code two times.
  sed -i '' "s/e395c745-4eea-4d94-bb92-46224221047c/$factory/g" "$work/BlackHole/BlackHole.plist"
  (cd "$work" && xcodebuild -quiet -project BlackHole.xcodeproj -target BlackHole -configuration Release \
    CONFIGURATION_BUILD_DIR="$work/out" PRODUCT_BUNDLE_IDENTIFIER="$bundle" \
    CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual DEVELOPMENT_TEAM= \
    GCC_PREPROCESSOR_DEFINITIONS="\$GCC_PREPROCESSOR_DEFINITIONS
      kHas_Driver_Name_Format=false kNumber_Of_Channels=1
      kDriver_Name=\\\"RedPhone$name\\\" kPlugIn_BundleID=\\\"$bundle\\\" kManufacturer_Name=\\\"RedPhone\\\"
      kDevice_Name=\\\"RedPhone\\ $name\\\" kDevice2_Name=\\\"RedPhone\\ $name\\ Bridge\\\"
      kDevice_IsHidden=false kDevice2_IsHidden=true
      kDevice_HasInput=$input kDevice_HasOutput=$output kDevice2_HasInput=$output kDevice2_HasOutput=$input
      kCanBeDefaultDevice=true kCanBeDefaultSystemDevice=false")
  mv "$work/out/BlackHole.driver" "$OUT/RedPhone$name.driver"
  codesign --force --deep --sign - "$OUT/RedPhone$name.driver"
  rm -rf "$work"
}

build Microphone true false 7b0c5a52-6a0e-4f0e-9d43-3f6f5d0b9a11
build Speaker false true 7b0c5a52-6a0e-4f0e-9d43-3f6f5d0b9a12
