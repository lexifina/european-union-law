"""Read an act from the Publications Office's web text (XHTML, old HTML, or article-per-heading text) into articles."""
import re
import xhtml
HEAD=re.compile(r"^(?:#+ )?(?:Article|ARTICLE|Art\.|Artikel)\s*(\d+|premier|PREMIER)\s*([a-z]{0,3})\.?$")
FR=re.compile(r"\b(?:le|la|les|du|des|présente?|considérant|règlement|être|aux)\b",re.I);EN=re.compile(r"\b(?:the|of|shall|and|this|to)\b",re.I)
DE=re.compile(r"\b(?:der|die|das|und|des|dieser?|ist|den)\b",re.I)
def language(t):
    n={'en':len(EN.findall(t)),'fr':len(FR.findall(t)),'de':len(DE.findall(t))};b=max(n,key=n.get)
    return b if b=='en' or n[b]>2*n['en'] else 'en'
def renum(x): return 1 if x.lower()=='premier' else int(x)
SOLE=re.compile(r"^(?:#+ )?(?:Sole|Single|Only|Unique) [Aa]rticle\.?$|^Article unique$|^(?:SOLE|SINGLE) ARTICLE$")
START=re.compile(r"(?:\b(?:HAS|HAVE)\b.*\b(?:ADOPTED|DECIDED|AGREED|RESOLVED|DRAWN UP)\b.*|(?:A|ONT) (?:ADOPTÉ|ARRÊTÉ|DÉCIDÉ).*|HEREBY (?:DECIDES?|AGREES?).*|AS FOLLOWS|HAVE AGREED.*|DECIDES)\s*:?$")
STOP=re.compile(r"^(?:Done at\b|ANNEX(?:E?S)?\b|PROTOCOL\b|Fait à\b|Geschehen zu\b|FINAL ACT\b|JOINT DECLARATION|IN WITNESS WHEREOF\b|For the (?:Commission|Council|EEA Joint Committee|European Parliament)\b|The President$|\(\s*\d+\s*\)\s*OJ\b|ELI:|ISSN )")
DIV=re.compile(r"^(?:TITLE|CHAPTER|PART|SECTION|Section|Chapter|Title)\s+[IVXLC\d]+\b")
def lines(raw,ext):
    if ext=='md': return [(x.strip(),'') for x in raw.decode('utf8','replace').split('\n') if x.strip()]
    t=raw
    if b'TexteOnly' in t: t=t[t.index(b'TexteOnly')+11:]
    return [(b.text,b.cls or '') for b in xhtml.blocks(t) if b.text]
def read(raw,ext,letters=False):
    """(articles, problem)"""
    L=lines(raw,ext); st=next((i for i,(x,c) in enumerate(L) if START.search(x)),None)
    hs=[i for i,(x,c) in enumerate(L) if (HEAD.match(x) or SOLE.match(x)) and (st is None or i>st)]
    if not hs:
        if st is None:
            if not letters or ext=='md': return None,'no articles and no enacting words'
            body=[]
            for x,c in L:
                if STOP.match(x) and body and len(body)>8: break
                body.append(x)
            return [{'num':'text','heading':'','lines':[x for x in body if not re.match(r"^(?:EN|L \d+/\d+|\d+\.\d+\.\d{4}|Official Journal of the European (?:Union|Communities)|L_\S+\.xml)$",x)]}],None
        body=[]
        for x,c in L[st+1:]:
            if STOP.match(x): break
            body.append(x)
        return ([{'num':'text','heading':'','lines':body}],None) if body else (None,'no text after the enacting words')
    arts=[];want=1
    keep=[]
    cut=None
    for i in hs:
        m=HEAD.match(L[i][0])
        if not m: keep.append((i,'sole'));continue
        n=renum(m[1])
        if n==1 and want>2: cut=i;break   # an annexed protocol starts its own numbering
        if n==want or (n==want-1 and m[2]): keep.append((i,str(n)+m[2]));want=n+1
    if not keep: return None,'articles do not start at 1'
    if cut is None and len(keep)<len(hs)*.5: return None,'article numbers out of order'
    for j,(i,num) in enumerate(keep):
        e=keep[j+1][0] if j+1<len(keep) else (cut or len(L));b=[];h=''
        for x,c in L[i+1:e]:
            if STOP.match(x): break
            if re.search(r'sti-art|stitle-article',c) and not b: h=x;continue
            b.append((x,c))
        while b and (DIV.match(b[-1][0]) or re.search(r'ti-section|title-division|ti-grseq',b[-1][1])): b.pop()
        while len(b)>1 and DIV.match(b[-2][0]) and len(b[-1][0])<150: b=b[:-2]
        arts.append({'num':num,'heading':h,'lines':[x for x,c in b]})
    return arts,None
