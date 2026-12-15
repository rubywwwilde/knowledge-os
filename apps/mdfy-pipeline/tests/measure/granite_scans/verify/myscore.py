import json,re,unicodedata,sys
from collections import Counter
B='./'
def norm(m):
    t=unicodedata.normalize('NFC',m)
    t=re.sub(r'^\s*\|?[-:| ]+\|\s*$',' ',t,flags=re.M)
    t=re.sub(r'[|#*_`]',' ',t).replace('№','No')
    return re.sub(r'\s+',' ',t).strip()
def lev(a,b):
    p=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        c=[i]
        for j,y in enumerate(b,1):
            c.append(min(p[j]+1,c[-1]+1,p[j-1]+(x!=y)))
        p=c
    return p[-1]
def words(t): return re.findall(r'\w+(?:[.@-]\w+)*',t.lower())
L="AaBCcEeHKkMOoPpTXxYyIi";R="АаВСсЕеНКкМОоРрТХхУуІі"
T=str.maketrans(L,R)
for run in ['ocr-earlier','ocr-current','granite-auto','granite-fine','docling-vlm']:
    d=json.load(open(B+f'runs/{run}.json'))
    for n,p in d['pages'].items():
        ref=norm(open(B+f'pages/{n}.txt').read());hyp=norm(p['markdown'])
        if not ref: print(run,n,'empty-ref',repr(hyp));continue
        rw,hw=Counter(words(ref)),Counter(words(hyp))
        hit=sum((rw&hw).values())
        f=lambda c:Counter(w.translate(T) for w in c.elements())
        la=sum((f(rw)&f(hw)).values())-hit
        extra=''
        if n=='ru-table':
            ref_rows=[[c.strip() for c in l.strip().strip('|').split('|')] for l in open(B+'pages/ru-table.txt') if l.strip().startswith('|') and not re.match(r'^\s*\|[-:| ]+\|\s*$',l)]
            got=[[c.strip() for c in r.strip().strip('|').split('|')] for r in p['markdown'].splitlines() if r.strip().startswith('|') and not re.match(r'^\s*\|[-:| ]+\|\s*$',r)]
            ok=sum(1 for r,rr in zip(got,ref_rows) for c,rc in zip(r,rr) if c.replace('№','No')==rc)
            extra=f' cells {ok} ({len(ref_rows)} ref rows, {len(got)} got)'
        print(f"{run:13}{n:12} CER {100*lev(hyp,ref)/len(ref):5.2f} words {hit}/{sum(rw.values())} la {la} sec {p['seconds']}{extra}")
