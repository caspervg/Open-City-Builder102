#!/usr/bin/env python3
# Phase 22, the linking audit: answers for the port definitions no record links to a Windows (GOG 1.1.641) function
# (tools/names/unlinked.py lists them), written into re/names/answers.tsv with the tool column link22.py so
# tools/names/ledger.py and unlinked.py read them. Windows data and port source only.
#   python3 -I tools/names/link22.py [--dry] [--min N]      (default: every unlinked definition of 8 lines or more)
# Rules, in order (the first that holds answers the row):
#   ledger    a win-ledger.tsv row whose evidence names the definition in full (Class::Method) and that is ported, or
#             covered with this definition's file named and a size to hold it (10 bytes a port line or more: a small
#             Windows piece inside a bigger port function is not its home; a mention, "used by", is not enough): paired
#             when one ported row, part-of otherwise
#   callers   under BIG lines, every port caller is linked to Windows (name map, port-aliases.tsv, win-ledger port
#             function, win-hand-named.tsv, an earlier answer) and each caller's Windows function, its calls aligned with
#             the port caller's (tools/names/link_one.py gap), makes no call where the port calls the helper (library and
#             compiler code and re/map/libraries.tsv aside): inlined there, part-of those Windows functions (the callers' comparisons look for its
#             values across the port file, tools/names/compare.py). A Windows call in that place: read by hand.
#   dead      nothing in native/src, native/tests or native/scripts/tests names it but its definition (any mention: function pointers too):
#             listed for deletion
# Everything else stays open and is read by hand with tools/names/link_one.py.
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger as L  # noqa: E402
import unlinked as U  # noqa: E402
import winlib as W  # noqa: E402
from win_calls import port_graph  # noqa: E402
from link_one import gap  # noqa: E402

TOOL = 'link22.py'
BIG = 30   # a helper this long may be a Windows function of its own: read by hand


def main():
    dry = '--dry' in sys.argv
    lo = int(sys.argv[sys.argv.index('--min') + 1]) if '--min' in sys.argv else 8
    rows = L.port_rows()
    answers = L.load_answers()
    rules = L.load_rules()
    keys = U.linked_keys()
    ledger = [c for c in W.rows(os.path.join(W.N, 'win-ledger.tsv')) if len(c) > 6]
    pcalls, pdefined = port_graph()
    keyname = {k: n for n, ks in pdefined.items() for k in ks}
    callers = collections.defaultdict(set)
    callkeys = collections.defaultdict(set)
    for key, lst in pcalls.items():
        for t in lst:
            callers[t].add(keyname.get(key))
            callkeys[t].add(key)
    _, wcallees = W.calls()
    wledger = {c[0]: c for c in ledger}
    name2w = collections.defaultdict(set)
    for r in rows:
        if r['windows']:
            name2w[r['name']].add(r['windows'])
    for c in W.rows(os.path.join(W.N, 'port-aliases.tsv'), skip=0):
        if len(c) >= 3 and c[2]:
            name2w[c[1]].add(W.a8(c[2]))
    for c in ledger:
        for part in c[5].split(';'):
            name = part.strip().partition(' ')[2].strip()
            if name:
                name2w[name].add(c[0])
    for c in W.rows(os.path.join(W.N, 'win-hand-named.tsv'), skip=0):
        if len(c) > 2 and ' ' in c[2]:
            name2w[c[2].partition(' ')[2].strip()].add(W.a8(c[0]))
    for (f, n, o), a in answers.items():
        if a['answer'] in ('paired', 'folded', 'part-of', 'inlined') and a['windows']:
            name2w[n].update(W.a8(x) for x in a['windows'].split(',') if x)
    text = '\n'.join(open(os.path.join(d, f), encoding='utf-8', errors='replace').read()
                     for top in ('native/src', 'native/tests', 'native/scripts/tests') for d, _, fs in os.walk(os.path.join(L.ROOT, top))
                     for f in fs if f.endswith(('.cpp', '.h', '.c', '.hpp')))
    linked_w = {w for ws in name2w.values() for w in ws}   # Windows functions some port function answers for
    for c in W.rows(os.path.join(L.ROOT, 're', 'map', 'libraries.tsv'), skip=0):
        if c:
            linked_w.add(W.a8(c[0]))                         # STLport / C runtime / Lua: never the port's helper
    mapname = {W.a8(c[0]): c[1] for c in W.rows(os.path.join(W.N, 'functions.tsv'), skip=0) if len(c) > 1}
    defined = {L.plain(r['name']) for r in rows}
    for w, nm in mapname.items():   # overloads the join left ambiguous: the port defines the name
        if L.plain(nm.partition('(')[0]) in defined:
            linked_w.add(w)
    out = collections.Counter()
    todo, decided = [], []
    for r in rows:
        if r['windows'] or L.source_dir(r['file']) in L.PORT_ONLY:
            continue
        a = answers.get((r['file'], r['name'], r['ord']))
        if (a and a['answer'] != 'open') or keys.get((r['file'], r['name'])) or L.rule_for(rules, r):
            continue
        n = L.body(r['file'], r['line']).count('\n') + 1
        if n < lo:
            continue
        name = r['name']
        said = [c for c in ledger if re.search(r'(?<![\w:])%s(?!\w)' % re.escape(name), c[6])
                and (c[4] == 'ported' or (c[4] == 'covered' and r['file'].replace('native/src/', '') in c[6]
                                          and c[1].isdigit() and int(c[1]) >= 10 * n))] \
            if '::' in name else []
        if said:
            ws = sorted({c[0] for c in said})
            kind = 'paired' if len(ws) == 1 and said[0][4] == 'ported' else 'part-of'
            L.put(answers, r, kind, ','.join(ws[:8]), 'win-ledger names it: %s' % '; '.join(
                '0x%s %s (%s)' % (c[0], c[4], c[6][:80]) for c in said[:3]), TOOL)
            out['ledger: ' + kind] += 1
            decided.append((r, n, answers[(r['file'], r['name'], r['ord'])]))
            continue
        cs = {c for c in callers.get(name, ()) if c and c != name}
        if cs and all(name2w.get(c) for c in cs) and n < BIG:
            # the Windows callers must make no call where the port calls the helper to a Windows function no port
            # function answers for (calls to linked ones are the helper's own callees, made directly once it is
            # inlined; library and compiler code aside): then its code is inlined there. Otherwise that unlinked
            # Windows callee may be the helper itself.
            seen, cand = 0, set()
            for key in callkeys[name]:
                for w in name2w.get(keyname.get(key), ()):
                    g = gap(name, pcalls[key], wcallees.get(w, []), name2w)
                    if g is None or w not in wcallees:
                        continue
                    seen += 1
                    cand.update(t for t in g if t not in linked_w and wledger.get(t, [''] * 5)[4] not in ('replaced', 'compiler'))
            # a covered / not-needed / unreached Windows callee already has its record; when a covered one says the
            # port carries its code inside this helper's lines, the helper is where that Windows code lives
            short = r['file'].replace('native/src/', '')
            home = sorted(t for t in cand if wledger.get(t, [''] * 7)[4] == 'covered' and any(
                short + ':' + str(x) in wledger[t][6] for x in range(r['line'], r['line'] + n)))
            cand = {t for t in cand if wledger.get(t, [''] * 5)[4] not in ('covered', 'not-needed', 'unreached')}
            if home and not cand:
                L.put(answers, r, 'paired' if len(home) == 1 else 'part-of', ','.join(home[:8]),
                      'win-ledger: the port carries 0x%s inside this definition (%s)' % (', 0x'.join(home), wledger[home[0]][6][:90]), TOOL)
                out['callers: covered inside it'] += 1
                decided.append((r, n, answers[(r['file'], r['name'], r['ord'])]))
                continue
            if seen and not cand:
                ws = sorted({w for c in cs for w in name2w[c]})
                L.put(answers, r, 'part-of', ','.join(ws[:8]), 'a helper the port split out, inlined on Windows: every port '
                      'caller is linked and its Windows function makes no call in that place (%s)' % (
                          ', '.join(sorted(cs)[:4]) + (', ...' if len(cs) > 4 else '')), TOOL)
                out['callers: part-of (inlined)'] += 1
                decided.append((r, n, answers[(r['file'], r['name'], r['ord'])]))
                continue
            out['callers linked, Windows calls something there: read by hand' if cand else
                'callers linked, no Windows call list to align: read by hand'] += 1
            todo.append(('gap', n, r, ' '.join('%s=%s' % (t, mapname.get(t, wledger.get(t, [''] * 5)[4] or '?').partition('(')[0])
                                               for t in sorted(cand)[:6])))
            continue
        meth = name.split('::')[-1]
        if not cs and len(re.findall(r'\b%s\b' % re.escape(meth), text)) <= 1 and not meth.startswith('~') \
                and meth != L.class_of(name).split('::')[-1]:
            out['dead (only its definition names it)'] += 1
            todo.append(('dead', n, r, ''))
            continue
        out['open: read by hand'] += 1
        todo.append(('open', n, r, ''))
    for k, v in sorted(out.items(), key=lambda kv: -kv[1]):
        print('%6d  %s' % (v, k))
    path = os.path.join(L.ROOT, 'scratch', 'link22-open.tsv')
    with open(path, 'w', encoding='utf-8') as f:
        for kind, n, r, cand in sorted(todo, key=lambda t: (t[0], -t[1])):
            f.write('%s\t%s:%d\t%s\t%d\t%s\n' % (kind, r['file'], r['line'], r['name'], n, cand))
    with open(os.path.join(L.ROOT, 'scratch', 'link22-decided.tsv'), 'w', encoding='utf-8') as f:
        for r, n, a in decided:
            f.write('%s:%d\t%s\t%d\t%s\t%s\t%s\n' % (r['file'], r['line'], r['name'], n, a['answer'], a['windows'], a['evidence']))
    print('left for reading:', path)
    if not dry:
        L.save_answers(answers)


if __name__ == '__main__':
    main()
