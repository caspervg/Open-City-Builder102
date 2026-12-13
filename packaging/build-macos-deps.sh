#!/bin/bash
# packaging/build-macos-deps.sh: the game's libraries for the macOS release, built from pinned sources as static libraries for both
# Apple Silicon (arm64) and Intel (x86_64), for macOS $OCB_MACOS_MIN and newer, into packaging/out/macos-deps/<arch>. Run on a Mac;
# build-macos-release.sh runs it. The same libraries and versions as the Windows image (build-windows.Containerfile): SDL3, the
# movie-only FFmpeg, zlib, libpng, FreeType, libjpeg-turbo, mpg123 and libepoxy. Homebrew's libraries are built for the macOS they
# run on, so a bundle of them would not start on an older one.
# Needs: Xcode command line tools, and brew install cmake ninja meson nasm pkg-config expat
# A library already built (its stamp file present) is skipped; delete packaging/out/macos-deps to rebuild everything.
set -euo pipefail
SDL3_TAG=release-3.4.22
FFMPEG_TAG=n8.1.4
ZLIB_TAG=v1.3.2
PNG_TAG=v1.6.59
FREETYPE_TAG=VER-2-15-0
JPEG_TAG=3.2.1
MPG123_VERSION=1.34.1
EPOXY_TAG=1.5.10
MIN=${OCB_MACOS_MIN:-13.0}
R="$(cd "$(dirname "$0")/.." && pwd)"; D="$R/packaging/out/macos-deps"
[ "$(uname -s)" = Darwin ] || { echo "run this on a Mac"; exit 1; }
mkdir -p "$D"
# autoconf refuses a source or install path with spaces (the project's folder may have them): the builds go through a temporary
# link to the same folder
LINK="$(mktemp -d)"; trap 'rm -rf "$LINK"' EXIT
ln -s "$D" "$LINK/d"; D="$LINK/d"; SRC="$D/src"
for tool in cmake ninja meson nasm pkg-config git curl brew; do command -v $tool >/dev/null || { echo "missing: $tool (see the header)"; exit 1; }; done
mkdir -p "$SRC"
JOBS=$(sysctl -n hw.ncpu)

fetch() {   # fetch NAME URL TAG: a shallow clone of the tag, kept in src/ between runs
  [ -d "$SRC/$1" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch "$3" "$2" "$SRC/$1"
}
fetch zlib https://github.com/madler/zlib.git $ZLIB_TAG
fetch png https://github.com/pnggroup/libpng.git $PNG_TAG
fetch freetype https://gitlab.freedesktop.org/freetype/freetype.git $FREETYPE_TAG
fetch jpeg https://github.com/libjpeg-turbo/libjpeg-turbo.git $JPEG_TAG
fetch epoxy https://github.com/anholt/libepoxy.git $EPOXY_TAG
fetch SDL https://github.com/libsdl-org/SDL.git $SDL3_TAG
fetch ffmpeg https://github.com/FFmpeg/FFmpeg.git $FFMPEG_TAG
if [ ! -d "$SRC/mpg123-$MPG123_VERSION" ]; then
  curl -fsSL "https://www.mpg123.de/download/mpg123-$MPG123_VERSION.tar.bz2" | tar -C "$SRC" -xjf -
fi

for A in arm64 x86_64; do
  P="$D/$A"; B="$D/build-$A"; mkdir -p "$P" "$B"
  echo "== $A (macOS $MIN)"
  HOST=$([ $A = arm64 ] && echo aarch64-apple-darwin || echo x86_64-apple-darwin)
  export CFLAGS="-arch $A -mmacosx-version-min=$MIN -O2" CXXFLAGS="-arch $A -mmacosx-version-min=$MIN -O2"
  export LDFLAGS="-arch $A -mmacosx-version-min=$MIN"
  export PKG_CONFIG_LIBDIR="$P/lib/pkgconfig" PKG_CONFIG_PATH=""   # only this prefix: nothing from Homebrew
  CM=(-G Ninja -DCMAKE_MAKE_PROGRAM="$(command -v ninja)" -DCMAKE_C_COMPILER=/usr/bin/clang -DCMAKE_CXX_COMPILER=/usr/bin/clang++
      -DCMAKE_ASM_NASM_COMPILER="$(command -v nasm)" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$P" -DCMAKE_PREFIX_PATH="$P" -DCMAKE_FIND_ROOT_PATH="$P"
      -DCMAKE_FIND_USE_SYSTEM_ENVIRONMENT_PATH=OFF -DCMAKE_IGNORE_PREFIX_PATH="/opt/homebrew;/usr/local"
      -DCMAKE_OSX_ARCHITECTURES=$A -DCMAKE_OSX_DEPLOYMENT_TARGET=$MIN -DBUILD_SHARED_LIBS=OFF -DCMAKE_SYSTEM_PROCESSOR=$A)
  cmake_lib() {   # cmake_lib NAME [cmake options...]
    local n=$1; shift
    [ -f "$P/.done-$n" ] && return 0
    echo "-- $n"; rm -rf "$B/$n"
    cmake -S "$SRC/$n" -B "$B/$n" "${CM[@]}" "$@" > "$B/$n.log" 2>&1 \
      && cmake --build "$B/$n" -j $JOBS >> "$B/$n.log" 2>&1 && cmake --install "$B/$n" >> "$B/$n.log" 2>&1 \
      || { tail -30 "$B/$n.log"; exit 1; }
    touch "$P/.done-$n"
  }
  cmake_lib zlib -DZLIB_BUILD_EXAMPLES=OFF -DZLIB_BUILD_SHARED=OFF -DZLIB_BUILD_TESTING=OFF
  [ -f "$P/lib/libz.a" ] || cp "$P/lib/libzs.a" "$P/lib/libz.a"
  cmake_lib png -DPNG_SHARED=OFF -DPNG_TESTS=OFF -DPNG_TOOLS=OFF -DPNG_FRAMEWORK=OFF -DZLIB_ROOT="$P"
  cmake_lib freetype -DFT_DISABLE_HARFBUZZ=ON -DFT_DISABLE_BROTLI=ON -DFT_DISABLE_BZIP2=ON -DFT_DISABLE_HVF=ON -DFT_REQUIRE_PNG=ON -DFT_REQUIRE_ZLIB=ON -DZLIB_ROOT="$P"
  cmake_lib jpeg -DENABLE_SHARED=OFF -DWITH_TURBOJPEG=OFF
  cmake_lib SDL -DSDL_SHARED=OFF -DSDL_STATIC=ON -DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF -DSDL_INSTALL_TESTS=OFF
  if [ ! -f "$P/.done-mpg123" ]; then
    echo "-- mpg123"; rm -rf "$B/mpg123"; mkdir -p "$B/mpg123"
    ( cd "$B/mpg123" && "$SRC/mpg123-$MPG123_VERSION/configure" --host=$HOST --prefix="$P" --disable-shared --enable-static \
        --disable-components --enable-libmpg123 && make -j $JOBS && make install ) > "$B/mpg123.log" 2>&1 || { tail -30 "$B/mpg123.log"; exit 1; }
    touch "$P/.done-mpg123"
  fi
  if [ ! -f "$P/.done-epoxy" ]; then
    echo "-- epoxy"; rm -rf "$B/epoxy"
    # its generator parses XML in meson's Python; a Homebrew Python can be built against a newer libexpat than the system's, and
    # Homebrew's expat (keg-only, never linked into the game) stands in for the run
    # (macOS drops DYLD_LIBRARY_PATH at every /bin/sh, so a python3 first on PATH puts it back before starting the real one)
    EXPAT_LIB="$(brew --prefix expat 2>/dev/null)/lib"; PYW="$B/pywrap"; mkdir -p "$PYW"
    printf '#!%s\nimport os, sys\nos.environ["DYLD_LIBRARY_PATH"] = "%s"\nos.execv(sys.executable, [sys.executable] + sys.argv[1:])\n' \
      "$(command -v python3)" "$EXPAT_LIB" > "$PYW/python3"; chmod +x "$PYW/python3"
    printf "[binaries]\nc = 'clang'\nar = 'ar'\nstrip = 'strip'\npkg-config = 'pkg-config'\n[built-in options]\nc_args = ['-arch', '%s', '-mmacosx-version-min=%s']\nc_link_args = ['-arch', '%s', '-mmacosx-version-min=%s']\n[host_machine]\nsystem = 'darwin'\ncpu_family = '%s'\ncpu = '%s'\nendian = 'little'\n" \
      $A $MIN $A $MIN $([ $A = arm64 ] && echo aarch64 || echo x86_64) $A > "$B/epoxy.cross"
    ( export PATH="$PYW:$PATH"; meson setup "$B/epoxy" "$SRC/epoxy" --cross-file "$B/epoxy.cross" --prefix="$P" --libdir=lib --default-library=static --buildtype=release \
        -Dtests=false -Degl=no -Dglx=no -Dx11=false && ninja -C "$B/epoxy" install ) > "$B/epoxy.log" 2>&1 || { tail -30 "$B/epoxy.log"; exit 1; }
    touch "$P/.done-epoxy"
  fi
  if [ ! -f "$P/.done-ffmpeg" ]; then
    echo "-- ffmpeg"; rm -rf "$B/ffmpeg"; mkdir -p "$B/ffmpeg"
    ( cd "$B/ffmpeg" && "$SRC/ffmpeg/configure" --prefix="$P" --cc=clang --enable-cross-compile --target-os=darwin \
        --arch=$([ $A = arm64 ] && echo aarch64 || echo x86_64) --extra-cflags="$CFLAGS" --extra-ldflags="$LDFLAGS" \
        --disable-everything --disable-autodetect --disable-programs --disable-doc --disable-network --disable-shared --enable-static \
        --disable-avdevice --disable-avfilter --enable-demuxer=ea --enable-decoder=eamad,adpcm_ea_r1 --enable-swscale --enable-swresample \
        && make -j $JOBS && make install ) > "$B/ffmpeg.log" 2>&1 || { tail -30 "$B/ffmpeg.log"; exit 1; }
    touch "$P/.done-ffmpeg"
  fi
  rm -f "$P"/lib/*.dylib   # static only: the game links nothing from here at run time
  # the .pc files name their prefix relative to themselves (they were written with the temporary link, and the project's path can
  # have spaces): the game build reads them through a link of its own
  REAL="$R/packaging/out/macos-deps/$A"
  for pc in "$P"/lib/pkgconfig/*.pc; do
    [ -L "$pc" ] && continue   # libpng.pc is a link to libpng16.pc
    sed -i '' -E "s#/(private/)?var/folders/[^ ]*/d/$A#\${pcfiledir}/../..#g; s#$REAL#\${pcfiledir}/../..#g" "$pc"
  done
done
echo "libraries in $R/packaging/out/macos-deps/{arm64,x86_64}"
