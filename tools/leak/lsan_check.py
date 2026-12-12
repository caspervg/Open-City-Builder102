#!/usr/bin/env python3
"""tools/leak/lsan_check.py [--plant] SUPP REPORT...: judge LeakSanitizer reports of a game run against a suppression file.

SUPP is in LeakSanitizer's own format (`leak:PATTERN` lines, `#` comments), so the same file also works as
LSAN_OPTIONS=suppressions=SUPP. A leak report is covered when a PATTERN matches the function or the source file of any of
its frames, as LeakSanitizer matches (substring, `*` = any run of characters).

Only direct leaks are judged: an indirect leak is reachable from a leaked block, so it belongs to a direct one (judged) or to a
cycle; the city-cycle kit's heap floor is what sees growth through cycles.

Prints one line per uncovered direct leak site, then:  lsan direct=N covered=C uncovered=U errors=E patterns_used=P/T
Exit 0 when U = 0 and E = 0. With --plant (the run's seeing control, SC4_LSAN_PLANT=1: the game leaks one block from
LeakCheckPlant just before the check): exit 0 only when the one uncovered site is that block and E = 0, so a run without leak
detection, or a report the checker cannot read, fails.
"""
import fnmatch, re, sys

args = sys.argv[1:]
plant = bool(args) and args[0] == '--plant'
if plant: args = args[1:]
supp_path, reports = args[0], args[1:]
patterns = []
for line in open(supp_path):
    line = line.split('#', 1)[0].strip()
    if line.startswith('leak:'):
        patterns.append(line[5:].strip())
used = {p: 0 for p in patterns}

frame_re = re.compile(r'#\d+ 0x[0-9a-f]+ in (.+?) (/\S.*?):(\d+)(?::\d+)?$|#\d+ 0x[0-9a-f]+ in (\S+)')
direct = covered = errors = 0
uncovered = {}
for path in reports:
    text = open(path, errors='replace').read()
    errors += len(re.findall(r'^==\d+==ERROR: AddressSanitizer: (?!detected memory leaks)', text, re.M))
    for block in text.split('\n\n'):
        m = re.match(r'(Direct|Indirect) leak of (\d+) byte\(s\) in (\d+) object', block.strip())
        if not m or m.group(1) != 'Direct':
            continue
        direct += 1
        frames = []
        for line in block.splitlines()[1:]:
            f = frame_re.search(line.strip())
            if f:
                frames.append((f.group(1) or f.group(4) or '', f.group(2) or ''))
        hit = None
        for p in patterns:
            glob = p if p.startswith('*') or p.startswith('^') else '*' + p
            glob = glob if glob.endswith('*') or glob.endswith('$') else glob + '*'
            glob = glob.lstrip('^').rstrip('$')
            if any(fnmatch.fnmatchcase(fn, glob) or fnmatch.fnmatchcase(src, glob) for fn, src in frames):
                hit = p
                break
        if hit:
            covered += 1
            used[hit] += 1
            continue
        own = [f'{fn.split("(")[0]}@{src.rsplit("/", 1)[-1]}' for fn, src in frames if '/native/src/' in src][:4]
        key = ' < '.join(own) or ' < '.join(fn for fn, _ in frames[:4])
        uncovered.setdefault(key, [0, 0])
        uncovered[key][0] += int(m.group(2))
        uncovered[key][1] += int(m.group(3))
for key, (size, count) in sorted(uncovered.items(), key=lambda kv: -kv[1][0]):
    print(f'uncovered {size} B in {count} object(s): {key}')
n_used = sum(1 for v in used.values() if v)
print(f'lsan direct={direct} covered={covered} uncovered={sum(1 for _ in uncovered)} errors={errors} patterns_used={n_used}/{len(patterns)}')
if plant:
    ok = errors == 0 and len(uncovered) == 1 and 'LeakCheckPlant' in next(iter(uncovered))
else:
    ok = errors == 0 and not uncovered
sys.exit(0 if ok else 1)
