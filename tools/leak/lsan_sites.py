#!/usr/bin/env python3
# tools/leak/lsan_sites.py REPORT [N]: a LeakSanitizer report's direct leaks, largest first: bytes, objects, the first N project frames (default 6)
import re, sys
t = open(sys.argv[1], errors='replace').read(); n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
rows = []
for b in t.split('\n\n'):
    m = re.match(r'Direct leak of (\d+) byte\(s\) in (\d+) object', b.strip())
    if not m: continue
    fr = re.findall(r"in (\S+?)(?:\(.*)?\s/\S.*?native/src/(\S+?):(\d+)", b)
    rows.append((int(m.group(1)), m.group(2), ' < '.join(f'{f[0].split("::")[-1]}@{f[1].split("/")[-1]}:{f[2]}' for f in fr[:n])))
for size, count, key in sorted(rows, reverse=True): print(size, count, key)
print('direct sites', len(rows), 'bytes', sum(r[0] for r in rows))
