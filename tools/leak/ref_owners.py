#!/usr/bin/env python3
"""tools/leak/ref_owners.py LOG [BINARY]: which functions keep references to a leaked object (SC4_REFTRACE + SC4_NOASLR runs).

Reads the "reftrace <class> <object> +1|-1 -> <count> from <f1> <f2> <f3> <f4>" lines (platform/RefTrace.h), picks every
object whose last count is above 0 (still alive at exit), symbolizes the frames (addr2line, load base 0x555555554000) and
charges each +1 to the first frame that is not QueryInterface / AddRef / a thunk / a plain getter, each -1 to its first frame.
Prints, per surviving object, the functions whose +1s outnumber their -1s: the holders that never gave theirs back.
LEAKS=REPORT keeps only the objects a LeakSanitizer report (LSAN_OPTIONS=report_objects=1) lists; AGG=1 prints one table over
all of them; SKIPMORE='|regex' skips more plumbing frames. tools/leak/owners.sh runs the whole thing.
"""
import collections, os, re, subprocess, sys

log = sys.argv[1]
binary = sys.argv[2] if len(sys.argv) > 2 else 'native/build/sc4_game_linux'
BASE = 0x555555554000
SKIP = re.compile(r'::QueryInterface\(|::AddRef\(|::Release\(|non-virtual thunk|AddRefThunk|::Terrain\(\)|::TerrainOf\(|'
                  r'::CityTerrain\(|cRZAutoRefCount|std::__1::|__exchange|cGZPersistCacheStrategyBasic::GetResource|cGZPersistResourceManager::|cGZPersistResourceFactory::|cSCResExemplarFactory::CreateInstance|cGZPersistCacheStrategyBasic::CacheResource' + os.environ.get('SKIPMORE', ''))

ops = collections.defaultdict(list)   # object -> [(op, count, frames)]
for line in open(log, errors='replace'):
    if not line.startswith('reftrace '):
        continue
    p = line.split()
    if len(p) < 7:
        continue
    ops[(p[1], p[2])].append((p[3], int(p[5]), p[7:]))
alive = [key for key, seq in ops.items() if seq and seq[-1][1] > 0]
# LEAKS=REPORT: only the objects a LeakSanitizer report (report_objects=1) lists as leaked; AGG=1: one table over all of them
import os
if os.environ.get('LEAKS'):
    leaked = {int(a, 16) for a in re.findall(r'^(0x[0-9a-f]+) \(\d+ bytes\)', open(os.environ['LEAKS'], errors='replace').read(), re.M)}
    alive = [key for key in alive if int(key[1], 16) in leaked]
    print(f"{len(leaked)} objects in the leak report, {len(alive)} of them traced")
addrs = sorted({a for key in alive for _, _, fr in ops[key] for a in fr if a.startswith('0x')})
names = {}
for i in range(0, len(addrs), 300):
    chunk = addrs[i:i + 300]
    out = subprocess.run(['addr2line', '-f', '-C', '-e', binary] + [hex(int(a, 16) - BASE) for a in chunk],
                         capture_output=True, text=True).stdout.splitlines()
    for j, a in enumerate(chunk):
        names[a] = out[2 * j] if 2 * j < len(out) else '?'
print(f"{len(ops)} objects traced, {len(alive)} alive at the end")
agg = collections.Counter(); aggobj = collections.Counter()
for key in (alive if os.environ.get('AGG') else alive[:10]):
    net = collections.Counter()
    for op, _, frames in ops[key]:
        named = [names.get(a, '?') for a in frames]
        if op == '+1':
            who = next((n for n in named if not SKIP.search(n)), named[0] if named else '?')
            net[who] += 1
        else:
            net[named[0] if named else '?'] -= 1
            who = next((n for n in named if not SKIP.search(n)), None)
            if who and who != (named[0] if named else None):
                net[named[0]] += 1
                net[who] -= 1
    if os.environ.get('AGG'):
        for who, n in net.items():
            if n: agg[who] += n; aggobj[who] += 1
        continue
    print(f"== {key[0]} {key[1]}: final count {ops[key][-1][1]}")
    for who, n in sorted(net.items(), key=lambda t: -t[1]):
        if n != 0:
            print(f"   {n:+d} {who[:160]}")
    print(f"   sum {sum(net.values()):+d} (= the final count when every +1 and -1 was charged)")
if os.environ.get('AGG'):
    print("net references per function over those objects (positive = took more than it gave back):")
    for who, n in sorted(agg.items(), key=lambda t: -t[1]):
        print(f"   {n:+6d} in {aggobj[who]:5d} objects  {who[:150]}")
