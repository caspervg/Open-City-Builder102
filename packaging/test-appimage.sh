#!/bin/bash
# packaging/test-appimage.sh APPIMAGE [GAMEDIR]: the AppImage in a clean Arch Linux container (SteamOS is Arch-based), with only
# what a SteamOS desktop has (Mesa, X11, fontconfig): every library of the launcher and the game resolves, the launcher's
# --probe runs, and with GAMEDIR (a PC game folder, mounted read-only; never shipped) the game boots to the region screen
# under Xvfb and quits. The container has no FUSE: the AppImage runs with APPIMAGE_EXTRACT_AND_RUN=1. Exit 0 = pass.
set -uo pipefail
APP=$(realpath "${1:?usage: packaging/test-appimage.sh APPIMAGE [GAMEDIR]}")
GAME=${2:-}; CPUS=${CPUS:-24-31}
mount=(-v "$APP:/app.AppImage:ro"); [ -n "$GAME" ] && mount+=(-v "$(realpath "$GAME"):/game:ro")
taskset -c "$CPUS" nice -n 10 podman run --rm "${mount[@]}" docker.io/library/archlinux:latest bash -c '
  set -e
  pacman -Sy --noconfirm --needed -q mesa libglvnd libx11 libxext libxcursor libxrandr libxi fontconfig libice libsm xorg-server-xvfb xorg-xauth dbus >/dev/null 2>&1 \
    || { echo "PACMAN FAILED"; exit 1; }
  cp /app.AppImage /tmp/app && chmod +x /tmp/app && cd /tmp && APPIMAGE_EXTRACT_AND_RUN=1 ./app --appimage-extract >/dev/null 2>&1 || true
  missing=$(LD_LIBRARY_PATH=/tmp/squashfs-root/usr/lib ldd /tmp/squashfs-root/sc4_game_linux /tmp/squashfs-root/open-city-builder /tmp/squashfs-root/*.so | grep "not found" || true)
  [ -z "$missing" ] || { echo "LDD: $missing"; exit 1; }
  export HOME=/tmp/home; mkdir -p $HOME
  rc=0; APPIMAGE_EXTRACT_AND_RUN=1 /tmp/app --probe || rc=$?; [ $rc -le 1 ] || { echo "PROBE rc=$rc"; exit 1; }
  if [ -d /game ]; then
    printf "wait-region 90000\nlive booted\nquit\n" > /tmp/s.txt
    SC4_GAME_DIR=/game LIBGL_ALWAYS_SOFTWARE=1 SDL_AUDIO_DRIVER=dummy SDL_VIDEO_DRIVER=x11 LD_LIBRARY_PATH=/tmp/squashfs-root/usr/lib timeout 240 \
      xvfb-run -a -s "-screen 0 1280x1024x24" dbus-run-session -- /tmp/squashfs-root/sc4_game_linux --size 1280x800 --script /tmp/s.txt > /tmp/game.log 2>&1 || true
    grep -q "^live: booted" /tmp/game.log && grep -q "framework: shut down (ok)" /tmp/game.log || { echo "GAME DID NOT BOOT"; tail -8 /tmp/game.log; exit 1; }
    grep "^gl:" /tmp/game.log
  fi
  echo OK'
