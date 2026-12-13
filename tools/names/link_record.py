#!/usr/bin/env python3
# Phase 22: writes a batch of hand-read links (tools/names/link_one.py, then the port body beside the Windows
# decompile) into the records the other tools read.
#   python3 -I tools/names/link_record.py BATCH.tsv
# BATCH.tsv columns: port name, kind, windows (comma list), verdict, evidence. The port definition is found by name
# among the unlinked ones (tools/names/unlinked.py; a name defined twice needs file:line in the first column).
#   kind pair      the port function IS that Windows function under another name -> port-aliases.tsv, and
#                  checked.tsv gets verdict (same / fixed / different) + evidence; '-' = compared later
#                  (OCB_COMPARE_PAIRS with tools/names/compare.py, then the verdict)
#   kind part-of   its code sits inside those Windows functions -> answers.tsv part-of
#   kind portmade  the port's own code with no Windows counterpart -> answers.tsv unnecessary, evidence = the reason
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger as L  # noqa: E402
import unlinked as U  # noqa: E402

TOOL = 'link_record.py'


def main():
    rows = L.port_rows()
    answers = L.load_answers()
    linked = {k for k, v in U.linked_keys().items() if v}
    by_name, by_loc = {}, {}
    for r in rows:
        by_name.setdefault(r['name'], []).append(r)
        by_loc['%s:%d' % (r['file'], r['line'])] = r
    aliases, checked, bad = [], [], 0
    for line in open(sys.argv[1], encoding='utf-8'):
        if not line.strip() or line.startswith('#'):
            continue
        c = line.rstrip('\n').split('\t')
        if len(c) < 5:
            print('short row:', line.strip())
            bad += 1
            continue
        who, kind, wins, verdict, evidence = c[:5]
        r = by_loc.get(who)
        if r is None:
            # by name among the definitions still unlinked; a namespace one side drops is ignored
            cands = [d for d in rows if not d['windows'] and (d['name'] == who or who.endswith('::' + d['name'])
                                                              or d['name'].endswith('::' + who))
                     and (d['file'], d['name']) not in linked
                     and answers.get((d['file'], d['name'], d['ord']), {}).get('answer', 'open') == 'open']
            r = cands[0] if len(cands) == 1 else None
        if r is None:
            print('not one unlinked definition:', who, len(cands))
            bad += 1
            continue
        ws = [w.strip().lower().zfill(8) for w in wins.split(',') if w.strip()]
        if kind == 'pair':
            aliases.append('%s\t%s\t%s\t%s (phase 22, %s)\n' % (r['file'], r['name'], ws[0], evidence, TOOL))
            if verdict in ('same', 'fixed', 'different'):
                checked.append('%s\t%s\t%s %s (phase 22)\n' % (ws[0], verdict, r['name'], evidence))
            L.put(answers, r, 'paired', ws[0], evidence, TOOL, replace=True)
        elif kind == 'part-of':
            L.put(answers, r, 'part-of', ','.join(ws), evidence, TOOL, replace=True)
            if verdict in ('fixed', 'different'):
                checked.append('%s\t%s\t%s %s (phase 22)\n' % (ws[0], verdict, r['name'], evidence))
        elif kind == 'portmade':
            L.put(answers, r, 'unnecessary', '', 'port-made: ' + evidence, TOOL, replace=True)
        else:
            print('unknown kind:', kind)
            bad += 1
    if bad:
        print('%d bad rows: nothing written' % bad)
        return 1
    with open(os.path.join(L.N, 'port-aliases.tsv'), 'a', encoding='utf-8') as f:
        f.writelines(aliases)
    with open(os.path.join(L.N, 'checked.tsv'), 'a', encoding='utf-8') as f:
        f.writelines(checked)
    L.save_answers(answers)
    print('written: %d pairs, %d checked rows' % (len(aliases), len(checked)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
