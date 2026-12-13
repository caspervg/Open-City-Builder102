#!/usr/bin/env python3
# Phase 22: the port definitions no record links to a Windows (GOG 1.1.641) function.
#   python3 -I tools/names/unlinked.py [--port PORT.tsv] [--min N] [--max N] [--out OUT.tsv]
# A definition counts as linked when any of these names it:
#   the name map (a Windows address in port-windows.tsv; regenerate with tools/names/port_windows.py first),
#   re/names/port-aliases.tsv (file + name), re/names/answers.tsv (phase 6k: any answer but open),
#   re/names/unnecessary.tsv (a rule), re/names/win-ledger.tsv (the port function column: file:line name, matched by
#   file + name since lines move), re/names/win-hand-named.tsv (hand verdicts on map-named functions). Phase 22 writes its records into answers.tsv too (tool column phase22).
# Everything else is printed (file, line, name, body lines), largest first. The host directories (ledger.PORT_ONLY:
# app, render, experimental_host, runtime) are the port's own code and are counted apart unless --host.
import argparse
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger as L  # noqa: E402

def tsv(path):
    if not os.path.exists(path):
        return []
    return [l.rstrip('\n').split('\t') for l in open(path, encoding='utf-8', errors='replace') if l.strip() and not l.startswith('#')]


def linked_keys():
    keys = collections.defaultdict(set)
    for c in tsv(os.path.join(L.N, 'port-aliases.tsv')):
        if len(c) >= 2:
            keys[(c[0], c[1])].add('alias')
    for c in tsv(os.path.join(L.N, 'win-ledger.tsv'))[1:]:
        if len(c) > 5 and c[5]:
            for part in c[5].split(';'):
                part = part.strip()
                if ':' in part and ' ' in part:
                    loc, _, name = part.partition(' ')
                    keys[(loc.rpartition(':')[0], name.strip())].add('win-ledger:' + c[4])
    for c in tsv(os.path.join(L.N, 'win-hand-named.tsv')):
        if len(c) > 2 and ' ' in c[2]:
            loc, _, name = c[2].partition(' ')
            keys[(loc.rpartition(':')[0], name.strip())].add('win-hand-named:' + c[1])
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', default=L.PORT)
    ap.add_argument('--min', type=int, default=20)
    ap.add_argument('--max', type=int, default=10 ** 9)
    ap.add_argument('--out')
    ap.add_argument('--host', action='store_true', help='list the host directories (ledger.PORT_ONLY) too')
    a = ap.parse_args()
    L.PORT = a.port
    rows = L.port_rows()
    answers = L.load_answers()
    rules = L.load_rules()
    keys = linked_keys()
    out, why = [], collections.Counter()
    for r in rows:
        if r['windows']:
            why['map'] += 1
            continue
        if L.source_dir(r['file']) in L.PORT_ONLY and not a.host:
            why['host directory (port-made)'] += 1
            continue
        k = (r['file'], r['name'])
        an = answers.get((r['file'], r['name'], r['ord']))
        if an and an['answer'] != 'open':
            why['answers:' + an['answer']] += 1
            continue
        if keys.get(k):
            why[sorted(keys[k])[0].split(':')[0]] += 1
            continue
        if L.rule_for(rules, r):
            why['rule'] += 1
            continue
        n = L.body(r['file'], r['line']).count('\n') + 1
        if a.min <= n <= a.max:
            out.append((n, r))
        else:
            why['unlinked, outside size'] += 1
    out.sort(key=lambda t: (-t[0], t[1]['file'], t[1]['line']))
    for k, v in sorted(why.items()):
        print('%-28s %6d' % (k, v), file=sys.stderr)
    print('%-28s %6d' % ('UNLINKED in size', len(out)), file=sys.stderr)
    f = open(a.out, 'w', encoding='utf-8') if a.out else sys.stdout
    for n, r in out:
        f.write('%s\t%d\t%s\t%d\n' % (r['file'], r['line'], r['name'], n))


if __name__ == '__main__':
    main()
