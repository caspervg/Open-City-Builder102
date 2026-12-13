#!/bin/bash
# Kept for the old command: builds if needed, then runs bin/open-city-builder-dev (see scripts/open-city-builder.sh): the game on
# a data folder, without the launcher.
#   scripts/run_linux_game.sh [DATA] [game arguments...]
set -e
cd "$(dirname "$0")/.."
[ -x ../bin/open-city-builder-dev ] || bash scripts/build_linux_game.sh
exec ../bin/open-city-builder-dev "$@"
