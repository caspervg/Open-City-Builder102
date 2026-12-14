#!/bin/bash
# packaging/test-source-build.sh [GAMEDIR] [DISTRO...]: follows the README's "Building from source" on fresh distro images (podman):
#   - installs the packages the README names for that distro (nothing else from this machine reaches the container)
#   - clones the public repository (REPO, default GitHub; REF, default main) and runs the README's build command
#   - with GAMEDIR (a PC game folder, mounted read-only; never shipped): bin/open-city-builder-dev boots it to the region screen
#     under Xvfb with the software renderer and quits ("live: booted" + "framework: shut down (ok)")
# SRC=DIR: clone this local repository instead (its committed HEAD; mounted read-only), to test a commit before pushing it.
# TESTS=1: also the README's native/scripts/run_tests.sh, the unit tests (TEST_JOBS of them at once, default 4).
# DISTRO: arch debian13 ubuntu2604 fedora ubuntu2404 debian12 (default: all). Prints one PASS / FAIL line per distro, the full logs in
# $OUT (default packaging/out/source-build). CPUS (default 24-31) pins the containers (taskset; rootless podman has no cpuset controller); MEM (default 12g) caps each.
set -uo pipefail
cd "$(dirname "$0")/.."
GAME=""; if [ $# -gt 0 ] && [ -d "$1" ]; then GAME=$(realpath "$1"); shift; fi
DISTROS=${*:-arch debian13 ubuntu2604 fedora ubuntu2404 debian12}
REPO=${REPO:-https://github.com/codingncaffeine/Open-City-Builder.git}; REF=${REF:-main}
SRCMOUNT=(); if [ -n "${SRC:-}" ]; then SRCMOUNT=(-v "$(realpath "$SRC"):/src:ro"); REPO=file:///src; REF=$(git -C "$SRC" rev-parse --abbrev-ref HEAD); fi
CPUS=${CPUS:-24-31}; MEM=${MEM:-12g}; OUT=${OUT:-packaging/out/source-build}
mkdir -p "$OUT"
# The README's package lines, word for word (keep them in step), then what the boot check alone needs (Xvfb, Mesa, D-Bus).
DEB_PKGS="git ca-certificates clang libc++-dev libc++abi-dev pkg-config xxd libsdl3-dev libepoxy-dev libfreetype-dev libpng-dev libjpeg-dev libmpg123-dev libvulkan-dev glslang-tools libavformat-dev libavcodec-dev libswscale-dev libswresample-dev libavutil-dev"
DEB_BOOT="xvfb xauth dbus libgl1 libgl1-mesa-dri libglx-mesa0"
image_of() { case $1 in
  arch) echo docker.io/library/archlinux:latest;; debian13) echo docker.io/library/debian:13;;
  ubuntu2604) echo docker.io/library/ubuntu:26.04;; ubuntu2404) echo docker.io/library/ubuntu:24.04;; debian12) echo docker.io/library/debian:12;;
  fedora) echo registry.fedoraproject.org/fedora:latest;; *) return 1;; esac; }
install_of() { case $1 in
  arch) echo "pacman -Syu --noconfirm --needed git clang libc++ pkgconf tinyxxd sdl3 libepoxy freetype2 libpng libjpeg-turbo mpg123 vulkan-headers glslang ffmpeg && pacman -S --noconfirm --needed xorg-server-xvfb xorg-xauth dbus mesa";;
  debian13|ubuntu2604) echo "apt-get update -q && apt-get install -y -q $DEB_PKGS && apt-get install -y -q --no-install-recommends $DEB_BOOT";;
  fedora) echo "dnf install -y -q git clang libcxx-devel libcxxabi-devel pkgconf-pkg-config xxd SDL3-devel libepoxy-devel freetype-devel libpng-devel libjpeg-turbo-devel mpg123-devel vulkan-headers glslang ffmpeg-free-devel && dnf install -y -q xorg-x11-server-Xvfb xorg-x11-xauth dbus-daemon mesa-dri-drivers which";;
  # Ubuntu 24.04 and Debian 12 package no SDL3: the README's steps build the SDL3 release from source first
  ubuntu2404|debian12) echo "apt-get update -q && apt-get install -y -q ${DEB_PKGS/libsdl3-dev/} cmake ninja-build libx11-dev libxext-dev libxrandr-dev libxcursor-dev libxi-dev libxss-dev libxfixes-dev libxtst-dev libxkbcommon-dev libwayland-dev wayland-protocols libdecor-0-dev libegl-dev libgl-dev libdrm-dev libgbm-dev libdbus-1-dev libudev-dev libasound2-dev libpulse-dev libpipewire-0.3-dev && apt-get install -y -q --no-install-recommends $DEB_BOOT && git clone -q --depth 1 --branch release-3.2.30 https://github.com/libsdl-org/SDL.git /tmp/SDL && cmake -S /tmp/SDL -B /tmp/SDL/build -G Ninja -DCMAKE_BUILD_TYPE=Release -DSDL_TESTS=OFF && cmake --build /tmp/SDL/build && cmake --install /tmp/SDL/build && ldconfig";;
  esac; }
fails=0
for d in $DISTROS; do
  image=$(image_of "$d") || { echo "unknown distro $d"; fails=$((fails + 1)); continue; }
  mount=(); [ -n "$GAME" ] && mount=(-v "$GAME:/game:ro")
  log="$OUT/$d.log"
  taskset -c "$CPUS" nice -n 10 podman run --rm --memory "$MEM" "${mount[@]}" "${SRCMOUNT[@]}" -e DEBIAN_FRONTEND=noninteractive \
    "$image" bash -c '
    set -e
    ( '"$(install_of "$d")"' ) > /tmp/install.log 2>&1 || { tail -15 /tmp/install.log; echo "INSTALL FAILED"; exit 1; }
    clang++ --version | head -1
    cd /tmp && git config --global --add safe.directory "*" && git clone -q --depth 1 --branch '"$REF"' '"$REPO"' ocb && cd ocb && git log --oneline -1
    # the README, as written
    native/scripts/build_linux_game.sh > /tmp/build.log 2>&1 || { tail -30 /tmp/build.log; echo "BUILD FAILED"; exit 1; }
    tail -3 /tmp/build.log
    [ -x bin/open-city-builder-dev ] && [ -x bin/sc4_game_linux ] || { echo "NOT INSTALLED in bin/"; exit 1; }
    if [ '"${TESTS:-0}"' = 1 ]; then
      JOBS='"${TEST_JOBS:-4}"' native/scripts/run_tests.sh > /tmp/tests.log 2>&1 || { grep -iE "fail|error" /tmp/tests.log | tail -15; first=$(grep -m1 "^FAIL" /tmp/tests.log | awk "{print \$2}"); [ -n "$first" ] && grep -m8 -iE "error|undefined|cannot find" /tmp/sc4-tests/$first.log /tmp/sc4-tests/$first.out 2>/dev/null; echo "TESTS FAILED"; exit 1; }
      tail -2 /tmp/tests.log
    fi
    if [ -d /game ]; then
      HOME=/tmp/home; mkdir -p $HOME
      printf "wait-region 90000\nlive booted\nquit\n" > /tmp/s.txt
      LIBGL_ALWAYS_SOFTWARE=1 SDL_AUDIO_DRIVER=dummy SDL_VIDEO_DRIVER=x11 timeout 300 xvfb-run -a -s "-screen 0 1280x1024x24" \
        dbus-run-session -- bin/open-city-builder-dev /game --size 1024x768 --script /tmp/s.txt > /tmp/game.log 2>&1 || true
      grep -q "^live: booted" /tmp/game.log && grep -q "framework: shut down (ok)" /tmp/game.log || { tail -12 /tmp/game.log; echo "GAME DID NOT BOOT"; exit 1; }
      grep -m1 "^gl:" /tmp/game.log || true
    fi
    echo OK' > "$log" 2>&1
  if tail -n 1 "$log" | grep -q "^OK$"; then echo "PASS $d ($(grep -m1 -i 'clang version' "$log" | grep -o 'clang version [0-9.]*'))"
  else echo "FAIL $d: $(tail -n 1 "$log")"; tail -8 "$log" | sed 's/^/  /'; fails=$((fails + 1)); fi
done
exit $((fails > 0))
