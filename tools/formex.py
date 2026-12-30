"""Read an Official Journal act in Formex 4 (the Publications Office's XML) into articles: {num, heading, lines}."""
import io, re, zipfile
import xml.etree.ElementTree as ET
SKIP = {'NOTE', 'BIB.INSTANCE', 'BIB.DATA', 'PREAMBLE', 'SIGNATURE', 'GR.ANNEX', 'ANNEX', 'NO.ELI'}
BLOCK = {'P', 'ALINEA', 'PARAG', 'LIST', 'ITEM', 'NP', 'TXT', 'TBL', 'ROW', 'CELL', 'CORPUS', 'GR.SEQ', 'TITLE', 'TI', 'STI', 'TI.ART',
         'STI.ART', 'ARTICLE', 'DIVISION', 'QUOT.S', 'DLIST', 'DLIST.ITEM', 'TERM', 'DEFINITION', 'INTRO', 'NO.PARAG', 'NO.P', 'CONSID',
         'VISA', 'GR.VISA', 'GR.CONSID', 'GR.TBL', 'BLK', 'TI.BLK', 'STI.BLK', 'GR.NOTES', 'ENACTING.TERMS', 'ENACTING.TERMS.CJT', 'TI.CJT',
         'CONTENTS', 'ACT', 'FINAL', 'AGR', 'PROT', 'LETTER', 'TOC', 'GR.ANNOTATION', 'ANNOTATION', 'PL.DATE', 'COMMENT', 'TI.GR.SEQ', 'STI.GR.SEQ', 'KEYWORD', 'FORMULA.S'}
MARK = {'QUOT.START': "'", 'QUOT.END': "'"}
def clean(s): return re.sub(r'\s+', ' ', s).strip()

def group(t):
    """4965800 -> 4 965 800, 914522,15 -> 914 522,15: how the Official Journal prints a number marked as one."""
    m = re.fullmatch(r'(\s*[-+]?)(\d{4,})((?:[.,]\d+)?\s*)', t)
    return m[1] + re.sub(r'(?<=\d)(?=(?:\d{3})+$)', ' ', m[2]) + m[3] if m and not m[2].startswith('0') else t

class W:
    """Collect block lines; a number (NO.P, NO.PARAG) stays on the line of the text that follows it."""
    def __init__(self): self.lines, self.buf, self.hold = [], '', ''
    def flush(self):
        t = clean(self.buf); self.buf = ''
        if t:
            self.lines.append(clean(f'{self.hold} {t}')); self.hold = ''
    def walk(self, e):
        tag = e.tag if isinstance(e.tag, str) else ''
        if tag in SKIP or not tag: return
        if tag in MARK: self.buf += MARK[tag]; return
        if tag in ('INCL.ELEMENT', 'IMG'): self.flush(); self.lines.append('>PIC FILE>'); return
        if tag in ('NO.P', 'NO.PARAG'):
            self.flush(); w = W(); w.kids(e); w.flush(); self.hold = clean(f'{self.hold} ' + ' '.join(w.lines)); return
        b = tag in BLOCK
        if b: self.flush()
        if tag == 'FT' and e.get('TYPE') in ('NUMBER', 'DECIMAL') and len(e) == 0:
            self.buf += group(e.text or ''); return
        self.kids(e)
        if b: self.flush()
        if tag in ('NP', 'PARAG', 'ITEM') and self.hold: self.lines.append(self.hold); self.hold = ''
    def kids(self, e):
        self.buf += e.text or ''
        for k in e: self.walk(k); self.buf += k.tail or ''

def lines_of(nodes):
    w = W()
    for n in nodes: w.walk(n)
    w.flush()
    if w.hold: w.lines.append(w.hold)
    return w.lines

def top_articles(e):
    for k in e:
        if k.tag == 'ARTICLE': yield k
        elif k.tag not in ('QUOT.S', 'NOTE', 'SIGNATURE', 'ANNEX'): yield from top_articles(k)

def number(e):
    ti = e.find('TI.ART'); t = clean(' '.join(lines_of([ti]))) if ti is not None else ''
    m = re.search(r'(?:\b|(?<=Article))(\d+)\s*([a-z]{0,3})\b', t)
    if m and re.match(r'(?i)art', t): return m[1] + m[2], t
    if re.search(r'(?i)\b(sole|single|only)\b', t): return 'sole', t
    if re.search(r'(?i)\bone\b', t): return '1', t
    return None, t

def read_act(root):
    """(articles, problems)"""
    en = root.find('ENACTING.TERMS')
    if en is None: en = root.find('.//ENACTING.TERMS')
    if en is None: return None, ['no enacting terms']
    arts, bad = [], []
    for a in top_articles(en):
        n, t = number(a)
        if not n: bad.append(f'article title {t!r}'); continue
        st = a.find('STI.ART')
        body = [k for k in a if k.tag not in ('TI.ART', 'STI.ART')]
        arts.append({'num': n, 'heading': clean(' '.join(lines_of([st]))) if st is not None else '', 'lines': lines_of(body)})
    if not arts and not bad: arts = [{'num': 'text', 'heading': '', 'lines': lines_of([en])}]
    fin = root.find('FINAL')
    if fin is not None and arts:
        out = []
        for k in fin:
            if k.tag == 'SIGNATURE': break
            out += lines_of([k])
        arts[-1]['lines'] += [x for x in out if not re.match(r'Done at\b', x)]
    return arts, bad

def ident(root):
    b = root.find('.//BIB.INSTANCE')
    if b is None: return None
    ns = []
    for d in b.findall('NO.DOC'):
        n, y = d.findtext('NO.CURRENT'), d.findtext('YEAR')
        if n and y and re.fullmatch(r'\d+', n.strip()) and re.fullmatch(r'\d+', y.strip()):
            y = int(y); y = y + (1900 if 50 < y < 100 else 2000 if y < 51 else 0); ns.append((y, int(n)))
    d = b.find('DATE')
    return {'nos': ns, 'date': d.get('ISO') if d is not None else None, 'lang': b.findtext('LG.DOC')}

def acts_in(raw):
    out = []
    z = zipfile.ZipFile(io.BytesIO(raw))
    for n in sorted(z.namelist()):
        if not n.lower().endswith('.xml') or '.doc.' in n or '.toc.' in n: continue
        try: r = ET.fromstring(z.read(n))
        except ET.ParseError as x: out.append((n, None, str(x))); continue
        out.append((n, r, None))
    return out
