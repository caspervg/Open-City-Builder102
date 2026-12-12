#!/usr/bin/env python3
# tools/leak/ref_history.py LOG OBJECT [BINARY] [DEPTH]: every AddRef / Release of one object (platform/RefTrace.h lines of an SC4_NOASLR run), symbolized; BINARY defaults to native/build/sc4_game_linux_debug
import subprocess, sys
log, obj = sys.argv[1], sys.argv[2]
binary = sys.argv[3] if len(sys.argv) > 3 else 'native/build/sc4_game_linux_debug'; depth = int(sys.argv[4]) if len(sys.argv) > 4 else 6
lines = [l.split() for l in open(log, errors='replace') if l.startswith('reftrace ') and l.split()[2] == obj]
addrs = sorted({a for p in lines for a in p[7:7 + depth] if a.startswith('0x') and a != '0x0'})
out = subprocess.run(['addr2line', '-f', '-C', '-e', binary] + [hex(int(a, 16) - 0x555555554000) for a in addrs], capture_output=True, text=True).stdout.splitlines()
names = {a: out[2 * i].split('(')[0] for i, a in enumerate(addrs)}
for p in lines: print(p[3], p[5], ' < '.join(names.get(a, '?') for a in p[7:7 + depth] if a in names))
