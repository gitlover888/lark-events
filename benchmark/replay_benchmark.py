"""Replays the page check against the hand-labelled benchmark, using saved pages (no AI, no web).

Usage: python3 benchmark/replay_benchmark.py <snapshot folder> [-v]
The snapshot folder is the unzipped "candidate-pages" artifact from the "Save candidate pages"
workflow (it holds index.json and pages/). Copies of other sites' pages aren't committed here."""
import copy, json, sys
from datetime import date
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent.parent))
import ai_picks
SNAP = next((a for a in sys.argv[1:] if not a.startswith('-')), 'snapshots')
from common import FetchError
bench = json.load(open(__import__('pathlib').Path(__file__).with_name('verification-benchmark.json')))
idx = {p['url']: p for p in json.load(open(SNAP + '/index.json'))['pages']}
today = date.fromisoformat(bench['today'])
area = bench.get('area') or {}
def page(url):
    e = idx.get(url)
    if not e or e['status'] != 'ok':
        raise FetchError(e.get('error', 'not saved') if e else 'not saved')
    return open(f"{SNAP}/pages/{e['id']}.html", encoding='utf-8').read()
rows, tp, fp, fn, tn, exp_ok = [], [], [], [], [], 0
fields = {"kept shown": 0, "removed guess": 0, "kept guess": [], "removed shown": []}
for b in bench['candidates']:
    pick = copy.deepcopy(b)
    if b['expected'] == 'experience':
        r = ai_picks.check_experience(pick, page)
        exp_ok += (r == '')
        rows.append((b['n'], 'experience', 'kept' if r == '' else r, b['title']))
        continue
    r = ai_picks.check_pick(pick, today, page, area)
    got = 'pass' if r == '' else 'fail'
    if got == 'pass' and b['expected'] == 'pass':
        for f, label in (b.get('fields') or {}).items():
            kept = bool(pick.get(f))
            if label == 'shown':
                if kept: fields['kept shown'] += 1
                else: fields['removed shown'].append((b['n'], f))
            else:
                if kept: fields['kept guess'].append((b['n'], f))
                else: fields['removed guess'] += 1
    (tp if got == 'pass' and b['expected'] == 'pass' else fp if got == 'pass' else fn if b['expected'] == 'pass' else tn).append(b['n'])
    rows.append((b['n'], b['expected'], got + ('' if r == '' else ' (' + r + ')') + (' cleared ' + ','.join(pick.get('unsupported', [])) if pick.get('unsupported') else ''), b['title']))
n = len(tp) + len(fp) + len(fn) + len(tn)
print(f"page check version {ai_picks.VERIFIER_VERSION}")
print(f"agrees with labels on {len(tp)+len(tn)} of {n}; correct passes {len(tp)}, false passes {len(fp)} {fp}, false rejections {len(fn)} {fn}, correct rejections {len(tn)}; experiences kept {exp_ok} of 4")
ok = fields['kept shown'] + fields['removed guess']
tot = ok + len(fields['kept guess']) + len(fields['removed shown'])
print(f"fields on correctly kept events: {ok} of {tot} right; guesses kept {len(fields['kept guess'])} {fields['kept guess']}, "
      f"real details removed {len(fields['removed shown'])} {fields['removed shown']}")
if '-v' in sys.argv:
    for r in rows:
        if (r[1] == 'pass') != r[2].startswith('pass') and r[1] != 'experience':
            print('  MISMATCH', r)
        elif '-vv' in sys.argv:
            print('  ', r)
