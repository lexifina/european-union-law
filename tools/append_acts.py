"""Append acts main does not hold yet, each as one block on top of the published main; nothing is rewritten.

    python -X utf8 append_acts.py <acts.jsonl> --repo <clone of the published repository> --docs-date YYYY-MM-DD
                                  --retrieved YYYY-MM-DD [--dry-run]

<acts.jsonl> holds one act per line, in the corpus form of tools/SCHEMA.md with three more fields: `path` (the act's
folder, <kind>/<year>/<number>), `celex` and `lang`; each act has one version. `first_law` names the act itself when the
text is the act as published in the Official Journal; `earlier_laws` lists {celex, title, date} for the act and every
amending act and corrigendum its consolidated version names (first version credited to the publisher).

Each act gets one commit, made as tools/build.py makes an act's first commit (author, message, trailers, noon
Europe/Brussels on its in-force day), with its files in its folder. Committer dates go on from the published head, one
second per commit, as in tools/append.py. A documentation commit is appended last: the act READMEs, data/paths.json,
data/versions.json, data/laws.csv and data/commits.csv extended (rows already there are kept as they are), and a section
of REPRODUCE.md for this append. New tags: <act id>/<day> and law/<key>; tags that exist are never moved.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path

PUBLISHER = {'name': 'Publications Office of the European Union (EUR-Lex)',
             'email': 'eur-lex@publications.europa.eu.invalid'}
COUNTRY = {'code': 'EU', 'name': 'European Union', 'slug': 'european-union', 'lang': 'en', 'tz': 'Europe/Brussels',
           'future_branch': 'future', 'publisher': PUBLISHER}
EURLEX = 'https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:'

SMALL = {'of', 'the', 'and', 'on', 'for', 'in', 'to', 'by', 'with', 'from', 'a', 'an', 'at', 'as', 'or', 'into',
         'between', 'concerning', 'laying', 'down', 'amending', 'establishing', 'its', 'their', 'under'}
UPPER = {'EU', 'EC', 'EEC', 'EAEC', 'ECSC', 'EEA', 'EFTA', 'CFSP', 'JHA', 'ECB', 'EP', 'EIB', 'GATT', 'WTO', 'UN', 'UK',
         'USA', 'OJ', 'EURATOM', 'II', 'III', 'IV', 'VI', 'VII', 'VIII', 'IX', 'XI', 'XII', 'ACP', 'OECD', 'NATO', 'PLO',
         'EUMS', 'EUSR', 'SRB', 'EMA', 'ESMA', 'EBA', 'EIOPA', 'TFEU', 'TEU'}


def smart_case(s: str) -> str:
    """A title the source prints in capitals, in sentence case for a label; other titles unchanged."""
    letters = [ch for ch in s if ch.isalpha()]
    if not letters or sum(ch.isupper() for ch in letters) / len(letters) < 0.8:
        return s
    out = []
    for i, w in enumerate(s.split(' ')):
        core = w.strip('()[],;:.')
        if core.upper() in UPPER or any(ch.isdigit() for ch in core) or (
                '-' in core and all(x.upper() in UPPER for x in core.split('-'))):
            out.append(w if core.upper() != 'EURATOM' else w.replace(core, 'Euratom'))
        elif core.lower() == 'no':
            out.append(w.replace(core, 'No'))
        elif i and core.lower() in SMALL:
            out.append(w.lower())
        else:
            out.append(w[:1].upper() + w[1:].lower() if not w.startswith('(') else '(' + w[1:2].upper() + w[2:].lower())
    return ' '.join(out)


def label_of(title: str, number: str, short: str) -> str:
    """'Council Implementing Regulation (EU) 2017/2459' from a title: the designation, before the date or the body.
    A title with no designation (a long description) gives the act's short citation instead."""
    title = re.sub(r'[<>\n]', '', title).strip()  # a git author name cannot hold < or >
    t = re.sub(r'^\d{2,4}/\d+/[A-Za-z]+:\s*', '', title).strip()      # '2002/360/EC: Commission Decision of ...'
    t = re.split(r'\s+(?:of|OF)\s+\d{1,2}(?:\.|\s)', t, maxsplit=1)[0]    # ' of 13 May 2002', ' of 9.9.1997'
    t = re.split(r'\s+OF THE\s+', t, maxsplit=1)[0] if t.isupper() else t
    t = smart_case(t).strip(' ,;:')
    if re.search(r'\d', t) and len(t) <= 100:
        return t
    if t and not re.search(r'\d', t) and len(t) <= 60:
        return f'{t} {number}'
    return short


def law_key_for(celex: str, by_celex: dict, place) -> str:
    if celex in by_celex:
        return by_celex[celex]
    p = place(celex)
    if p:
        return p[0]
    return 'celex-' + re.sub(r'[^a-z0-9]+', '-', celex.lower()).strip('-')


def read_laws(repo: Path) -> list[dict]:
    return list(csv.DictReader(io.StringIO(git(repo, 'show', 'main:data/laws.csv'))))


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(['git', *args], cwd=repo, capture_output=True, text=True, encoding='utf-8')
    if r.returncode:
        raise SystemExit(f'git {" ".join(args[:3])} failed: {r.stderr.strip()}')
    return r.stdout


def readme(a: dict) -> str:
    v = a['versions'][0]
    rows = [f'# {a["title"]}', '', f'{a["short"]} · 1 versions, from {v["from"]} (latest in force: {v["from"]})'
            + (f' · <{a["url"]}>' if a.get('url') else ''), '']
    if v.get('note'):
        rows += [v['note'], '']
    rows += ['| Provision | File | Changes | Last changed |', '| --- | --- | ---: | --- |']
    for k in sorted(v['units']):
        rows.append(f'| {v["units"][k]["label"]} | [{k}.md]({k}.md) | 0 |  |')
    return '\n'.join(rows) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('acts')
    ap.add_argument('--repo', required=True)
    ap.add_argument('--docs-date', required=True)
    ap.add_argument('--retrieved', required=True)
    ap.add_argument('--held', help='JSON {reason: [celex, ...]}: acts left out of this append, for REPRODUCE.md')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    repo = Path(a.repo).resolve()
    sys.path.insert(0, str(repo / 'tools'))
    import build as B  # noqa: E402  (the repository's own builder)
    import append as A  # noqa: E402
    import check_repo as K  # noqa: E402
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from plan_acts import place as _place  # noqa: E402  (as shipped in tools/)
    except ImportError:
        from plan import place as _place  # noqa: E402

    def place(celex: str):
        m = re.match(r'^([1-4])\d{4}([A-Z])', celex)
        return _place(celex, m.group(1), m.group(2)) if m else None

    raw = Path(a.acts).read_bytes()
    acts = [json.loads(x) for x in raw.decode('utf-8').splitlines() if x.strip()]
    held = json.loads(Path(a.held).read_text(encoding='utf-8')) if a.held else {}

    if git(repo, 'status', '--porcelain', '--untracked-files=no').strip():
        raise SystemExit(f'{repo} has uncommitted changes')
    head = git(repo, 'rev-parse', 'main').strip()
    origin = git(repo, 'rev-parse', 'origin/main').strip()
    if head != origin:
        raise SystemExit(f'main {head[:12]} is not origin/main {origin[:12]}')
    head_ct, head_tz = git(repo, 'log', '-1', '--format=%ct %ci', 'main').split()[0::3]

    paths_doc = json.loads(git(repo, 'show', 'main:data/paths.json'))
    held_paths = paths_doc['paths']
    versions_doc = json.loads(git(repo, 'show', 'main:data/versions.json'))
    laws_rows = read_laws(repo)
    by_celex = {}
    for r in laws_rows:
        m = re.search(r'CELEX:([^&/]+)', r['url'] or '')
        if m:
            by_celex.setdefault(m.group(1), r['key'])
    laws = {r['key']: {'label': r['label'], 'kind': r['kind'], 'title': r['title'], 'enacted': r['enacted'] or None,
                       'published': r['published'] or None, 'url': r['url'] or None} for r in laws_rows}
    old_keys = set(laws)
    taken = set(held_paths.values()) | set(held_paths) | {x['slug'] for x in versions_doc['acts']}

    # Laws for each act: the act itself (as enacted) or the acts its consolidated version names.
    for act in acts:
        if act['slug'] in taken or act['path'] in taken:
            raise SystemExit(f'{act["slug"]}: already in the repository')
        number = act['short'].split(' ')[-1]
        if act['first_law']:
            key = law_key_for(act['celex'], by_celex, place)
            if key not in laws:
                laws[key] = {'label': label_of(act['title'], number, act['short']), 'kind': 'law', 'title': act['title'],
                             'enacted': act.get('enacted'), 'published': None, 'url': EURLEX + act['celex']}
            act['first_law'] = key
        keys = []
        for e in act['earlier_laws']:
            key = law_key_for(e['celex'], by_celex, place)
            if key not in laws:
                p = place(e['celex'])
                num = p[2].split(' ')[-1] if p else e['celex']
                title = e.get('title') or ''
                fallback = p[2] if p else f'CELEX {e["celex"]}'
                label = label_of(title, num, fallback) if title else fallback
                laws[key] = {'label': label, 'kind': 'law', 'title': title or label,
                             'enacted': e.get('date') if e.get('date') and B._is_date(e['date']) else None,
                             'published': None, 'url': EURLEX + e['celex']}
            if key not in keys:
                keys.append(key)
        act['earlier_laws'] = keys
    c = {'country': COUNTRY, 'laws': laws, 'acts': acts, 'sources': [], 'applies': [], '_docs_date': a.docs_date}
    errs = B.validate(c)
    if errs:
        raise SystemExit('problems:\n  ' + '\n  '.join(errs[:40]))
    if any(v['from'] > a.docs_date for x in acts for v in x['versions']):
        raise SystemExit('a version is in force after --docs-date')

    commits = B.plan(c)
    assert all(x['kind'] == 'start' for x in commits) and len(commits) == len(acts)
    planned = []
    for x in commits:
        author, msg, trailers = B.start_message(c, x)
        act, v = x['act'], x['version']
        if act['lang'] != 'en':
            trailers.append(f'Language: {act["lang"]}')
        trailers.append(f'Act-path: {act["path"]}')
        B.check_trailers(trailers)
        files = {f'{act["path"]}/{k}.md': u['text'] for k, u in v['units'].items()}
        planned.append({'x': x, 'author': author, 'files': files,
                        'text': '\n'.join(msg).rstrip('\n') + '\n\n' + '\n'.join(trailers) + '\n'})
    existing_tags = set(git(repo, 'tag', '--list').split())
    summary = {'head': head, 'acts': len(acts), 'commits': len(planned) + 1,
               'files': sum(len(p['files']) for p in planned), 'laws_new': len(set(laws) - old_keys)}
    if a.dry_run:
        print(json.dumps(summary, indent=1))
        print(planned[0]['author'], planned[0]['text'], sep='\n')
        return

    committer = ('Lexifina', f'{COUNTRY["slug"]}-law@lexifina.com')
    clock = B.Clock(COUNTRY['tz'])
    w = A.Appender(repo, head, int(head_ct), head_tz)
    tags: dict[str, int] = {}
    log = []
    for p in planned:
        x = p['x']
        mark = w.commit(p['author'], clock.stamp(x['day']), committer, p['text'], p['files'])
        tags.setdefault(f'{x["act"]["slug"]}/{x["day"]}', mark)
        if x['act'].get('first_law'):
            tags.setdefault(f'law/{x["act"]["first_law"]}', mark)
        log.append({'day': x['day'], 'kind': 'start', 'law': x['act'].get('first_law'), 'acts': [x['act']['slug']],
                    'units': len(p['files']), 'branch': 'main'})

    # ---- documentation commit: every table extended, nothing already there changed
    docs: dict[str, str] = {}
    for act in acts:
        docs[f'{act["path"]}/README.md'] = readme(act)
    paths_doc['paths'].update({act['slug']: act['path'] for act in acts})
    docs['data/paths.json'] = json.dumps(paths_doc, ensure_ascii=False, indent=1) + '\n'
    versions_doc['acts'] += [{'slug': x['slug'], 'short': x['short'], 'title': x['title'], 'url': x.get('url'),
                              'versions': [{'from': v['from'], 'units': len(v['units']), 'source_url': v.get('source_url'),
                                            'sha256': None} for v in x['versions']]} for x in acts]
    docs['data/versions.json'] = json.dumps(versions_doc, ensure_ascii=False, indent=1) + '\n'
    days: dict[str, list[str]] = {}
    for e in log:
        if e['law']:
            days.setdefault(e['law'], []).append(e['day'])
    rows = []
    for r in laws_rows:
        if r['key'] in days:
            ds = sorted(set(r['in_force_days'].split()) | set(days[r['key']]))
            r = {**r, 'in_force_days': ' '.join(ds), 'commits': str(int(r['commits'] or 0) + len(days[r['key']]))}
        rows.append(r)
    for key in sorted(set(laws) - old_keys):
        law = laws[key]
        ds = sorted(set(days.get(key, [])))
        rows.append({'key': key, 'label': law['label'], 'kind': law['kind'], 'title': law.get('title') or '',
                     'enacted': law.get('enacted') or '', 'published': law.get('published') or '',
                     'in_force_days': ' '.join(ds), 'commits': str(len(days.get(key, []))), 'url': law.get('url') or ''})
    rows.sort(key=lambda r: (r['published'] or r['enacted'] or '9999', r['enacted'] or '9999', r['key']))
    buf = io.StringIO()
    wr = csv.DictWriter(buf, fieldnames=['key', 'label', 'kind', 'title', 'enacted', 'published', 'in_force_days',
                                         'commits', 'url'], lineterminator='\n')
    wr.writeheader()
    wr.writerows(rows)
    docs['data/laws.csv'] = buf.getvalue()
    commits_csv = git(repo, 'show', 'main:data/commits.csv')
    buf = io.StringIO()
    cw = csv.writer(buf, lineterminator='\n')
    for e in log:
        cw.writerow([e['day'], e['kind'], e['law'] or '', ' '.join(e['acts']), e['units'], e['branch']])
    docs['data/commits.csv'] = commits_csv + buf.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    part = f'corpus.d/{a.docs_date}-acts.jsonl'
    docs['data/corpus.sha256'] = git(repo, 'show', 'main:data/corpus.sha256') + f'{sha}  {part}\n'
    docs['tools/append_acts.py'] = Path(__file__).read_text(encoding='utf-8').replace('\r\n', '\n')
    here = Path(__file__).resolve().parent
    docs['tools/plan_acts.py'] = ((here / 'plan_acts.py') if (here / 'plan_acts.py').exists() else (here / 'plan.py')) \
        .read_text(encoding='utf-8').replace('\r\n', '\n')
    if held:
        docs['data/pending.json'] = json.dumps({'note': 'Acts in force that the source lists and this record does not '
                                                'hold yet, by reason, as CELEX numbers.', 'as_of': a.docs_date,
                                                'acts': held}, ensure_ascii=False, indent=1) + '\n'

    # README: the count of acts beyond the named ones, by kind (the one generated paragraph that changes).
    kinds_all: dict[str, int] = {}
    for x in acts:
        kinds_all[x['path'].split('/')[0]] = kinds_all.get(x['path'].split('/')[0], 0) + 1
    rd = git(repo, 'show', 'main:README.md')
    m_old = re.search(r'^Also in this record: the current text of (\d+) more regulations and directives in force '
                      r'\((\d+) directives, (\d+) regulations\)[^\n]*$', rd, flags=re.M)
    if not m_old:
        raise SystemExit('README: the "Also in this record" paragraph is not where it was')
    more, dirs, regs = (int(g) for g in m_old.groups())
    regs += kinds_all.get('regulation', 0)
    dirs += kinds_all.get('directive', 0)
    dec = kinds_all.get('decision', 0)
    agr = kinds_all.get('agreement', 0)
    aba = kinds_all.get('agreement-body-act', 0)
    rest = len(acts) - kinds_all.get('regulation', 0) - kinds_all.get('directive', 0) - dec - agr - aba
    n_other_lang = sum(1 for x in acts if x['lang'] != 'en')
    para = (f'Also in this record: the current text of {more + len(acts)} more acts in force: {regs} regulations, '
            f'{dirs} directives, {dec} decisions, {agr} international agreements, {aba} acts of bodies set up by '
            f'agreements and {rest} others (ECB guidelines, rules of procedure, CFSP and JHA acts, ECSC acts and acts of '
            "the Member States' representatives). Each is in its latest consolidated version or, if it has none, as "
            'published in the Official Journal, filed by kind, year and number (`regulation/<year>/<number>/`, '
            '`decision/<year>/<number>/`, ...); `data/paths.json` maps each act id to its folder. '
            f'{n_other_lang} are in French or German, where the Publications Office has no English text. '
            f'`data/pending.json` lists the {sum(len(v) for v in held.values())} acts in force not yet held, and why.')
    docs['README.md'] = rd[:m_old.start()] + para + rd[m_old.end():]

    corpus = json.loads(git(repo, 'show', 'main:corpus.json'))
    n_old = corpus['acts']
    m = re.match(r'(\d+) acts, (\d+) dated versions from (\S+) to (\S+)', corpus['coverage'])
    corpus['acts'] = n_old + len(acts)
    last = max([m.group(4)] + [v['from'] for x in acts for v in x['versions']])
    corpus['coverage'] = f'{corpus["acts"]} acts, {int(m.group(2)) + len(acts)} dated versions from {m.group(3)} to {last}'
    docs['corpus.json'] = json.dumps(corpus, ensure_ascii=False, indent=1) + '\n'

    kinds: dict[str, int] = {}
    for x in acts:
        kinds[x['path'].split('/')[0]] = kinds.get(x['path'].split('/')[0], 0) + 1
    rep = git(repo, 'show', 'main:REPRODUCE.md')
    rows_md = '\n'.join(f'| `{x["slug"]}` | {x["title"]} | 1 | {x["versions"][0]["from"]} to {x["versions"][0]["from"]} |'
                        for x in acts)
    lines = rep.split('\n')
    last_row = max(i for i, l in enumerate(lines) if l.startswith('| `'))
    lines.insert(last_row + 1, rows_md)
    rep = '\n'.join(lines)
    n_cons = sum(1 for x in acts if not x['first_law'])
    n_amended = sum(1 for x in acts if x['first_law'] and 'no consolidated text' in (x['versions'][0].get('note') or ''))
    n_dated = sum(1 for x in acts if 'dated by the date of the act' in (x['versions'][0].get('note') or ''))
    n_lang = {lg: sum(1 for x in acts if x['lang'] == lg) for lg in sorted({x['lang'] for x in acts} - {'en'})}
    n_pre = sum(1 for e in log if e['day'] < '1970-01-01')
    n_table = sum(1 for x in acts if any('>TABLE>' in u['text'] or '>PIC FILE' in u['text']
                                         for u in x['versions'][0]['units'].values()))
    held_lines = ''.join(f'- {reason}: {len(cs)} ({", ".join(cs[:8])}{", ..." if len(cs) > 8 else ""})\n'
                         for reason, cs in held.items())
    kind_list = ', '.join(f'{n} {k}' for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
    lang_names = {'fr': 'French', 'de': 'German'}
    rep = rep.rstrip('\n') + f'''

## Acts appended on {time.strftime('%Y-%m-%d', time.gmtime())}

{len(acts)} acts in force that the record did not hold were appended to `main` at `{head[:12]}`, one commit each, and
nothing before them was changed. They are every binding act the Publications Office's Cellar repository lists as in
force on {a.retrieved} and this record lacked, except those listed below: {kind_list}.

- Source: the Publications Office of the European Union, Cellar (EUR-Lex documents), English XHTML, retrieved
  {a.retrieved}; acts in force and entry-into-force dates from Cellar's SPARQL service.
- Folders: `<kind>/<year>/<number>/`, as `data/paths.json` maps each act id. Regulations, directives, decisions, CFSP and
  JHA acts and ECSC acts use the year and number of their CELEX number. Agreements (CELEX sector 2, type A), acts of
  bodies set up by agreements (sector 2, type D), acts of the Member States' representatives (sector 4), ECB
  guidelines, institutional acts (rules of procedure), concentration decisions and acts with a five-digit or
  page-suffixed CELEX number keep the CELEX number as written, and are cited by it.
- First version: an act the source has no consolidated text of is the act as published in the Official Journal,
  credited to the act itself and dated by its entry into force as Cellar records it ({len(acts) - n_cons} acts). An
  act with a consolidated version is its latest consolidated version on {a.retrieved}, dated by that version's date and
  credited to the publisher as the oldest version available, naming the act and every amending act and corrigendum the
  version lists ({n_cons} acts).
- {n_amended} acts published as enacted have later amending acts that Cellar names but no consolidated text; each
  commit says so and names them, and their changes are not yet in this record.
- {n_dated} acts have no usable entry-into-force date in Cellar (none, or 1001-01-01): each is dated by the date of the
  act itself, and its commit says so.
- {', '.join(f'{n} acts are in {lang_names.get(lg, lg)}' for lg, n in n_lang.items()) or 'No act is in another language'}: the Publications Office has no English text of them; each commit carries
  `Language:`.
- Only the articles are recorded, as for every act here. An act with no articles is one file, `text.md`; a sole article
  is `art-sole.md`.
- Typesetting is normalised as everywhere in this record, and the consolidation markers (▼B, ►M1 … ◄) are dropped.
  An article ends where the signatures ('Done at …') or an annex heading begin, and footnotes ('(1) OJ L …') are left
  out. Where the source runs a list's items into one paragraph, they stay on one line.
- `>TABLE>` and `>PIC FILE=…>` are the source's own marks where its text omits a table or a picture
  ({n_table} acts).
- {n_pre} commits are dated 1 January 1970: in force before 1970, with the real day in their `In-force` trailer.
- Each commit also carries `Act-path:` (the act's folder). Committer dates go on from the published head, one second
  per commit, so they never go backwards.
- Corpus part: `{part}`, sha256 `{sha}` ({len(raw)} bytes). `tools/plan_acts.py` writes it from the documents;
  `tools/append_acts.py` appends it with `tools/build.py`'s messages and `tools/append.py`'s writer.

Left out of this append, to be added when read again:

{held_lines}'''
    docs['REPRODUCE.md'] = rep.rstrip('\n') + '\n'

    ts, tz = clock.stamp(a.docs_date).split()
    w.commit(committer, f'{min(int(ts), int(time.time()))} {tz}', committer,
             f'Documentation, tables, tools and REPRODUCE.md\n\nAppended {len(log)} acts to {head[:12]}; corpus part '
             f'sha256 {sha}, data retrieved {a.retrieved}.\n', docs)
    for name, mark in sorted(tags.items()):
        if name not in existing_tags:
            w.tag(name, mark)
    w.finish()
    git(repo, '-c', 'checkout.workers=0', 'checkout', '-q', '-f', 'main')
    new_head = git(repo, 'rev-parse', 'main').strip()
    if subprocess.run(['git', 'merge-base', '--is-ancestor', head, new_head], cwd=repo).returncode:
        raise SystemExit('the published head is not an ancestor of the new main')
    summary.update({'main': new_head, 'tags_added': sum(1 for t in tags if t not in existing_tags)})
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
