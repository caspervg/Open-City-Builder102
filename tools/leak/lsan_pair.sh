#!/bin/bash
# tools/leak/lsan_pair.sh TAG: what grows per city. Two LeakSanitizer runs of the AddressSanitizer build, Konradshohe opened
# once (scratch/s19/out/s95_lsan.txt) and three times (s95_lsan3.txt); reports in scratch/s19/out/s95/lsan1TAG.* and
# lsan3TAG.*, then tools/leak/lsan_diff.py of the two (the allocation sites whose leaks grow with the cities). Behind the wall.
R="$(cd "$(dirname "$0")/../.." && pwd)"; S="$R/scratch"; cd "$S" || exit 1
mkdir -p s19/out; cp "$R/tools/leak/city1.txt" s19/out/s95_lsan.txt; cp "$R/tools/leak/city3.txt" s19/out/s95_lsan3.txt   # the scenarios; T=$1; mkdir -p s19/out/s95 s95
for n in 1 3; do
  f=s95_lsan; [ $n = 3 ] && f=s95_lsan3
  rm -f s19/out/s95/lsan$n$T.*
  SC4_ASAN_OPTIONS="detect_leaks=1:exitcode=0:log_path=/tmp/out/s95/lsan$n$T" taskset -c 8-15 nice -n 10 bash s19/run-linux.sh sc4_game_linux_debug --size 1280x960 --script /tmp/out/$f.txt > s95/lsan$n$T-run.log 2>&1
done
python3 "$R/tools/leak/lsan_diff.py" s19/out/s95/lsan1$T.* s19/out/s95/lsan3$T.*
