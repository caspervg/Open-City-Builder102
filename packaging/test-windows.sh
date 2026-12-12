#!/bin/bash
# packaging/test-windows.sh SETUP.exe GAMEDIR: the Windows installer under Wine (the build's test bed; Windows itself is the
# user's), in a sandbox (own /dev, /tmp and home, no network, Xvfb + its own session bus) with a fresh prefix:
#   1. a silent install (/S) puts every program file in %LOCALAPPDATA%\Programs\Open City Builder and registers the uninstaller
#   2. the launcher's --probe runs, and finds the game through the GOG installer's registry entry
#   3. with a saved game folder (GAMEDIR, read-only; never shipped) the launcher starts sc4_game.exe on it: the game writes its
#      configuration log to Documents\SimCity 4 (the GUI program has no console output)
#   4. the uninstaller removes the program and leaves Documents\SimCity 4
# Exit 0 = every step passed.
set -uo pipefail
SETUP=$(realpath "${1:?usage: packaging/test-windows.sh SETUP.exe GAMEDIR}"); GAME=$(realpath "${2:?GAMEDIR}")
timeout -k 5 600 bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --tmpfs /home --tmpfs /run/user --unshare-all --die-with-parent \
  --ro-bind "$SETUP" /tmp/setup.exe --dir /home/probe/game --ro-bind "$GAME" /home/probe/game --dir /tmp/.X11-unix \
  --setenv HOME /home/probe --setenv XDG_RUNTIME_DIR /run/user/probe --dir /run/user/probe \
  --setenv LIBGL_ALWAYS_SOFTWARE 1 --setenv __EGL_VENDOR_LIBRARY_FILENAMES /usr/share/glvnd/egl_vendor.d/50_mesa.json --setenv __GLX_VENDOR_LIBRARY_NAME mesa \
  --setenv WINEDEBUG -all --setenv WINEDLLOVERRIDES "mscoree,mshtml=" --setenv SDL_AUDIO_DRIVER dummy \
  --unsetenv DISPLAY --unsetenv WAYLAND_DISPLAY --unsetenv DBUS_SESSION_BUS_ADDRESS --unsetenv PULSE_SERVER \
  xvfb-run -a -s "-screen 0 1280x1024x24" dbus-run-session -- bash -c '
    fail() { echo "FAIL: $*"; exit 1; }
    wineboot -i >/dev/null 2>&1; wineserver -w
    wine /tmp/setup.exe /S; wineserver -w
    APPS="$(winepath -u "$(wine cmd /c echo %LOCALAPPDATA% 2>/dev/null | tr -d "\r")" 2>/dev/null)/Programs/Open City Builder"
    for f in open-city-builder.exe sc4_game.exe av_libglesv2.dll libHarfBuzzSharp.dll libSkiaSharp.dll LICENSE.txt uninstall.exe; do
      [ -f "$APPS/$f" ] || fail "install: $f missing"; done
    wine reg query "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\OpenCityBuilder" /v DisplayVersion 2>/dev/null | grep -q DisplayVersion \
      || fail "install: no uninstall entry"
    echo "install ok: $APPS"
    rc=0; wine "$APPS/open-city-builder.exe" --probe > /tmp/probe.txt 2>&1 || rc=$?
    [ $rc -le 1 ] || fail "probe rc=$rc: $(tail -3 /tmp/probe.txt)"
    echo "probe ok (rc $rc)"
    # the registry entry of the GOG installer (game id 1207664593) pointing at the game folder: the probe must list it
    wine reg add "HKLM\\SOFTWARE\\WOW6432Node\\GOG.com\\Games\\1207664593" /v path /d "Z:\\home\\probe\\game" /f >/dev/null 2>&1; wineserver -w
    wine "$APPS/open-city-builder.exe" --probe > /tmp/probe2.txt 2>&1
    grep -q "^GOG" /tmp/probe2.txt || fail "the probe did not find the GOG registry entry: $(cat /tmp/probe2.txt)"
    echo "probe finds the GOG install: $(grep "^GOG" /tmp/probe2.txt | head -1 | tr -d "\r")"
    CONFIG="$(winepath -u "$(wine cmd /c echo %APPDATA% 2>/dev/null | tr -d "\r")" 2>/dev/null)/Open City Builder"
    DOCS="$(winepath -u "$(wine cmd /c echo %USERPROFILE% 2>/dev/null | tr -d "\r")" 2>/dev/null)/Documents/SimCity 4"
    mkdir -p "$CONFIG"; printf "{\"GameFolder\": \"Z:\\\\\\\\home\\\\\\\\probe\\\\\\\\game\"}" > "$CONFIG/launcher.json"
    cat "$CONFIG/launcher.json"; echo
    printf "wait-region 90000\nquit\n" > /tmp/s.txt
    wine "$APPS/open-city-builder.exe" --size 1024x768 --script Z:\\tmp\\s.txt > /tmp/launch.txt 2>&1
    for i in $(seq 1 180); do ls "$DOCS"/*-config-log.txt >/dev/null 2>&1 && break; sleep 1; done
    ls "$DOCS"/*-config-log.txt >/dev/null 2>&1 || fail "the game did not start through the launcher: $(tail -3 /tmp/launch.txt)"
    echo "game started through the launcher: $(ls "$DOCS" | tr "\n" " ")"
    wineserver -w
    wine "$APPS/uninstall.exe" /S; sleep 3; wineserver -w
    [ -f "$APPS/sc4_game.exe" ] && fail "uninstall: sc4_game.exe still there"
    [ -d "$DOCS" ] || fail "uninstall removed the saves folder"
    echo "uninstall ok, saves kept"
    echo PASS'
