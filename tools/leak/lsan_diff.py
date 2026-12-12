#!/usr/bin/env python3
# tools/leak/lsan_diff.py A B: two LeakSanitizer reports (A = fewer city cycles than B) grouped by their first 3 project frames; prints the groups that grow, largest first
import re, sys, collections
def load(p):
    g = collections.Counter(); b_ = collections.Counter()
    for blk in open(p, errors='replace').read().split('\n\n'):
        m = re.match(r'(Direct|Indirect) leak of (\d+) byte\(s\) in (\d+) object', blk.strip())
        if not m: continue
        fr = re.findall(r'in (\S+?)\(.*?/native/src/(\S+?):(\d+)', blk)
        key = m.group(1)[0] + ' ' + ' < '.join(f'{f[0].split("::")[-1]}@{f[1].split("/")[-1]}:{f[2]}' for f in fr[:3])
        g[key] += int(m.group(3)); b_[key] += int(m.group(2))
    return g, b_
(ga, ba), (gb, bb) = load(sys.argv[1]), load(sys.argv[2])
rows = sorted(((bb[k] - ba.get(k, 0), gb[k] - ga.get(k, 0), k) for k in gb if gb[k] > ga.get(k, 0)), reverse=True)
for d, n, k in rows: print(f'{d:8d} B {n:6d} obj  {k}')
print('total growth', sum(r[0] for r in rows), 'B')
