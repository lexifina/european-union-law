"""Append acts with their status, in force or ended, on top of the published main; nothing before them is changed.

    python -X utf8 append_ended.py <acts.jsonl> --repo <clone> --held <held.json> --corrections <corr.json> --day YYYY-MM-DD

As append_acts.py (same messages, folders and tables), with two additions. An act the source says has ended gets a second
commit on the day after its last day in force (`Kind: end`), which removes its articles; its folder keeps a README.md
that says so, and data/acts.json records the end. A corrigendum whose wrong words stand in an article this record holds
is a `Kind: correction` commit on the day the act took effect.
"""
import argparse, csv, hashlib, io, json, re, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
for x in ('acts',): ap.add_argument(x)
for x in ('--repo', '--held', '--corrections', '--day', '--tools'): ap.add_argument(x)
a = ap.parse_args()
repo = Path(a.repo).resolve()
sys.path[:0] = [str(repo / 'tools') if (repo / 'tools').exists() else a.tools, a.tools or str(HERE)]
import build as B, append as A, append_acts as AA
from plan_acts import place as _place
git = AA.git
place = lambda c: (lambda m: _place(c, m.group(1), m.group(2)) if m else None)(re.match(r'^([1-5])\d{4}([A-Z])', c))
raw = Path(a.acts).read_bytes()
acts = [json.loads(x) for x in raw.decode('utf-8').splitlines() if x.strip()]
held = json.loads(Path(a.held).read_text(encoding='utf-8')); corr = json.loads(Path(a.corrections).read_text(encoding='utf-8'))
head = git(repo, 'rev-parse', 'main').strip()
if head != git(repo, 'rev-parse', 'origin/main').strip(): raise SystemExit('main is not origin/main')
head_ct, head_tz = git(repo, 'log', '-1', '--format=%ct %ci', 'main').split()[0::3]
show = lambda p: git(repo, 'show', 'main:' + p)
paths_doc = json.loads(show('data/paths.json')); versions_doc = json.loads(show('data/versions.json')); laws_rows = AA.read_laws(repo)
by_celex = {}
for r in laws_rows:
    m = re.search(r'CELEX:([^&/]+)', r['url'] or '')
    if m: by_celex.setdefault(m.group(1), r['key'])
laws = {r['key']: {k: (r[k] or None) for k in ('label', 'kind', 'title', 'enacted', 'published', 'url')} for r in laws_rows}
old_keys = set(laws); taken = set(paths_doc['paths'].values()) | set(paths_doc['paths'])
for act in acts:
    if act['slug'] in taken or act['path'] in taken: raise SystemExit(act['slug'] + ': already in the repository')
    number = act['short'].split(' ')[-1]
    if act['first_law']:
        key = AA.law_key_for(act['celex'], by_celex, place)
        laws.setdefault(key, {'label': AA.label_of(act['title'], number, act['short']), 'kind': 'law', 'title': act['title'],
                              'enacted': act.get('enacted'), 'published': None, 'url': AA.EURLEX + act['celex']})
        act['first_law'] = key
    keys = []
    for e in act['earlier_laws']:
        key = AA.law_key_for(e['celex'], by_celex, place)
        if key not in laws:
            p = place(e['celex']); fb = p[2] if p else f'CELEX {e["celex"]}'; t = e.get('title') or ''
            lab = AA.label_of(t, fb.split(' ')[-1], fb) if t else fb
            laws[key] = {'label': lab, 'kind': 'law', 'title': t or lab, 'enacted': e.get('date') or None, 'published': None, 'url': AA.EURLEX + e['celex']}
        if key not in keys: keys.append(key)
    act['earlier_laws'] = keys
c = {'country': AA.COUNTRY, 'laws': laws, 'acts': acts, 'sources': [], 'applies': [], '_docs_date': a.day}
errs = B.validate(c)
if errs: raise SystemExit('problems:\n  ' + '\n  '.join(errs[:40]))
plan = B.plan(c); assert len(plan) == len(acts) and all(x['kind'] == 'start' for x in plan)
committer = ('Lexifina', 'european-union-law@lexifina.com'); pub = (AA.PUBLISHER['name'], AA.PUBLISHER['email'])
clock = B.Clock('Europe/Brussels'); w = A.Appender(repo, head, int(head_ct), head_tz); log = []; docs = {}
def readme(x):
    v = x['versions'][0]
    if not x['end']: return AA.readme(x)
    by = f' The source names as ending it: {", ".join(x["ended_by"])}.' if x['ended_by'] else ''
    return (f'# {x["title"]}\n\n{x["short"]} · no longer in force · <{x["url"]}>\n\nIn force from {v["from"]} to {x["last_day"]}, as the Publications Office '
            f'records it.{by} Its articles are not in this folder now; the text it had is in the history:\n`python tools/on.py {x["last_day"]} {x["slug"]}`.\n'
            + (f'\n{v["note"]}\n' if v.get('note') else ''))
for p in plan:
    act, v = p['act'], p['version']
    author, msg, tr = B.start_message(c, p)
    if act['lang'] != 'en': tr.append(f'Language: {act["lang"]}')
    tr.append(f'Act-path: {act["path"]}'); B.check_trailers(tr)
    files = {f'{act["path"]}/{k}.md': u['text'] for k, u in v['units'].items()}
    files[f'{act["path"]}/README.md'] = readme(act)
    w.commit(author, clock.stamp(p['day']), committer, '\n'.join(msg).rstrip('\n') + '\n\n' + '\n'.join(tr) + '\n', files)
    log.append((p['day'], 'start', act.get('first_law') or '', act['slug'], len(files) - 1))
    if act['end']:
        how = f'The source names as ending it: {", ".join(act["ended_by"])}.' if act['ended_by'] else 'The source names no act as ending it.'
        body = [B.short_subject(f'{act["short"]}: no longer in force from {act["end"]}'), '',
                *B.wrap(f'The Publications Office gives {act["last_day"]} as the last day this act was in force, so its articles leave the record the day after. {how}'), '']
        tr = ['Kind: end', f'In-force: {act["end"]}', f'Act: {act["short"]}', f'Provisions: {len(v["units"])}', f'Source: {act["url"]}', f'Act-path: {act["path"]}']
        B.check_trailers(tr)
        w.commit(pub, clock.stamp(act['end']), committer, '\n'.join(body) + '\n' + '\n'.join(tr) + '\n', {f: None for f in files if not f.endswith('/README.md')})
        log.append((act['end'], 'end', '', act['slug'], len(files) - 1))
last = {}
for f in corr['apply']:
    sup = next(h for h in git(repo, 'log', '--format=%H', 'main', '--', f['path'], *[q for q in [f['slug']]]).split() if git(repo, 'log', '-1', '--format=%(trailers:key=Kind,valueonly)', h).strip() not in ('documentation', 'correction'))
    fl = {n: last.get(n) or t for n, t in f['files'].items()}
    for n in list(fl):
        for x, y in f['pairs']: fl[n] = fl[n].replace(x, y) if n in last else f['files'][n]
        last[n] = fl[n]
    said = '; '.join(f"for '{x}' read '{y}'" for x, y in f['pairs'])
    tr = ['Kind: correction', f'In-force: {f["frm"]}', f'Corrects: {f["slug"]} {f["frm"]}..', f'Supersedes: {sup}', f'Reason: corrigendum {f["celex"]} published in the Official Journal',
          f'Source: {AA.EURLEX}{f["celex"]}', f'Act: {f["short"]}', f'Act-path: {f["path"]}'] + [f'Files: {n}' for n in sorted(fl)]
    w.commit(committer, clock.stamp(f['frm']), committer, '\n'.join([B.short_subject(f'{f["short"]}: corrected by corrigendum {f["celex"]}'), '', *B.wrap(said + '.'), '']) + '\n' + '\n'.join(tr) + '\n', fl)
    log.append((f['frm'], 'correction', '', f['slug'], len(fl)))
# tables
paths_doc['paths'].update({x['slug']: x['path'] for x in acts}); docs['data/paths.json'] = json.dumps(paths_doc, ensure_ascii=False, indent=1) + '\n'
versions_doc['acts'] += [{'slug': x['slug'], 'short': x['short'], 'title': x['title'], 'url': x['url'], **({'ended': x['end']} if x['end'] else {}),
                          'versions': [{'from': v['from'], 'units': len(v['units']), 'source_url': v['source_url'], 'sha256': None} for v in x['versions']]} for x in acts]
docs['data/versions.json'] = json.dumps(versions_doc, ensure_ascii=False, indent=1) + '\n'
rows = []
for x in acts:
    how = 'repealed' if x['ended_by'] else 'expired'
    r = {'slug': x['slug'], 'path': x['path'], 'short': x['short'], 'celex': x['celex'], 'enacted': x['enacted'], 'in_force': x['versions'][0]['from'], 'status': how if x['end'] else 'in force'}
    if x['end']: r[how] = x['end']; r['last_day'] = x['last_day']
    if x['end'] and x['ended_by']: r['repealed_by'] = ', '.join(x['ended_by'])
    rows.append(r)
docs['data/acts.json'] = '{\n "note": "The acts appended on ' + a.day + ' with the status the Publications Office gives them. The acts before them were all listed in force when added; they are not in this file.",\n "acts": [\n  ' + ',\n  '.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n ]\n}\n'
days = {}
for d, k, law, s, n in log:
    if law: days.setdefault(law, []).append(d)
out = []
for r in laws_rows:
    if r['key'] in days: r = {**r, 'in_force_days': ' '.join(sorted(set(r['in_force_days'].split()) | set(days[r['key']]))), 'commits': str(int(r['commits'] or 0) + len(days[r['key']]))}
    out.append(r)
for key in sorted(set(laws) - old_keys):
    l = laws[key]; out.append({'key': key, 'label': l['label'], 'kind': l['kind'], 'title': l.get('title') or '', 'enacted': l.get('enacted') or '', 'published': '',
                               'in_force_days': ' '.join(sorted(set(days.get(key, [])))), 'commits': str(len(days.get(key, []))), 'url': l.get('url') or ''})
out.sort(key=lambda r: (r['published'] or r['enacted'] or '9999', r['enacted'] or '9999', r['key']))
buf = io.StringIO(); wr = csv.DictWriter(buf, fieldnames=list(laws_rows[0]), lineterminator='\n'); wr.writeheader(); wr.writerows(out); docs['data/laws.csv'] = buf.getvalue()
buf = io.StringIO(); csv.writer(buf, lineterminator='\n').writerows([*l, 'main'] for l in log); docs['data/commits.csv'] = show('data/commits.csv') + buf.getvalue()
sha = hashlib.sha256(raw).hexdigest(); docs['data/corpus.sha256'] = show('data/corpus.sha256') + f'{sha}  corpus.d/{a.day}-acts.jsonl\n'
# what is still missing: earlier list less the acts now held, and this comparison's list
old = json.loads(show('data/pending.json')); now = {x['celex'] for x in acts}; seen = {y for v in held.values() for y in v}
pend = {k: [y for y in v if y not in now and y not in seen] for k, v in old['acts'].items()}
docs['data/pending.json'] = json.dumps({'note': 'Acts this record does not hold, by reason, as CELEX numbers. "acts": listed in force by the source on 2026-12-07. "compared": from the comparison of ' + a.day + ' with a second collection; most of these have no stated status, so they are not added as law in force.',
    'as_of': a.day, 'acts': {k: v for k, v in pend.items() if v}, 'compared': {**held, **corr['held']}}, ensure_ascii=False, indent=1) + '\n'
n_on = sum(not x['end'] for x in acts); n_end = len(acts) - n_on; n_corr = len(corr['apply']); n_pend = sum(map(len, pend.values())); n_cmp = sum(map(len, held.values())) + sum(map(len, corr['held'].values()))
rd = show('README.md'); m = re.search(r'^Also in this record: the current text of (\d+) more acts in force:[^\n]*$', rd, re.M); para = m.group(0)
para = para.replace(re.search(r'`data/pending\.json`[^\n]*$', para).group(0), '').rstrip() + (f'\n\nAdded on {a.day}: {len(acts)} acts, mostly of 2004 to 2016. {n_on} are in force. {n_end} have ended: each is in the record from its first day to the last day the Publications Office gives it, '
    f'and then its articles are removed, so they are in the history and not among the files of today; `data/acts.json` gives the status and dates of each. '
    f'Acts added as published do not carry later amendments, and say so. {n_corr} corrigenda were applied. `data/pending.json` lists what is not held, and why: {n_pend} acts listed in force on 2026-12-07, and {n_cmp} acts and corrigenda from the comparison of {a.day}, most of them because the source does not say whether they are still in force.')
docs['README.md'] = rd[:m.start()] + para + rd[m.end():]
cj = json.loads(show('corpus.json')); m = re.match(r'(\d+) acts, (\d+) dated versions', cj['coverage'])
newest = max(x['versions'][0]['from'] for x in acts)
cj.update(acts=cj['acts'] + len(acts), history_from='1952-02-20', record_to='2026-12-07', checked_on=a.day)
cj['coverage'] = f'{cj["acts"]} acts ({n_end} of them no longer in force), {int(m.group(2)) + len(acts)} dated versions from 1952-02-20 to {max(newest, "2026-12-07")}'
cj['record_note'] = ('Publisher: Publications Office of the European Union (EUR-Lex). The list of acts in force was last compared in full on 2026-12-07; '
                     f'acts added on {a.day} were checked for status that day. Acts whose status the source does not state are not held (data/pending.json).')
docs['corpus.json'] = json.dumps(cj, ensure_ascii=False, indent=1) + '\n'
hl = lambda h: ''.join(f'- {k}: {len(v)} ({", ".join(v[:6])}{", ..." if len(v) > 6 else ""})\n' for k, v in h.items())
n_am = sum('those changes are not in this record' in (x['versions'][0]['note'] or '') for x in acts); n_cons = sum(not x['first_law'] for x in acts); lg = {l: sum(x['lang'] == l for x in acts) for l in ('fr', 'de')}
docs['REPRODUCE.md'] = show('REPRODUCE.md').rstrip('\n') + f'''

## Acts appended on {a.day}, with their status

{len(acts)} acts the record did not hold, on top of `{head[:12]}`: {n_on} in force and {n_end} that have ended. They come from a comparison
with a second collection of the Official Journal's acts, mostly of 2004 to 2016. Nothing before them was changed.

- Status: for every act, the Publications Office's own record (Cellar, SPARQL service, {a.day}): whether it is in force, its first
  day and its last day. An act is added as in force only if that record says so. An act that has ended is added with its first
  day and leaves the record on the day after its last day (`Kind: end`). 9999-12-31 is the source's mark for no end and
  1001-01-01 for an unknown day; neither is used as a date.
- Text: the articles, from the Official Journal's XML (Formex 4), read by `tools/formex.py`, or from the web text, read by
  `tools/webtext.py`. An act in force with a consolidated version has the latest one ({n_cons} acts). The others are as published;
  {n_am} of them were amended later, and their commits say that those changes are not here.
- Language: {lg['fr']} acts are in French and {lg['de']} in German, where the source has no English text.
- Where the source also gives an earlier day, before the act was made, from which it has effect, the act is dated by its entry into
  force and its commit names the earlier day.
- Signatures, recitals, footnotes and annexes are not recorded, as for every act here.
- Corrigenda: {n_corr} are applied, where the words they replace stand exactly in an article this record holds (`Kind: correction`).
- `corpus.json`: `history_from` was 1001-01-01, the source's mark for an unknown day; the earliest real day in the record is
  1952-02-20. `checked_on` was earlier than the newest text.
- Checks: 90 of the new acts, taken at random, were compared with the source's web text: all but one of their 2,409 lines stand
  in it word for word, and that one differs only in how a list is laid out. 79 acts already held were read again from XML
  and agree with the published articles, apart from line breaks, empty footnote marks, a chapter heading at the end of an
  article, and Regulation 198/2009, where the published Article 2 also holds the text of Article 3.
- Corpus part: `corpus.d/{a.day}-acts.jsonl`, sha256 `{sha}` ({len(raw)} bytes).

Not added:

{hl(held)}{hl(corr['held'])}'''
st = show('STRUCTURE.md'); docs['STRUCTURE.md'] = st.replace('Each article is one file (`art-001.md`); each act folder has a `README.md` listing its provisions.', 'Each article is one file (`art-001.md`); each act folder has a `README.md` listing its provisions. The folder of an act that has ended\nholds only that `README.md`, which gives its dates; its articles are in the history, and `data/acts.json` records its end.')
assert docs['STRUCTURE.md'] != st
for n in ('formex.py', 'webtext.py', 'append_ended.py'): docs['tools/' + n] = (HERE / n).read_text(encoding='utf-8').replace('\r\n', '\n')
w.commit(committer, f'{int(time.time())} +0000', committer, f'Documentation, tables and tools for the acts appended on {a.day}\n\n{len(acts)} acts ({n_on} in force, {n_end} ended) and {n_corr} corrigenda on top of {head[:12]}; corpus part sha256 {sha}.\n\nKind: documentation\nIn-force: {a.day}\n', docs)
w.finish()
print(json.dumps(dict(head=head, main=git(repo, 'rev-parse', 'main').strip(), acts=len(acts), in_force=n_on, ended=n_end, corr=n_corr, commits=len(log) + 1, laws_new=len(set(laws) - old_keys), pending=n_pend, compared=n_cmp)))
