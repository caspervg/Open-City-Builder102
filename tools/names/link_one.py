#!/usr/bin/env python3
# Phase 22: for a port definition no record links to Windows (tools/names/unlinked.py), the Windows (GOG 1.1.641)
# functions that hold its code, from the call graphs on both sides.
#   python3 -I tools/names/link_one.py NAME|FILE:LINE ...   (re/names/port-windows.tsv current: tools/names/port_windows.py)
# A port function counts as linked to a Windows address through the name map (port-windows.tsv), port-aliases.tsv or
# the port function column of win-ledger.tsv. For the asked definition U:
#   callers   each linked port caller P (Windows W): P's calls and W's calls aligned by the callees linked on both sides
#             (longest common run); the Windows callees in the gap that holds U are candidates (one vote per caller)
#   slot      a method: the function in the same slot of the Windows table of its class and part (re/names/vtables.tsv)
#   callees   each linked callee of U: its Windows function's static callers are candidates (one vote per callee)
# Every candidate is printed with its votes, size and its win-ledger row (answer, port function), so the record is one
# read away (and win-ledger rows whose evidence names U are printed first): a candidate whose ledger row already names a port function that calls U means U is part of that code.
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import winlib as W  # noqa: E402
from win_calls import port_graph  # noqa: E402


def lcs(a, b):
    n, m = len(a), len(b)
    t = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            t[i][j] = t[i + 1][j + 1] + 1 if a[i] is not None and a[i] == b[j] else max(t[i + 1][j], t[i][j + 1])
    out, i, j = [], 0, 0
    while i < n and j < m:
        if a[i] is not None and a[i] == b[j]:
            out.append((i, j))
            i += 1
            j += 1
        elif t[i + 1][j] >= t[i][j + 1]:
            i += 1
        else:
            j += 1
    return out


def gap(u, b, wcalls, name2w):
    """the Windows callees (in order, once each) in the stretch of wcalls that lines up with the port calls b around
    the call to u; the stretches are cut by the callees linked on both sides. None when b does not call u."""
    if u not in b:
        return None
    a_t = [t for _, t in wcalls]
    a = []
    for t in a_t:
        a.append(next((n for n in b if t in name2w.get(n, ())), None))
    pairs = lcs(a, b)
    anchors = [(-1, -1)] + pairs + [(len(a), len(b))]
    out = []
    for (i1, j1), (i2, j2) in zip(anchors, anchors[1:]):
        if u in b[j1 + 1:j2]:
            out.extend(a_t[i1 + 1:i2])
    return list(dict.fromkeys(out))


def main():
    args = sys.argv[1:]
    fn = W.functions()
    _, wcallees = W.calls()
    wcallers = collections.defaultdict(set)
    for w, lst in wcallees.items():
        for _, t in lst:
            wcallers[t].add(w)
    ledger = {}
    for c in W.rows(os.path.join(W.N, 'win-ledger.tsv')):
        if len(c) > 5:
            ledger[c[0]] = c
    pcalls, pdefined = port_graph()
    name2w = collections.defaultdict(set)
    key_of = {}
    for f, line, name, win in W.port_defs():
        key_of.setdefault(name, (f, line))
        if win:
            name2w[name].add(win)
    for c in W.rows(os.path.join(W.N, 'port-aliases.tsv'), skip=0):
        if len(c) >= 3 and c[2]:
            name2w[c[1]].add(W.a8(c[2]))
    for a, c in ledger.items():
        if c[5]:
            for part in c[5].split(';'):
                loc, _, name = part.strip().partition(' ')
                if name:
                    name2w[name.strip()].add(a)
    pcallers = collections.defaultdict(set)
    for key, lst in pcalls.items():
        for t in lst:
            pcallers[t].add(key)
    keyname = {}
    for name, keys in pdefined.items():
        for k in keys:
            keyname[k] = name

    mapname = {}
    for c in W.rows(os.path.join(W.N, 'functions.tsv'), skip=0):
        if len(c) > 1:
            mapname[W.a8(c[0])] = c[1]
    w2port = collections.defaultdict(list)
    for n, ws in name2w.items():
        for w in ws:
            w2port[w].append(n)

    def show(a):
        c = ledger.get(a)
        if not c:
            return '0x%s %5sB map %s = port %s' % (a, fn.get(a, '?'), mapname.get(a, '?'), ','.join(w2port.get(a, ['-'])[:3]))
        row = '%s %s | %s' % (c[4], c[5], c[6][:110]) if c else '(no ledger row)'
        return '0x%s %5sB %s' % (a, fn.get(a, '?'), row)

    # the port's vtables (class, part, index, method) and the Windows tables of the same class and part
    wtab = {}
    for c in W.rows(os.path.join(W.N, 'vtables.tsv'), skip=0):
        if len(c) >= 3:
            wtab.setdefault((c[1], c[2]), []).append(W.a8(c[0]))
    tabs = W.tables()
    pslot = collections.defaultdict(list)
    for c in W.rows(os.path.join(W.N, 'port-vtables.tsv')):
        if len(c) >= 6 and c[5] == c[0]:
            pslot['%s::%s' % (c[0], c[4])].append((c[1], int(c[3])))

    for q in args:
        if ':' in q and q.rsplit(':', 1)[1].isdigit():
            f, line = q.rsplit(':', 1)
            names = [keyname[k] for k in keyname if k == (f, int(line))]
            u = names[0] if names else q
        else:
            u = q
        print('== %s  (linked: %s)' % (u, ','.join(sorted(name2w.get(u, ()))) or 'no'))
        votes = collections.defaultdict(list)
        for key in sorted(pcallers.get(u, ())):
            p = keyname.get(key)
            for w in sorted(name2w.get(p, ())):
                if w not in wcallees:
                    continue
                for t in gap(u, pcalls[key], wcallees[w], name2w) or ():
                    votes[t].append('caller %s (0x%s)' % (p, w))
        for n in dict.fromkeys(pcalls.get(key_of.get(u), [])):
            for w in name2w.get(n, ()):
                for c in wcallers.get(w, ()):
                    votes[c].append('callee %s (0x%s)' % (n, w))
        for part, idx in pslot.get(u, []):
            for t in wtab.get((u.rpartition('::')[0], part), []):
                if idx < len(tabs.get(t, [])):
                    print('   vtable slot: table 0x%s part %s index %d -> %s' % (t, part, idx, show(tabs[t][idx])))
        said = [a for a, c in ledger.items() if len(c) > 6 and (u in c[6] or (len(u.split('::')[-1]) >= 10 and ('::' + u.split('::')[-1] + ' ') in c[6]))]
        for a in said[:6]:
            print('   evidence names it: %s' % show(a))
        if not votes:
            print('   no candidates (no linked caller or callee)')
        for t, why in sorted(votes.items(), key=lambda kv: -len(kv[1]))[:8]:
            print('   %2d  %s' % (len(why), show(t)))
            for y in why[:4]:
                print('         <- %s' % y)


if __name__ == '__main__':
    main()
