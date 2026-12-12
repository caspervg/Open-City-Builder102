#!/bin/bash
# packaging/test-deb.sh DEB [GAMEDIR]: installs the .deb on Debian 12, Debian 13, Ubuntu 22.04 and Ubuntu 24.04 (podman), then:
#   - apt resolves its Depends (a missing or misnamed one fails the install)
#   - ldd finds every library of the game and the launcher
#   - the launcher's --probe runs (exit 1 = nothing found: no game in the container's home)
#   - with GAMEDIR (a PC game folder, mounted read-only; never shipped): the game boots to the region screen under Xvfb
#     with the software renderer and quits ("live: booted" + "framework: shut down (ok)")
# Prints one PASS / FAIL line per image; exit 0 when all pass. CPUS (default 24-31) pins the containers.
set -uo pipefail
DEB=$(realpath "${1:?usage: packaging/test-deb.sh DEB [GAMEDIR]}"); GAME=${2:-}; CPUS=${CPUS:-24-31}
IMAGES="docker.io/library/debian:12 docker.io/library/debian:13 docker.io/library/ubuntu:22.04 docker.io/library/ubuntu:24.04"
fails=0
for image in $IMAGES; do
  mount=(-v "$DEB:/pkg.deb:ro"); [ -n "$GAME" ] && mount+=(-v "$(realpath "$GAME"):/game:ro")
  out=$(taskset -c "$CPUS" nice -n 10 podman run --rm "${mount[@]}" "$image" bash -c '
    set -e
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q >/dev/null && apt-get install -y -q /pkg.deb xvfb xauth dbus libgl1-mesa-dri >/dev/null 2>/tmp/apt.err || { echo "INSTALL FAILED"; tail -5 /tmp/apt.err; exit 1; }
    missing=$(ldd /opt/open-city-builder/sc4_game_linux /opt/open-city-builder/open-city-builder /opt/open-city-builder/*.so | grep "not found" || true)
    [ -z "$missing" ] || { echo "LDD: $missing"; exit 1; }
    HOME=/tmp/home; mkdir -p $HOME; rc=0; open-city-builder --probe || rc=$?; [ $rc -le 1 ] || { echo "PROBE rc=$rc"; exit 1; }
    if [ -d /game ]; then
      printf "wait-region 90000\nlive booted\nquit\n" > /tmp/s.txt
      SC4_GAME_DIR=/game LIBGL_ALWAYS_SOFTWARE=1 SDL_AUDIO_DRIVER=dummy SDL_VIDEO_DRIVER=x11 timeout 240 xvfb-run -a -s "-screen 0 1280x1024x24" \
        dbus-run-session -- /opt/open-city-builder/sc4_game_linux --size 1024x768 --script /tmp/s.txt > /tmp/game.log 2>&1 || true
      grep -q "^live: booted" /tmp/game.log && grep -q "framework: shut down (ok)" /tmp/game.log || { echo "GAME DID NOT BOOT"; tail -8 /tmp/game.log; exit 1; }
      grep "^gl:" /tmp/game.log
    fi
    echo OK' 2>&1)
  if echo "$out" | tail -n 1 | grep -q "^OK$"; then echo "PASS $image $(echo "$out" | grep '^gl:' | cut -c1-60)"; else echo "FAIL $image"; echo "$out" | tail -10 | sed 's/^/  /'; fails=$((fails + 1)); fi
done
exit $((fails > 0))
