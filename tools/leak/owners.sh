#!/bin/bash
# tools/leak/owners.sh TAG CLASS[,CLASS...] [SCRIPT]: who keeps the leaked objects of CLASS alive.
# Runs the AddressSanitizer build (native/build/sc4_game_linux_debug) once in the test sandbox (scratch/s19/run-linux.sh) with
# ASLR off, SC4_REFTRACE=CLASS (the class's AddRef / Release must use OCB_REFTRACE, platform/RefTrace.h) and LeakSanitizer
# listing every leaked object's address; then charges each +1 / -1 of exactly those objects to the function that made it
# (tools/leak/ref_owners.py LEAKS= AGG=1). A function with a positive total took a reference it never gave back.
# SCRIPT is a scenario file in scratch/s19/out (default s95_lsan3.txt: Berlin, Konradshohe opened and closed 3 times).
# Output: scratch/s95/owner-TAG.txt; one object's whole history: tools/leak/ref_history.py LOG OBJECT. Run behind the wall.
R="$(cd "$(dirname "$0")/../.." && pwd)"; S="$R/scratch"; cd "$S" || exit 1
mkdir -p s19/out; cp "$R/tools/leak/city1.txt" s19/out/s95_lsan.txt; cp "$R/tools/leak/city3.txt" s19/out/s95_lsan3.txt   # the scenarios
T=$1; C=$2; SC=${3:-s95_lsan3.txt}; mkdir -p s19/out/s95 s95
rm -f s19/out/s95/owner$T.*
SC4_NOASLR=1 SC4_REFTRACE=$C SC4_ASAN_OPTIONS="detect_leaks=1:exitcode=0:log_path=/tmp/out/s95/owner$T" SC4_LSAN_OPTIONS="report_objects=1" \
  KIT_TIMEOUT=1200 taskset -c 8-15 nice -n 10 bash s19/run-linux.sh sc4_game_linux_debug --size 1280x960 --script /tmp/out/$SC > s95/owner$T-run.log 2>&1
report=$(ls s19/out/s95/owner$T.* 2>/dev/null | head -1)
[ -n "$report" ] || { echo "no leak report: nothing leaked"; exit 0; }
LEAKS=$report AGG=1 python3 "$R/tools/leak/ref_owners.py" s95/owner$T-run.log "$R/native/build/sc4_game_linux_debug" > s95/owner-$T.txt 2>&1
head -40 s95/owner-$T.txt
