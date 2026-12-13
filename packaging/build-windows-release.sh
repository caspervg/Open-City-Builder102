#!/bin/bash
# packaging/build-windows-release.sh VERSION: the Windows release in packaging/out/VERSION-windows/:
#   open-city-builder-VERSION-windows-x64.zip, open-city-builder-VERSION-windows-x64-setup.exe (NSIS, per user, no admin
#   prompt, made from the zip's own files), sc4_game-VERSION.exe.debug (symbols), SHA256SUMS.
# The game is cross-built in packaging/build-windows.Containerfile's image (llvm-mingw, the libraries static) as a GUI program;
# the launcher is published for win-x64 in the .NET 10 SDK image; makensis runs in a small Debian image. Needs podman only.
set -euo pipefail
V=${1:?usage: packaging/build-windows-release.sh VERSION}
R="$(cd "$(dirname "$0")/.." && pwd)"; P="$R/packaging"; OUT="$P/out/$V-windows"; CPUS=${CPUS:-24-31}
BID=$(git -C "$R" rev-parse --short=8 HEAD)$(git -C "$R" diff --quiet HEAD -- native 2>/dev/null || echo +changes)   # the game's build stamp
IMAGE=ocb-build-windows:1; SDK=mcr.microsoft.com/dotnet/sdk:10.0; NSIS=localhost/ocb-nsis:debian13
STEM=open-city-builder-$V-windows-x64
rm -rf "$OUT"; mkdir -p "$OUT/payload/Open City Builder"
PAY="$OUT/payload/Open City Builder"

echo "== build image"
taskset -c "$CPUS" nice -n 10 podman build -q -t $IMAGE -f "$P/build-windows.Containerfile" "$P" > /dev/null

echo "== game"
taskset -c "$CPUS" nice -n 10 podman run --rm --network none -e OCB_VERSION="$V" -e OCB_BUILD_ID="$BID" -v "$R:/w" -w /w/native $IMAGE bash -c '
  set -e
  JOBS=8 WERROR=1 bash scripts/build_linux_game.sh windows
  x86_64-w64-mingw32-objcopy --only-keep-debug build/sc4_game.exe build/sc4_game.exe.debug
  x86_64-w64-mingw32-objcopy --strip-debug --add-gnu-debuglink=build/sc4_game.exe.debug build/sc4_game.exe build/sc4_game.stripped.exe'
install -m 755 "$R/native/build/sc4_game.stripped.exe" "$PAY/sc4_game.exe"
cp "$R/native/build/sc4_game.exe.debug" "$OUT/sc4_game-$V.exe.debug"

echo "== launcher"
taskset -c "$CPUS" nice -n 10 podman run --rm -v "$R/launcher:/src:ro" -v "$R/art:/art:ro" -v "$OUT:/out" $SDK bash -c '
  cp -r /src /tmp/launcher && cp -r /art /tmp/art && rm -rf /tmp/launcher/bin /tmp/launcher/obj && cd /tmp/launcher &&
  DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 dotnet publish -c Release -r win-x64 --self-contained -v q -p:PublishSingleFile=true \
    -p:VersionPrefix='"$V"' -p:DebugType=none -p:TreatWarningsAsErrors=true -o /out/launcher > /tmp/publish.log 2>&1 || { tail -20 /tmp/publish.log; exit 1; }'
for f in open-city-builder.exe av_libglesv2.dll libHarfBuzzSharp.dll libSkiaSharp.dll; do cp "$OUT/launcher/$f" "$PAY/"; done
sed 's/$/\r/' "$R/LICENSE" > "$PAY/LICENSE.txt"   # Windows line ends, for Notepad and the installer's page
rm -rf "$OUT/launcher"

echo "== zip"
( cd "$OUT/payload" && rm -f "../$STEM.zip" && TZ=UTC zip -q -X -r "../$STEM.zip" "Open City Builder" )

echo "== installer"
if ! podman image exists $NSIS; then
  printf 'FROM docker.io/library/debian:13\nENV DEBIAN_FRONTEND=noninteractive\nRUN apt-get update && apt-get install -y --no-install-recommends nsis && rm -rf /var/lib/apt/lists/*\n' \
    | podman build -q -t $NSIS - > /dev/null
fi
W="$OUT/nsis"; mkdir -p "$W"; cp "$P/windows/installer.nsi" "$R/art/logo.ico" "$W/"; cp -r "$OUT/payload/Open City Builder" "$W/payload"
taskset -c "$CPUS" nice -n 10 podman run --rm --network none -e SOURCE_DATE_EPOCH="$(git -C "$R" log -1 --format=%ct)" -v "$W:/w" -w /w $NSIS \
  makensis -V2 -WX -DVERSION="$V" -DPAYLOAD=payload -DICON=logo.ico -DOUTFILE="$STEM-setup.exe" installer.nsi
mv "$W/$STEM-setup.exe" "$OUT/"; rm -rf "$W" "$OUT/payload"
( cd "$OUT" && sha256sum *.zip *.exe > SHA256SUMS )
ls -la "$OUT"
