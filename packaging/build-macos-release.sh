#!/bin/bash
# packaging/build-macos-release.sh VERSION: the macOS release, run ON a Mac (Apple Silicon or Intel), in packaging/out/VERSION-macos/:
#   Open City Builder.app (the launcher as the app's executable, the game next to it in Contents/MacOS, the Homebrew libraries
#   in Contents/Frameworks, ad-hoc signed) and open-city-builder-VERSION-macos-ARCH.dmg.
# Needs: Xcode command line tools (xcode-select --install), Homebrew, and
#   brew install pkg-config sdl3 libepoxy freetype libpng jpeg-turbo mpg123 ffmpeg dylibbundler
#   brew install --cask dotnet-sdk
# Notarization needs a paid Apple developer account and is not done here: the first start of an unnotarized app is Control-click
# > Open.
# Verified 2026-12-13 on an M4 (macOS 26.2, SDL 3.4.22): builds with WERROR=1, bundles, boots the intro, region and city.
# Known limits: Homebrew builds its libraries for the macOS it runs on (minos 26.0 here, `otool -l ... | grep minos`), so the app
# needs that macOS or newer whatever LSMinimumSystemVersion says; Homebrew's FFmpeg also pulls in encoders the game never uses
# (x264, x265, SVT-AV1, libvpx, OpenSSL), most of the ~70 MB disk image.
set -euo pipefail
V=${1:?usage: packaging/build-macos-release.sh VERSION}
[ "$(uname -s)" = Darwin ] || { echo "run this on a Mac"; exit 1; }
R="$(cd "$(dirname "$0")/.." && pwd)"; OUT="$R/packaging/out/$V-macos"
ARCH=$(uname -m); RID=$([ "$ARCH" = arm64 ] && echo osx-arm64 || echo osx-x64)
APP="$OUT/Open City Builder.app"; C="$APP/Contents"
for tool in pkg-config dylibbundler dotnet xxd; do command -v $tool >/dev/null || { echo "missing: $tool (see the header)"; exit 1; }; done
rm -rf "$OUT"; mkdir -p "$C/MacOS" "$C/Resources" "$C/Frameworks"

echo "== game"
( cd "$R/native" && WERROR=1 bash scripts/build_linux_game.sh )
cp "$R/native/build/sc4_game_linux" "$C/MacOS/sc4_game"
dsymutil "$C/MacOS/sc4_game" -o "$OUT/sc4_game-$V.dSYM" 2>/dev/null || true
strip -S "$C/MacOS/sc4_game"
# the Homebrew libraries into the bundle, their load paths rewritten to it
dylibbundler -od -b -x "$C/MacOS/sc4_game" -d "$C/Frameworks" -p @executable_path/../Frameworks > /dev/null
# dylibbundler reports a path it could not rewrite and still exits 0: nothing in the bundle may load from Homebrew
LEFT=$(for f in "$C/MacOS/sc4_game" "$C/Frameworks/"*.dylib; do otool -L "$f" | tail -n +2; done | grep -E "/opt/homebrew|/usr/local" || true)
[ -z "$LEFT" ] || { echo "libraries still loaded from Homebrew:"; echo "$LEFT" | sort -u; exit 1; }

echo "== launcher"
( cd "$R/launcher" && dotnet publish -c Release -r $RID --self-contained -v q -p:PublishSingleFile=true -p:VersionPrefix="$V" \
    -p:DebugType=none -o "$OUT/launcher" )
cp "$OUT/launcher/open-city-builder" "$OUT/launcher/"*.dylib "$C/MacOS/"
rm -rf "$OUT/launcher"

echo "== icon and Info.plist"
I="$OUT/icon.iconset"; mkdir -p "$I"
for s in 16 32 64 128 256; do sips -z $s $s "$R/art/logo-256.png" --out "$I/icon_${s}x${s}.png" > /dev/null; done
for s in 16 32 64 128; do cp "$I/icon_$((s * 2))x$((s * 2)).png" "$I/icon_${s}x${s}@2x.png"; done
iconutil -c icns "$I" -o "$C/Resources/OpenCityBuilder.icns"; rm -rf "$I"
cat > "$C/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Open City Builder</string>
  <key>CFBundleDisplayName</key><string>Open City Builder</string>
  <key>CFBundleIdentifier</key><string>io.github.codingncaffeine.OpenCityBuilder</string>
  <key>CFBundleExecutable</key><string>open-city-builder</string>
  <key>CFBundleIconFile</key><string>OpenCityBuilder</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$V</string>
  <key>CFBundleVersion</key><string>$V</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSApplicationCategoryType</key><string>public.app-category.simulation-games</string>
</dict></plist>
PLIST
cp "$R/LICENSE" "$C/Resources/LICENSE.txt"

echo "== sign and disk image"
codesign --force --deep -s - "$APP"
codesign --verify --deep --strict "$APP"
hdiutil create -quiet -volname "Open City Builder" -srcfolder "$APP" -ov -format UDZO "$OUT/open-city-builder-$V-macos-$ARCH.dmg"
( cd "$OUT" && shasum -a 256 *.dmg > SHA256SUMS )
ls -la "$OUT"
