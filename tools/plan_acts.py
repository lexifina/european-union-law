"""Plan the acts to append to european-union-law: one JSON line per act (corpus act form) + a report.

    python -X utf8 plan.py <eu workspace> <repo clone> <out dir> --docs-date YYYY-MM-DD
"""
import argparse
import collections
import html
import json
import re
import sys
from pathlib import Path

KINDS = {  # (sector, CELEX type) -> (folder kind, short label)
    ('3', 'R'): ('regulation', 'Regulation'),
    ('3', 'L'): ('directive', 'Directive'),
    ('3', 'D'): ('decision', 'Decision'),
    ('3', 'O'): ('guideline', 'Guideline'),
    ('3', 'Q'): ('institutional-act', 'Institutional act'),
    ('3', 'E'): ('cfsp-act', 'CFSP act'),
    ('3', 'F'): ('jha-act', 'JHA act'),
    ('3', 'S'): ('ecsc-decision', 'ECSC decision'),
    ('3', 'K'): ('ecsc-recommendation', 'ECSC recommendation'),
    ('3', 'J'): ('concentration-decision', 'Concentration decision'),
    ('2', 'A'): ('agreement', 'Agreement'),
    ('2', 'D'): ('agreement-body-act', 'Agreement body act'),
    ('4', 'A'): ('member-states-agreement', "Member States' agreement"),
    ('4', 'D'): ('member-states-decision', "Member States' decision"),
}
# Sector 3 kinds whose CELEX number is the act's own number (year/number); the others are cited by CELEX.
OWN_NUMBER = {'R', 'L', 'D', 'E', 'F', 'S', 'K'}

CEL3 = re.compile(r'^([234])(\d{4})([A-Z])(\d+)(?:\((\d+)\)|P(\d+))?$')
CEL1 = re.compile(r'^1(\d{4})([A-Z])(?:/(.+))?$')

TRANS = str.maketrans({' ': ' ', ' ': ' ', ' ': ' ', ' ': ' ', '‘': "'", '’': "'",
                       '‚': "'", '‛': "'", '′': "'", '“': "'", '”': "'", '„': "'",
                       '″': "'", '–': '-', '—': '-', '−': '-', '­': None, '​': None,
                       '﻿': None})


MARK = re.compile(r'[▼►]\s?(?:(?:B|[MACR]\d+)(?=\s|$|[▼►◄])\s?)?|\s?◄')  # consolidation markers: ▼B ▼M1 ►M2 … ◄


OJ_HEADER = re.compile(r'^Official Journal [LC] \d+')
FOOTNOTE = re.compile(r'^\(\s*\d*\s*\)\s*(?:OJ|ABl\.|JO)\s+[LC]?\s*\d')  # '(1) OJ L 226, 13.8.1987, p. 2.'
END = re.compile(r'^(?:Done at\b|Fait à\b|Geschehen zu\b|ANNEXE?S?\b(?!.*\b(?:shall|is|are|be|replaced|amended|SHALL|IS|ARE|BE|REPLACED|AMENDED)\b))')


def norm(s: str) -> str:
    """The repository's typesetting rule: spaces, quotes (double and typographic become ') and dashes (-) normalised
    once; HTML entities decoded; consolidation markers dropped."""
    s = MARK.sub(' ', html.unescape(s)).translate(TRANS).replace('"', "'")
    return re.sub(r'\s+', ' ', s).strip()


def place(celex: str, sector: str, typ: str):
    """(slug, path, short, kind) or None."""
    if sector == '1':
        m = CEL1.match(celex)
        if not m:
            return None
        year, letter, rest = m.groups()
        num = letter.lower() + ('-' + re.sub(r'[^a-z0-9]+', '-', rest.lower()).strip('-') if rest else '')
        return f'treaty-{year}-{num}', f'treaty/{year}/{num}', f'Treaty document {celex}', 'treaty'
    m = CEL3.match(celex)
    if not m or (sector, typ) not in KINDS or m.group(1) != sector or m.group(3) != typ:
        return None
    _, year, _, digits, suf, page = m.groups()
    kind, label = KINDS[(sector, typ)]
    # Five-digit numbers (0xxxx, acts published in the C series) and page-suffixed numbers are not the act's own
    # number: they are kept as written and the act is cited by CELEX, as are sectors 2 and 4 (date-based numbers
    # before 2015) and the sector 3 kinds numbered by the Publications Office.
    own = sector == '3' and typ in OWN_NUMBER and len(digits) == 4 and not page
    num = (str(int(digits)) if sector == '3' and len(digits) == 4 else digits) \
        + (f'-{suf}' if suf else '') + (f'-p{page}' if page else '')
    short = f'{label} {year}/{int(digits)}' + (f' ({suf})' if suf else '') if own else f'{label} {celex}'
    return f'{kind}-{year}-{num}', f'{kind}/{year}/{num}', short, kind


def unit_key(num: str, width: int):
    if num == 'text':
        return 'text', 'Text'
    if num == 'sole':
        return 'art-sole', 'Sole article'
    m = re.fullmatch(r'(\d+)([a-z]*)', num)
    if not m:
        return None, None
    n, suf = m.groups()
    return f'art-{int(n):0{width}d}' + (f'-{suf}' if suf else ''), f'Article {int(n)}{suf}'


def units_of(d: dict) -> tuple[dict, list[str]]:
    nums = [a['num'] for a in d['arts']]
    width = max([3] + [len(str(int(x))) for x in (re.match(r'\d+', n).group() for n in nums if re.match(r'\d+', n))])
    out, problems = {}, []
    for a in d['arts']:
        key, label = unit_key(a['num'], width)
        if not key:
            problems.append(f'number {a["num"]!r}')
            continue
        base, i = key, 1
        while key in out:  # the source repeats a number (e.g. an article inserted twice): -2, -3 ...
            i += 1
            key = f'{base}-{i}'
        lines = [norm(x) for x in a['lines']]
        lines = [x for x in lines if x and not OJ_HEADER.match(x) and not FOOTNOTE.match(x)]
        # Signatures and annexes are not recorded (the repository's rule): an article ends at 'Done at …' or at an
        # ANNEX heading, where the reader ran the end of the act into the last article.
        cut = next((i for i, x in enumerate(lines) if END.match(x)), None)
        if cut is not None:
            lines = lines[:cut]
        if not lines:
            problems.append(f'{a["num"]}: no text')
            continue
        head = [] if key == 'text' else [f'# {label}'] + ([norm(a['heading'])] if norm(a.get('heading') or '') else [])
        out[key] = {'label': label + (f' ({i})' if i > 1 else ''), 'kind': 'art', 'text': '\n'.join(head + lines) + '\n'}
    return out, problems


GLUE = re.compile(r'(?:^|[.;:)]\s+)Article (\d+)[a-z]*(?=\s|$)')


def glued(units: dict) -> bool:
    """An 'Article N' at a sentence boundary inside another article, N missing from the act (or the next number after
    its last): the reader ran that article's heading, and its text, into the one before."""
    nums = {int(m.group(1)) for k in units for m in [re.match(r'art-(\d+)', k)] if m}
    if not nums:
        return False
    miss = set(range(min(nums), max(nums) + 2)) - nums
    for u in units.values():
        for line in u['text'].split('\n')[1:]:
            if any(int(m.group(1)) in miss for m in GLUE.finditer(line)):
                return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ws')
    ap.add_argument('repo')
    ap.add_argument('out')
    ap.add_argument('--docs-date', required=True)
    a = ap.parse_args()
    ws, repo, out = Path(a.ws), Path(a.repo), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(x) for x in open(ws / 'parsed/eu/missing_from_global_law.jsonl', encoding='utf-8')]
    cel = {}
    for x in open(ws / 'parsed/eu/cellar.jsonl', encoding='utf-8'):
        r = json.loads(x)
        cel[r['celex'].replace('_', '/')] = r
    held_paths = json.loads((repo / 'data/paths.json').read_text(encoding='utf-8'))['paths']
    held = json.loads((repo / 'data/versions.json').read_text(encoding='utf-8'))['acts']
    held_celex = {x['url'].split('CELEX:')[-1].split('/TXT')[0] for x in held if x.get('url')}
    held_slugs = set(held_paths) | {x['slug'] for x in held}
    law_keys = {}
    import csv
    for r in csv.DictReader(open(repo / 'data/laws.csv', encoding='utf-8')):
        law_keys[r['key']] = r
    rep = collections.Counter()
    skipped = collections.defaultdict(list)
    acts = []
    seen = set()
    xd = ws / 'raw/eu/extra'
    for r in rows:
        c = r['celex']
        if c in held_celex:
            skipped['already held'].append(c); continue
        f = xd / (c.replace('/', '_') + '.json')
        if not f.exists():
            skipped['no text'].append(c); continue
        d = json.loads(f.read_text(encoding='utf-8'))
        if d.get('source') or d.get('items') or d.get('item'):
            skipped['read from a PDF scan or text item (not checked)'].append(c); continue
        p = place(c, r['sector'], r['type'])
        if not p:
            skipped['no folder rule'].append(c); continue
        slug, path, short, kind = p
        if slug in held_slugs or slug in seen:
            skipped['slug taken'].append(c); continue
        units, probs = units_of(d)
        if probs:
            rep['acts with unit problems'] += 1
        if not units:
            skipped['no units'].append(c); continue
        if glued(units):
            skipped['an article heading runs into the article before (to read again)'].append(c); continue
        if kind == 'treaty':
            skipped['Treaty documents (CELEX sector 1): fragments and contents pages, held for the Treaty history'].append(c)
            continue
        body = ' '.join(x for u in units.values() for x in u['text'].split('\n') if x and not x.startswith('# '))
        t0 = norm(r.get('title') or d.get('title') or cel.get(c, {}).get('title') or '')
        header_page = any(OJ_HEADER.match(norm(x)) for y in d['arts'] for x in y['lines']) and len(body) < 400
        if len(body) < 40 or header_page or (t0 and body.strip(' .').lower() == t0.strip(' .').lower()):
            skipped['title only: the source has no text of the act'].append(c); continue
        m = cel.get(c, {})
        title = norm(r.get('title') or d.get('title') or m.get('title') or '')
        if title.endswith(' # CONTENTS'):
            title = title[:-11]
        if not title:
            rep['title from short'] += 1
            title = short
        consolidated = d['version'] != c
        note = []
        if consolidated:
            cm = re.search(r'-(\d{4})(\d{2})(\d{2})$', d['version'])
            if not cm:
                skipped['consolidated version without a date'].append(c); continue
            frm = '-'.join(cm.groups())
            first_law = None
            mods = d.get('mods') or {}
            earlier = [c] + [v for k, v in sorted(mods.items(), key=lambda kv: int(re.sub(r'\D', '', kv[0]) or 0)) if v != c]
            rep['consolidated'] += 1
        else:
            frm = m.get('eif')
            # Cellar writes 1001-01-01 for an unknown day: anything before the first Treaty (1951) is not a date.
            if not frm or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', frm) or frm >= '9999' or frm < '1951-01-01':
                frm = r['date']
                note.append('The source gives no entry-into-force date for this act; it is dated by the date of the '
                            'act itself.')
                rep['dated by the act date'] += 1
            first_law = slug
            earlier = []
            amended = [x for x in (m.get('amended_by') or []) if x != c]
            if amended:
                rep['as enacted, amended later (no consolidated text)'] += 1
                note.append(f'The source publishes no consolidated text of this act. {len(amended)} later act'
                            f'{"s" if len(amended) > 1 else ""} amend{"" if len(amended) > 1 else "s"} it '
                            f'({", ".join(amended[:6])}{", ..." if len(amended) > 6 else ""}); their changes are not '
                            'yet in this record.')
        if not frm or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', frm):
            skipped['no date'].append(c); continue
        if frm > a.docs_date:
            skipped['in force after the docs date'].append(c); continue
        lang = d.get('lang')
        if lang:
            name = {'fr': 'French', 'de': 'German'}.get(lang, lang)
            note.append(f'The source has no English text of this act; this is its {name} text, equally authentic.')
            rep[f'text in {name}'] += 1
        seen.add(slug)
        rep[kind] += 1
        acts.append({
            'slug': slug, 'path': path, 'short': short, 'title': title, 'celex': c, 'kind': kind,
            'url': r['eur_lex'].split('?uri=CELEX:')[0] + '?uri=CELEX:' + c,
            'lang': lang or 'en', 'enacted': r.get('date'),
            'first_law': first_law,
            'earlier_laws': [{'celex': e, 'title': title if e == c else norm(cel.get(e, {}).get('title') or ''),
                              'date': r.get('date') if e == c else cel.get(e, {}).get('date')} for e in earlier],
            'versions': [{'from': frm, 'source_url': r['cellar'] if not consolidated else
                          f'http://publications.europa.eu/resource/celex/{d["version"]}',
                          'units': units, 'note': ' '.join(note) or None}],
        })
    # Folder sizes after the append (a year folder holds one entry per act).
    have = collections.Counter('/'.join(v.split('/')[:2]) for v in held_paths.values() if v.count('/') == 2)
    new = collections.Counter('/'.join(x['path'].split('/')[:2]) for x in acts)
    kinds = collections.Counter(x['path'].split('/')[0] for x in acts) + collections.Counter(
        v.split('/')[0] for v in held_paths.values() if v.count('/') == 2)
    over = {k: (have[k], new[k]) for k in set(have) | set(new) if have[k] + new[k] > 1000}
    with open(out / 'new_acts.jsonl', 'w', encoding='utf-8', newline='\n') as fh:
        for x in acts:
            fh.write(json.dumps(x, ensure_ascii=False) + '\n')
    report = {'rows': len(rows), 'acts': len(acts), 'units': sum(len(x['versions'][0]['units']) for x in acts),
              'counts': dict(rep), 'skipped': {k: len(v) for k, v in skipped.items()},
              'skipped_celex': {k: v for k, v in skipped.items()},
              'year_folders_over_1000': over, 'kind_folders': {k: v for k, v in kinds.items()},
              'max_year_folder': max((have[k] + new[k], k) for k in set(have) | set(new)),
              'from_min': min(x['versions'][0]['from'] for x in acts),
              'from_max': max(x['versions'][0]['from'] for x in acts),
              'law_keys_reused': sum(1 for x in acts if x['first_law'] in law_keys)}
    (out / 'plan_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'skipped_celex'}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
